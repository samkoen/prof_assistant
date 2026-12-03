import { describe, expect, it } from "vitest";

import type { ScanSheet } from "../../api/client";
import { boxStyle, optionLetter, parsePoints, sortSheets, studentChoices, toggleAnswer } from "../scanReview";

describe("scanReview", () => {
  it("toggles answers", () => {
    expect(toggleAnswer([], 5, false)).toEqual([5]);
    expect(toggleAnswer([4], 5, false)).toEqual([5]);
    expect(toggleAnswer([4], 5, true)).toEqual([4, 5]);
    expect(toggleAnswer([4, 5], 5, true)).toEqual([4]);
  });

  it("letters follow the sheet direction", () => {
    expect(optionLetter(1, true)).toBe("ב");
    expect(optionLetter(1, false)).toBe("B");
  });

  it("sheets to review come first", () => {
    const sheet = (id: number, status: ScanSheet["status"]) => ({ id, status }) as ScanSheet;
    expect(sortSheets([sheet(1, "validated"), sheet(2, "ready"), sheet(3, "review")]).map((s) => s.id)).toEqual([3, 2, 1]);
  });

  it("places boxes in percent of the page", () => {
    expect(boxStyle([21, 29.7, 10.5, 14.85], [210, 297])).toEqual({ left: "10%", top: "10%", width: "5%", height: "5%" });
  });

  it("flattens students of every group", () => {
    const choices = studentChoices([
      { session_id: 3, label: "יא1", grading_locked: false, students: [{ id: 8, name: "דנה", student_number: "123" }] },
    ]);
    expect(choices).toEqual([{ sessionId: 3, studentId: 8, name: "דנה", number: "123", group: "יא1" }]);
  });

  it("parses points", () => {
    expect(parsePoints("", 8)).toBeNull();
    expect(parsePoints("5,5", 8)).toBe(5.5);
    expect(parsePoints("9", 8)).toBe("invalid");
    expect(parsePoints("abc", 8)).toBe("invalid");
  });
});
