/** Écran de revue des feuilles scannées : petites règles sans React, testées à part. */

import type { ScanSessionStudents, ScanSheet, ScanSheetStatus } from "../api/client";
import type { Box } from "./omr";
import type { ScanLayout, ScanLayoutVersion } from "./scanSource";

const HEBREW = "אבגדהוזחט";
const LATIN = "ABCDEFGHI";

export function optionLetter(index: number, rtl: boolean): string {
  return (rtl ? HEBREW : LATIN)[index] ?? String(index + 1);
}

/** Nouvelle sélection après un clic sur une case (une seule réponse : remplace). */
export function toggleAnswer(selected: number[], optionId: number, multiple: boolean): number[] {
  if (selected.includes(optionId)) return selected.filter((id) => id !== optionId);
  return multiple ? [...selected, optionId] : [optionId];
}

export const STATUS_ORDER: ScanSheetStatus[] = ["review", "student", "ready", "validated"];

export function sortSheets(sheets: ScanSheet[]): ScanSheet[] {
  return [...sheets].sort(
    (a, b) => STATUS_ORDER.indexOf(a.status) - STATUS_ORDER.indexOf(b.status) || a.id - b.id,
  );
}

export function sheetLayout(layout: ScanLayout | null, sheet: ScanSheet): { version: ScanLayoutVersion; questions: ScanLayoutVersion["sheets"][number]["questions"] } | null {
  const version = layout?.versions.find((v) => v.public_code === sheet.public_code);
  const page = version?.sheets.find((s) => s.sheet_no === sheet.sheet_no);
  return version && page ? { version, questions: page.questions } : null;
}

/** Case en pourcentage de la page : l'image archivée est la page A4 redressée. */
export function boxStyle(box: Box, page: [number, number]) {
  const [x, y, w, h] = box;
  return {
    left: `${(x / page[0]) * 100}%`,
    top: `${(y / page[1]) * 100}%`,
    width: `${(w / page[0]) * 100}%`,
    height: `${(h / page[1]) * 100}%`,
  };
}

export type StudentChoice = { sessionId: number; studentId: number; name: string; number: string | null; group: string };

export function studentChoices(groups: ScanSessionStudents[]): StudentChoice[] {
  return groups.flatMap((g) =>
    g.students.map((s) => ({ sessionId: g.session_id, studentId: s.id, name: s.name, number: s.student_number, group: g.label })),
  );
}

/** Points saisis : vide = pas de note ; sinon un nombre entre 0 et le maximum. */
export function parsePoints(raw: string, max: number): number | null | "invalid" {
  const text = raw.trim().replace(",", ".");
  if (!text) return null;
  const value = Number(text);
  if (!Number.isFinite(value) || value < 0 || value > max) return "invalid";
  return value;
}
