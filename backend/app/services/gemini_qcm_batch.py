import re
from dataclasses import dataclass

from fastapi import HTTPException

from app.services.gemini_batch_plan import GeminiBatchSlice
from app.services.gemini_question_dedup import find_duplicate_against

_HEADER_RE = re.compile(
    r"^Q(\d+)\b",
    re.IGNORECASE | re.MULTILINE,
)
_HEADER_TAIL_RE = re.compile(
    r"^Q\d+\b\s*(?:\[[^\]]*\])?\s*(?:\([^)]*\))?\s*[:\-–.]?\s*",
    re.IGNORECASE,
)
_DIRECTIVE_RE = re.compile(r"^(?:EXAM|SECTION)\b", re.IGNORECASE)
_OPTION_START_RE = re.compile(r"^[A-D]\)\s*", re.IGNORECASE | re.MULTILINE)


@dataclass(frozen=True)
class BatchValidationResult:
    normalized_raw: str
    stems: list[str]
    accepted_count: int
    warnings: list[str]


def header_remainder(line: str) -> str | None:
    """Texte de la question écrit sur la ligne Q. None si la ligne n'est pas un en-tête."""
    stripped = line.strip()
    if not _HEADER_RE.match(stripped):
        return None
    return _HEADER_TAIL_RE.sub("", stripped, count=1).strip()


def _first_content_line(block: str) -> str:
    return next((line.strip() for line in block.splitlines() if line.strip()), "")


def _is_lone_header(block: str) -> bool:
    lines = [line.strip() for line in block.splitlines() if line.strip()]
    return len(lines) == 1 and header_remainder(lines[0]) == ""


def _can_attach_to_header(block: str) -> bool:
    first = _first_content_line(block)
    if not first or _DIRECTIVE_RE.match(first):
        return False
    return header_remainder(first) is None


def _merge_header_splits(parts: list[str]) -> list[str]:
    """Un « --- » juste sous Qn sépare le titre du texte : on recolle."""
    merged: list[str] = []
    for part in parts:
        if merged and _is_lone_header(merged[-1]) and _can_attach_to_header(part):
            merged[-1] = f"{merged[-1]}\n{part}"
            continue
        merged.append(part)
    return merged


def split_qcm_blocks(raw: str) -> list[str]:
    parts = re.split(r"^\s*---\s*$", raw.strip(), flags=re.MULTILINE)
    return _merge_header_splits([p.strip() for p in parts if p.strip()])


def _stem_from_body(lines: list[str]) -> list[str]:
    stem_lines: list[str] = []
    for stripped in lines:
        if _OPTION_START_RE.match(stripped):
            break
        if stripped.upper().startswith("ANSWER:") or stripped.startswith("תשובה:"):
            break
        stem_lines.append(stripped)
    return stem_lines


def extract_block_stem(block: str) -> str:
    lines = [line.strip() for line in block.splitlines() if line.strip()]
    if not lines:
        return ""
    remainder = header_remainder(lines[0])
    body = lines[1:] if remainder is not None else lines
    stem_lines = [remainder] if remainder else []
    stem_lines.extend(_stem_from_body(body))
    return "\n".join(stem_lines).strip()


def extract_batch_stems(raw: str) -> list[str]:
    return [extract_block_stem(block) for block in split_qcm_blocks(raw)]


def _join_blocks(blocks: list[str]) -> str:
    return "\n---\n".join(blocks)


def _validate_block_header(block: str, expected_q: int, block_index: int) -> None:
    header_line = next((line.strip() for line in block.splitlines() if line.strip()), "")
    match = _HEADER_RE.search(header_line)
    if not match or int(match.group(1)) != expected_q:
        raise HTTPException(
            status_code=502,
            detail=f"מספור שגוי: צפוי Q{expected_q}, התקבל בלוק {block_index + 1}",
        )


def _duplicate_warning(expected_q: int) -> str:
    return f"שאלה Q{expected_q} דומה מדי לשאלה קודמת"


