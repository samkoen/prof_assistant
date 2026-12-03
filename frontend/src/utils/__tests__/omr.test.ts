import { describe, expect, it } from "vitest";

import {
  type Box,
  type GrayImage,
  type Matrix3,
  type Point,
  darkThreshold,
  homography,
  locateSheet,
  parseQrPayload,
  project,
  readMarks,
  warpToPage,
} from "../omr";

const PAGE: [number, number] = [210, 297];
const MARKERS: Box[] = [
  [10, 10, 8, 8],
  [192, 10, 8, 8],
  [10, 279, 8, 8],
  [192, 279, 8, 8],
];
const QR: Box = [22, 12, 26, 26];

const inBox = (p: Point, [x, y, w, h]: Box) => p.x >= x && p.x <= x + w && p.y >= y && p.y <= y + h;

/** Feuille « scannée » : chaque pixel est ramené en mm par l'inverse de `toPx` puis colorié. */
function render(toPx: Matrix3, size: [number, number], paint: (mm: Point) => number): GrayImage {
  const toMm = homography(
    [{ x: 0, y: 0 }, { x: 210, y: 0 }, { x: 0, y: 297 }, { x: 210, y: 297 }].map((p) => project(toPx, p)),
    [{ x: 0, y: 0 }, { x: 210, y: 0 }, { x: 0, y: 297 }, { x: 210, y: 297 }],
  );
  const [width, height] = size;
  const data = new Uint8ClampedArray(width * height);
  for (let y = 0; y < height; y += 1) {
    for (let x = 0; x < width; x += 1) {
      data[y * width + x] = paint(project(toMm, { x: x + 0.5, y: y + 0.5 }));
    }
  }
  return { width, height, data };
}

function rotation(deg: number, scale: number, dx: number, dy: number): Matrix3 {
  const r = (deg * Math.PI) / 180;
  const c = Math.cos(r) * scale;
  const s = Math.sin(r) * scale;
  return [c, -s, dx, s, c, dy, 0, 0, 1];
}

const boxes: Box[] = [0, 1, 2, 3].map((i) => [34 + i * 7.5, 81.5, 5.5, 5.5]);
const questions = [{ question_id: 7, number: 1, multiple: false, option_ids: [70, 71, 72, 73], boxes }];

function paintSheet(mm: Point, extra?: (mm: Point) => boolean): number {
  if (mm.x < 0 || mm.y < 0 || mm.x > 210 || mm.y > 297) return 255;
  if (MARKERS.some((m) => inBox(mm, m))) return 0;
  // Faux QR : un carré plein bordé de blanc suffit (seule sa position compte ici).
  if (inBox(mm, [24, 14, 22, 22])) return 20;
  if (extra?.(mm)) return 10;
  for (const b of boxes) {
    const [x, y, w, h] = b;
    const edge = inBox(mm, b) && (mm.x - x < 0.3 || x + w - mm.x < 0.3 || mm.y - y < 0.3 || y + h - mm.y < 0.3);
    if (edge) return 30;
    // Lettre grise imprimée dans la case : doit rester « claire ».
    if (inBox(mm, [x + 2, y + 2, 1.5, 1.5])) return 170;
  }
  return 245;
}

function qrLocation(toPx: Matrix3) {
  return {
    topLeft: project(toPx, { x: QR[0], y: QR[1] }),
    topRight: project(toPx, { x: QR[0] + QR[2], y: QR[1] }),
    bottomLeft: project(toPx, { x: QR[0], y: QR[1] + QR[3] }),
  };
}

