/**
 * Lecture d'une feuille de réponses scannée (phase 3), sans accès au DOM : testable sous vitest.
 *
 * Étapes : seuil sombre/clair de la page, position approximative par le QR code (il donne aussi le
 * sens de la page), recherche des 4 carrés noirs de coin, homographie millimètres → pixels, puis
 * taux de pixels sombres dans chaque case (`fill`) et dans les bandes au-dessus et au-dessous
 * (`ring`, case entourée). Le serveur décide ensuite ce qui est coché.
 */

export type Point = { x: number; y: number };
export type Box = [number, number, number, number]; // x, y, largeur, hauteur (mm)
export type Matrix3 = number[]; // 9 coefficients, ligne par ligne

export type GrayImage = { width: number; height: number; data: Uint8ClampedArray };

export type QrLocation = { topLeft: Point; topRight: Point; bottomLeft: Point };

export type SheetQuestionLayout = {
  question_id: number;
  number: number;
  multiple: boolean;
  option_ids: number[];
  boxes: Box[];
};

export type ScanMarks = Record<string, { fill: number[]; ring: number[] }>;

/** Marge intérieure exclue (bord imprimé de la case), en mm. */
export const INNER_MARGIN = 1.0;
/** Bandes testées au-dessus et au-dessous de la case, distance au bord en mm. */
export const RING_NEAR = 0.8;
export const RING_FAR = 2.2;
const SAMPLES = 9;

export function toGray(rgba: Uint8ClampedArray, width: number, height: number): GrayImage {
  const data = new Uint8ClampedArray(width * height);
  for (let i = 0, j = 0; i < data.length; i += 1, j += 4) {
    data[i] = (rgba[j] * 299 + rgba[j + 1] * 587 + rgba[j + 2] * 114) / 1000;
  }
  return { width, height, data };
}

/** Seuil d'Otsu, borné : le gris clair des lettres dans les cases doit rester « clair ». */
export function darkThreshold(image: GrayImage): number {
  const hist = new Array<number>(256).fill(0);
  for (let i = 0; i < image.data.length; i += 1) hist[image.data[i]] += 1;
  const total = image.data.length;
  let sum = 0;
  for (let t = 0; t < 256; t += 1) sum += t * hist[t];
  let sumB = 0;
  let weightB = 0;
  let best = 0;
  let threshold = 128;
  for (let t = 0; t < 256; t += 1) {
    weightB += hist[t];
    if (!weightB) continue;
    const weightF = total - weightB;
    if (!weightF) break;
    sumB += t * hist[t];
    const meanB = sumB / weightB;
    const meanF = (sum - sumB) / weightF;
    const between = weightB * weightF * (meanB - meanF) ** 2;
    if (between > best) {
      best = between;
      threshold = t;
    }
  }
  return Math.min(140, Math.max(80, threshold));
}

/** Homographie qui envoie src[i] sur dst[i] (4 points). */
export function homography(src: Point[], dst: Point[]): Matrix3 {
  const a: number[][] = [];
  for (let i = 0; i < 4; i += 1) {
    const { x, y } = src[i];
    const { x: u, y: v } = dst[i];
    a.push([x, y, 1, 0, 0, 0, -u * x, -u * y, u]);
    a.push([0, 0, 0, x, y, 1, -v * x, -v * y, v]);
  }
  for (let col = 0; col < 8; col += 1) {
    let pivot = col;
    for (let r = col + 1; r < 8; r += 1) if (Math.abs(a[r][col]) > Math.abs(a[pivot][col])) pivot = r;
    if (Math.abs(a[pivot][col]) < 1e-12) throw new Error("points alignés");
    [a[col], a[pivot]] = [a[pivot], a[col]];
    for (let r = 0; r < 8; r += 1) {
      if (r === col) continue;
      const factor = a[r][col] / a[col][col];
      for (let c = col; c < 9; c += 1) a[r][c] -= factor * a[col][c];
    }
  }
  const h = a.map((row, i) => row[8] / row[i]);
  return [...h, 1];
}

