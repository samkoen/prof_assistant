import { useEffect, useState } from "react";
import { Alert, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, TextField, Tooltip, Typography } from "@mui/material";

import { api, type PaperGradeRow, type PaperGrades } from "../../api/client";
import { he } from "../../i18n/he";
import { parsePoints } from "../../utils/scanReview";

function shortText(text: string): string {
  // Énoncé en markdown / LaTeX : on n'en garde que le texte pour l'en-tête de colonne.
  const plain = text.replace(/[*_#`>$\\]/g, "").replace(/\s+/g, " ").trim();
  return plain.length > 40 ? `${plain.slice(0, 40)}…` : plain;
}

function PointsCell({ row, questionId, max, onSaved }: { row: PaperGradeRow; questionId: number; max: number; onSaved: (row: PaperGradeRow) => void }) {
  const saved = row.open_scores[String(questionId)];
  const [value, setValue] = useState(saved === undefined ? "" : String(saved));
  const [error, setError] = useState("");
  useEffect(() => setValue(saved === undefined ? "" : String(saved)), [saved]);

  const save = async () => {
    const points = parsePoints(value, max);
    if (points === "invalid") {
      setError(he.scanPointsInvalid(max));
      return;
    }
    setError("");
    if ((points ?? undefined) === saved) return;
    try {
      onSaved(
        await api<PaperGradeRow>(`/api/attempts/${row.attempt_id}/paper-open-scores`, {
          method: "PUT",
          body: JSON.stringify({ scores: { [String(questionId)]: points } }),
        }),
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : he.errorGeneric);
    }
  };

  return (
    <TextField
      size="small"
      value={value}
      error={Boolean(error)}
      helperText={error || undefined}
      onChange={(e) => setValue(e.target.value)}
      onBlur={() => void save()}
      onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
      inputProps={{ inputMode: "decimal", style: { width: 56, textAlign: "center" } }}
    />
  );
}

/** Points des questions ouvertes des copies papier validées : un élève par ligne, une question par colonne. */
export default function PaperGradesTable({ examId, refreshKey }: { examId: number; refreshKey: number }) {
  const [data, setData] = useState<PaperGrades | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api<PaperGrades>(`/api/exams/${examId}/paper-grades`)
      .then(setData)
      .catch((e) => setError(e instanceof Error ? e.message : he.errorGeneric));
  }, [examId, refreshKey]);

  if (error) return <Alert severity="error">{error}</Alert>;
  if (!data) return null;
  if (data.open_questions.length === 0) return <Typography color="text.secondary">{he.scanOpenNone}</Typography>;
  if (data.rows.length === 0) return <Typography color="text.secondary">{he.scanOpenEmpty}</Typography>;

  const replace = (row: PaperGradeRow) =>
    setData((d) => (d ? { ...d, rows: d.rows.map((r) => (r.attempt_id === row.attempt_id ? row : r)) } : d));

  return (
    <>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>{he.scanOpenHint}</Typography>
      <TableContainer sx={{ border: "1px solid", borderColor: "divider", borderRadius: 1 }}>
        <Table size="small">
          <TableHead>
            <TableRow>
              <TableCell>{he.scanStudent}</TableCell>
              {data.open_questions.map((q) => (
                <TableCell key={q.id} align="center">
                  <Tooltip title={q.text}>
                    <span>{shortText(q.text)} ({q.points})</span>
                  </Tooltip>
                </TableCell>
              ))}
              <TableCell align="center">{he.scanScore}</TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {data.rows.map((row) => (
              <TableRow key={row.attempt_id}>
                <TableCell>{row.student_name}</TableCell>
                {data.open_questions.map((q) => (
                  <TableCell key={q.id} align="center">
                    <PointsCell row={row} questionId={q.id} max={q.points} onSaved={replace} />
                  </TableCell>
                ))}
                <TableCell align="center">
                  {row.score ?? "—"} / {row.max_score ?? "—"}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </TableContainer>
    </>
  );
}