def batch_retry_hint(attempt: int, detail: object, *, attempts: int, follow: str) -> str:
    extra = ""
    if "ללא טקסט" in str(detail):
        extra = (
            " Put the question text on the line right after the Q header, before Solution:."
            " Do not insert a --- line between the header and the question."
        )
    return f"Retry ({attempt + 2}/{attempts}): {detail}. {follow}{extra}"


def _validate_block_stem(
    block: str,
    expected_q: int,
    prior_stems: list[str],
    stems: list[str],
    warnings: list[str],
) -> str:
    stem = extract_block_stem(block)
    if not stem:
        raise HTTPException(status_code=502, detail=f"שאלה Q{expected_q} ללא טקסט")
    dup_idx = find_duplicate_against(stem, prior_stems + stems)
    if dup_idx is not None:
        warnings.append(_duplicate_warning(expected_q))
    return stem


def _validate_blocks(
    blocks: list[str],
    *,
    from_q: int,
    prior_stems: list[str],
) -> tuple[list[str], list[str]]:
    stems: list[str] = []
    warnings: list[str] = []
    for idx, block in enumerate(blocks):
        expected_q = from_q + idx
        _validate_block_header(block, expected_q, idx)
        stems.append(_validate_block_stem(block, expected_q, prior_stems, stems, warnings))
    return stems, warnings


def _choose_accept_count(
    block_count: int,
    batch: GeminiBatchSlice,
    *,
    plan_total: int,
) -> int:
    max_accept = plan_total - batch.from_q + 1
    if block_count > max_accept:
        raise HTTPException(
            status_code=502,
            detail=f"המודל החזיר {block_count} שאלות — מקסימום {plan_total} נדרשו",
        )
    if block_count < batch.count:
        raise HTTPException(
            status_code=502,
            detail=f"המודל החזיר {block_count} שאלות — נדרשות לפחות {batch.count} בקבוצה זו",
        )
    if block_count == batch.count:
        return batch.count
    if block_count >= max_accept:
        return max_accept
    return batch.count


def validate_batch_raw(
    raw: str,
    batch: GeminiBatchSlice,
    *,
    prior_stems: list[str],
    plan_total: int,
) -> BatchValidationResult:
    blocks = split_qcm_blocks(raw)
    accept_count = _choose_accept_count(len(blocks), batch, plan_total=plan_total)
    accepted = blocks[:accept_count]
    stems, warnings = _validate_blocks(accepted, from_q=batch.from_q, prior_stems=prior_stems)
    return BatchValidationResult(
        normalized_raw=_join_blocks(accepted),
        stems=stems,
        accepted_count=accept_count,
        warnings=warnings,
    )


def validate_reproduced_raw(raw: str) -> BatchValidationResult:
    """Examen reproduit depuis un fichier : nombre de questions libre, numérotation Q1…Qn exigée."""
    blocks = split_qcm_blocks(raw)
    if not blocks:
        raise HTTPException(status_code=502, detail="המודל לא החזיר שאלות")
    stems: list[str] = []
    for idx, block in enumerate(blocks):
        _validate_block_header(block, idx + 1, idx)
        stems.append(_validate_block_stem(block, idx + 1, [], [], []))
    return BatchValidationResult(
        normalized_raw=_join_blocks(blocks),
        stems=stems,
        accepted_count=len(blocks),
        warnings=[],
    )


def merge_accumulated_raw(accumulated: str, batch_raw: str) -> str:
    blocks = split_qcm_blocks(batch_raw)
    if not blocks:
        raise HTTPException(status_code=502, detail="תשובה ריקה מהמודל")
    chunk = _join_blocks(blocks)
    acc = accumulated.strip()
    if not acc:
        return f"---\n{chunk}"
    return f"{acc}\n---\n{chunk}"


def stems_from_accumulated(accumulated: str) -> list[str]:
    if not accumulated.strip():
        return []
    return [s for s in extract_batch_stems(accumulated) if s]
