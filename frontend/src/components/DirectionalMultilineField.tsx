import { useCallback, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { ChangeEvent, ClipboardEvent, KeyboardEvent } from "react";
import { Alert, Box, IconButton, TextField, ToggleButton, ToggleButtonGroup, Tooltip, Typography } from "@mui/material";
import type { TextFieldProps } from "@mui/material";
import CodeIcon from "@mui/icons-material/Code";
import FormatTextdirectionLToR from "@mui/icons-material/FormatTextdirectionLToR";
import FormatTextdirectionRToL from "@mui/icons-material/FormatTextdirectionRToL";
import type { TextDirection } from "../utils/textDirectionShortcut";
import { bidiInputSlotProps, useRegisterBidiFocus } from "../hooks/useBidiTextField";
import { he } from "../i18n/he";
import { toggleCodeMarkup } from "../utils/codeBlockMarkup";
import { applyMixedTextChange, reconcileMixedLineMarks, tryInsertMixedNewline } from "../utils/bidiLineDirection";
import { bidiMixedEditSx } from "../styles/bidiMixedText";
import RichMarkupToolbar, { type RichEdit } from "./RichMarkupToolbar";
import CodeMarkedText from "./CodeMarkedText";
import { replaceSelection } from "../utils/richMarkupEdit";
import { convertPastedHtml, dataUriToFile, shouldConvertPastedHtml } from "../utils/wordPaste";
import { usesRichMarkup } from "../utils/latexMarkup";

export type DirectionalFieldVariant = "directional" | "mixed";

interface DirectionalMultilineFieldProps
  extends Pick<
    TextFieldProps,
    "label" | "placeholder" | "disabled" | "required" | "minRows" | "maxRows" | "size" | "sx"
  > {
  value: string;
  onChange: (value: string) => void;
  /** Par ligne (hébreu + code) — ignore direction / onDirectionChange. */
  variant?: DirectionalFieldVariant;
  direction?: TextDirection;
  onDirectionChange?: (dir: TextDirection) => void;
  /** Afficher la légende RTL/LTR ou mixte au-dessus du champ. */
  showHint?: boolean;
  /** Mode mixte : Maj+Entrée = nouvelle ligne bidi ; Entrée seule = comportement natif (ex. envoi). */
  mixedNewlineOnShiftEnter?: boolean;
  onKeyDown?: (e: KeyboardEvent<HTMLTextAreaElement>) => void;
  /** Bouton code : entoure la sélection avec ``` … ``` */
  enableCodeMarkup?: boolean;
  /** Contenu aligné à droite (RTL) sur la barre d’outils — ex. checkbox « נכון ». */
  toolbarInlineStart?: ReactNode;
  /** Barre gras / listes / tableau / formules + collage Word converti en markdown et LaTeX. */
  enableRichMarkup?: boolean;
  /** Aperçu rendu sous le champ dès qu'il y a de la mise en forme. */
  livePreview?: boolean;
  /** Image seule collée (capture, image copiée depuis Word) : téléversée à part. */
  onPasteImage?: (file: File) => void;
}

function DirectionToolbar({
  direction,
  onDirection,
  disabled,
}: {
  direction: TextDirection;
  onDirection: (dir: TextDirection) => void;
  disabled?: boolean;
}) {
  return (
    <ToggleButtonGroup
      size="small"
      exclusive
      value={direction}
      disabled={disabled}
      onChange={(_, v: TextDirection | null) => {
        if (v) onDirection(v);
      }}
      aria-label={he.textDirectionToolbar}
    >
      <ToggleButton
        value="rtl"
        aria-label={he.textDirectionRtl}
        title={`${he.textDirectionRtl} (${he.textDirectionShortcutRtl})`}
      >
        <FormatTextdirectionRToL fontSize="small" />
      </ToggleButton>
      <ToggleButton
        value="ltr"
        aria-label={he.textDirectionLtr}
        title={`${he.textDirectionLtr} (${he.textDirectionShortcutLtr})`}
      >
        <FormatTextdirectionLToR fontSize="small" />
      </ToggleButton>
    </ToggleButtonGroup>
  );
}

export default function DirectionalMultilineField({
  label,
  value: rawValue,
  onChange,
  variant = "directional",
  direction = "rtl",
  onDirectionChange,
  disabled,
  required,
  placeholder,
  minRows = 3,
  maxRows = 8,
  size,
  sx,
  showHint = true,
  mixedNewlineOnShiftEnter = false,
  onKeyDown,
  enableCodeMarkup = false,
  toolbarInlineStart,
  enableRichMarkup = false,
  livePreview = false,
  onPasteImage,
}: DirectionalMultilineFieldProps) {
  const [pasteNotices, setPasteNotices] = useState<string[]>([]);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const pendingCursorRef = useRef<number | null>(null);
  const pendingSelectionEndRef = useRef<number | null>(null);
  const isMixed = variant === "mixed";
  // Texte enregistré avant une règle corrigée : marques de ligne recalculées dès l'affichage.
  const value = useMemo(() => (isMixed ? reconcileMixedLineMarks(rawValue) : rawValue), [isMixed, rawValue]);

  useLayoutEffect(() => {
    const start = pendingCursorRef.current;
    if (start == null || !inputRef.current) return;
    const end = pendingSelectionEndRef.current ?? start;
    inputRef.current.selectionStart = start;
    inputRef.current.selectionEnd = end;
    pendingCursorRef.current = null;
    pendingSelectionEndRef.current = null;
  }, [value]);

  const emitMixedChange = useCallback(
    (raw: string, cursor: number) => {
      const { text, cursor: nextCursor } = applyMixedTextChange(value, raw, cursor);
      onChange(text);
      if (nextCursor !== cursor) pendingCursorRef.current = nextCursor;
    },
    [value, onChange],
  );

  const handleMixedKeyDown = useCallback(
    (e: KeyboardEvent<HTMLTextAreaElement>) => {
      const shouldInsert =
        mixedNewlineOnShiftEnter
          ? e.key === "Enter" && e.shiftKey && !e.ctrlKey && !e.metaKey && !e.altKey
          : e.key === "Enter" && !e.shiftKey && !e.ctrlKey && !e.metaKey && !e.altKey;
      if (shouldInsert) {
        const nextCursor = tryInsertMixedNewline(e, value, (next) => {
          const pos = e.currentTarget.selectionStart ?? 0;
          emitMixedChange(next, pos);
        });
        if (nextCursor != null) pendingCursorRef.current = nextCursor;
      }
      onKeyDown?.(e);
    },
    [value, emitMixedChange, mixedNewlineOnShiftEnter, onKeyDown],
  );

  const handleMixedChange = useCallback(
    (e: ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
      const el = e.target;
      emitMixedChange(el.value, el.selectionStart ?? el.value.length);
    },
    [emitMixedChange],
  );
  const onDirection = useCallback(
    (dir: TextDirection) => {
      if (!isMixed) onDirectionChange?.(dir);
    },
    [isMixed, onDirectionChange],
  );
  const handleCodeToggle = useCallback(() => {
    const el = inputRef.current;
    if (!el || disabled) return;
    const start = el.selectionStart ?? 0;
    const end = el.selectionEnd ?? 0;
    if (start >= end) return;
    const result = toggleCodeMarkup(value, start, end);
    onChange(result.text);
    pendingCursorRef.current = result.selectionStart;
    pendingSelectionEndRef.current = result.selectionEnd;
  }, [value, onChange, disabled]);

  /** Applique une édition de la barre d'outils / du collage et restaure la sélection. */
  const applyEdit = useCallback(
    (edit: RichEdit) => {
      const el = inputRef.current;
      if (!el || disabled) return;
      const result = edit(value, el.selectionStart ?? value.length, el.selectionEnd ?? value.length);
      let { text, selectionStart, selectionEnd } = result;
      if (isMixed) {
        const atEnd = applyMixedTextChange(value, text, selectionEnd);
        selectionStart = applyMixedTextChange(value, text, selectionStart).cursor;
        selectionEnd = atEnd.cursor;
        text = atEnd.text;
      }
      onChange(text);
      pendingCursorRef.current = selectionStart;
      pendingSelectionEndRef.current = selectionEnd;
      el.focus();
    },
    [value, onChange, disabled, isMixed],
  );

  const handlePaste = useCallback(
    (e: ClipboardEvent<HTMLTextAreaElement>) => {
      const data = e.clipboardData;
      const image = Array.from(data.files).find((f) => f.type.startsWith("image/"));
      if (onPasteImage && image && !data.getData("text/plain").trim()) {
        e.preventDefault();
        setPasteNotices([]);
        onPasteImage(image);
        return;
      }
      const html = enableRichMarkup ? data.getData("text/html") : "";
      if (!html || !shouldConvertPastedHtml(html)) return;
      const converted = convertPastedHtml(html);
      const attach = onPasteImage && converted.images.length > 0 ? dataUriToFile(converted.images[0]) : null;
      if (!converted.text.trim() && !attach) return;
      e.preventDefault();
      if (converted.text.trim()) applyEdit((v, s, end) => replaceSelection(v, s, end, converted.text));
      if (attach) onPasteImage?.(attach);
      const notices: string[] = [];
      if (converted.missingEquations) notices.push(he.pasteMissingEquations(converted.missingEquations));
      if (attach) notices.push(he.pasteImageAttached);
      const dropped = converted.droppedImages + converted.images.length - (attach ? 1 : 0);
      if (dropped) notices.push(he.pasteDroppedImages(dropped));
      setPasteNotices(notices);
    },
    [applyEdit, enableRichMarkup, onPasteImage],
  );

  useRegisterBidiFocus(inputRef, onDirection);
  const baseSlotProps = isMixed
    ? {
        htmlInput: { dir: "auto" as const, "data-bidi": "off", onKeyDown: handleMixedKeyDown },
        input: { onKeyDown: handleMixedKeyDown },
      }
    : bidiInputSlotProps(direction, onDirection);
  const slotProps = { ...baseSlotProps, htmlInput: { ...baseSlotProps.htmlInput, onPaste: handlePaste } };
  const showToolbar = showHint || enableCodeMarkup || enableRichMarkup || toolbarInlineStart;

  return (
    <Box sx={sx}>
      {showToolbar && (
        <Box
          sx={{
            display: "flex",
            flexWrap: "wrap",
            alignItems: "center",
            gap: 0.5,
            width: "100%",
            mb: showHint ? 0.5 : 0.25,
          }}
        >
          {toolbarInlineStart}
          {showHint ? (
            <Typography variant="caption" color="text.secondary" sx={{ flex: 1, minWidth: 0 }}>
              {isMixed ? he.textDirectionMixedHint : he.textDirectionHint}
            </Typography>
          ) : (
            <Box sx={{ flex: 1, minWidth: 0 }} />
          )}
          <Box sx={{ display: "flex", alignItems: "center", gap: 0.5, flexShrink: 0 }}>
            {enableRichMarkup && <RichMarkupToolbar disabled={disabled} onEdit={applyEdit} />}
            {enableCodeMarkup && (
              <Tooltip title={he.markSelectionAsCode}>
                <span>
                  <IconButton
                    size="small"
                    aria-label={he.markSelectionAsCode}
                    onClick={handleCodeToggle}
                    disabled={disabled}
                  >
                    <CodeIcon fontSize="small" />
                  </IconButton>
                </span>
              </Tooltip>
            )}
            {!isMixed && onDirectionChange && (
              <DirectionToolbar direction={direction} onDirection={onDirectionChange} disabled={disabled} />
            )}
          </Box>
        </Box>
      )}
      <TextField
        label={label}
        value={value}
        onChange={isMixed ? handleMixedChange : (e) => onChange(e.target.value)}
        inputRef={inputRef}
        fullWidth
        multiline
        size={size}
        minRows={minRows}
        maxRows={maxRows}
        dir={isMixed ? "auto" : direction}
        disabled={disabled}
        required={required}
        placeholder={placeholder}
        slotProps={slotProps}
        sx={
          isMixed
            ? { width: "100%", "& textarea": { ...bidiMixedEditSx, fontFamily: "inherit" } }
            : { width: "100%" }
        }
      />
      {pasteNotices.length > 0 && (
        <Alert severity="warning" onClose={() => setPasteNotices([])} sx={{ mt: 0.5, py: 0 }}>
          {pasteNotices.map((n) => (
            <div key={n}>{n}</div>
          ))}
        </Alert>
      )}
      {livePreview && usesRichMarkup(value) && (
        <Box sx={{ mt: 0.75, p: 1.25, border: "1px dashed", borderColor: "divider", borderRadius: 1, bgcolor: "action.hover" }}>
          <Typography variant="caption" color="text.secondary" display="block" sx={{ mb: 0.5 }}>
            {he.richLivePreview}
          </Typography>
          <Box sx={{ typography: "body2" }}>
            <CodeMarkedText text={value} questionText={value} />
          </Box>
        </Box>
      )}
    </Box>
  );
}