describe("omr", () => {
  it("homography maps the four points", () => {
    const src = [{ x: 0, y: 0 }, { x: 10, y: 0 }, { x: 0, y: 10 }, { x: 10, y: 10 }];
    const dst = [{ x: 5, y: 5 }, { x: 25, y: 7 }, { x: 3, y: 30 }, { x: 28, y: 33 }];
    const h = homography(src, dst);
    src.forEach((p, i) => {
      const q = project(h, p);
      expect(q.x).toBeCloseTo(dst[i].x, 6);
      expect(q.y).toBeCloseTo(dst[i].y, 6);
    });
  });

  it("parses the QR payload", () => {
    expect(parseQrPayload("EX1:ABCD2345:2")).toEqual({ code: "ABCD2345", sheetNo: 2 });
    expect(parseQrPayload("EX2:ABCD2345:1")).toBeNull();
    expect(parseQrPayload("hello")).toBeNull();
  });

  it("reads a tilted, offset scan", () => {
    const toPx = rotation(2.5, 4, 40, 10);
    const filled = (mm: Point) => inBox(mm, [boxes[2][0] + 0.6, boxes[2][1] + 0.6, 4.3, 4.3]);
    const image = render(toPx, [960, 1300], (mm) => paintSheet(mm, filled));
    const threshold = darkThreshold(image);
    expect(threshold).toBeLessThan(170);
    const located = locateSheet(image, threshold, qrLocation(toPx), QR, MARKERS);
    if ("error" in located) throw new Error("markers not found");
    const truth = project(toPx, { x: 120, y: 200 });
    const found = project(located.h, { x: 120, y: 200 });
    expect(Math.hypot(truth.x - found.x, truth.y - found.y)).toBeLessThan(2.5);

    const marks = readMarks(image, threshold, located.h, questions)["7"];
    expect(marks.fill[2]).toBeGreaterThan(0.8);
    for (const i of [0, 1, 3]) expect(marks.fill[i]).toBeLessThan(0.1);
    expect(Math.max(...marks.ring)).toBeLessThan(0.05);
  });

  it("reads an upside-down scan through the QR orientation", () => {
    const toPx = rotation(180, 4, 880, 1220);
    const filled = (mm: Point) => inBox(mm, [boxes[0][0] + 0.8, boxes[0][1] + 0.8, 4, 4]);
    const image = render(toPx, [900, 1250], (mm) => paintSheet(mm, filled));
    const threshold = darkThreshold(image);
    const located = locateSheet(image, threshold, qrLocation(toPx), QR, MARKERS);
    if ("error" in located) throw new Error("markers not found");
    const marks = readMarks(image, threshold, located.h, questions)["7"];
    expect(marks.fill[0]).toBeGreaterThan(0.8);
    expect(marks.fill[1]).toBeLessThan(0.1);
  });

  it("sees a circled box in the bands around it", () => {
    const toPx = rotation(0, 4, 20, 20);
    const [x, y, w, h] = boxes[1];
    const cx = x + w / 2;
    const cy = y + h / 2;
    const ring = (mm: Point) => Math.abs(Math.hypot(mm.x - cx, mm.y - cy) - 4.2) < 0.35;
    const image = render(toPx, [900, 1250], (mm) => paintSheet(mm, ring));
    const threshold = darkThreshold(image);
    const located = locateSheet(image, threshold, qrLocation(toPx), QR, MARKERS);
    if ("error" in located) throw new Error("markers not found");
    const below = { ...questions[0], question_id: 8, boxes: boxes.map(([bx, by, bw, bh]): Box => [bx, by + 8.5, bw, bh]) };
    const above = { ...questions[0], question_id: 6, boxes: boxes.map(([bx, by, bw, bh]): Box => [bx, by - 8.5, bw, bh]) };
    const marks = readMarks(image, threshold, located.h, [...questions, below, above]);
    expect(marks["7"].ring[1]).toBeGreaterThan(0.12);
    expect(marks["7"].ring[0]).toBeLessThan(0.12);
    // Le cercle déborde dans les bandes des lignes voisines, mais d'un seul côté.
    expect(marks["8"].ring[1]).toBeLessThan(0.12);
    expect(marks["6"].ring[1]).toBeLessThan(0.12);
  });

  it("refuses a page whose corner markers are missing", () => {
    const toPx = rotation(0, 4, 20, 20);
    const image = render(toPx, [900, 1250], (mm) => (inBox(mm, MARKERS[3]) ? 245 : paintSheet(mm)));
    const located = locateSheet(image, darkThreshold(image), qrLocation(toPx), QR, MARKERS);
    expect(located).toEqual({ error: "markers" });
  });

  it("warps the page back to A4", () => {
    const toPx = rotation(3, 4, 40, 10);
    const image = render(toPx, [960, 1300], (mm) => paintSheet(mm));
    const located = locateSheet(image, darkThreshold(image), qrLocation(toPx), QR, MARKERS);
    if ("error" in located) throw new Error("markers not found");
    const page = warpToPage(image, located.h, PAGE, 2);
    expect([page.width, page.height]).toEqual([420, 594]);
    expect(page.data[Math.round(14 * 2) * page.width + Math.round(14 * 2)]).toBeLessThan(50);
    expect(page.data[Math.round(150 * 2) * page.width + Math.round(100 * 2)]).toBeGreaterThan(200);
  });
});
