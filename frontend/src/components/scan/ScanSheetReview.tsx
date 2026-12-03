import { useState } from "react";
import {
  Alert,
  Autocomplete,
  Box,
  Button,
  Chip,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  Stack,
  TextField,
  Typography,
} from "@mui/material";

import { api, resolveApiUrl, type ScanSheet } from "../../api/client";
import { he } from "../../i18n/he";
import { boxStyle, optionLetter, sheetLayout, type StudentChoice, toggleAnswer } from "../../utils/scanReview";
import type { ScanLayout } from "../../utils/scanSource";

type Props = {
  sheet: ScanSheet;
  layout: ScanLayout;
  students: StudentChoice[];
  onChanged: (sheet: ScanSheet) => void;
  onDeleted: (id: number) => void;
  onClose: () => void;
};

const FLAG_COLOR = "#ea580c";
const CHOSEN_COLOR = "#16a34a";

/** Revue d'une feuille : image redressée avec les cases lues, réponses modifiables, choix de l'élève. */
export default function ScanSheetReview({ sheet, layout, students, onChanged, onDeleted, onClose }: Props) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const placed = sheetLayout(layout, sheet);
  const rtl = placed?.version.rtl ?? true;
  const student = students.find((s) => s.studentId === sheet.student_id && s.sessionId === sheet.exam_session_id) ?? null;

  const send = async (path: string, init: RequestInit) => {
    setBusy(true);
    setError("");
    try {
      onChanged(await api<ScanSheet>(path, init));
    } catch (e) {
      setError(e instanceof Error ? e.message : he.errorGeneric);
    } finally {
      setBusy(false);
    }
  };

  const patch = (body: object) => send(`/api/scan-sheets/${sheet.id}`, { method: "PATCH", body: JSON.stringify(body) });
  const setAnswer = (qid: number, selected: number[]) => void patch({ answers: { [String(qid)]: selected } });

  const remove = async () => {
    setBusy(true);
    try {
      await api(`/api/scan-sheets/${sheet.id}`, { method: "DELETE" });
      onDeleted(sheet.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : he.errorGeneric);
      setBusy(false);
    }
  };

  return (
    <Dialog open onClose={onClose} maxWidth="lg" fullWidth dir="rtl">
      <DialogTitle>
        {he.scanVersionSheet(sheet.version_label, sheet.sheet_no)}
        <Chip size="small" sx={{ mx: 1 }} label={he.scanStatus[sheet.status]} color={sheet.status === "validated" ? "success" : sheet.status === "review" ? "warning" : "default"} />
      </DialogTitle>
      <DialogContent dividers>
        {error && <Alert severity="error" sx={{ mb: 2 }} onClose={() => setError("")}>{error}</Alert>}
        {sheet.validated_at && <Alert severity="success" sx={{ mb: 2 }}>{he.scanValidatedNote}</Alert>}
        <Box sx={{ display: "flex", gap: 3, flexDirection: { xs: "column", md: "row" }, alignItems: "flex-start" }}>
          <Box sx={{ position: "relative", flex: "0 0 auto", width: { xs: "100%", md: 520 }, border: "1px solid", borderColor: "divider" }} dir="ltr">
            <img src={resolveApiUrl(sheet.image_url)} alt="" style={{ width: "100%", display: "block" }} />
            {placed?.questions.flatMap((q) =>
              q.boxes.map((box, i) => {
                const chosen = (sheet.answers[String(q.question_id)] ?? []).includes(q.option_ids[i]);
                const flagged = Boolean(sheet.flags[String(q.question_id)]);
                return (
                  <Box
                    key={`${q.question_id}-${i}`}
                    title={he.scanQuestion(q.number)}
                    onClick={() => !busy && setAnswer(q.question_id, toggleAnswer(sheet.answers[String(q.question_id)] ?? [], q.option_ids[i], q.multiple))}
                    sx={{
                      position: "absolute",
                      ...boxStyle(box, layout.page),
                      outline: chosen || flagged ? `2px solid ${chosen ? CHOSEN_COLOR : FLAG_COLOR}` : "none",
                      outlineOffset: 1,
                      cursor: "pointer",
                    }}
                  />
                );
              }),
            )}
          </Box>
          <Box sx={{ flex: 1, minWidth: 0 }}>
            <Autocomplete
              options={students}
              value={student}
              disabled={busy || Boolean(sheet.validated_at)}
              groupBy={(s) => s.group}
              getOptionLabel={(s) => (s.number ? `${s.name} · ${s.number}` : s.name)}
              isOptionEqualToValue={(a, b) => a.studentId === b.studentId && a.sessionId === b.sessionId}
              onChange={(_, value) =>
                void patch({ student_id: value?.studentId ?? null, exam_session_id: value?.sessionId ?? null })
              }
              renderInput={(params) => <TextField {...params} label={he.scanStudent} helperText={he.scanStudentHint} size="small" />}
              sx={{ mb: 2 }}
            />
            <Typography variant="caption" color="text.secondary">{he.scanClickHint}</Typography>
            <Stack spacing={0.5} sx={{ mt: 1, maxHeight: 520, overflowY: "auto" }}>
              {placed?.questions.map((q) => {
                const key = String(q.question_id);
                const selected = sheet.answers[key] ?? [];
                const flag = sheet.flags[key];
                return (
                  <Box key={key} sx={{ display: "flex", alignItems: "center", gap: 1, py: 0.25, px: 1, borderRadius: 1, bgcolor: flag ? "#fff7ed" : undefined }}>
                    <Typography variant="body2" sx={{ width: 64, fontWeight: 600 }}>
                      {q.number}{q.multiple ? "*" : ""}
                    </Typography>
                    <Stack direction="row" spacing={0.5}>
                      {q.option_ids.map((optionId, i) => (
                        <Chip
                          key={optionId}
                          size="small"
                          label={optionLetter(i, rtl)}
                          color={selected.includes(optionId) ? "success" : "default"}
                          variant={selected.includes(optionId) ? "filled" : "outlined"}
                          disabled={busy}
                          onClick={() => setAnswer(q.question_id, toggleAnswer(selected, optionId, q.multiple))}
                        />
                      ))}
                    </Stack>
                    {flag && (
                      <>
                        <Typography variant="caption" sx={{ color: FLAG_COLOR }}>{he.scanFlag[flag]}</Typography>
                        <Button size="small" disabled={busy || (!q.multiple && selected.length > 1)} onClick={() => setAnswer(q.question_id, selected)}>
                          {he.scanConfirmAnswer}
                        </Button>
                      </>
                    )}
                  </Box>
                );
              })}
            </Stack>
          </Box>
        </Box>
      </DialogContent>
      <DialogActions sx={{ justifyContent: "space-between" }}>
        {confirmDelete ? (
          <Stack direction="row" spacing={1} alignItems="center">
            <Typography variant="body2">{he.scanDeleteConfirm}</Typography>
            <Button color="error" disabled={busy} onClick={() => void remove()}>{he.scanDelete}</Button>
            <Button onClick={() => setConfirmDelete(false)}>{he.cancel}</Button>
          </Stack>
        ) : (
          <Button color="error" disabled={busy} onClick={() => setConfirmDelete(true)}>{he.scanDelete}</Button>
        )}
        <Stack direction="row" spacing={1}>
          <Button onClick={onClose}>{he.close}</Button>
          {!sheet.validated_at && (
            <Button
              variant="contained"
              disabled={busy || sheet.status !== "ready"}
              onClick={() => void send(`/api/scan-sheets/${sheet.id}/validate`, { method: "POST" })}
            >
              {he.scanValidate}
            </Button>
          )}
        </Stack>
      </DialogActions>
    </Dialog>
  );
}
