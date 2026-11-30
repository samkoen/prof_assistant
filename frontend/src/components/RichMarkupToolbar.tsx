import { useState, type ReactNode } from "react";
import { Box, Button, Divider, IconButton, ListSubheader, Menu, MenuItem, Tooltip } from "@mui/material";
import FormatBoldIcon from "@mui/icons-material/FormatBold";
import DataObjectIcon from "@mui/icons-material/DataObject";
import FormatListBulletedIcon from "@mui/icons-material/FormatListBulleted";
import FormatListNumberedIcon from "@mui/icons-material/FormatListNumbered";
import TableChartOutlinedIcon from "@mui/icons-material/TableChartOutlined";
import FunctionsIcon from "@mui/icons-material/Functions";
import { he } from "../i18n/he";
import {
  insertBlock,
  insertLatex,
  prefixLines,
  tableTemplate,
  wrapSelection,
  type EditResult,
} from "../utils/richMarkupEdit";

export type RichEdit = (value: string, start: number, end: number) => EditResult;

type RichMarkupToolbarProps = {
  disabled?: boolean;
  onEdit: (edit: RichEdit) => void;
};

const MATH_SYMBOLS: [string, string][] = [
  ["≤", "\\le "], ["≥", "\\ge "], ["≠", "\\ne "], ["·", "\\cdot "], ["×", "\\times "],
  ["±", "\\pm "], ["∞", "\\infty "], ["→", "\\to "], ["π", "\\pi "], ["∈", "\\in "],
];

function casesTemplate(): string {
  const cond = (parity: string) => `\\text{${he.richMathCasesIf} } n \\text{ ${parity}}`;
  return [
    "$$",
    "a_n = \\begin{cases}",
    `a_{n-1} + 2a_{n-2} & ${cond(he.richMathCasesEven)} \\\\`,
    `a_{n-1} + a_{n-2} & ${cond(he.richMathCasesOdd)}`,
    "\\end{cases}",
    "$$",
  ].join("\n");
}

const MATH_ITEMS: { label: string; preview: string; edit: RichEdit }[] = [
  { label: he.richMathInline, preview: "$x$", edit: (v, s, e) => insertLatex(v, s, e, "|x|") },
  { label: he.richMathDisplay, preview: "$$", edit: (v, s, e) => insertBlock(v, s, e, "$$\nx^{2}\n$$", "x^{2}") },
  { label: he.richMathFraction, preview: "a/b", edit: (v, s, e) => insertLatex(v, s, e, "\\frac{|a|}{b}") },
  { label: he.richMathPower, preview: "xⁿ", edit: (v, s, e) => insertLatex(v, s, e, "x^{|2|}") },
  { label: he.richMathIndex, preview: "aₙ", edit: (v, s, e) => insertLatex(v, s, e, "a_{|n|}") },
  { label: he.richMathSqrt, preview: "√x", edit: (v, s, e) => insertLatex(v, s, e, "\\sqrt{|x|}") },
  { label: he.richMathSum, preview: "Σ", edit: (v, s, e) => insertLatex(v, s, e, "\\sum_{i=1}^{|n|} ") },
  { label: he.richMathCases, preview: "{", edit: (v, s, e) => insertBlock(v, s, e, casesTemplate(), "a_{n-1} + 2a_{n-2}") },
];

function ToolButton({ title, disabled, onClick, children }: { title: string; disabled?: boolean; onClick: (el: HTMLElement) => void; children: ReactNode }) {
  return (
    <Tooltip title={title}>
      <span>
        <IconButton size="small" aria-label={title} onClick={(ev) => onClick(ev.currentTarget)} disabled={disabled}>
          {children}
        </IconButton>
      </span>
    </Tooltip>
  );
}

/** Gras, code, listes, tableau et menu de formules — chaque bouton agit sur la sélection du champ. */
export default function RichMarkupToolbar({ disabled, onEdit }: RichMarkupToolbarProps) {
  const [mathAnchor, setMathAnchor] = useState<HTMLElement | null>(null);
  const runMath = (edit: RichEdit) => {
    setMathAnchor(null);
    onEdit(edit);
  };

  return (
    <Box role="toolbar" aria-label={he.richToolbarLabel} sx={{ display: "flex", alignItems: "center", gap: 0.25 }}>
      <ToolButton title={he.richBold} disabled={disabled} onClick={() => onEdit((v, s, e) => wrapSelection(v, s, e, "**", "**", "טקסט"))}>
        <FormatBoldIcon fontSize="small" />
      </ToolButton>
      <ToolButton title={he.richInlineCode} disabled={disabled} onClick={() => onEdit((v, s, e) => wrapSelection(v, s, e, "`", "`", "code"))}>
        <DataObjectIcon fontSize="small" />
      </ToolButton>
      <ToolButton title={he.richBulletList} disabled={disabled} onClick={() => onEdit((v, s, e) => prefixLines(v, s, e, false))}>
        <FormatListBulletedIcon fontSize="small" />
      </ToolButton>
      <ToolButton title={he.richNumberedList} disabled={disabled} onClick={() => onEdit((v, s, e) => prefixLines(v, s, e, true))}>
        <FormatListNumberedIcon fontSize="small" />
      </ToolButton>
      <ToolButton
        title={he.richTable}
        disabled={disabled}
        onClick={() => onEdit((v, s, e) => insertBlock(v, s, e, tableTemplate(2, 2, he.richTableHeader), he.richTableHeader(1)))}
      >
        <TableChartOutlinedIcon fontSize="small" />
      </ToolButton>
      <ToolButton title={he.richMathMenu} disabled={disabled} onClick={setMathAnchor}>
        <FunctionsIcon fontSize="small" />
      </ToolButton>
      <Menu anchorEl={mathAnchor} open={!!mathAnchor} onClose={() => setMathAnchor(null)} dir="rtl">
        {MATH_ITEMS.map((item) => (
          <MenuItem key={item.label} dense onClick={() => runMath(item.edit)} sx={{ gap: 2, justifyContent: "space-between" }}>
            <span>{item.label}</span>
            <Box component="span" dir="ltr" sx={{ color: "text.secondary", fontFamily: "serif", minWidth: 32, textAlign: "center" }}>
              {item.preview}
            </Box>
          </MenuItem>
        ))}
        <Divider />
        <ListSubheader sx={{ lineHeight: 2, bgcolor: "transparent" }}>{he.richMathSymbols}</ListSubheader>
        <Box dir="ltr" sx={{ display: "grid", gridTemplateColumns: "repeat(5, 1fr)", px: 1, pb: 0.5 }}>
          {MATH_SYMBOLS.map(([shown, tex]) => (
            <Button key={tex} size="small" sx={{ minWidth: 0, fontSize: "1rem" }} onClick={() => runMath((v, s, e) => insertLatex(v, s, e, tex))}>
              {shown}
            </Button>
          ))}
        </Box>
      </Menu>
    </Box>
  );
}
