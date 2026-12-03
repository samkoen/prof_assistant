const API_BASE = import.meta.env.VITE_API_URL ?? "";

export function resolveApiUrl(path: string | null | undefined): string {
  if (!path) return "";
  if (path.startsWith("http://") || path.startsWith("https://")) return path;
  return `${API_BASE}${path}`;
}

export async function uploadQuestionImage(examId: number, file: File): Promise<string> {
  const form = new FormData();
  form.append("file", file);
  const res = await fetch(`${API_BASE}/api/exams/${examId}/question-images`, {
    method: "POST",
    credentials: "include",
    body: form,
  });
  if (!res.ok) {
    let data: unknown = null;
    try {
      data = await res.json();
    } catch {
      /* ignore */
    }
    throw new ApiError(errorMessage(data, "אירעה שגיאה"), res.status, data);
  }
  const data = (await res.json()) as { url: string };
  return data.url;
}

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public data: unknown = null,
  ) {
    super(message);
  }
}

function errorMessage(data: unknown, fallback: string): string {
  if (!data || typeof data !== "object") return fallback;
  const detail = (data as { detail?: unknown }).detail;
  if (typeof detail === "string") return detail;
  if (detail && typeof detail === "object" && "message" in detail) {
    const message = (detail as { message?: unknown }).message;
    if (typeof message === "string") return message;
  }
  return fallback;
}

