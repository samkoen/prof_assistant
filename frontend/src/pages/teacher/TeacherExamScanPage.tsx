import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import {
  Alert,
  Box,
  Button,
  Chip,
  LinearProgress,
  Stack,
  Tab,
  Tabs,
  Typography,
} from "@mui/material";
import DocumentScannerOutlinedIcon from "@mui/icons-material/DocumentScannerOutlined";

import { api, uploadScanSheet, type ScanSessionStudents, type ScanSheet } from "../../api/client";
import PaperGradesTable from "../../components/scan/PaperGradesTable";
import ScanSheetReview from "../../components/scan/ScanSheetReview";
import AppPageHeader from "../../components/ui/AppPageHeader";
import BrandPageLoader from "../../components/ui/BrandPageLoader";
import { he } from "../../i18n/he";
import { sortSheets, studentChoices } from "../../utils/scanReview";
import { loadScanPages, readScanPage, type ScanLayout } from "../../utils/scanSource";

type Failure = { name: string; reason: string };

const STATUS_COLOR = { review: "warning", student: "info", ready: "primary", validated: "success" } as const;

/** Phase 3 : lecture des feuilles de réponses dans le navigateur, revue, validation, points des questions ouvertes. */
export default function TeacherExamScanPage() {
  const examId = Number(useParams<{ examId: string }>().examId);
  const [title, setTitle] = useState("");
  const [layout, setLayout] = useState<ScanLayout | null>(null);
  const [sheets, setSheets] = useState<ScanSheet[]>([]);
  const [groups, setGroups] = useState<ScanSessionStudents[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);
  const [failures, setFailures] = useState<Failure[]>([]);
  const [readCount, setReadCount] = useState<number | null>(null);
  const [openId, setOpenId] = useState<number | null>(null);
  const [tab, setTab] = useState(0);
  const [gradesKey, setGradesKey] = useState(0);
  const [validating, setValidating] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    try {
      const [exam, lay, list, students] = await Promise.all([
        api<{ title: string }>(`/api/exams/${examId}`),
        api<ScanLayout>(`/api/exams/${examId}/scan-layout`),
        api<ScanSheet[]>(`/api/exams/${examId}/scan-sheets`),
        api<ScanSessionStudents[]>(`/api/exams/${examId}/scan-students`),
      ]);
      setTitle(exam.title);
      setLayout(lay);
      setSheets(list);
      setGroups(students);
    } catch (e) {
      setError(e instanceof Error ? e.message : he.errorGeneric);
    } finally {
      setLoading(false);
    }
  }, [examId]);

  useEffect(() => {
    void load();
  }, [load]);

  const students = useMemo(() => studentChoices(groups), [groups]);
  const nameOf = useMemo(() => new Map(students.map((s) => [`${s.sessionId}:${s.studentId}`, s.name])), [students]);
  const ordered = useMemo(() => sortSheets(sheets), [sheets]);
  const ready = sheets.filter((s) => s.status === "ready");
  const open = sheets.find((s) => s.id === openId) ?? null;

  const replace = (sheet: ScanSheet) => {
    setSheets((list) => list.map((s) => (s.id === sheet.id ? sheet : s)));
    if (sheet.validated_at) setGradesKey((k) => k + 1);
  };

  const scanFiles = async (files: File[]) => {
    if (!layout || files.length === 0) return;
    setFailures([]);
    setReadCount(null);
    setError("");
    setProgress({ done: 0, total: 0 });
    const failed: Failure[] = [];
    let ok = 0;
    try {
      const pages = await loadScanPages(files);
      for (let i = 0; i < pages.length; i += 1) {
        setProgress({ done: i, total: pages.length });
        const reading = await readScanPage(pages[i], layout);
        if (!reading.ok) {
          failed.push({ name: reading.name, reason: reading.reason });
          continue;
        }
        try {
          const sheet = await uploadScanSheet(examId, reading.jpeg, {
            public_code: reading.code,
            sheet_no: reading.sheetNo,
            marks: reading.marks,
          });
          setSheets((list) => [...list, sheet]);
          ok += 1;
        } catch (e) {
          failed.push({ name: reading.name, reason: e instanceof Error ? e.message : "upload" });
        }
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : he.errorGeneric);
    } finally {
      setProgress(null);
      setFailures(failed);
      setReadCount(ok);
      if (input.current) input.current.value = "";
    }
  };

  const validateReady = async () => {
    setValidating(true);
    try {
      for (const sheet of ready) {
        replace(await api<ScanSheet>(`/api/scan-sheets/${sheet.id}/validate`, { method: "POST" }));
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : he.errorGeneric);
    } finally {
      setValidating(false);
      setGradesKey((k) => k + 1);
    }
  };

  if (loading) return <BrandPageLoader />;

  const canScan = Boolean(layout && layout.versions.length > 0);

  return (
    <Box dir="rtl" sx={{ width: "100%", minWidth: 0 }}>
      <AppPageHeader
        back={{ to: "/teacher/exams", label: he.backToExams }}
        size="medium"
        title={title}
        subtitle={he.scanSheets}
        actions={
          canScan && (
            <Button
              variant="contained"
              startIcon={<DocumentScannerOutlinedIcon />}
              disabled={progress !== null}
              onClick={() => input.current?.click()}
            >
              {he.scanChooseFiles}
            </Button>
          )
        }
      />
      <input
        ref={input}
        type="file"
        hidden
        multiple
        accept="application/pdf,image/*"
        onChange={(e) => void scanFiles(Array.from(e.target.files ?? []))}
      />
      {error && <Alert severity="error" sx={{ mb: 2 }} onClose={() => setError("")}>{error}</Alert>}
      {!canScan && <Alert severity="info" sx={{ mb: 2 }}>{he.scanNoSheets}</Alert>}
      {canScan && <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>{he.scanIntro}</Typography>}
      {progress && (
        <Box sx={{ mb: 2 }}>
          <Typography variant="body2">
            {progress.total ? he.scanProcessing(progress.done + 1, progress.total) : he.scanLoadingFiles}
          </Typography>
          <LinearProgress variant={progress.total ? "determinate" : "indeterminate"} value={progress.total ? (progress.done / progress.total) * 100 : 0} />
        </Box>
      )}
      {readCount !== null && <Alert severity="success" sx={{ mb: 1 }} onClose={() => setReadCount(null)}>{he.scanDone(readCount)}</Alert>}
      {failures.length > 0 && (
        <Alert severity="warning" sx={{ mb: 2 }} onClose={() => setFailures([])}>
          <Typography variant="body2" sx={{ fontWeight: 600 }}>{he.scanFailedPages}</Typography>
          {failures.map((f, i) => (
            <Typography key={i} variant="body2">
              {f.name} — {he.scanReason[f.reason] ?? f.reason}
            </Typography>
          ))}
        </Alert>
      )}

      <Tabs value={tab} onChange={(_, v) => setTab(v)} sx={{ mb: 2 }}>
        <Tab label={`${he.scanTabSheets} (${sheets.length})`} />
        <Tab label={he.scanTabOpen} />
      </Tabs>

      {tab === 0 && (
        <>
          {ready.length > 0 && (
            <Button variant="outlined" sx={{ mb: 2 }} disabled={validating} onClick={() => void validateReady()}>
              {he.scanValidateAll(ready.length)}
            </Button>
          )}
          {ordered.length === 0 ? (
            <Typography color="text.secondary">{he.scanEmpty}</Typography>
          ) : (
            <Stack spacing={1}>
              {ordered.map((sheet) => (
                <Box
                  key={sheet.id}
                  onClick={() => setOpenId(sheet.id)}
                  sx={{
                    display: "flex",
                    alignItems: "center",
                    gap: 2,
                    p: 1.25,
                    border: "1px solid",
                    borderColor: "divider",
                    borderRadius: 1,
                    cursor: "pointer",
                    "&:hover": { bgcolor: "action.hover" },
                  }}
                >
                  <Chip size="small" color={STATUS_COLOR[sheet.status]} label={he.scanStatus[sheet.status]} />
                  <Typography variant="body2" sx={{ minWidth: 120 }}>
                    {he.scanVersionSheet(sheet.version_label, sheet.sheet_no)}
                  </Typography>
                  <Typography variant="body2" sx={{ flex: 1 }}>
                    {sheet.student_id ? nameOf.get(`${sheet.exam_session_id}:${sheet.student_id}`) ?? "—" : he.scanNoStudent}
                  </Typography>
                  {Object.keys(sheet.flags).length > 0 && (
                    <Typography variant="caption" color="warning.main">
                      {Object.keys(sheet.flags).length} · {he.scanStatus.review}
                    </Typography>
                  )}
                </Box>
              ))}
            </Stack>
          )}
        </>
      )}
      {tab === 1 && <PaperGradesTable examId={examId} refreshKey={gradesKey} />}

      {open && layout && (
        <ScanSheetReview
          sheet={open}
          layout={layout}
          students={students}
          onChanged={replace}
          onDeleted={(id) => {
            setSheets((list) => list.filter((s) => s.id !== id));
            setOpenId(null);
          }}
          onClose={() => setOpenId(null)}
        />
      )}
    </Box>
  );
}
