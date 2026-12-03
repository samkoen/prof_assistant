import { describe, expect, it } from "vitest";
import { BIDI_LRM, BIDI_RLM, lineDirectionFromContent, reconcileMixedLineMarks } from "../bidiLineDirection";

describe("lineDirectionFromContent", () => {
  it("ignore les puces, numéros et gras Markdown comme l'aperçu", () => {
    expect(lineDirectionFromContent("- תאריך הבחינה")).toBe("rtl");
    expect(lineDirectionFromContent("**חלק א' – מכיל שאלה אחת**-")).toBe("rtl");
    expect(lineDirectionFromContent("1. **נוהל הבחינות** של המרכז")).toBe("rtl");
    expect(lineDirectionFromContent("## כותרת")).toBe("rtl");
  });

  it("garde de gauche à droite le code et le texte latin", () => {
    expect(lineDirectionFromContent("- Item one")).toBe("ltr");
    expect(lineDirectionFromContent("x = 5;")).toBe("ltr");
    expect(lineDirectionFromContent("a += 2;")).toBe("ltr");
    expect(lineDirectionFromContent("cout << x << endl;")).toBe("ltr");
  });
});

describe("reconcileMixedLineMarks", () => {
  it("corrige les marques d'un texte déjà enregistré", () => {
    const stored = `${BIDI_LRM}- מחשבון: אסור.\n${BIDI_LRM}**בהצלחה רבה**`;
    expect(reconcileMixedLineMarks(stored)).toBe(`${BIDI_RLM}- מחשבון: אסור.\n${BIDI_RLM}**בהצלחה רבה**`);
  });
});
