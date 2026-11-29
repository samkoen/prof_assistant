"""Petit fichier .docx fabriqué en mémoire pour les tests (pas de dépendance à Word)."""

import zipfile
from io import BytesIO

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_M = "http://schemas.openxmlformats.org/officeDocument/2006/math"


def paragraph(text: str) -> str:
    return f'<w:p><w:r><w:t xml:space="preserve">{text}</w:t></w:r></w:p>'


def cell(*lines: str) -> str:
    return f"<w:tc>{''.join(paragraph(line) for line in lines)}</w:tc>"


def table(*rows: str) -> str:
    return f"<w:tbl>{''.join(f'<w:tr>{row}</w:tr>' for row in rows)}</w:tbl>"


def subscript(base: str, sub: str) -> str:
    return (
        f"<w:p><m:oMath><m:sSub><m:e><m:r><m:t>{base}</m:t></m:r></m:e>"
        f"<m:sub><m:r><m:t>{sub}</m:t></m:r></m:sub></m:sSub></m:oMath></w:p>"
    )


def make_docx(body: str) -> bytes:
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<w:document xmlns:w="{_W}" xmlns:m="{_M}"><w:body>{body}</w:body></w:document>'
    )
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", xml)
    return buffer.getvalue()