export function project(h: Matrix3, p: Point): Point {
  const w = h[6] * p.x + h[7] * p.y + h[8];
  return { x: (h[0] * p.x + h[1] * p.y + h[2]) / w, y: (h[3] * p.x + h[4] * p.y + h[5]) / w };
}

/** Correspondance approximative mm → pixels à partir des trois coins du QR (bord du symbole). */
export function affineFromQr(qr: QrLocation, qrBox: Box): (p: Point) => Point {
  const [qx, qy, size] = qrBox;
  const ux = { x: (qr.topRight.x - qr.topLeft.x) / size, y: (qr.topRight.y - qr.topLeft.y) / size };
  const uy = { x: (qr.bottomLeft.x - qr.topLeft.x) / size, y: (qr.bottomLeft.y - qr.topLeft.y) / size };
  return (p) => ({
    x: qr.topLeft.x + (p.x - qx) * ux.x + (p.y - qy) * uy.x,
    y: qr.topLeft.y + (p.x - qx) * ux.y + (p.y - qy) * uy.y,
  });
}

function darkIntegral(image: GrayImage, threshold: number, x0: number, y0: number, w: number, h: number): Int32Array {
  const out = new Int32Array((w + 1) * (h + 1));
  for (let y = 0; y < h; y += 1) {
    let row = 0;
    const iy = y0 + y;
    for (let x = 0; x < w; x += 1) {
      const ix = x0 + x;
      const inside = ix >= 0 && iy >= 0 && ix < image.width && iy < image.height;
      if (inside && image.data[iy * image.width + ix] < threshold) row += 1;
      out[(y + 1) * (w + 1) + x + 1] = out[y * (w + 1) + x + 1] + row;
    }
  }
  return out;
}

/**
 * Centre du carré noir le plus plein près de `around` (pixels). `side` : côté attendu en pixels.
 * Le texte voisin est peu dense : seul un carré presque entièrement noir est accepté.
 */
export function findMarker(
  image: GrayImage,
  threshold: number,
  around: Point,
  side: number,
  radius: number,
  minDensity = 0.7,
): Point | null {
  const s = Math.max(3, Math.round(side));
  const x0 = Math.round(around.x - radius - s / 2);
  const y0 = Math.round(around.y - radius - s / 2);
  const w = Math.round(2 * radius + s);
  const h = w;
  const integral = darkIntegral(image, threshold, x0, y0, w, h);
  const stride = w + 1;
  let best = -1;
  let bestX = 0;
  let bestY = 0;
  for (let y = 0; y + s <= h; y += 1) {
    for (let x = 0; x + s <= w; x += 1) {
      const count =
        integral[(y + s) * stride + x + s] - integral[y * stride + x + s] - integral[(y + s) * stride + x] + integral[y * stride + x];
      if (count > best) {
        best = count;
        bestX = x;
        bestY = y;
      }
    }
  }
  if (best / (s * s) < minDensity) return null;
  // Plusieurs positions à égalité : on prend le milieu de la plage pleine.
  let sx = 0;
  let sy = 0;
  let n = 0;
  for (let y = 0; y + s <= h; y += 1) {
    for (let x = 0; x + s <= w; x += 1) {
      const count =
        integral[(y + s) * stride + x + s] - integral[y * stride + x + s] - integral[(y + s) * stride + x] + integral[y * stride + x];
      if (count >= best * 0.98) {
        sx += x;
        sy += y;
        n += 1;
      }
    }
  }
  bestX = sx / n;
  bestY = sy / n;
  return { x: x0 + bestX + s / 2, y: y0 + bestY + s / 2 };
}

