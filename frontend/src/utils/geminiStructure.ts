import { he } from "../i18n/he";
import type { GeminiExamStructure } from "../types/geminiQuestionSeries";
import type { GeminiSeriesApiPayload } from "./geminiSeriesApi";
import type { ParsedQuestion } from "./qcmImportParser";

/** Mode « reproduire l'examen du fichier » : le nombre et le type des questions viennent du fichier. */
export const REPRODUCE_SERIES: GeminiSeriesApiPayload[] = [
  {
    instructions: "שחזור המבחן מהקובץ כפי שהוא",
    question_count: 1,
    level: "medium",
    question_types: ["single", "multiple", "open"],
    language: "he",
  },
];

export type StructureSectionView = { title: string; rule: string; instructions: string };

export type StructureView = { hasContent: boolean; facts: string[]; sections: StructureSectionView[] };

function sectionView(
  section: GeminiExamStructure["sections"][number],
  present: Set<number>,
): StructureSectionView | null {
  const total = section.q_nums.filter((n) => present.has(n)).length;
  if (total === 0) return null;
  const required = section.required_count;
  const rule =
    required != null && required < total
      ? he.examSectionChooseRule(required, total)
      : he.examSectionAnswerAll(total);
  return { title: section.title, rule, instructions: section.instructions };
}

/** Résumé lisible de la structure, limité aux questions réellement présentes dans l'aperçu. */
export function describeStructure(structure: GeminiExamStructure, questions: ParsedQuestion[]): StructureView {
  const present = new Set(questions.flatMap((q) => (q.q_num != null ? [q.q_num] : [])));
  const sections = structure.sections.flatMap((s) => sectionView(s, present) ?? []);
  const facts: string[] = [];
  if (structure.duration_minutes) facts.push(he.geminiStructureDuration(structure.duration_minutes));
  if (structure.score_cap != null) facts.push(he.examScoreCapNote(structure.score_cap));
  const hasContent = sections.length > 0 || facts.length > 0 || structure.instructions.trim().length > 0;
  return { hasContent, facts, sections };
}

/** Numéro « Q<n> » de chaque question envoyée : le serveur s'en sert pour la rattacher à sa partie. */
export function questionNumbers(questions: ParsedQuestion[]): (number | null)[] {
  return questions.map((q) => q.q_num ?? null);
}
