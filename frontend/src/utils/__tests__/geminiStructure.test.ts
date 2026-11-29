import { describe, expect, it } from "vitest";
import { describeStructure, questionNumbers, REPRODUCE_SERIES } from "../geminiStructure";
import type { GeminiExamStructure } from "../../types/geminiQuestionSeries";
import type { ParsedQuestion } from "../qcmImportParser";

const question = (q_num?: number): ParsedQuestion => ({ text: "שאלה", question_type: "open", points: 1, options: [], q_num });

const structure: GeminiExamStructure = {
  instructions: "חומר עזר: אסור.",
  score_cap: 100,
  duration_minutes: 90,
  sections: [
    { title: "חלק א'", instructions: "", required_count: null, q_nums: [1] },
    { title: "חלק ב'", instructions: "בחרו", required_count: 6, q_nums: [2, 3, 4, 5, 6, 7, 8] },
  ],
};

describe("structure d'un examen reproduit depuis un fichier", () => {
  it("décrit la règle « N sur M » de chaque partie", () => {
    const view = describeStructure(structure, [1, 2, 3, 4, 5, 6, 7, 8].map(question));
    expect(view.sections.map((s) => s.rule)).toEqual(["יש לענות על השאלה", "יש לענות על 6 מתוך 7 שאלות"]);
    expect(view.facts).toEqual(["משך המבחן: 90 דקות", "הציון הסופי במבחן לא יעלה על 100"]);
  });

  it("abandonne la règle quand il ne reste pas plus de questions que le quota", () => {
    const view = describeStructure(structure, [2, 3, 4].map(question));
    expect(view.sections).toEqual([{ title: "חלק ב'", rule: "יש לענות על כל 3 השאלות", instructions: "בחרו" }]);
  });

  it("n'affiche rien pour une structure vide", () => {
    const empty = { instructions: "", score_cap: null, duration_minutes: null, sections: [] };
    expect(describeStructure(empty, [question(1)]).hasContent).toBe(false);
  });

  it("envoie le numéro de chaque question, ou null s'il manque", () => {
    expect(questionNumbers([question(3), question()])).toEqual([3, null]);
  });

  it("demande une seule série en mode reproduction", () => {
    expect(REPRODUCE_SERIES).toHaveLength(1);
  });
});
