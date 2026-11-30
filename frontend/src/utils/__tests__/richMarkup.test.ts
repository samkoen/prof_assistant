import { describe, expect, it } from "vitest";
import {
  hasLatexMath,
  hasMarkdownTable,
  needsMarkdownRender,
  splitLatexSegments,
  usesRichMarkup,
} from "../latexMarkup";
import {
  cursorInsideMath,
  insertBlock,
  insertLatex,
  prefixLines,
  tableTemplate,
  wrapSelection,
} from "../richMarkupEdit";
import { renderMathMarkup } from "../mathMarkup";

describe("latexMarkup", () => {
  it("splits inline and display formulas", () => {
    expect(splitLatexSegments("סכום $a_1 + a_2$ ואז $$x^{2}$$.")).toEqual([
      { kind: "text", text: "סכום " },
      { kind: "math", tex: "a_1 + a_2", display: false },
      { kind: "text", text: " ואז " },
      { kind: "math", tex: "x^{2}", display: true },
      { kind: "text", text: "." },
    ]);
  });

  it("does not read prices or shell variables as formulas", () => {
    expect(hasLatexMath("costs $5 and $10")).toBe(false);
    expect(hasLatexMath("echo $ HOME $ PATH")).toBe(false);
    expect(hasLatexMath("price \\$x\\$")).toBe(false);
    expect(hasLatexMath("$x$")).toBe(true);
  });

  it("detects GFM tables, also behind editor bidi marks", () => {
    expect(hasMarkdownTable("| a | b |\n|---|---|\n| 1 | 2 |")).toBe(true);
    expect(hasMarkdownTable("‏| קלט | פלט |\n‎|---|---|")).toBe(true);
    expect(hasMarkdownTable("a | b")).toBe(false);
  });

  it("asks the markdown renderer only for block constructs", () => {
    expect(needsMarkdownRender("$$\na_n = 1\n$$")).toBe(true);
    expect(needsMarkdownRender("נוסחה $a_n$ בשורה")).toBe(false);
    expect(usesRichMarkup("נוסחה $a_n$ בשורה")).toBe(true);
    expect(usesRichMarkup("טקסט רגיל n^2")).toBe(false);
  });
});

describe("renderMathMarkup", () => {
  it("unescapes markdown punctuation pasted from Word", () => {
    expect(renderMathMarkup("2\\*3 \\* 4 my\\_var \\$5").join("")).toBe("2*3 * 4 my_var $5");
  });
});

describe("richMarkupEdit", () => {
  it("wraps and unwraps bold", () => {
    const on = wrapSelection("abc def", 4, 7, "**", "**", "x");
    expect(on.text).toBe("abc **def**");
    expect(on.text.slice(on.selectionStart, on.selectionEnd)).toBe("def");
    expect(wrapSelection(on.text, on.selectionStart, on.selectionEnd, "**", "**", "x").text).toBe("abc def");
  });

  it("selects a placeholder when nothing is selected", () => {
    const r = wrapSelection("ab", 1, 1, "`", "`", "code");
    expect(r.text).toBe("a`code`b");
    expect(r.text.slice(r.selectionStart, r.selectionEnd)).toBe("code");
  });

  it("toggles list markers line by line, keeping bidi marks first", () => {
    const text = "‏אחד\n‏שניים";
    const on = prefixLines(text, 0, text.length, true);
    expect(on.text).toBe("‏1. אחד\n‏2. שניים");
    expect(prefixLines(on.text, 0, on.text.length, true).text).toBe(text);
    expect(prefixLines("x", 0, 0, false).text).toBe("- x");
  });

  it("wraps LaTeX in $ only outside an open formula", () => {
    const out = insertLatex("a ", 2, 2, "\\frac{|a|}{b}");
    expect(out.text).toBe("a $\\frac{a}{b}$");
    expect(out.text.slice(out.selectionStart, out.selectionEnd)).toBe("a");
    expect(cursorInsideMath("$x + ", 5)).toBe(true);
    expect(insertLatex("$x + $", 5, 5, "\\le ").text).toBe("$x + \\le $");
  });

  it("knows the cursor is inside a $$ block, on one or several lines", () => {
    const block = "$$\na_n = \\begin{cases}\nx & y \\\\\nz\n\\end{cases}\n$$";
    const inRow = block.indexOf("x &") + 1;
    expect(cursorInsideMath(block, inRow)).toBe(true);
    expect(insertLatex(block, inRow, inRow, "\\le ").text).toBe(block.slice(0, inRow) + "\\le " + block.slice(inRow));
    expect(cursorInsideMath("$$x + $$", 5)).toBe(true);
    expect(insertLatex("$$x + $$", 6, 6, "\\le ").text).toBe("$$x + \\le $$");
  });

  it("knows the cursor is outside after a closed block or inline formula", () => {
    expect(cursorInsideMath("$$x$$ אחרי ", 11)).toBe(false);
    expect(cursorInsideMath("$$\nx\n$$\nטקסט ", 13)).toBe(false);
    expect(cursorInsideMath("$a$ $$b$$ ", 10)).toBe(false);
    expect(cursorInsideMath("$x\nשורה", 7)).toBe(false);
    expect(cursorInsideMath("price \\$5 ", 10)).toBe(false);
    expect(insertLatex("$$x$$ ", 6, 6, "|y|").text).toBe("$$x$$ $y$");
  });

  it("puts blocks on their own lines with blank lines around", () => {
    const r = insertBlock("לפני\nאחרי", 4, 4, "$$\nx\n$$", "x");
    expect(r.text).toBe("לפני\n\n$$\nx\n$$\n\nאחרי");
    expect(r.text.slice(r.selectionStart, r.selectionEnd)).toBe("x");
    expect(insertBlock("", 0, 0, "B").text).toBe("B");
  });

  it("builds a GFM table", () => {
    expect(tableTemplate(2, 1, (i) => `c${i}`)).toBe("| c1 | c2 |\n|---|---|\n|   |   |");
  });
});
