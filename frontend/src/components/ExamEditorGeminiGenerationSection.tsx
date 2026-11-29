import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Alert, Box, Button, LinearProgress, ToggleButton, ToggleButtonGroup, Typography } from "@mui/material";
import AddIcon from "@mui/icons-material/Add";
import AutoAwesomeIcon from "@mui/icons-material/AutoAwesome";
import RefreshIcon from "@mui/icons-material/Refresh";
import GeminiGeneratedQuestionsPreview from "./GeminiGeneratedQuestionsPreview";
import GeminiQuestionSeriesCard from "./GeminiQuestionSeriesCard";
import ExamGeminiSourcesPanel from "./ExamGeminiSourcesPanel";
import GeminiPromptTransparencyPanel from "./GeminiPromptTransparencyPanel";
import GeminiAiWorkingBanner from "./GeminiAiWorkingBanner";
import BrandSpinner from "./ui/BrandSpinner";
import QcmParseFailureAlert from "./QcmParseFailureAlert";
import DisabledActionTooltip from "./DisabledActionTooltip";
import { api, ApiError, type ExamDetail } from "../api/client";
import {
  createGeminiQuestionSeries,
  type GeminiGenerationSession,
  type GeminiQuestionSeriesDraft,
} from "../types/geminiQuestionSeries";
import { parseQcmText, toImportPayload } from "../utils/qcmImportParser";
import { applyResolutions, pendingMismatches, type CheckResolution, type CheckResolutions } from "../utils/answerChecks";
import { logGeminiPrompt } from "../utils/geminiSessionDebug";
import {
  fetchRemainingGeminiBatches,
  isGeminiTimeoutError,
  refreshGeminiSession,
  resolveGeminiApiError,
} from "../utils/geminiBatchGeneration";
import { seriesListToApiPayload } from "../utils/geminiSeriesApi";
import type { GeminiSource } from "../types/geminiSource";
import GeminiFlowStepper from "./exams/ai/GeminiFlowStepper";
import GeminiRequestSummary from "./exams/ai/GeminiRequestSummary";
import { geminiFlowStep, summarizeRequest } from "../utils/geminiFlow";
import { remainingPasteAfterImport } from "../utils/qcmPartialImport";
import { isLowTopicOverlap } from "../utils/geminiTopicOverlap";
import type { GeminiGenerationPreview } from "../types/geminiGenerationPreview";
import GeminiCostEstimate from "./exams/ai/GeminiCostEstimate";
import { useGeminiAutoStructureFix } from "../hooks/useGeminiAutoStructureFix";
import { hebrewActionsBarRtlSx, hebrewAlignRightSx } from "../styles/hebrewAlign";
import { AiCreditBalance, useAiCreditsPaywall } from "./AiCreditsPaywall";
import { TEACHER_AI_PRODUCT } from "../utils/aiCredits";
import { useRefreshBalanceAfterGeneration } from "../hooks/useRefreshBalanceAfterGeneration";
import { he } from "../i18n/he";
import Spinner from "./ui/Spinner";
import GeminiStructurePreview from "./exams/ai/GeminiStructurePreview";
import { REPRODUCE_SERIES, questionNumbers } from "../utils/geminiStructure";

interface ExamEditorGeminiGenerationSectionProps {
  examId: number;
  exam: ExamDetail;
  onImported: () => void | Promise<void>;
  onSuccess: (message: string) => void;
  onError: (message: string) => void;
  onParseFailed?: (rawText: string) => void;
  onPasteChange?: (value: string) => void;
}

