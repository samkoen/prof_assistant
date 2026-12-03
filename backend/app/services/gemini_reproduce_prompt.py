"""Prompt « reproduire l'examen du fichier tel quel » (transcription, pas création)."""

from app.services.gemini_question_prompt import GENERATION_PROMPT_MARKER, SOLUTION_RULE
from app.services.gemini_text_cleanup import clean_gemini_user_text

_FORMULA_RULE = r"""- Formulas: LaTeX. Inside a line: $a_{n-1}$, $x^{2}$, $\frac{a}{b}$. A formula on its own line (or a piecewise definition) goes between two $$ lines, e.g.
$$
a_n = \begin{cases} a_{n-1} + 2a_{n-2} & \text{אם } n \text{ זוגי} \\ a_{n-1} + a_{n-2} & \text{אחרת} \end{cases}
$$
  Use \cdot for multiplication inside formulas, never *. The source text may show formulas as a_(n-1), x^2, (a)/(b): rewrite them in LaTeX."""

_RULES = f"""Transcription rules:
- Output every question of the source exam, in the source order, with the source wording, in the source language. Do not add, drop, merge, split, reorder, translate or rephrase anything.
- A question with sub-parts (סעיף א', סעיף ב', (a), (b)…) is ONE question: keep all its sub-parts inside the question text.
- Text that introduces a question (a program, a table, a definition) belongs to that question's text.
- Code: copy it exactly (including intentional bugs) inside a ``` block. Tables: write data tables as markdown tables (| a | b | then a |---|---| line under the header); when a table holds code or labelled alternatives (e.g. אפשרות א' / אפשרות ב'), write each label followed by its content.
{_FORMULA_RULE}
- Leave out what only makes sense on paper: cover-page fields to fill in (student number, campus, lecturer names), blank answer lines (____), "answer to question N" headings (תשובה לשאלה…), page numbers and tool markers such as [Info], [q2], [a].
- Never write an answer, a solution or sample code of your own inside a question text: an open question contains the source text of the question only.
- Points: write each question's points from the source in its header, e.g. (7 pt). If the source gives no points, use (1 pt).
- Type: a question with answer choices is [single] ([multiple] only when the source says several answers may be correct); a question answered in writing is [open].
- Options: copy every option of the source, in the source order, as A) B) C) D) E)… (convert א) ב) or 1) 2) labels to letters).
- The source usually does not show the right answer: solve each choice question yourself before marking it.

Exam structure — write these blocks so the exam keeps its instructions, its parts and their rules:
1) First block, exactly once:
EXAM
Duration: <minutes — omit the line when the source gives none>
ScoreCap: <maximum final grade when the source caps it (e.g. "the final grade will not exceed 100") — otherwise omit the line>
Instructions:
<the instructions of the source copied as written, from the exam date / duration lines to the end of the notes to the student (allowed material, description of the parts, rules). Not the exam title, not the fields the student fills in.>
2) Right before the first question of each part of the exam (חלק א', Part B…):
SECTION <part title as in the source>
Answer: <all | N>
Instructions:
<the instructions of this part, copied from the source>
"Answer: N" means the student must answer only N of the questions of this part (e.g. "answer 6 of the 7 questions" → Answer: 6); otherwise "Answer: all".
If the exam has no parts, write no SECTION block.

Required format:
- Separate all blocks (EXAM, SECTION, each question) with a --- line only
- Question header on its own line: Q<num> [single|multiple|open] (<points> pt) — one running number for the whole exam, starting at Q1
- Question text on the next line (not on the Q line). Never put a --- line between the header and the question text
- {SOLUTION_RULE}
- Options: A) B) C) D) E)… — only for single/multiple
- For open questions: question text only, no A) B) and no correct-answer mark
- Correct mark (required): * at the end of the correct option line, or a line with only * right after A) for a multi-line option
- Single choice: exactly one option with * (without it the system rejects the question)
- No * inside option text (only as the correct mark); markdown allowed: ``` for code, **bold**, `code`, lists with -, tables, LaTeX formulas in $...$ / $$...$$"""


def build_reproduce_prompt(
    exam_title: str | None,
    sources_block: str,
    retry_hint: str | None = None,
) -> str:
    title = clean_gemini_user_text(exam_title) if exam_title else ""
    title_line = f"Exam: {title}\n" if title else ""
    retry = f"\n{retry_hint.strip()}\n" if retry_hint else ""
    return f"""{GENERATION_PROMPT_MARKER}
Task: reproduce the source exam below exactly as it is. This is a transcription, not a creation.
{title_line}
{sources_block}

{_RULES}
{retry}
Start immediately with --- then EXAM — no preamble."""


REPRODUCE_REFINE_NOTE = (
    "Keep the EXAM block and every SECTION block in your answer, in the same format, each SECTION right "
    "before the first question of its part, so that every question stays in its part after renumbering."
)