export async function api<T>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      ...options.headers,
    },
  });
  if (!res.ok) {
    let data: unknown = null;
    try {
      data = await res.json();
    } catch {
      /* ignore */
    }
    throw new ApiError(errorMessage(data, "אירעה שגיאה"), res.status, data);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

function buildPdfFilename(title: string | undefined, examId: number): string {
  let base = (title ?? "").trim() || `exam_${examId}`;
  base = base.replace(/[\r\n"/\\?*:|<>]/g, "").slice(0, 120);
  return base.toLowerCase().endsWith(".pdf") ? base : `${base}.pdf`;
}

function filenameFromContentDisposition(
  header: string,
  fallbackTitle: string | undefined,
  examId: number,
): string {
  const utf8 = header.match(/filename\*=UTF-8''([^;]+)/i);
  if (utf8?.[1]) {
    try {
      return decodeURIComponent(utf8[1].trim());
    } catch {
      /* ignore */
    }
  }
  const quoted = header.match(/filename="([^"]+)"/i);
  if (quoted?.[1]) {
    const generic = quoted[1] === `exam_${examId}.pdf`;
    if (!generic || !fallbackTitle?.trim()) return quoted[1];
  }
  return buildPdfFilename(fallbackTitle, examId);
}

async function saveExamPdfResponse(res: Response, examId: number, title?: string): Promise<void> {
  await saveDownloadResponse(res, (disposition) =>
    disposition ? filenameFromContentDisposition(disposition, title, examId) : buildPdfFilename(title, examId),
  );
}

async function saveDownloadResponse(res: Response, filenameFor: (disposition: string) => string): Promise<void> {
  if (!res.ok) {
    let detail: unknown = "אירעה שגיאה";
    try {
      const data = await res.json();
      detail = errorMessage(data, "אירעה שגיאה");
    } catch {
      /* ignore */
    }
    throw new ApiError(typeof detail === "string" ? detail : JSON.stringify(detail), res.status);
  }
  const blob = await res.blob();
  const filename = filenameFor(res.headers.get("Content-Disposition") ?? "");
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}

export async function downloadExamPdf(examId: number, title?: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/exams/${examId}/pdf`, { credentials: "include" });
  await saveExamPdfResponse(res, examId, title);
}

export interface PdfStudentFields {
  name: boolean;
  id_number: boolean;
  class_name: boolean;
}

/** Champs du modèle d'entête de l'enseignant (repris d'un examen à l'autre). */
export interface PdfHeaderTemplate {
  institution_name: string;
  teacher_name: string;
  instructions: string;
  allowed_material: string;
  student_fields: PdfStudentFields;
  logo_url?: string | null;
}

export interface PdfHeaderFields extends Omit<PdfHeaderTemplate, "logo_url"> {
  title: string;
  course_name: string;
  class_name: string;
  exam_date: string;
  duration_minutes: number | null;
  show_total_points: boolean;
  show_logo: boolean;
}

export type PdfHeaderOverrides = { [K in keyof PdfHeaderFields]?: PdfHeaderFields[K] | null };

export interface ExamPdfHeader {
  template: PdfHeaderTemplate;
  defaults: PdfHeaderFields;
  overrides: PdfHeaderOverrides;
  logo_url: string | null;
  shuffle_questions: boolean;
  shuffle_options: boolean;
  has_qcm: boolean;
}

export interface PaperSetCreateBody {
  version_count: number;
  shuffle_questions: boolean;
  shuffle_options: boolean;
  answer_sheet: boolean;
  color: boolean;
  header: PdfHeaderFields;
}

/** Tirage de versions papier enregistré (retéléchargeable à l'identique). */
export interface PaperSet {
  id: number;
  exam_id: number;
  created_at: string;
  version_count: number;
  shuffle_questions: boolean;
  shuffle_options: boolean;
  answer_sheet: boolean;
  color: boolean;
  title: string;
  exam_changed: boolean;
  versions: { id: number; label: string; public_code: string }[];
}

export type PaperSetKind = "students" | "teacher" | "answer_key";
export type PaperSetFormat = "merged" | "zip";

export async function downloadPaperSet(setId: number, kind: PaperSetKind, format: PaperSetFormat = "merged"): Promise<void> {
  const params = new URLSearchParams({ kind, format });
  const res = await fetch(`${API_BASE}/api/paper-sets/${setId}/download?${params}`, { credentials: "include" });
  const fallback = `paper_set_${setId}.${format === "zip" ? "zip" : "pdf"}`;
  await saveDownloadResponse(res, (disposition) => {
    const utf8 = disposition.match(/filename\*=UTF-8''([^;]+)/i);
    if (utf8?.[1]) {
      try {
        return decodeURIComponent(utf8[1].trim());
      } catch {
        /* ignore */
      }
    }
    return fallback;
  });
}

export interface ExamPdfExportBody {
  include_answers: boolean;
  color: boolean;
  header: PdfHeaderFields;
}

export async function exportExamPdf(examId: number, body: ExamPdfExportBody, title?: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/exams/${examId}/pdf`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  await saveExamPdfResponse(res, examId, title);
}

export async function uploadPdfHeaderLogo(file: File): Promise<PdfHeaderTemplate> {
  const form = new FormData();
  form.append("file", file);
  const res = await fetch(`${API_BASE}/api/teachers/me/pdf-header/logo`, {
    method: "POST",
    credentials: "include",
    body: form,
  });
  if (!res.ok) {
    let data: unknown = null;
    try {
      data = await res.json();
    } catch {
      /* ignore */
    }
    throw new ApiError(errorMessage(data, "אירעה שגיאה"), res.status, data);
  }
  return (await res.json()) as PdfHeaderTemplate;
}

export type UserRole = "admin" | "teacher" | "student";
export type ExplanationLanguage = "he" | "fr" | "en" | "ru";

export interface User {
  id: number;
  email: string;
  full_name: string;
  role: UserRole;
  phone: string | null;
  student_id: string | null;
  avatar_url: string | null;
  email_verified: boolean;
  is_blocked?: boolean;
  ai_explanation_language?: ExplanationLanguage;
}

/** Cours catalogue — contenu pédagogique réutilisable. */
export type TeacherShareType = "exam" | "catalog";
export type TeacherShareStatus = "pending" | "accepted" | "declined";
export type OfferingTeacherRole = "owner" | "co_teacher";
export type OfferingTeacherInviteStatus = "pending" | "accepted" | "declined";

export interface OfferingTeacherRef {
  id: number;
  name: string;
  role: OfferingTeacherRole;
}

export interface OfferingTeacherInvite {
  id: number;
  offering_id: number;
  catalog_name: string;
  group_name: string;
  academic_year: number;
  semester: number;
  inviter_id: number;
  inviter_name: string;
  recipient_id: number;
  recipient_name: string;
  status: OfferingTeacherInviteStatus;
  message: string | null;
  created_at: string;
  resolved_at: string | null;
}

export interface OfferingTeachersPayload {
  teachers: OfferingTeacherRef[];
  pending_invites: OfferingTeacherInvite[];
}

export interface TeacherShare {
  id: number;
  share_type: TeacherShareType;
  status: TeacherShareStatus;
  sender_id: number;
  sender_name: string;
  recipient_id: number;
  recipient_name: string;
  source_exam_id: number | null;
  source_exam_title: string | null;
  source_catalog_id: number | null;
  source_catalog_name: string | null;
  source_exam_count: number | null;
  target_catalog_id: number | null;
  target_catalog_name: string | null;
  message: string | null;
  created_at: string;
  resolved_at: string | null;
  suggested_catalog_id: number | null;
}

export interface CatalogCourse {
  id: number;
  name: string;
  description: string | null;
  teacher_id: number | null;
  teacher_name: string;
  exam_count: number;
  exercise_count: number;
  created_at: string;
}

/** Instance de cours — prof + année + semestre + groupe. */
export interface CourseOffering {
  id: number;
  catalog_course_id: number;
  catalog_name: string;
  group_name: string;
  academic_year: number;
  semester: number;
  description: string | null;
  is_open_enrollment: boolean;
  auto_approve_enrollment: boolean;
  teacher_name: string;
  teachers?: OfferingTeacherRef[];
  created_at: string;
  is_personal?: boolean;
  enrollment_status?: "pending" | "approved" | "rejected" | null;
  join_token?: string | null;
  join_token_expires_at?: string | null;
}

export interface TeacherOpenOfferings {
  teacher_id: number;
  teacher_name: string;
  teacher_email: string;
  offerings: CourseOffering[];
}

export interface JoinPreview {
  offering_id: number;
  catalog_name: string;
  group_name: string;
  academic_year: number;
  semester: number;
  teacher_name: string;
  teachers?: OfferingTeacherRef[];
  description: string | null;
  is_open_enrollment: boolean;
  auto_approve_enrollment: boolean;
  already_enrolled: boolean;
  enrollment_status: "pending" | "approved" | "rejected" | null;
  join_link_expired: boolean;
  join_token_expires_at: string | null;
}

export interface CatalogItemScope {
  created_by_id: number;
  created_by_name: string | null;
  scope_teacher_id: number | null;
  scope_teacher_name: string | null;
  scope_academic_year: number | null;
  scope_semester: number | null;
  scope_group_name: string | null;
}

export interface CatalogItemScopeInput {
  scope_teacher_id?: number | null;
  scope_academic_year?: number | null;
  scope_semester?: number | null;
  scope_group_name?: string | null;
}

export interface Exam extends CatalogItemScope {
  id: number;
  catalog_course_id: number;
  title: string;
  description: string | null;
  duration_minutes: number;
  shuffle_questions: boolean;
  shuffle_options: boolean;
  show_detailed_correction: boolean;
  ai_tutor_enabled?: boolean;
  warning_minutes: number;
  auto_submit_on_timeout: boolean;
  default_multiple_scoring: string;
  questions_language: "he" | "fr" | "en" | "ru";
  is_tirgoul?: boolean;
  kind?: "official" | "tirgoul" | "task";
  question_count: number;
  can_delete?: boolean;
  hidden_from_students?: boolean;
  /** Plafond de la note finale (ex. 102 points possibles, note limitée à 100). */
  score_cap?: number | null;
}

/** Partie d'un examen (חלק א', חלק ב'…) : consigne et règle « répondre à N questions ». */
export interface ExamSection {
  id: number;
  title: string;
  instructions: string | null;
  order_index: number;
  /** null = toutes les questions ; N = seules N réponses sont notées. */
  required_count: number | null;
}

export type ExamSectionInput = Pick<ExamSection, "title" | "instructions" | "required_count">;

export interface ExamSession {
  id: number;
  exam_id: number;
  offering_id: number;
  exam_title: string;
  catalog_name: string;
  group_name: string;
  academic_year: number;
  semester: number;
  status: "draft" | "active" | "closed";
  activated_at: string | null;
  closed_at: string | null;
  results_published: boolean;
  grading_locked?: boolean;
  integrity_mode_enabled: boolean;
  is_tirgoul?: boolean;
  kind?: "official" | "tirgoul" | "task";
  question_count: number;
}

export interface QuestionOption {
  id: number;
  text: string;
  is_correct: boolean | null;
  order_index: number;
  image_url?: string | null;
}

export interface Question {
  id: number;
  text: string;
  image_url?: string | null;
  question_type: "single" | "multiple" | "open";
  order_index: number;
  points: number;
  section_id?: number | null;
  multiple_scoring_mode: string | null;
  model_answer?: string | null;
  model_answer_source?: "teacher" | "ai" | null;
  options: QuestionOption[];
}

export interface ExamDetail extends Exam {
  catalog_course_name?: string;
  questions: Question[];
  sections?: ExamSection[];
  is_editable: boolean;
}

export interface StudentQuestionOption {
  id: number;
  text: string;
  order_index: number;
  image_url?: string | null;
}

export interface StudentQuestion {
  id: number;
  text: string;
  image_url?: string | null;
  question_type: "single" | "multiple" | "open";
  order_index: number;
  points: number;
  section_id?: number | null;
  options: StudentQuestionOption[];
}

export interface ExamAttempt {
  id: number;
  exam_session_id: number;
  exam_id: number;
  started_at: string | null;
  expires_at: string | null;
  submitted_at: string | null;
  score: number | null;
  max_score: number | null;
  progress_index: number;
  can_resubmit: boolean;
  practice_active?: boolean;
  practice_score?: number | null;
  practice_max_score?: number | null;
  practice_submitted_at?: string | null;
  rules_accepted_at?: string | null;
  focus_loss_count?: number;
  total_hidden_seconds?: number;
  session_token?: string | null;
}

export interface StudentExamResult {
  student_id: number;
  student_name: string;
  student_number: string | null;
  attempt_id: number | null;
  started_at: string | null;
  submitted_at: string | null;
  score: number | null;
  max_score: number | null;
  status: "not_started" | "in_progress" | "submitted";
  focus_loss_count?: number | null;
  total_hidden_seconds?: number | null;
}

export interface ExamSessionResults {
  session_id: number;
  exam_id: number;
  exam_title: string;
  offering_label: string;
  integrity_mode_enabled: boolean;
  can_correct_answer_key: boolean;
  results_published?: boolean;
  kind?: "official" | "tirgoul" | "task";
  results: StudentExamResult[];
}

export interface StudentOfferingExamResult {
  session_id: number;
  exam_id: number;
  exam_title: string;
  session_status: "draft" | "active" | "closed";
  attempt_id: number | null;
  started_at: string | null;
  submitted_at: string | null;
  score: number | null;
  max_score: number | null;
  status: "not_started" | "in_progress" | "submitted";
}

export interface StudentOfferingExamResults {
  student_id: number;
  student_name: string;
  student_number: string | null;
  offering_id: number;
  offering_label: string;
  results: StudentOfferingExamResult[];
}

export interface ExamTake {
  session_id: number;
  offering_id: number;
  exam_title: string;
  description: string | null;
  duration_minutes: number;
  warning_minutes: number;
  auto_submit_on_timeout: boolean;
  integrity_mode_enabled: boolean;
  results_published?: boolean;
  grading_locked?: boolean;
  questions_language?: "he" | "fr" | "en" | "ru";
  is_tirgoul?: boolean;
  kind?: "official" | "tirgoul" | "task";
  attempt: ExamAttempt;
  questions: StudentQuestion[];
  sections?: ExamSection[];
  score_cap?: number | null;
  saved_answers?: { question_id: number; selected_option_ids: number[]; text_answer?: string | null }[];
}

export interface ExamReviewCorrectOption {
  text: string;
  image_url?: string | null;
}

export interface ExamReviewQuestion {
  id: number;
  text: string;
  image_url?: string | null;
  question_type: "single" | "multiple" | "open";
  order_index: number;
  points: number;
  is_correct: boolean;
  correct_options: ExamReviewCorrectOption[];
  student_options: ExamReviewCorrectOption[];
  student_text_answer?: string | null;
  model_answer?: string | null;
  appreciation?: string | null;
  earned_points?: number | null;
  evaluation_pending?: boolean;
  section_id?: number | null;
  /** false : question hors des N réponses notées d'une partie à choix. */
  counted?: boolean;
}

export interface ExamReview {
  session_id: number;
  exam_title: string;
  show_correction: boolean;
  results_published?: boolean;
  questions_language?: "he" | "fr" | "en" | "ru";
  attempt: ExamAttempt;
  questions: ExamReviewQuestion[];
  sections?: ExamSection[];
  for_practice?: boolean;
  ai_tutor_enabled?: boolean;
}

export interface PracticeResult {
  id: number;
  score: number;
  max_score: number;
  submitted_at: string;
}

export interface StudentExamSessionWithAttempt extends ExamSession {
  attempt: ExamAttempt | null;
  owned_by_me?: boolean;
}

export interface StudentOfferingExamsBoard {
  offering: CourseOffering;
  sessions: StudentExamSessionWithAttempt[];
}

export interface StudentCoursesBoard {
  offerings: CourseOffering[];
  pending_offerings: CourseOffering[];
  active_exam_counts: Record<number, number>;
}

export interface TeacherOfferingExamsBoard {
  offering: CourseOffering;
  exams: Exam[];
  sessions: ExamSession[];
}

export interface AiExplanation {
  question_id: number;
  explanation: string;
  from_cache?: boolean;
}

export interface OpenEvaluation {
  question_id: number;
  appreciation: string;
  suggested_score: number;
  model_answer?: string | null;
  from_cache?: boolean;
  attempt_score?: number | null;
  attempt_max_score?: number | null;
}

export interface Enrollment {
  id: number;
  offering_id: number;
  student_id: number;
  student_name: string;
  student_email: string;
  status: "pending" | "approved" | "rejected";
  created_at: string;
  catalog_name?: string | null;
  group_name?: string | null;
  academic_year?: number | null;
  semester?: number | null;
}

export interface AiExplanationCacheStats {
  total_rows: number;
  distinct_students: number;
  distinct_attempts: number;
}

export interface AiExplanationCleanupResult {
  deleted_rows: number;
}

export interface StudentAccount {
  id: number;
  email: string;
  full_name: string;
  phone: string | null;
  student_id: string | null;
  email_verified: boolean;
  ai_explanation_language?: ExplanationLanguage;
}

export interface UserProfileUpdatePayload {
  full_name?: string;
  email?: string;
  phone?: string | null;
  student_id?: string | null;
  current_password?: string;
  new_password?: string;
}

export interface UserProfileUpdateResult {
  user: User;
  email_verification_sent: boolean;
}

export function updateMyProfile(payload: UserProfileUpdatePayload): Promise<UserProfileUpdateResult> {
  return api<UserProfileUpdateResult>("/api/auth/me", {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function updateAiExplanationLanguage(language: ExplanationLanguage): Promise<User> {
  return api<User>("/api/auth/me/ai-explanation-language", {
    method: "PATCH",
    body: JSON.stringify({ language }),
  });
}

export function verifyStudentEmailBypass(studentId: number): Promise<{ ok: boolean }> {
  return api<{ ok: boolean }>(`/api/students/${studentId}/verify-email-bypass`, {
    method: "POST",
  });
}

export function deleteStudent(studentId: number): Promise<void> {
  return api<void>(`/api/students/${studentId}`, { method: "DELETE" });
}

export function fetchAiExplanationCacheStats(): Promise<AiExplanationCacheStats> {
  return api<AiExplanationCacheStats>("/api/admin/ai-explanations/stats");
}

export function cleanupAiExplanations(olderThanDays?: number): Promise<AiExplanationCleanupResult> {
  const query = olderThanDays ? `?older_than_days=${olderThanDays}` : "";
  return api<AiExplanationCleanupResult>(`/api/admin/ai-explanations${query}`, {
    method: "DELETE",
  });
}

export function semesterLabel(semester: number): string {
  if (semester === 1) return "סמסטר א";
  if (semester === 2) return "סמסטר ב";
  return `סמסטר ${semester}`;
}

export function offeringLabel(o: CourseOffering): string {
  return `${o.catalog_name} — ${o.group_name} (${o.academic_year}, ${semesterLabel(o.semester)})`;
}

export function enrollmentOfferingLabel(e: Enrollment): string | null {
  if (!e.catalog_name || !e.group_name || e.academic_year == null || e.semester == null) {
    return null;
  }
  return offeringLabel({
    id: e.offering_id,
    catalog_course_id: 0,
    catalog_name: e.catalog_name,
    group_name: e.group_name,
    academic_year: e.academic_year,
    semester: e.semester,
    description: null,
    is_open_enrollment: true,
    auto_approve_enrollment: false,
    teacher_name: "",
    created_at: "",
  });
}

export function examMatchesOffering(exam: CatalogItemScope, offering: CourseOffering): boolean {
  if (exam.scope_academic_year != null && exam.scope_academic_year !== offering.academic_year) return false;
  if (exam.scope_semester != null && exam.scope_semester !== offering.semester) return false;
  if (exam.scope_group_name != null && exam.scope_group_name !== offering.group_name) return false;
  return true;
}

export function formatScopeSummary(item: CatalogItemScope): string {
  const parts: string[] = [];
  if (item.scope_teacher_name) parts.push(item.scope_teacher_name);
  else if (item.scope_teacher_id) parts.push(`מורה #${item.scope_teacher_id}`);
  if (item.scope_academic_year) parts.push(String(item.scope_academic_year));
  if (item.scope_semester) parts.push(semesterLabel(item.scope_semester));
  if (item.scope_group_name) parts.push(item.scope_group_name);
  return parts.length ? parts.join(" · ") : "ללא הגבלה";
}

// --- Scan des feuilles de réponses (phase 3) ---

export type ScanSheetStatus = "review" | "student" | "ready" | "validated";
export type ScanFlag = "doubtful" | "several" | "circled" | "unread";

export interface ScanSheet {
  id: number;
  exam_id: number;
  version_id: number;
  version_label: string;
  public_code: string;
  sheet_no: number;
  created_at: string;
  status: ScanSheetStatus;
  student_id: number | null;
  exam_session_id: number | null;
  detected: Record<string, number[]>;
  answers: Record<string, number[]>;
  flags: Record<string, ScanFlag>;
  fill: Record<string, { fill: number[]; ring: number[] }>;
  attempt_id: number | null;
  validated_at: string | null;
  image_url: string;
}

export interface ScanSessionStudents {
  session_id: number;
  label: string;
  grading_locked: boolean;
  students: { id: number; name: string; student_number: string | null }[];
}

export interface PaperGradeRow {
  attempt_id: number;
  student_id: number;
  student_name: string;
  exam_session_id: number;
  score: number | null;
  max_score: number | null;
  open_scores: Record<string, number>;
}

export interface PaperGrades {
  open_questions: { id: number; text: string; points: number }[];
  rows: PaperGradeRow[];
}

export async function uploadScanSheet(
  examId: number,
  jpeg: Blob,
  data: { public_code: string; sheet_no: number; marks: Record<string, { fill: number[]; ring: number[] }> },
): Promise<ScanSheet> {
  const form = new FormData();
  form.append("image", jpeg, "sheet.jpg");
  form.append("data", JSON.stringify(data));
  const res = await fetch(`${API_BASE}/api/exams/${examId}/scan-sheets`, {
    method: "POST",
    credentials: "include",
    body: form,
  });
  if (!res.ok) {
    let body: unknown = null;
    try {
      body = await res.json();
    } catch {
      /* ignore */
    }
    throw new ApiError(errorMessage(body, "אירעה שגיאה"), res.status, body);
  }
  return (await res.json()) as ScanSheet;
}
