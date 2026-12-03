import { describe, expect, it } from "vitest";
import { splitTextForAsciiDiagrams } from "../asciiDiagramMarkup";

describe("splitTextForAsciiDiagrams", () => {
  it("garde un arbre entier, y compris les lignes de plusieurs nœuds", () => {
    const tree = "    30\n   /  \\\n  20    40\n /\n10";
    const segments = splitTextForAsciiDiagrams(`Soit l'arbre AVL suivant :\n${tree}\nQue se passe-t-il ?`);
    expect(segments).toEqual([
      { kind: "text", content: "Soit l'arbre AVL suivant :" },
      { kind: "code", content: tree },
      { kind: "text", content: "Que se passe-t-il ?" },
    ]);
  });

  it("laisse en texte une suite de nombres sans branche", () => {
    const segments = splitTextForAsciiDiagrams("Réponse :\n1 3 6 8 10");
    expect(segments.every((s) => s.kind === "text")).toBe(true);
    expect(segments.map((s) => s.content).join("\n")).toBe("Réponse :\n1 3 6 8 10");
  });
});
