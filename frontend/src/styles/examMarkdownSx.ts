import type { SxProps, Theme } from "@mui/material";
import { katexBidiSx } from "../utils/latexMarkup";

const markdownCodeSx = {
  fontFamily: "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace",
  fontSize: "0.9em",
  bgcolor: "action.hover",
  borderRadius: 0.5,
  px: 0.5,
  direction: "ltr",
  unicodeBidi: "isolate",
} as const;

const markdownPreSx = {
  margin: 0,
  direction: "ltr",
  textAlign: "left",
  unicodeBidi: "plaintext",
  whiteSpace: "pre-wrap",
} as const;

export function examMarkdownSx(dir: "ltr" | "rtl"): SxProps<Theme> {
  return {
    wordBreak: "break-word",
    typography: "body2",
    direction: dir,
    textAlign: "start",
    "& p": { margin: "0 0 0.75em" },
    "& p:last-child": { mb: 0 },
    "& strong": { fontWeight: 700 },
    "& em": { fontStyle: "italic" },
    "& code": markdownCodeSx,
    "& ul, & ol": { margin: "0.5em 0", paddingInlineStart: "1.25em" },
    "& li": { mb: 0.25 },
    "& li:last-child": { mb: 0 },
    "& pre": markdownPreSx,
    "& table": { borderCollapse: "collapse", my: 1, maxWidth: "100%", display: "block", overflowX: "auto" },
    "& th, & td": { border: "1px solid", borderColor: "divider", px: 1, py: 0.5, textAlign: "start" },
    "& th": { bgcolor: "action.hover", fontWeight: 700 },
    "& h1, & h2, & h3, & h4": { fontSize: "1.05em", fontWeight: 700, margin: "0.75em 0 0.4em" },
    ...katexBidiSx,
  };
}
