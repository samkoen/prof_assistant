import { Box, Typography } from "@mui/material";
import AccountTreeOutlinedIcon from "@mui/icons-material/AccountTreeOutlined";
import { he } from "../../../i18n/he";
import { brand } from "../../../theme/brand";
import type { GeminiExamStructure } from "../../../types/geminiQuestionSeries";
import type { ParsedQuestion } from "../../../utils/qcmImportParser";
import { describeStructure } from "../../../utils/geminiStructure";

type Props = { structure: GeminiExamStructure; questions: ParsedQuestion[] };

const preSx = { whiteSpace: "pre-wrap", color: "text.secondary" } as const;

/** Structure lue dans le fichier (consigne, parties, « N sur M », plafond) : appliquée à l'acceptation. */
export default function GeminiStructurePreview({ structure, questions }: Props) {
  const view = describeStructure(structure, questions);
  if (!view.hasContent) return null;
  return (
    <Box dir="rtl" sx={{ mt: 2, p: 2, borderRadius: 2, textAlign: "right", borderInlineStart: `4px solid ${brand.primary600}`, bgcolor: "action.hover" }}>
      <Box sx={{ display: "flex", alignItems: "center", gap: 1, mb: 1, color: brand.primary700 }}>
        <AccountTreeOutlinedIcon fontSize="small" />
        <Typography variant="subtitle1" fontWeight={700}>{he.geminiStructureTitle}</Typography>
      </Box>
      <Typography variant="body2" sx={{ mb: 1 }}>{he.geminiStructureHint}</Typography>
      {view.facts.length > 0 && (
        <Typography variant="body2" fontWeight={700} sx={{ mb: 1 }}>{view.facts.join(" · ")}</Typography>
      )}
      {view.sections.map((section) => (
        <Box key={section.title} sx={{ mb: 1 }}>
          <Typography variant="body2" fontWeight={700}>{section.title} — {section.rule}</Typography>
          {section.instructions && <Typography variant="caption" component="div" sx={preSx}>{section.instructions}</Typography>}
        </Box>
      ))}
      {structure.instructions && (
        <>
          <Typography variant="body2" fontWeight={700}>{he.examInstructionsTitle}</Typography>
          <Typography variant="caption" component="div" sx={preSx}>{structure.instructions}</Typography>
        </>
      )}
    </Box>
  );
}
