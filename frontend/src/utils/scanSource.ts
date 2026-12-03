/**
 * Côté navigateur du scan : pages d'un PDF ou d'images → lecture des feuilles (QR, cases) et image
 * redressée en JPEG gris pour l'archive. Le calcul lui-même est dans `omr.ts`.
 */

import jsQR from "jsqr";

import {
  type Box,
  type GrayImage,
  type ScanMarks,
  type SheetQuestionLayout,
  darkThreshold,
  locateSheet,
  parseQrPayload,
  readMarks,
  toGray,
  warpToPage,
} from "./omr";

export type ScanLayoutVersion = {
  public_code: string;
  version_id: number;
  label: string;
  set_id: number;
  rtl: boolean;
  sheets: { sheet_no: number; questions: SheetQuestionLayout[] }[];
};

export type ScanLayout = {
  page: [number, number];
  markers: Box[];
  qr: Box;
  versions: ScanLayoutVersion[];
};

export type ScanPage = { name: string; image: ImageData };

export type PageReading =
  | { ok: true; name: string; code: string; sheetNo: number; label: string; marks: ScanMarks; jpeg: Blob }
  | { ok: false; name: string; reason: "qr" | "code" | "sheet" | "markers" };

const RENDER_DPI = 150;
const MAX_IMAGE_WIDTH = 1800;
const ARCHIVE_PX_PER_MM = 5; // 1050 × 1485 px, assez pour relire les marques et le nom
const JPEG_QUALITY = 0.7;

function canvas(width: number, height: number): HTMLCanvasElement {
  const c = document.createElement("canvas");
  c.width = width;
  c.height = height;
  return c;
}

async function pdfPages(file: File): Promise<ScanPage[]> {
  const pdfjs = await import("pdfjs-dist");
  const worker = await import("pdfjs-dist/build/pdf.worker.min.mjs?url");
  pdfjs.GlobalWorkerOptions.workerSrc = worker.default;
  const doc = await pdfjs.getDocument({ data: await file.arrayBuffer() }).promise;
  const pages: ScanPage[] = [];
  for (let n = 1; n <= doc.numPages; n += 1) {
    const page = await doc.getPage(n);
    const viewport = page.getViewport({ scale: RENDER_DPI / 72 });
    const c = canvas(Math.round(viewport.width), Math.round(viewport.height));
    const ctx = c.getContext("2d", { willReadFrequently: true })!;
    ctx.fillStyle = "#fff";
    ctx.fillRect(0, 0, c.width, c.height);
    await page.render({ canvasContext: ctx, viewport }).promise;
    pages.push({ name: `${file.name} · ${n}`, image: ctx.getImageData(0, 0, c.width, c.height) });
  }
  await doc.destroy();
  return pages;
}

async function imagePage(file: File): Promise<ScanPage> {
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, MAX_IMAGE_WIDTH / bitmap.width);
  const c = canvas(Math.round(bitmap.width * scale), Math.round(bitmap.height * scale));
  const ctx = c.getContext("2d", { willReadFrequently: true })!;
  ctx.drawImage(bitmap, 0, 0, c.width, c.height);
  bitmap.close();
  return { name: file.name, image: ctx.getImageData(0, 0, c.width, c.height) };
}

/** Toutes les pages des fichiers choisis (PDF : une image par page). */
export async function loadScanPages(files: File[]): Promise<ScanPage[]> {
  const pages: ScanPage[] = [];
  for (const file of files) {
    if (file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf")) {
      pages.push(...(await pdfPages(file)));
    } else {
      pages.push(await imagePage(file));
    }
  }
  return pages;
}

function findQr(image: ImageData) {
  const direct = jsQR(image.data, image.width, image.height, { inversionAttempts: "dontInvert" });
  if (direct) return direct;
  // Scan très net ou très grand : une version réduite aide parfois le détecteur.
  const c = canvas(Math.round(image.width / 2), Math.round(image.height / 2));
  const ctx = c.getContext("2d", { willReadFrequently: true })!;
  const full = canvas(image.width, image.height);
  full.getContext("2d")!.putImageData(image, 0, 0);
  ctx.drawImage(full, 0, 0, c.width, c.height);
  const small = ctx.getImageData(0, 0, c.width, c.height);
  const found = jsQR(small.data, small.width, small.height, { inversionAttempts: "attemptBoth" });
  if (!found) return null;
  const up = (p: { x: number; y: number }) => ({ x: p.x * 2, y: p.y * 2 });
  return {
    ...found,
    location: {
      ...found.location,
      topLeftCorner: up(found.location.topLeftCorner),
      topRightCorner: up(found.location.topRightCorner),
      bottomLeftCorner: up(found.location.bottomLeftCorner),
    },
  };
}

function grayJpeg(page: GrayImage): Promise<Blob> {
  const c = canvas(page.width, page.height);
  const ctx = c.getContext("2d")!;
  const rgba = ctx.createImageData(page.width, page.height);
  for (let i = 0, j = 0; i < page.data.length; i += 1, j += 4) {
    rgba.data[j] = rgba.data[j + 1] = rgba.data[j + 2] = page.data[i];
    rgba.data[j + 3] = 255;
  }
  ctx.putImageData(rgba, 0, 0);
  return new Promise((resolve, reject) =>
    c.toBlob((blob) => (blob ? resolve(blob) : reject(new Error("jpeg"))), "image/jpeg", JPEG_QUALITY),
  );
}

export async function readScanPage(page: ScanPage, layout: ScanLayout): Promise<PageReading> {
  const qr = findQr(page.image);
  const payload = qr ? parseQrPayload(qr.data) : null;
  if (!qr || !payload) return { ok: false, name: page.name, reason: "qr" };
  const version = layout.versions.find((v) => v.public_code === payload.code);
  if (!version) return { ok: false, name: page.name, reason: "code" };
  const sheet = version.sheets.find((s) => s.sheet_no === payload.sheetNo);
  if (!sheet) return { ok: false, name: page.name, reason: "sheet" };
  const gray = toGray(page.image.data, page.image.width, page.image.height);
  const threshold = darkThreshold(gray);
  const located = locateSheet(
    gray,
    threshold,
    {
      topLeft: qr.location.topLeftCorner,
      topRight: qr.location.topRightCorner,
      bottomLeft: qr.location.bottomLeftCorner,
    },
    layout.qr,
    layout.markers,
  );
  if ("error" in located) return { ok: false, name: page.name, reason: "markers" };
  const marks = readMarks(gray, threshold, located.h, sheet.questions);
  const jpeg = await grayJpeg(warpToPage(gray, located.h, layout.page, ARCHIVE_PX_PER_MM));
  return { ok: true, name: page.name, code: payload.code, sheetNo: payload.sheetNo, label: version.label, marks, jpeg };
}

export const ARCHIVE_SCALE = ARCHIVE_PX_PER_MM;
