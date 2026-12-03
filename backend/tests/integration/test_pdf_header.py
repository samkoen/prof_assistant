"""Entête PDF : modèle de l'enseignant repris d'un examen à l'autre, champs propres à un examen, export."""

from io import BytesIO

import pytest
from PIL import Image
from pypdf import PdfReader

from app.config import settings
from tests.integration.conftest import ItEnv
from tests.integration.exam_flow import add_single_question, create_draft_exam, teacher_catalog_and_offering
from tests.integration.http_helpers import json_ok, login
from tests.integration.seed import TEACHER_EMAIL

TEMPLATE = {
    "institution_name": "תיכון הדוגמה",
    "teacher_name": "ישראל ישראלי",
    "instructions": "אין להשתמש במחשבון.",
    "allowed_material": "דף נוסחאות",
    "student_fields": {"name": True, "id_number": True, "class_name": True},
}


def _words(pdf: bytes) -> str:
    return (PdfReader(BytesIO(pdf)).pages[0].extract_text() or "")


def _has(text: str, word: str) -> bool:
    return word in text or word[::-1] in text


async def _two_exams(client) -> tuple[int, int]:
    catalog_id, offering_id = await teacher_catalog_and_offering(client)
    first = await create_draft_exam(client, catalog_id, offering_id, title="מבחן ראשון")
    second = await create_draft_exam(client, catalog_id, offering_id, title="מבחן שני")
    for exam in (first, second):
        await add_single_question(client, exam["id"])
    return first["id"], second["id"]


@pytest.mark.asyncio
async def test_template_is_kept_and_exam_overrides_stay_on_their_exam(it_env: ItEnv):
    client = it_env.client
    await login(client, TEACHER_EMAIL)
    first, second = await _two_exams(client)

    fresh = await json_ok(await client.get(f"/api/exams/{first}/pdf-header"))
    assert fresh["defaults"]["title"] == "מבחן ראשון"
    assert fresh["defaults"]["teacher_name"]  # nom du compte tant qu'aucun modèle n'existe
    assert fresh["overrides"] == {k: None for k in fresh["overrides"]}

    await json_ok(await client.put("/api/teachers/me/pdf-header", json=TEMPLATE))
    await json_ok(
        await client.put(f"/api/exams/{first}/pdf-header", json={"exam_date": "2026-12-15", "class_name": "י'2"})
    )

    first_header = await json_ok(await client.get(f"/api/exams/{first}/pdf-header"))
    assert first_header["defaults"]["institution_name"] == "תיכון הדוגמה"
    assert first_header["overrides"]["exam_date"] == "2026-12-15"

    second_header = await json_ok(await client.get(f"/api/exams/{second}/pdf-header"))
    assert second_header["defaults"]["institution_name"] == "תיכון הדוגמה"
    assert second_header["overrides"]["exam_date"] is None
    template = await json_ok(await client.get("/api/teachers/me/pdf-header"))
    assert template["instructions"] == "אין להשתמש במחשבון."

    stored = await client.post(f"/api/exams/{first}/pdf", json={"color": False})
    assert stored.status_code == 200 and stored.headers["content-type"] == "application/pdf"
    text = _words(stored.content)
    assert _has(text, "הדוגמה") and "15.12.2026" in text

    other = _words((await client.post(f"/api/exams/{second}/pdf", json={})).content)
    assert _has(other, "הדוגמה") and "15.12.2026" not in other


@pytest.mark.asyncio
async def test_export_with_header_from_the_dialog(it_env: ItEnv):
    client = it_env.client
    await login(client, TEACHER_EMAIL)
    first, _ = await _two_exams(client)
    header = {**TEMPLATE, "title": "בוחן פתע", "exam_date": "2027-01-03", "duration_minutes": 0}
    response = await client.post(f"/api/exams/{first}/pdf", json={"header": header, "include_answers": True})
    assert response.status_code == 200
    text = _words(response.content)
    assert _has(text, "פתע") and "03.01.2027" in text

    legacy = await client.get(f"/api/exams/{first}/pdf")
    assert legacy.status_code == 200

    empty_title = await client.post(f"/api/exams/{first}/pdf", json={"header": {**header, "title": ""}})
    assert empty_title.status_code == 422


@pytest.mark.asyncio
async def test_logo_upload_appears_in_pdf_and_can_be_removed(it_env: ItEnv, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "question_images_dir", str(tmp_path))
    client = it_env.client
    await login(client, TEACHER_EMAIL)
    first, _ = await _two_exams(client)
    image = BytesIO()
    Image.new("RGB", (200, 80), (10, 10, 10)).save(image, format="PNG")
    uploaded = await json_ok(
        await client.post(
            "/api/teachers/me/pdf-header/logo", files={"file": ("logo.png", image.getvalue(), "image/png")}
        )
    )
    assert uploaded["logo_url"].startswith("/api/teachers/me/pdf-header/logo/")
    fetched = await client.get(uploaded["logo_url"])
    assert fetched.status_code == 200 and fetched.content == image.getvalue()

    pdf = (await client.post(f"/api/exams/{first}/pdf", json={})).content
    assert len(PdfReader(BytesIO(pdf)).pages[0].images) == 1
    hidden = await client.put(f"/api/exams/{first}/pdf-header", json={"show_logo": False})
    assert hidden.status_code == 200
    pdf = (await client.post(f"/api/exams/{first}/pdf", json={})).content
    assert not PdfReader(BytesIO(pdf)).pages[0].images

    removed = await json_ok(await client.delete("/api/teachers/me/pdf-header/logo"))
    assert removed["logo_url"] is None
    assert (await client.get(uploaded["logo_url"])).status_code == 404

    bad = await client.post(
        "/api/teachers/me/pdf-header/logo", files={"file": ("logo.txt", b"hello", "text/plain")}
    )
    assert bad.status_code == 400


@pytest.mark.asyncio
async def test_failed_commit_keeps_the_previous_logo(it_env: ItEnv, tmp_path, monkeypatch):
    """L'ancien fichier n'est effacé qu'après le commit : un échec en base ne casse pas l'entête."""
    from sqlalchemy.ext.asyncio import AsyncSession

    monkeypatch.setattr(settings, "question_images_dir", str(tmp_path))
    client = it_env.client
    await login(client, TEACHER_EMAIL)
    image = BytesIO()
    Image.new("RGB", (200, 80), (10, 10, 10)).save(image, format="PNG")
    png = image.getvalue()
    first = await json_ok(
        await client.post("/api/teachers/me/pdf-header/logo", files={"file": ("a.png", png, "image/png")})
    )

    async def failing_commit(self):
        raise RuntimeError("base indisponible")

    monkeypatch.setattr(AsyncSession, "commit", failing_commit)
    for attempt in (
        lambda: client.post("/api/teachers/me/pdf-header/logo", files={"file": ("b.png", png, "image/png")}),
        lambda: client.delete("/api/teachers/me/pdf-header/logo"),
    ):
        try:
            response = await attempt()
            assert response.status_code == 500
        except RuntimeError:  # le transport de test relance l'erreur de l'application
            pass
    monkeypatch.undo()
    monkeypatch.setattr(settings, "question_images_dir", str(tmp_path))

    template = await json_ok(await client.get("/api/teachers/me/pdf-header"))
    assert template["logo_url"] == first["logo_url"]
    assert (await client.get(first["logo_url"])).status_code == 200
    logos = list((tmp_path / "pdf_logos").rglob("*.png"))
    assert len(logos) == 1, "le fichier du logo refusé est retiré"
