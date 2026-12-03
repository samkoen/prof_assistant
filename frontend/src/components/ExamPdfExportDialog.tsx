import { useEffect, useRef, useState } from "react";
import {
  Alert,
  Box,
  Button,
  Checkbox,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControlLabel,
  Radio,
  RadioGroup,
  Stack,
  TextField,
  Typography,
} from "@mui/material";
import LoadingButton from "./ui/LoadingButton";
import Spinner from "./ui/Spinner";
import QuestionImageDisplay from "./QuestionImageDisplay";
import {
  api,
  ApiError,
  exportExamPdf,
  uploadPdfHeaderLogo,
  type ExamPdfHeader,
  type PdfHeaderFields,
  type PdfHeaderTemplate,
  type PdfStudentFields,
} from "../api/client";
import {
  canExportPdf,
  initialPdfForm,
  overridesFor,
  parseDuration,
  templateChanged,
  templateFromHeader,
  type PdfExportForm,
} from "../utils/pdfExportForm";
import { hebrewFormControlLabelSx } from "../styles/hebrewAlign";
import { he } from "../i18n/he";

type Props = {
  open: boolean;
  examId: number;
  examTitle: string;
  onClose: () => void;
};

const LOGO_ACCEPT = "image/jpeg,image/png,image/gif,image/webp";

function errorText(e: unknown): string {
  return e instanceof ApiError ? e.message : he.errorGeneric;
}

function Section({ title, hint, children }: { title: string; hint?: string; children: React.ReactNode }) {
  return (
    <Box component="fieldset" sx={{ border: "1px solid", borderColor: "divider", borderRadius: 1, p: 2, m: 0 }}>
      <Typography component="legend" variant="subtitle2" sx={{ px: 0.5 }}>
        {title}
      </Typography>
      {hint && (
        <Typography variant="caption" color="text.secondary" display="block" sx={{ mb: 1 }}>
          {hint}
        </Typography>
      )}
      <Stack spacing={1.5}>{children}</Stack>
    </Box>
  );
}

function Check({ label, checked, onChange }: { label: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <FormControlLabel
      sx={hebrewFormControlLabelSx}
      control={<Checkbox size="small" checked={checked} onChange={(e) => onChange(e.target.checked)} />}
      label={label}
    />
  );
}

