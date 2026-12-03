import { describe, expect, it } from "vitest";
import type { ExamPdfHeader, PdfHeaderFields } from "../../api/client";
import {
  canExportPdf,
  initialPdfForm,
  overridesFor,
  paperSetBody,
  paperSetKind,
  parseDuration,
  usesPaperSet,
  templateChanged,
  templateFromHeader,
} from "../pdfExportForm";

const template = {
  institution_name: "תיכון הדוגמה",
  teacher_name: "ישראל ישראלי",
  instructions: "",
  allowed_material: "",
  student_fields: { name: true, id_number: true, class_name: false },
  logo_url: null,
};

const defaults: PdfHeaderFields = {
  ...templateFromHeader({ ...template } as unknown as PdfHeaderFields),
  title: "מבחן סוף סמסטר",
  course_name: "מבוא",
  class_name: "",
  exam_date: "",
  duration_minutes: 90,
  show_total_points: true,
  show_logo: true,
};

const data = (overrides: ExamPdfHeader["overrides"] = {}): ExamPdfHeader => ({
  template,
  defaults,
  overrides,
  logo_url: null,
  shuffle_questions: true,
  shuffle_options: false,
  has_qcm: true,
});

describe("ouverture du dialogue", () => {
  it("valeurs par défaut : sujet élève, noir et blanc, modèle enregistré", () => {
    const form = initialPdfForm(data());
    expect(form.includeAnswers).toBe(false);
    expect(form.color).toBe(false);
    expect(form.saveTemplate).toBe(true);
    expect(form.header).toEqual(defaults);
    expect(form.versionCount).toBe(1);
    expect(form.shuffleQuestions).toBe(true);
    expect(form.shuffleOptions).toBe(false);
    expect(form.answerSheet).toBe(true);
  });

  it("reprend ce qui a été changé pour cet examen, ignore les champs non changés", () => {
    const form = initialPdfForm(data({ exam_date: "2026-12-15", class_name: null }));
    expect(form.header.exam_date).toBe("2026-12-15");
    expect(form.header.class_name).toBe("");
  });
});

describe("enregistrement", () => {
  it("changer la date ne touche pas au modèle", () => {
    const form = initialPdfForm(data());
    form.header = { ...form.header, exam_date: "2026-12-15" };
    expect(templateChanged(form.header, template)).toBe(false);
    expect(overridesFor(form, defaults)).toEqual({ exam_date: "2026-12-15" });
  });

  it("modèle enregistré : ses champs ne restent pas sur l'examen", () => {
    const form = initialPdfForm(data());
    form.header = { ...form.header, institution_name: "אורט", exam_date: "2026-12-15" };
    expect(templateChanged(form.header, template)).toBe(true);
    expect(templateFromHeader(form.header).institution_name).toBe("אורט");
    expect(overridesFor(form, defaults)).toEqual({ exam_date: "2026-12-15" });
  });

  it("modèle non enregistré : le champ changé est gardé pour cet examen seulement", () => {
    const form = { ...initialPdfForm(data()), saveTemplate: false };
    form.header = {
      ...form.header,
      institution_name: "אורט",
      student_fields: { ...form.header.student_fields, class_name: true },
    };
    expect(overridesFor(form, defaults)).toEqual({
      institution_name: "אורט",
      student_fields: { name: true, id_number: true, class_name: true },
    });
  });

  it("revenir à la valeur par défaut efface la modification", () => {
    const form = initialPdfForm(data({ exam_date: "2026-12-15" }));
    form.header = { ...form.header, exam_date: "" };
    expect(overridesFor(form, defaults)).toEqual({});
  });
});

describe("validation", () => {
  it("le titre est obligatoire", () => {
    const form = initialPdfForm(data());
    expect(canExportPdf(form)).toBe(true);
    expect(canExportPdf({ ...form, header: { ...form.header, title: "  " } })).toBe(false);
  });

  it("durée : vide = non imprimée, valeur invalide refusée", () => {
    expect(parseDuration("")).toBe(0);
    expect(parseDuration("120")).toBe(120);
    expect(parseDuration("-3")).toBeNull();
    expect(parseDuration("1.5")).toBeNull();
  });
});

describe("versions et feuille de réponses", () => {
  it("feuille de réponses ou plusieurs versions : tirage enregistré", () => {
    const form = initialPdfForm(data());
    expect(usesPaperSet(form)).toBe(true);
    expect(usesPaperSet({ ...form, answerSheet: false })).toBe(false);
    expect(usesPaperSet({ ...form, answerSheet: false, versionCount: 3 })).toBe(true);
    expect(usesPaperSet({ ...form, includeAnswers: true })).toBe(false);
  });

  it("une seule version garde l'ordre de l'enseignant", () => {
    const form = { ...initialPdfForm(data()), shuffleOptions: true };
    expect(paperSetBody(form)).toMatchObject({ version_count: 1, shuffle_questions: false, shuffle_options: false });
    expect(paperSetBody({ ...form, versionCount: 4 })).toMatchObject({
      version_count: 4,
      shuffle_questions: true,
      shuffle_options: true,
      answer_sheet: true,
      color: false,
    });
  });

  it("corrigé demandé : sujets enseignant", () => {
    const form = initialPdfForm(data());
    expect(paperSetKind(form)).toBe("students");
    expect(paperSetKind({ ...form, includeAnswers: true })).toBe("teacher");
  });
});
