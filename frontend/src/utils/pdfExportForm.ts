import type {
  ExamPdfHeader,
  PaperSetCreateBody,
  PaperSetKind,
  PdfHeaderFields,
  PdfHeaderOverrides,
  PdfHeaderTemplate,
} from "../api/client";

export const MAX_VERSIONS = 8;

/** Champs repris d'un examen à l'autre (modèle de l'enseignant) ; les autres sont propres à l'examen. */
export const TEMPLATE_KEYS = [
  "institution_name",
  "teacher_name",
  "instructions",
  "allowed_material",
  "student_fields",
] as const;

type TemplateKey = (typeof TEMPLATE_KEYS)[number];
type HeaderKey = keyof PdfHeaderFields;

export type PdfExportForm = {
  header: PdfHeaderFields;
  includeAnswers: boolean;
  /** Défaut : noir et blanc. */
  color: boolean;
  /** Vrai : les champs du modèle modifiés ici deviennent le modèle pour les examens suivants. */
  saveTemplate: boolean;
  versionCount: number;
  shuffleQuestions: boolean;
  shuffleOptions: boolean;
  /** Feuille de réponses à cocher en dernière page (défaut : oui s'il y a des QCM). */
  answerSheet: boolean;
};

function isTemplateKey(key: HeaderKey): key is TemplateKey {
  return (TEMPLATE_KEYS as readonly string[]).includes(key);
}

function sameValue(a: unknown, b: unknown): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

/** Entête affichée à l'ouverture : modèle et examen, puis ce qui a déjà été changé pour cet examen. */
export function initialPdfForm(data: ExamPdfHeader): PdfExportForm {
  const header: PdfHeaderFields = { ...data.defaults, student_fields: { ...data.defaults.student_fields } };
  for (const [key, value] of Object.entries(data.overrides) as [HeaderKey, unknown][]) {
    if (value !== null && value !== undefined) (header as Record<HeaderKey, unknown>)[key] = value;
  }
  return {
    header,
    includeAnswers: false,
    color: false,
    saveTemplate: true,
    versionCount: 1,
    shuffleQuestions: data.shuffle_questions,
    shuffleOptions: data.shuffle_options,
    answerSheet: data.has_qcm,
  };
}

export function templateFromHeader(header: PdfHeaderFields): Omit<PdfHeaderTemplate, "logo_url"> {
  return {
    institution_name: header.institution_name,
    teacher_name: header.teacher_name,
    instructions: header.instructions,
    allowed_material: header.allowed_material,
    student_fields: { ...header.student_fields },
  };
}

export function templateChanged(header: PdfHeaderFields, template: PdfHeaderTemplate): boolean {
  return TEMPLATE_KEYS.some((key) => !sameValue(header[key], template[key]));
}

/**
 * Champs à enregistrer sur l'examen : ceux qui diffèrent de l'entête par défaut.
 * Si le modèle est enregistré, ses champs n'y figurent pas (le modèle les porte déjà).
 */
export function overridesFor(form: PdfExportForm, defaults: PdfHeaderFields): PdfHeaderOverrides {
  const overrides: PdfHeaderOverrides = {};
  for (const key of Object.keys(form.header) as HeaderKey[]) {
    if (form.saveTemplate && isTemplateKey(key)) continue;
    if (!sameValue(form.header[key], defaults[key])) {
      (overrides as Record<HeaderKey, unknown>)[key] = form.header[key];
    }
  }
  return overrides;
}

export function canExportPdf(form: PdfExportForm): boolean {
  return form.header.title.trim().length > 0;
}

/** Durée saisie : vide → pas de durée imprimée (0). */
export function parseDuration(raw: string): number | null {
  const trimmed = raw.trim();
  if (!trimmed) return 0;
  const value = Number(trimmed);
  return Number.isInteger(value) && value >= 0 && value <= 1440 ? value : null;
}

/**
 * Un tirage enregistré est nécessaire dès qu'il y a plusieurs versions ou une feuille de réponses
 * (son QR renvoie au tirage). Une seule version avec corrigé n'en a pas besoin.
 */
export function usesPaperSet(form: PdfExportForm): boolean {
  return form.versionCount > 1 || (form.answerSheet && !form.includeAnswers);
}

export function paperSetBody(form: PdfExportForm): PaperSetCreateBody {
  const several = form.versionCount > 1;
  return {
    version_count: form.versionCount,
    // Une seule version : ordre de l'enseignant (la feuille de réponses suit cet ordre).
    shuffle_questions: several && form.shuffleQuestions,
    shuffle_options: several && form.shuffleOptions,
    answer_sheet: form.answerSheet,
    color: form.color,
    header: form.header,
  };
}

export function paperSetKind(form: PdfExportForm): PaperSetKind {
  return form.includeAnswers ? "teacher" : "students";
}