function LogoField({
  logoUrl,
  onTemplate,
  onError,
}: {
  logoUrl: string | null;
  onTemplate: (t: PdfHeaderTemplate) => void;
  onError: (message: string) => void;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const run = async (task: () => Promise<PdfHeaderTemplate>) => {
    setBusy(true);
    try {
      onTemplate(await task());
    } catch (e) {
      onError(errorText(e));
    } finally {
      setBusy(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  };
  const pick = (file: File | undefined) => file && void run(() => uploadPdfHeaderLogo(file));
  const remove = () => void run(() => api<PdfHeaderTemplate>("/api/teachers/me/pdf-header/logo", { method: "DELETE" }));
  return (
    <Box>
      <Typography variant="body2" sx={{ mb: 0.5 }}>{he.pdfLogo}</Typography>
      {logoUrl && <QuestionImageDisplay url={logoUrl} maxHeight={60} sx={{ mt: 0 }} />}
      <Stack direction="row" spacing={1} alignItems="center">
        <Button size="small" variant="outlined" disabled={busy} onClick={() => inputRef.current?.click()}>
          {he.pdfLogoUpload}
        </Button>
        {logoUrl && (
          <Button size="small" color="error" disabled={busy} onClick={remove}>
            {he.pdfLogoRemove}
          </Button>
        )}
        {busy && <Spinner size={18} />}
      </Stack>
      <input ref={inputRef} type="file" accept={LOGO_ACCEPT} hidden onChange={(e) => pick(e.target.files?.[0])} />
    </Box>
  );
}

function HeaderFields({
  form,
  logoUrl,
  setHeader,
  setForm,
  onTemplate,
  onError,
}: {
  form: PdfExportForm;
  logoUrl: string | null;
  setHeader: (patch: Partial<PdfHeaderFields>) => void;
  setForm: (patch: Partial<PdfExportForm>) => void;
  onTemplate: (t: PdfHeaderTemplate) => void;
  onError: (message: string) => void;
}) {
  const h = form.header;
  const text = (key: keyof PdfHeaderFields, label: string, extra: object = {}) => (
    <TextField
      size="small"
      fullWidth
      label={label}
      value={(h[key] as string) ?? ""}
      onChange={(e) => setHeader({ [key]: e.target.value } as Partial<PdfHeaderFields>)}
      {...extra}
    />
  );
  const student = (key: keyof PdfStudentFields, label: string) => (
    <Check
      label={label}
      checked={h.student_fields[key]}
      onChange={(v) => setHeader({ student_fields: { ...h.student_fields, [key]: v } })}
    />
  );
  const titleMissing = !canExportPdf(form);
  return (
    <>
      <Section title={he.pdfHeaderExam}>
        {text("title", he.pdfExamTitle, { required: true, error: titleMissing, helperText: titleMissing ? he.pdfTitleRequired : "" })}
        {text("course_name", he.pdfCourseName)}
        <Stack direction={{ xs: "column", sm: "row" }} spacing={1.5}>
          {text("class_name", he.pdfClassName)}
          {text("exam_date", he.pdfExamDate, { type: "date", InputLabelProps: { shrink: true } })}
          <TextField
            size="small"
            fullWidth
            type="number"
            label={he.pdfDuration}
            value={h.duration_minutes ? String(h.duration_minutes) : ""}
            inputProps={{ min: 0, max: 1440 }}
            onChange={(e) => {
              const value = parseDuration(e.target.value);
              if (value !== null) setHeader({ duration_minutes: value });
            }}
          />
        </Stack>
        <Check label={he.pdfShowTotalPoints} checked={h.show_total_points} onChange={(v) => setHeader({ show_total_points: v })} />
        {logoUrl && <Check label={he.pdfShowLogo} checked={h.show_logo} onChange={(v) => setHeader({ show_logo: v })} />}
      </Section>
      <Section title={he.pdfHeaderSchool} hint={form.saveTemplate ? he.pdfHeaderSchoolHint : undefined}>
        {text("institution_name", he.pdfInstitutionName)}
        <LogoField logoUrl={logoUrl} onTemplate={onTemplate} onError={onError} />
        {text("teacher_name", he.pdfTeacherName)}
        {text("instructions", he.pdfInstructions, { multiline: true, minRows: 2 })}
        {text("allowed_material", he.pdfAllowedMaterial, { multiline: true, minRows: 1 })}
        <Box>
          <Typography variant="body2">{he.pdfStudentZone}</Typography>
          <Stack direction="row" flexWrap="wrap">
            {student("name", he.pdfStudentName)}
            {student("id_number", he.pdfStudentId)}
            {student("class_name", he.pdfStudentClass)}
          </Stack>
        </Box>
        <Check label={he.pdfSaveTemplate} checked={form.saveTemplate} onChange={(v) => setForm({ saveTemplate: v })} />
      </Section>
    </>
  );
}

function OptionsFields({ form, setForm }: { form: PdfExportForm; setForm: (patch: Partial<PdfExportForm>) => void }) {
  const radio = (value: string, label: string) => (
    <FormControlLabel sx={hebrewFormControlLabelSx} value={value} control={<Radio size="small" />} label={label} />
  );
  return (
    <Section title={he.pdfOptions}>
      <Box>
        <Typography variant="body2">{he.pdfContent}</Typography>
        <RadioGroup row value={form.includeAnswers ? "answers" : "student"} onChange={(e) => setForm({ includeAnswers: e.target.value === "answers" })}>
          {radio("student", he.pdfContentStudent)}
          {radio("answers", he.pdfContentAnswers)}
        </RadioGroup>
      </Box>
      <Box>
        <Typography variant="body2">{he.pdfColorMode}</Typography>
        <RadioGroup row value={form.color ? "color" : "bw"} onChange={(e) => setForm({ color: e.target.value === "color" })}>
          {radio("bw", he.pdfColorBw)}
          {radio("color", he.pdfColorColor)}
        </RadioGroup>
      </Box>
    </Section>
  );
}

/** Dialogue d'export PDF : entête (modèle de l'enseignant + champs de l'examen), contenu, couleur. */
export default function ExamPdfExportDialog({ open, examId, examTitle, onClose }: Props) {
  const [data, setData] = useState<ExamPdfHeader | null>(null);
  const [form, setFormState] = useState<PdfExportForm | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setData(null);
    setFormState(null);
    setError("");
    api<ExamPdfHeader>(`/api/exams/${examId}/pdf-header`)
      .then((loaded) => {
        if (cancelled) return;
        setData(loaded);
        setFormState(initialPdfForm(loaded));
      })
      .catch((e) => !cancelled && setError(errorText(e)));
    return () => {
      cancelled = true;
    };
  }, [open, examId]);

  const setForm = (patch: Partial<PdfExportForm>) => setFormState((f) => (f ? { ...f, ...patch } : f));
  const setHeader = (patch: Partial<PdfHeaderFields>) =>
    setFormState((f) => (f ? { ...f, header: { ...f.header, ...patch } } : f));
  const onTemplate = (template: PdfHeaderTemplate) =>
    setData((d) => (d ? { ...d, template: { ...d.template, logo_url: template.logo_url }, logo_url: template.logo_url ?? null } : d));

  const download = async () => {
    if (!data || !form || !canExportPdf(form)) return;
    setBusy(true);
    setError("");
    try {
      if (form.saveTemplate && templateChanged(form.header, data.template)) {
        await api("/api/teachers/me/pdf-header", { method: "PUT", body: JSON.stringify(templateFromHeader(form.header)) });
      }
      await api(`/api/exams/${examId}/pdf-header`, { method: "PUT", body: JSON.stringify(overridesFor(form, data.defaults)) });
      await exportExamPdf(examId, { include_answers: form.includeAnswers, color: form.color, header: form.header }, form.header.title || examTitle);
      onClose();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onClose={busy ? undefined : onClose} fullWidth maxWidth="sm" dir="rtl">
      <DialogTitle>{he.pdfExportTitle}</DialogTitle>
      <DialogContent dividers>
        {error && <Alert severity="error" sx={{ mb: 2 }} onClose={() => setError("")}>{error}</Alert>}
        {!form && !error && <Box sx={{ display: "flex", justifyContent: "center", py: 4 }}><Spinner /></Box>}
        {form && data && (
          <Stack spacing={2}>
            <OptionsFields form={form} setForm={setForm} />
            <HeaderFields
              form={form}
              logoUrl={data.logo_url}
              setHeader={setHeader}
              setForm={setForm}
              onTemplate={onTemplate}
              onError={setError}
            />
          </Stack>
        )}
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose} disabled={busy}>{he.cancel}</Button>
        <LoadingButton variant="contained" loading={busy} disabled={!form || !canExportPdf(form)} onClick={() => void download()}>
          {he.pdfExportDownload}
        </LoadingButton>
      </DialogActions>
    </Dialog>
  );
}
