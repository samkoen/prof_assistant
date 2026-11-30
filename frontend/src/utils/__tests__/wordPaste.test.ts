// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { convertPastedHtml, dataUriToFile, shouldConvertPastedHtml } from "../wordPaste";
import { ommlMarkupToLatex } from "../ommlToLatex";
import WORD_CLIPBOARD from "./fixtures/wordClipboard.txt?raw";

const PNG_1PX =
  "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==";

// WORD_CLIPBOARD : copie réelle depuis Word 16 (document de test : la question de la suite a_n).

describe("convertPastedHtml — real Word clipboard", () => {
  const out = convertPastedHtml(WORD_CLIPBOARD);

  it("keeps the whole question, in order", () => {
    expect(out.text).toBe(
      [
        "**שאלה 1: חישוב סכום איברי סדרה**",
        "נתונה סדרה המוגדרת באופן הבא:",
        "",
        "$$",
        "a_1=2, a_2=3, a_3=5",
        "$$",
        "",
        "עבור n≥4, כל איבר בסדרה מחושב לפי הכלל הבא:",
        "",
        "$$",
        "a_n=\\begin{cases}",
        "a_{n-1}+2a_{n-2}-a_{n-3} &\\text{ אם }n\\text{ זוגי }\\\\",
        "a_{n-1}+a_{n-2}+2a_{n-3} &\\text{ אם }n\\text{ זוגי-אי}",
        "\\end{cases}",
        "$$",
        "",
        "יש לכתוב פונקציה בשם `series` המקבלת ערך שלם וחיובי.",
        "**דוגמאות להרצה:**",
        "- עבור הקלט 1 ← הפונקציה תחזיר 2",
        "- עבור הקלט 3 ← הפונקציה תחזיר 10 (2 + 3 + 5 = 10)",
        "",
        "```",
        "def series(n):",
        "    return n * 2",
        "```",
        "",
        "| קלט | פלט |",
        "|---|---|",
        "| 4 | 19 |",
      ].join("\n"),
    );
  });

  it("does not report the equations' fallback images as lost", () => {
    expect(out.missingEquations).toBe(0);
    expect(out.droppedImages).toBe(0);
    expect(out.images).toEqual([]);
  });

  it("is recognised as Word HTML", () => {
    expect(shouldConvertPastedHtml(WORD_CLIPBOARD)).toBe(true);
    expect(shouldConvertPastedHtml("<span>plain</span>")).toBe(false);
  });
});

describe("convertPastedHtml — other sources", () => {
  it("marks an equation that has only its fallback image", () => {
    const html = `<p>ראו <![if !msEquation]><img src="file:///C:/x.png"><![endif]> כאן</p>`;
    const out = convertPastedHtml(html);
    expect(out.text).toBe("ראו [נוסחה] כאן");
    expect(out.missingEquations).toBe(1);
    expect(out.droppedImages).toBe(0);
  });

  it("collects embedded images and counts unreachable ones", () => {
    const html = `<p>שרטוט:</p><p><![if !vml]><img src="${PNG_1PX}"><![endif]></p><p><img src="file:///C:/a.png"></p>`;
    const out = convertPastedHtml(html);
    expect(out.text).toBe("שרטוט:");
    expect(out.images).toEqual([PNG_1PX]);
    expect(out.droppedImages).toBe(1);
  });

  it("handles Google Docs style HTML (bold wrapper with normal weight, nested lists)", () => {
    const html =
      '<b style="font-weight:normal" id="docs-internal-guid-1"><p><span style="font-weight:700">כותרת</span></p>' +
      "<ul><li>אחד<ul><li>פנימי</li></ul></li><li>שניים</li></ul><p>סוף</p></b>";
    expect(convertPastedHtml(html).text).toBe("**כותרת**\n- אחד\n   - פנימי\n- שניים\n\nסוף");
  });

  it("escapes markdown characters typed as text", () => {
    const html = "<p><b>x</b> cost $5, a*b*c, my_var</p>";
    expect(convertPastedHtml(html).text).toBe("**x** cost \\$5, a\\*b\\*c, my\\_var");
  });

  it("keeps Hebrew-numbered Word lists literally", () => {
    const html =
      `<p style="mso-list:l0 level1 lfo1"><![if !supportLists]><span style="mso-list:Ignore">א.<span> </span></span><![endif]>ראשון</p>` +
      `<p style="mso-list:l0 level1 lfo1"><![if !supportLists]><span style="mso-list:Ignore">2.<span> </span></span><![endif]>שני</p>`;
    expect(convertPastedHtml(html).text).toBe("א. ראשון\n2. שני");
  });
});

describe("ommlMarkupToLatex", () => {
  const omml = (inner: string, para = false) =>
    para ? `<m:oMathPara><m:oMath>${inner}</m:oMath></m:oMathPara>` : `<m:oMath>${inner}</m:oMath>`;
  const r = (t: string) => `<m:r>${t}</m:r>`;

  it("converts fractions, roots, powers and symbols", () => {
    const tex = ommlMarkupToLatex(
      omml(
        `<m:f><m:num>${r("a")}</m:num><m:den>${r("b")}</m:den></m:f>${r("≤")}` +
          `<m:rad><m:radPr><m:degHide m:val="1"/></m:radPr><m:deg></m:deg><m:e>${r("x")}</m:e></m:rad>` +
          `<m:sSup><m:e>${r("y")}</m:e><m:sup>${r("10")}</m:sup></m:sSup>`,
      ),
    );
    expect(tex).toEqual({ latex: "\\frac{a}{b}\\le \\sqrt{x}y^{10}", display: false });
  });

  it("turns a {-delimited equation array into cases", () => {
    const tex = ommlMarkupToLatex(
      omml(
        `<m:d><m:dPr><m:begChr m:val="{"/><m:endChr m:val=""/></m:dPr><m:e><m:eqArr>` +
          `<m:e>${r("1")}${r("&amp;")}${r("x>0")}</m:e><m:e>${r("0")}${r(" ")}${r("אחרת")}</m:e>` +
          `</m:eqArr></m:e></m:d>`,
        true,
      ),
    );
    expect(tex).toEqual({ latex: "\\begin{cases}\n1&x>0 \\\\\n0 &\\text{ אחרת}\n\\end{cases}", display: true });
  });

  it("converts n-ary sums with limits", () => {
    const tex = ommlMarkupToLatex(
      omml(
        `<m:nary><m:naryPr><m:chr m:val="∑"/></m:naryPr><m:sub>${r("i=1")}</m:sub><m:sup>${r("n")}</m:sup><m:e>${r("i")}</m:e></m:nary>`,
      ),
    );
    expect(tex?.latex).toBe("\\sum_{i=1}^{n} i");
  });
});

describe("dataUriToFile", () => {
  it("decodes a base64 PNG", () => {
    const file = dataUriToFile(PNG_1PX);
    expect(file?.type).toBe("image/png");
    expect(file?.name).toBe("pasted-image.png");
    expect(file?.size).toBeGreaterThan(50);
    expect(dataUriToFile("data:text/plain;base64,eA==")).toBeNull();
  });
});
