import { useEffect, useRef, useState } from "react";
import { Box, Button, IconButton, Tooltip, Typography } from "@mui/material";
import ImageIcon from "@mui/icons-material/Image";
import DeleteOutlineIcon from "@mui/icons-material/DeleteOutline";
import { ApiError, uploadQuestionImage } from "../api/client";
import QuestionImageDisplay from "./QuestionImageDisplay";
import { he } from "../i18n/he";
import Spinner from "./ui/Spinner";

const ACCEPT = "image/jpeg,image/png,image/gif,image/webp";

type QuestionImageFieldProps = {
  examId: number;
  value: string | null | undefined;
  onChange: (url: string | null) => void;
  disabled?: boolean;
  label?: string;
  /** Sans libellé, boutons icônes — pour les lignes d’options. */
  compact?: boolean;
  /** Image collée dans le champ texte voisin : téléversée comme si elle avait été choisie ici. */
  pastedFile?: File | null;
};

export default function QuestionImageField({
  examId,
  value,
  onChange,
  disabled = false,
  label,
  compact = false,
  pastedFile = null,
}: QuestionImageFieldProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState("");

  const pickFile = () => {
    if (!disabled && !uploading) inputRef.current?.click();
  };

  const handleFile = async (file: File | undefined) => {
    if (!file) return;
    setUploading(true);
    setError("");
    try {
      const url = await uploadQuestionImage(examId, file);
      onChange(url);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : he.questionImageUploadError);
    } finally {
      setUploading(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  };

  // Un fichier déjà présent au montage (boîte rouverte) a été traité avant : on ne le renvoie pas.
  const handledPasteRef = useRef<File | null>(pastedFile);
  useEffect(() => {
    if (!pastedFile || pastedFile === handledPasteRef.current) return;
    handledPasteRef.current = pastedFile;
    void handleFile(pastedFile);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pastedFile]);

  const addButton = compact ? (
    <Tooltip title={he.addQuestionImage}>
      <span>
        <IconButton
          size="small"
          color="primary"
          onClick={pickFile}
          disabled={disabled || uploading}
          aria-label={he.addQuestionImage}
        >
          {uploading ? <Spinner size={16} /> : <ImageIcon fontSize="small" />}
        </IconButton>
      </span>
    </Tooltip>
  ) : (
    <Button
      size="small"
      variant="outlined"
      startIcon={uploading ? <Spinner size={16} /> : <ImageIcon />}
      onClick={pickFile}
      disabled={disabled || uploading}
    >
      {he.addQuestionImage}
    </Button>
  );

  return (
    <Box sx={{ mb: compact ? 0 : 1.5 }}>
      {label && !compact && (
        <Typography variant="caption" color="text.secondary" display="block" gutterBottom>
          {label}
        </Typography>
      )}
      {value && (
        <QuestionImageDisplay
          url={value}
          maxHeight={compact ? 96 : 220}
          sx={compact ? { mt: 0.5, mb: 0.5 } : undefined}
        />
      )}
      <Box display="flex" alignItems="center" gap={0.5} flexWrap="wrap">
        <input
          ref={inputRef}
          type="file"
          accept={ACCEPT}
          hidden
          onChange={(e) => void handleFile(e.target.files?.[0])}
        />
        {addButton}
        {value && (
          <Tooltip title={he.removeQuestionImage}>
            <IconButton
              size="small"
              color="error"
              onClick={() => onChange(null)}
              disabled={disabled || uploading}
              aria-label={he.removeQuestionImage}
            >
              <DeleteOutlineIcon fontSize="small" />
            </IconButton>
          </Tooltip>
        )}
      </Box>
      {uploading && pastedFile && (
        <Typography variant="caption" color="text.secondary" display="block" sx={{ mt: 0.5 }}>
          {he.pasteImageUploading}
        </Typography>
      )}
      {error && (
        <Typography variant="caption" color="error" display="block" sx={{ mt: 0.5 }}>
          {error}
        </Typography>
      )}
    </Box>
  );
}
