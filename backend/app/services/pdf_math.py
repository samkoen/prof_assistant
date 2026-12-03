"""Formules LaTeX du PDF : rendu vectoriel (SVG) par ziamath, inséré tel quel par fpdf2.

Le texte hébreu d'un `\\text{…}` n'existe pas dans la police mathématique (STIX) :
il est pris dans la police du PDF et posé dans l'ordre visuel, comme à l'écran (KaTeX).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import ziafont
import ziamath as zm
from fpdf.bidi import BidiParagraph
from fpdf.enums import TextDirection
from ziafont.fonttypes import BBox
from ziamath.drawable import Glyph
from ziamath.mathfont import MathFont
from ziamath.nodes.mnumber import Mtext
from ziamath.nodes.nodetools import subglyph

PT_TO_MM = 25.4 / 72
MATH_FONT = Path(zm.__file__).parent / "fonts" / "STIXTwoMath-Regular.ttf"
_FALLBACK_PATH: dict[str, Path] = {}
_FALLBACK: dict[str, ziafont.Font] = {}
_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Formula:
    svg: bytes
    width: float  # mm
    ascent: float  # mm au-dessus de la ligne de base
    descent: float  # mm sous la ligne de base

    @property
    def height(self) -> float:
        return self.ascent + self.descent


def configure(text_font: Path) -> None:
    """À appeler avant le premier rendu : police de repli pour les lettres absentes de STIX.

    Chargée seulement au premier glyphe manquant (lecture de la police : ~2 s).
    """
    _FALLBACK_PATH.setdefault("font", text_font)


def _fallback_font() -> ziafont.Font | None:
    if "font" not in _FALLBACK and "font" in _FALLBACK_PATH:
        _FALLBACK["font"] = ziafont.Font(str(_FALLBACK_PATH["font"]))
    return _FALLBACK.get("font")


def _hex(color: tuple[int, int, int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*color)


@lru_cache(maxsize=512)
def render(tex: str, size_pt: float, display: bool, color: tuple[int, int, int]) -> Formula | None:
    """SVG de la formule ; None si ziamath ne sait pas la lire (le texte brut est alors imprimé)."""
    try:
        math = zm.Latex(_visual_text(tex), size=size_pt, inline=not display, color=_hex(color), margin=0)
        width, height = math.getsize()
        descent = -math.getyofst()
        svg = math.svg().encode("utf-8")
    except Exception:  # noqa: BLE001 — formule invalide : on retombe sur le texte
        _log.info("formule non rendue: %r", tex, exc_info=True)
        return None
    return Formula(
        svg=svg,
        width=width * PT_TO_MM,
        ascent=(height - descent) * PT_TO_MM,
        descent=descent * PT_TO_MM,
    )


def _visual_text(tex: str) -> str:
    """Met le contenu des `\\text{…}` contenant de l'hébreu dans l'ordre visuel (ziamath dessine de gauche à droite)."""
    out: list[str] = []
    i = 0
    while True:
        start = tex.find("\\text{", i)
        if start < 0:
            out.append(tex[i:])
            return "".join(out)
        body_start = start + len("\\text{")
        end = _closing_brace(tex, body_start)
        if end < 0:
            out.append(tex[i:])
            return "".join(out)
        out.append(tex[i:body_start])
        out.append(_visual_order(tex[body_start:end]))
        out.append("}")
        i = end + 1


def _closing_brace(tex: str, start: int) -> int:
    depth = 1
    for pos in range(start, len(tex)):
        if tex[pos] == "{" and (pos == 0 or tex[pos - 1] != "\\"):
            depth += 1
        elif tex[pos] == "}" and tex[pos - 1] != "\\":
            depth -= 1
            if depth == 0:
                return pos
    return -1


def _visual_order(text: str) -> str:
    if not any("\u0590" <= ch <= "\u05ff" for ch in text):
        return text
    return BidiParagraph(text=text, base_direction=TextDirection.LTR).get_reordered_string()


# --- Repli de police pour \text{…} --------------------------------------------------------
# ziamath 0.13 dessine \text avec la seule police mathématique et convertit les avances avec
# l'échelle de cette police. On prend les glyphes absents dans la police du PDF, avec leur
# propre échelle. Version de ziamath figée dans requirements.txt.

_original_findglyph = MathFont.findglyph


def _findglyph(self: MathFont, char: str, variant):
    glyph = _original_findglyph(self, char, variant)
    if glyph.index != 0 or not char.strip():
        return glyph
    fallback = _fallback_font()
    if fallback is not None:
        candidate = fallback.glyph(char)
        if candidate.index != 0:
            return candidate
    return glyph


def _glyph_units_to_points(node: Mtext, glyph, value: float) -> float:
    own = glyph.font.info.layout.unitsperem
    base = node.font.info.layout.unitsperem
    return node.units_to_points(value) * base / own


def _mtext_setup(self: Mtext, **kwargs) -> None:
    """Copie de Mtext._setup (ziamath 0.13) sans le trait « --- », avec l'échelle propre à chaque glyphe."""
    self.font.language("DFLT", "")
    ymin, ymax, x = 9999.0, -9999.0, 0.0
    for char in self.string:
        glyph = self.font.findglyph(char, self.style.mathvariant)
        if (kwargs.get("sup") or kwargs.get("sub")) and glyph.font is self.font:
            glyph = subglyph(glyph, self.font)
        self.nodes.append(Glyph(glyph, char, self.glyphsize, self.style, **kwargs))
        self.nodexy.append((x, 0))
        x += _glyph_units_to_points(self, glyph, glyph.advance())
        ymin = min(ymin, _glyph_units_to_points(self, glyph, glyph.path.bbox.ymin))
        ymax = max(ymax, _glyph_units_to_points(self, glyph, glyph.path.bbox.ymax))
    xmin = self.nodes[0].bbox.xmin if self.nodes else 0.0
    if not self.nodes:
        ymin = ymax = 0.0
    self.bbox = BBox(xmin, x, ymin, ymax)
    self.font.language("math", "")


MathFont.findglyph = _findglyph
Mtext._setup = _mtext_setup
ziafont.config.svg2 = False  # fpdf2 ne lit pas <symbol>/<use>