/** Part de pixels sombres dans un rectangle en mm (grille de points projetés). */
export function darkRatio(image: GrayImage, threshold: number, h: Matrix3, x: number, y: number, w: number, hh: number): number {
  let dark = 0;
  let total = 0;
  for (let i = 0; i < SAMPLES; i += 1) {
    for (let j = 0; j < SAMPLES; j += 1) {
      const p = project(h, { x: x + ((i + 0.5) / SAMPLES) * w, y: y + ((j + 0.5) / SAMPLES) * hh });
      const px = Math.round(p.x);
      const py = Math.round(p.y);
      if (px < 0 || py < 0 || px >= image.width || py >= image.height) continue;
      total += 1;
      if (image.data[py * image.width + px] < threshold) dark += 1;
    }
  }
  return total ? dark / total : 0;
}

export function boxFill(image: GrayImage, threshold: number, h: Matrix3, box: Box): number {
  const [x, y, w, hh] = box;
  return darkRatio(image, threshold, h, x + INNER_MARGIN, y + INNER_MARGIN, w - 2 * INNER_MARGIN, hh - 2 * INNER_MARGIN);
}

export function boxRing(image: GrayImage, threshold: number, h: Matrix3, box: Box): number {
  const [x, y, w, hh] = box;
  const band = RING_FAR - RING_NEAR;
  const above = darkRatio(image, threshold, h, x, y - RING_FAR, w, band);
  const below = darkRatio(image, threshold, h, x, y + hh + RING_NEAR, w, band);
  // Un cercle autour de la case coupe les deux bandes ; un cercle de la ligne voisine, une seule.
  return Math.min(above, below);
}

export function readMarks(image: GrayImage, threshold: number, h: Matrix3, questions: SheetQuestionLayout[]): ScanMarks {
  const marks: ScanMarks = {};
  for (const q of questions) {
    marks[String(q.question_id)] = {
      fill: q.boxes.map((b) => round3(boxFill(image, threshold, h, b))),
      ring: q.boxes.map((b) => round3(boxRing(image, threshold, h, b))),
    };
  }
  return marks;
}

function round3(v: number): number {
  return Math.round(v * 1000) / 1000;
}

export function boxCenter(box: Box): Point {
  return { x: box[0] + box[2] / 2, y: box[1] + box[3] / 2 };
}

export type QrPayload = { code: string; sheetNo: number };

export function parseQrPayload(text: string): QrPayload | null {
  const match = /^EX(\d+):([A-Z0-9]{4,16}):(\d+)$/.exec(text.trim());
  if (!match || match[1] !== "1") return null;
  return { code: match[2], sheetNo: Number(match[3]) };
}

export type LocateResult = { h: Matrix3; markers: Point[] } | { error: "markers" };

/** Homographie mm → pixels à partir du QR (position approximative) puis des 4 carrés de coin. */
export function locateSheet(image: GrayImage, threshold: number, qr: QrLocation, qrBox: Box, markers: Box[]): LocateResult {
  const approx = affineFromQr(qr, qrBox);
  const unit = Math.hypot(qr.topRight.x - qr.topLeft.x, qr.topRight.y - qr.topLeft.y) / qrBox[2];
  const found: Point[] = [];
  for (const m of markers) {
    const center = approx(boxCenter(m));
    const point = findMarker(image, threshold, center, m[2] * unit, 7 * unit);
    if (!point) return { error: "markers" };
    found.push(point);
  }
  const h = homography(markers.map(boxCenter), found);
  return { h, markers: found };
}

/** Feuille redressée en A4 (`pxPerMm` pixels par mm), niveaux de gris, pour l'archive et la revue. */
export function warpToPage(image: GrayImage, h: Matrix3, page: [number, number], pxPerMm: number): GrayImage {
  const width = Math.round(page[0] * pxPerMm);
  const height = Math.round(page[1] * pxPerMm);
  const data = new Uint8ClampedArray(width * height).fill(255);
  for (let y = 0; y < height; y += 1) {
    for (let x = 0; x < width; x += 1) {
      const p = project(h, { x: (x + 0.5) / pxPerMm, y: (y + 0.5) / pxPerMm });
      const px = Math.round(p.x);
      const py = Math.round(p.y);
      if (px >= 0 && py >= 0 && px < image.width && py < image.height) {
        data[y * width + x] = image.data[py * image.width + px];
      }
    }
  }
  return { width, height, data };
}