export default function ExamEditorGeminiGenerationSection({
  examId,
  exam,
  onImported,
  onSuccess,
  onError,
  onParseFailed,
  onPasteChange,
}: ExamEditorGeminiGenerationSectionProps) {
  const lastForwardedRawRef = useRef<string | null>(null);
  const lastReportedRawRef = useRef<string | null>(null);
  const [seriesList, setSeriesList] = useState<GeminiQuestionSeriesDraft[]>(() => [
    createGeminiQuestionSeries(),
  ]);
  const [session, setSession] = useState<GeminiGenerationSession | null>(null);
  const [loadingSession, setLoadingSession] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [accepting, setAccepting] = useState(false);
  const [sources, setSources] = useState<GeminiSource[]>([]);
  const [batchError, setBatchError] = useState<{ message: string; timeout: boolean } | null>(
    null,
  );
  const [previewStep, setPreviewStep] = useState(false);
  const [previewData, setPreviewData] = useState<GeminiGenerationPreview | null>(null);
  const [loadingPreview, setLoadingPreview] = useState(false);
  const [resolutions, setResolutions] = useState<CheckResolutions>({});
  // Mode « reproduire l'examen du fichier » : pas de séries, le fichier dicte questions et structure.
  const [reproduce, setReproduce] = useState(false);
  const { openFromError, dialog: creditsDialog } = useAiCreditsPaywall();

  useRefreshBalanceAfterGeneration(generating);

  const editable = exam.is_editable;
  const allSeriesValid = reproduce
    ? sources.length > 0
    : seriesList.every(
        (s) => s.instructions.trim().length > 0 && s.questionCount >= 1 && s.questionTypes.length > 0,
      );
  const requestBody = () =>
    JSON.stringify({
      series: reproduce ? REPRODUCE_SERIES : seriesListToApiPayload(seriesList),
      source_ids: sources.map((s) => s.id),
      reproduce,
    });

  const rawText = session?.raw_text ?? null;
  const generationComplete = session?.generation_progress?.complete ?? true;
  const batchProgress = session?.generation_progress;
  const parseResult = useMemo(() => (rawText ? parseQcmText(rawText) : null), [rawText]);
  const parsedQuestions =
    parseResult && parseResult.errors.length === 0 ? parseResult.questions : [];
  const showQuestionPreview = parsedQuestions.length > 0 && !!session;
  const showFullPreview = showQuestionPreview && generationComplete;
  const showPartialPreview = showQuestionPreview && !generationComplete;
  const generationStarted =
    !!session && (generating || !!rawText || (!!batchProgress && !batchProgress.complete));
  const showBatchProgress =
    !!batchProgress && !batchProgress.complete && (generating || !!batchError);
  // Pendant l'aperçu ou le lancement, on masque le formulaire : la bannière d'attente reste
  // en haut du bloc, à l'endroit où l'utilisateur regarde, au lieu d'apparaître sous le formulaire.
  const showRequestForm = !generationStarted && !previewStep && !loadingPreview && !generating;
  const showBusyBanner = loadingPreview || (generating && !showBatchProgress);
  const canContinueGeneration =
    !!session &&
    !!batchProgress &&
    !batchProgress.complete &&
    !generating &&
    editable;

  const instructionTexts = previewData?.instructions ?? seriesList.map((s) => s.instructions.trim());
  const topicMismatch =
    !session?.reproduce &&
    !!rawText &&
    parsedQuestions.length > 0 &&
    isLowTopicOverlap(instructionTexts, parsedQuestions.map((q) => q.text));
  const generationWarnings = session?.generation_warnings ?? [];
  const answerChecks = useMemo(() => session?.answer_checks ?? [], [session?.answer_checks]);
  const resolveCheck = (qNum: number, resolution: CheckResolution | undefined) =>
    setResolutions((prev) => {
      const next = { ...prev };
      if (resolution) next[qNum] = resolution;
      else delete next[qNum];
      return next;
    });

  useEffect(() => {
    setResolutions({});
  }, [rawText]);

  const busyRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (showBusyBanner) busyRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [showBusyBanner]);
  const showDuplicateWarnings =
    generationWarnings.length > 0 && (showPartialPreview || showFullPreview);

  const continueIncompleteSession = useCallback(
    async (current: GeminiGenerationSession) => {
      if (!current.generation_progress || current.generation_progress.complete) return current;
      setGenerating(true);
      setBatchError(null);
      onError("");
      try {
        const finished = await fetchRemainingGeminiBatches(current, (updated) => {
          setSession(updated);
        });
        setSession(finished);
        return finished;
      } catch (e) {
        try {
          const refreshed = await refreshGeminiSession(current.id);
          setSession(refreshed);
        } catch {
          setSession(current);
        }
        if (openFromError(e)) return current;
        const message = resolveGeminiApiError(e);
        const timeout = isGeminiTimeoutError(e);
        setBatchError({ message, timeout });
        onError(message);
        return current;
      } finally {
        setGenerating(false);
      }
    },
    [onError, openFromError],
  );

  const loadActiveSession = useCallback(async () => {
    setLoadingSession(true);
    try {
      const active = await api<GeminiGenerationSession | null>(
        `/api/exams/${examId}/gemini-sessions/active`,
      );
      setSession(active);
      if (active?.generation_progress && !active.generation_progress.complete) {
        await continueIncompleteSession(active);
      }
    } catch {
      setSession(null);
    } finally {
      setLoadingSession(false);
    }
  }, [examId, continueIncompleteSession]);

  useEffect(() => {
    loadActiveSession();
  }, [loadActiveSession]);

  const parseErrors = parseResult?.errors ?? [];
  const { autoFixing } = useGeminiAutoStructureFix({
    session,
    errors: parseErrors,
    rawText,
    enabled:
      editable &&
      generationComplete &&
      !generating &&
      !accepting &&
      parseErrors.length > 0,
    onSessionUpdate: setSession,
    onError,
    onCreditsRequired: openFromError,
  });

  useEffect(() => {
    if (!rawText || !parseResult || parseResult.errors.length === 0 || !session) return;
    if (!generationComplete || autoFixing) return;
    if (lastForwardedRawRef.current === rawText) return;
    lastForwardedRawRef.current = rawText;
    logGeminiPrompt(session.messages);
    onParseFailed?.(rawText);
    if (lastReportedRawRef.current !== rawText) {
      lastReportedRawRef.current = rawText;
      void api(`/api/gemini-sessions/${session.id}/report-parse-error`, {
        method: "POST",
        body: JSON.stringify({ errors: parseResult.errors }),
      }).catch(() => {});
    }
  }, [rawText, parseResult, session, generationComplete, autoFixing, onParseFailed]);

  const addSeries = () => setSeriesList((prev) => [...prev, createGeminiQuestionSeries()]);
  const updateSeries = (id: string, next: GeminiQuestionSeriesDraft) => {
    setSeriesList((prev) => prev.map((s) => (s.id === id ? next : s)));
  };
  const removeSeries = (id: string) => {
    setSeriesList((prev) => prev.filter((s) => s.id !== id));
  };

  const resetSession = async () => {
    if (session) {
      try {
        await api(`/api/gemini-sessions/${session.id}/abandon`, { method: "POST" });
      } catch {
        /* ignore */
      }
    }
    setSession(null);
    setBatchError(null);
    setPreviewStep(false);
    setPreviewData(null);
  };

  const requestPreview = async () => {
    setLoadingPreview(true);
    onError("");
    try {
      const preview = await api<GeminiGenerationPreview>(
        `/api/exams/${examId}/gemini-sessions/preview`,
        {
          method: "POST",
          body: requestBody(),
        },
      );
      setPreviewData(preview);
      setPreviewStep(true);
    } catch (e) {
      if (!openFromError(e)) onError(resolveGeminiApiError(e));
    } finally {
      setLoadingPreview(false);
    }
  };

  const cancelPreview = () => {
    setPreviewStep(false);
    setPreviewData(null);
  };

  const startSession = async () => {
    setGenerating(true);
    setBatchError(null);
    onError("");
    try {
      if (session) {
        await api(`/api/gemini-sessions/${session.id}/abandon`, { method: "POST" });
      }
      const created = await api<GeminiGenerationSession>(`/api/exams/${examId}/gemini-sessions`, {
        method: "POST",
        body: requestBody(),
      });
      setSession(created);
      if (created.generation_progress && !created.generation_progress.complete) {
        await continueIncompleteSession(created);
      }
    } catch (e) {
      if (!openFromError(e)) {
        const message = resolveGeminiApiError(e);
        setBatchError({ message, timeout: isGeminiTimeoutError(e) });
        onError(message);
      }
    } finally {
      setGenerating(false);
    }
  };

  const finishAcceptedImport = async (importedCount: number) => {
    onSuccess(`${he.importSuccess}: ${importedCount} ${he.questionsImported}`);
    onPasteChange?.(remainingPasteAfterImport(rawText ?? ""));
    setSession(null);
    setBatchError(null);
    setPreviewStep(false);
    setPreviewData(null);
    await onImported();
  };

  const acceptDraft = async () => {
    if (!parseResult || parseResult.questions.length === 0 || !session || !generationComplete) {
      return;
    }
    const pending = pendingMismatches(parseResult.questions, answerChecks, resolutions);
    if (pending.length > 0) {
      onError(he.answerCheckPendingReason(pending.length));
      return;
    }
    setAccepting(true);
    onError("");
    try {
      const questionsLanguage = seriesList[0]?.language ?? "he";
      const res = await api<{ imported_count: number }>(
        `/api/gemini-sessions/${session.id}/accept`,
        {
          method: "POST",
          body: JSON.stringify({
            questions: toImportPayload(applyResolutions(parseResult.questions, answerChecks, resolutions)),
            q_nums: questionNumbers(parseResult.questions),
            questions_language: questionsLanguage,
          }),
        },
      );
      await finishAcceptedImport(res.imported_count);
    } catch (e) {
      onError(e instanceof ApiError ? e.message : he.errorGeneric);
    } finally {
      setAccepting(false);
    }
  };

  const handleReject = async () => {
    await resetSession();
  };

  if (loadingSession) {
    return (
      <Box display="flex" justifyContent="center" py={3}>
        <BrandSpinner size={44} />
      </Box>
    );
  }

  return (
    <Box dir="rtl">
      {creditsDialog}
      <AiCreditBalance product={TEACHER_AI_PRODUCT} />
      <Typography variant="body2" color="text.secondary" paragraph sx={hebrewAlignRightSx}>
        {he.geminiGenerateIntro}
      </Typography>
      <GeminiFlowStepper step={geminiFlowStep({ previewStep, generationStarted, generationComplete })} />
      {showBusyBanner && (
        <Box ref={busyRef} sx={{ scrollMarginTop: 96 }}>
          <GeminiAiWorkingBanner />
        </Box>
      )}
      {!editable && (
        <Alert severity="warning" sx={{ mb: 2 }}>
          {he.examNotEditable}
        </Alert>
      )}
      {showRequestForm && (
        <Box sx={{ mb: 2 }}>
          <ToggleButtonGroup
            exclusive
            size="small"
            color="primary"
            value={reproduce ? "reproduce" : "create"}
            onChange={(_, value) => value && setReproduce(value === "reproduce")}
            disabled={!editable || generating || autoFixing}
          >
            <ToggleButton value="create">{he.geminiModeCreate}</ToggleButton>
            <ToggleButton value="reproduce">{he.geminiModeReproduce}</ToggleButton>
          </ToggleButtonGroup>
          {reproduce && (
            <Alert severity="info" sx={{ mt: 1.5 }}>
              <Typography variant="body2" sx={hebrewAlignRightSx}>{he.geminiReproduceHint}</Typography>
            </Alert>
          )}
        </Box>
      )}
      {showRequestForm && (
        <ExamGeminiSourcesPanel
          examId={examId}
          disabled={!editable || generating || autoFixing}
          onSourcesChange={setSources}
          onError={onError}
        />
      )}
      {showRequestForm && !reproduce && (
        <Typography variant="h6" fontWeight={700} sx={{ mb: 1.5, ...hebrewAlignRightSx }}>
          {he.geminiBriefRequestTitle}
        </Typography>
      )}
      {showRequestForm &&
        !reproduce &&
        seriesList.map((series, index) => (
          <GeminiQuestionSeriesCard
            key={series.id}
            index={index}
            series={series}
            canRemove={seriesList.length > 1}
            disabled={!editable || generating || autoFixing}
            onChange={(next) => updateSeries(series.id, next)}
            onRemove={() => removeSeries(series.id)}
          />
        ))}
      {showRequestForm && (
        <>
          <Box sx={{ ...hebrewActionsBarRtlSx, mb: 2 }}>
            {!reproduce && (
              <Button
                variant="outlined"
                size="small"
                startIcon={<AddIcon />}
                onClick={addSeries}
                disabled={!editable || generating || autoFixing}
              >
                {he.geminiAddSeries}
              </Button>
            )}
            <DisabledActionTooltip
              disabled={!editable || !allSeriesValid || generating || autoFixing || loadingPreview}
              disabledReason={
                !editable
                  ? he.examNotEditable
                  : !allSeriesValid
                    ? reproduce
                      ? he.geminiReproduceNeedsFile
                      : he.geminiSeriesIncomplete
                    : undefined
              }
            >
              <Button
                variant="contained"
                startIcon={
                  loadingPreview ? (
                    <Spinner size={18} color="inherit" />
                  ) : (
                    <AutoAwesomeIcon />
                  )
                }
                onClick={requestPreview}
                disabled={loadingPreview || generating}
              >
                {loadingPreview
                  ? he.geminiPreviewLoading
                  : reproduce
                    ? he.geminiReproduceButton
                    : he.geminiGenerateQuestions}
              </Button>
            </DisabledActionTooltip>
          </Box>
          {!reproduce && <GeminiRequestSummary summary={summarizeRequest(seriesList, sources)} />}
        </>
      )}

      {previewStep && previewData && !generationStarted && (
        <Box sx={{ mb: 2 }}>
          <GeminiPromptTransparencyPanel
            instructions={previewData.instructions}
            sources={previewData.sources}
            defaultExpanded
          />
          <Alert severity="info" sx={{ mb: 2 }}>
            <Typography variant="subtitle2" fontWeight={600} gutterBottom sx={hebrewAlignRightSx}>
              {he.geminiPreviewSummaryTitle}
            </Typography>
            <Typography variant="body2" sx={hebrewAlignRightSx}>
              {previewData.ai_summary}
            </Typography>
          </Alert>
          <GeminiCostEstimate preview={previewData} />
          <Box sx={{ ...hebrewActionsBarRtlSx }}>
            <Button variant="outlined" onClick={cancelPreview} disabled={generating}>
              {he.geminiPreviewCorrect}
            </Button>
            <Button
              variant="contained"
              startIcon={
                generating ? <Spinner size={18} color="inherit" /> : <AutoAwesomeIcon />
              }
              onClick={() => {
                setPreviewStep(false);
                void startSession();
              }}
              disabled={generating}
            >
              {generating ? he.geminiGenerating : he.geminiPreviewConfirm}
            </Button>
          </Box>
        </Box>
      )}

      {previewData && generationStarted && (
        <GeminiPromptTransparencyPanel
          instructions={previewData.instructions}
          sources={previewData.sources}
        />
      )}

      {topicMismatch && (showPartialPreview || showFullPreview) && (
        <Alert severity="warning" sx={{ mb: 2 }}>
          <Typography variant="body2" sx={hebrewAlignRightSx}>
            {he.geminiTopicMismatch}
          </Typography>
        </Alert>
      )}

      {showDuplicateWarnings && (
        <Alert severity="warning" sx={{ mb: 2 }}>
          <Typography variant="subtitle2" fontWeight={600} gutterBottom sx={hebrewAlignRightSx}>
            {he.geminiDuplicateWarningsTitle}
          </Typography>
          <Box component="ul" sx={{ m: 0, pr: 2.5 }}>
            {generationWarnings.map((warning) => (
              <Typography key={warning} component="li" variant="body2" sx={hebrewAlignRightSx}>
                {warning}
              </Typography>
            ))}
          </Box>
        </Alert>
      )}

      {batchError && (
        <Alert severity={batchError.timeout ? "error" : "warning"} sx={{ mb: 2 }}>
          <Typography variant="body2">{batchError.message}</Typography>
          {canContinueGeneration && (
            <Box sx={{ display: "flex", gap: 1, flexWrap: "wrap", mt: 1 }}>
              <Button
                size="small"
                variant="outlined"
                startIcon={<RefreshIcon />}
                onClick={() => session && void continueIncompleteSession(session)}
              >
                {he.geminiContinueGeneration}
              </Button>
              <Button size="small" color="inherit" onClick={() => void handleReject()}>
                {he.geminiStartOver}
              </Button>
            </Box>
          )}
        </Alert>
      )}

      {showBatchProgress && batchProgress && (
        <Box sx={{ mb: 2 }}>
          <GeminiAiWorkingBanner />
          <Typography variant="body2" color="text.secondary" sx={{ mb: 1, ...hebrewAlignRightSx }}>
            {he.geminiBatchProgress(
              batchProgress.generated_questions,
              batchProgress.total_questions,
              Math.min(batchProgress.completed_batches + 1, batchProgress.total_batches),
              batchProgress.total_batches,
            )}
          </Typography>
          <LinearProgress
            variant="determinate"
            value={
              batchProgress.total_questions > 0
                ? (batchProgress.generated_questions / batchProgress.total_questions) * 100
                : 0
            }
          />
        </Box>
      )}


      {showPartialPreview && (
        <GeminiGeneratedQuestionsPreview
          questions={parsedQuestions}
          accepting={accepting}
          editable={editable}
          checks={answerChecks}
          resolutions={resolutions}
          onResolve={resolveCheck}
          partial
          onAccept={acceptDraft}
          onReject={handleReject}
        />
      )}

      {rawText && parseResult && parseResult.errors.length > 0 && session && generationComplete && (
        <Box sx={{ mt: 2 }}>
          {autoFixing ? (
            <GeminiAiWorkingBanner message={he.geminiAutoFixingFormat} />
          ) : (
            <QcmParseFailureAlert
              errors={parseResult.errors}
              validCount={parseResult.questions.length}
              hint={he.geminiParseFailedHint}
              editable={editable}
              importing={accepting}
              onImportValid={() => void acceptDraft()}
            />
          )}
          <Button size="small" onClick={handleReject} sx={{ mt: 1 }} disabled={autoFixing || accepting}>
            {he.geminiRejectQuestions}
          </Button>
        </Box>
      )}

      {showFullPreview && session && (
        <>
          {session.structure && (
            <GeminiStructurePreview structure={session.structure} questions={parsedQuestions} />
          )}
          <GeminiGeneratedQuestionsPreview
            questions={parsedQuestions}
            accepting={accepting}
            editable={editable}
            checks={answerChecks}
            resolutions={resolutions}
            onResolve={resolveCheck}
            onAccept={acceptDraft}
            onReject={handleReject}
          />
          <Button size="small" onClick={handleReject} sx={{ mt: 1 }} disabled={accepting || autoFixing}>
            {he.geminiStartOver}
          </Button>
        </>
      )}
    </Box>
  );
}
