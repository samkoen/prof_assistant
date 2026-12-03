"""Phase 3 : feuilles de réponses scannées, revue, validation en copie de l'élève, points des questions ouvertes."""

import json

import pytest
from sqlalchemy import func, select, text

import app.database as database
from app.models.scan_sheet import ExamScanImage, ExamScanSheet

from tests.integration.conftest import ItEnv
from tests.integration.exam_flow import (
    activate_exam,
    create_draft_exam,
    enroll_student,
    student_start_exam,
    student_submit_qcm,
    teacher_catalog_and_offering,
)
from tests.integration.http_helpers import json_ok, login, logout
from tests.integration.seed import STUDENT_EMAIL, TEACHER_EMAIL

JPEG = b"\xff\xd8\xff\xe0fake-jpeg\xff\xd9"


async def _questions(client, exam_id: int) -> tuple[list[dict], int]:
    qcm = []
    for k in range(3):
        qcm.append(
            await json_ok(
                await client.post(
                    f"/api/exams/{exam_id}/questions",
                    json={
                        "text": f"שאלה {k}",
                        "question_type": "single",
                        "points": 2,
                        "options": [{"text": f"{k}-{j}", "is_correct": j == 1, "order_index": j} for j in range(4)],
                    },
                )
            )
        )
    open_q = await json_ok(
        await client.post(
            f"/api/exams/{exam_id}/questions",
            json={"text": "הסבירו.", "question_type": "open", "points": 8, "options": []},
        )
    )
    return qcm, open_q["id"]


def _correct(question: dict) -> int:
    return next(o["id"] for o in question["options"] if o["is_correct"])


def _marks(sheet: dict, chosen: dict[int, list[int]], doubtful: dict[int, int] | None = None) -> dict:
    """Taux de remplissage comme les enverrait le lecteur : 0.9 pour une case cochée."""
    marks = {}
    for q in sheet["questions"]:
        fill = [0.9 if o in chosen.get(q["question_id"], []) else 0.02 for o in q["option_ids"]]
        if doubtful and q["question_id"] in doubtful:
            fill[q["option_ids"].index(doubtful[q["question_id"]])] = 0.3
        marks[str(q["question_id"])] = {"fill": fill, "ring": [0.0] * len(fill)}
    return marks


async def _upload(client, exam_id: int, code: str, marks: dict, sheet_no: int = 1):
    return await client.post(
        f"/api/exams/{exam_id}/scan-sheets",
        files={"image": ("sheet.jpg", JPEG, "image/jpeg")},
        data={"data": json.dumps({"public_code": code, "sheet_no": sheet_no, "marks": marks})},
    )


@pytest.mark.asyncio
async def test_scanned_sheet_replaces_online_copy_and_takes_open_points(it_env: ItEnv):
    client = it_env.client
    users = it_env.users
    await login(client, TEACHER_EMAIL)
    catalog_id, offering_id = await teacher_catalog_and_offering(client)
    exam = await create_draft_exam(client, catalog_id, offering_id, title="מבחן סריקה")
    qcm, open_id = await _questions(client, exam["id"])
    await enroll_student(client, offering_id, users.student_id)
    await enroll_student(client, offering_id, users.classmate_id)
    session = await activate_exam(client, exam["id"], offering_id)
    await logout(client)

    # Copie en ligne (fausse) : la copie papier la remplacera.
    await login(client, STUDENT_EMAIL)
    await student_start_exam(client, session["id"])
    wrong = next(o["id"] for o in qcm[0]["options"] if not o["is_correct"])
    await student_submit_qcm(client, session["id"], qcm[0]["id"], wrong)
    await logout(client)

    await login(client, TEACHER_EMAIL)
    paper = await json_ok(await client.post(f"/api/exams/{exam['id']}/paper-sets", json={"version_count": 2}))
    layout = await json_ok(await client.get(f"/api/exams/{exam['id']}/scan-layout"))
    assert len(layout["markers"]) == 4 and layout["page"] == [210.0, 297.0]
    version = next(v for v in layout["versions"] if v["public_code"] == paper["versions"][0]["public_code"])
    sheet = version["sheets"][0]
    assert [q["question_id"] for q in sheet["questions"]] != [] and len(sheet["questions"]) == 3
    assert all(len(q["boxes"]) == 4 for q in sheet["questions"])

    q0, q1, q2 = (q["id"] for q in qcm)
    chosen = {q0: [_correct(qcm[0])], q1: [_correct(qcm[1])]}
    uploaded = await json_ok(
        await _upload(client, exam["id"], version["public_code"], _marks(sheet, chosen, {q2: _correct(qcm[2])}))
    )
    assert uploaded["status"] == "review"
    assert uploaded["flags"] == {str(q2): "doubtful"}
    assert uploaded["detected"][str(q0)] == [_correct(qcm[0])] and uploaded["detected"][str(q2)] == []

    assert (await client.post(f"/api/scan-sheets/{uploaded['id']}/validate")).status_code == 409
    image = await client.get(uploaded["image_url"])
    assert image.status_code == 200 and image.content == JPEG

    fixed = await json_ok(
        await client.patch(f"/api/scan-sheets/{uploaded['id']}", json={"answers": {str(q2): [_correct(qcm[2])]}})
    )
    assert fixed["flags"] == {} and fixed["status"] == "student"

    students = await json_ok(await client.get(f"/api/exams/{exam['id']}/scan-students"))
    assert students[0]["session_id"] == session["id"]
    assert users.student_id in {s["id"] for s in students[0]["students"]}
    ready = await json_ok(
        await client.patch(
            f"/api/scan-sheets/{uploaded['id']}",
            json={"student_id": users.student_id, "exam_session_id": session["id"]},
        )
    )
    assert ready["status"] == "ready"
    validated = await json_ok(await client.post(f"/api/scan-sheets/{uploaded['id']}/validate"))
    assert validated["status"] == "validated" and validated["attempt_id"]

    results = await json_ok(await client.get(f"/api/exams/sessions/{session['id']}/results"))
    row = next(r for r in results["results"] if r["student_id"] == users.student_id)
    assert row["status"] == "submitted"
    assert (row["score"], row["max_score"]) == (6.0, 14.0)

    grades = await json_ok(await client.get(f"/api/exams/{exam['id']}/paper-grades"))
    assert [q["id"] for q in grades["open_questions"]] == [open_id]
    assert grades["rows"][0]["attempt_id"] == validated["attempt_id"]
    graded = await json_ok(
        await client.put(
            f"/api/attempts/{validated['attempt_id']}/paper-open-scores", json={"scores": {str(open_id): 5.5}}
        )
    )
    assert graded["score"] == 11.5 and graded["open_scores"] == {str(open_id): 5.5}
    capped = await json_ok(
        await client.put(
            f"/api/attempts/{validated['attempt_id']}/paper-open-scores", json={"scores": {str(open_id): 50}}
        )
    )
    assert capped["score"] == 14.0

    # Correction après validation : la note suit.
    wrong1 = next(o["id"] for o in qcm[1]["options"] if not o["is_correct"])
    await json_ok(await client.patch(f"/api/scan-sheets/{uploaded['id']}", json={"answers": {str(q1): [wrong1]}}))
    grades = await json_ok(await client.get(f"/api/exams/{exam['id']}/paper-grades"))
    assert grades["rows"][0]["score"] == 12.0

    # Même feuille scannée une seconde fois pour le même élève : elle remplace la première.
    again = await json_ok(await _upload(client, exam["id"], version["public_code"], _marks(sheet, chosen)))
    assert again["flags"] == {}
    await json_ok(
        await client.patch(
            f"/api/scan-sheets/{again['id']}",
            json={"student_id": users.student_id, "exam_session_id": session["id"]},
        )
    )
    await json_ok(await client.post(f"/api/scan-sheets/{again['id']}/validate"))
    listed = await json_ok(await client.get(f"/api/exams/{exam['id']}/scan-sheets"))
    assert [s["id"] for s in listed] == [again["id"]]


@pytest.mark.asyncio
async def test_scan_checks_code_student_and_access(it_env: ItEnv):
    client = it_env.client
    await login(client, TEACHER_EMAIL)
    catalog_id, offering_id = await teacher_catalog_and_offering(client)
    exam = await create_draft_exam(client, catalog_id, offering_id, title="א")
    other = await create_draft_exam(client, catalog_id, offering_id, title="ב")
    qcm, _ = await _questions(client, exam["id"])
    await _questions(client, other["id"])
    session = await activate_exam(client, exam["id"], offering_id)
    paper = await json_ok(await client.post(f"/api/exams/{exam['id']}/paper-sets", json={"version_count": 1}))
    other_paper = await json_ok(await client.post(f"/api/exams/{other['id']}/paper-sets", json={"version_count": 1}))
    code = paper["versions"][0]["public_code"]

    assert (await _upload(client, exam["id"], other_paper["versions"][0]["public_code"], {})).status_code == 400
    assert (await _upload(client, exam["id"], "ZZZZZZZZ", {})).status_code == 404
    assert (await _upload(client, exam["id"], code, {}, sheet_no=2)).status_code == 400

    unread = await json_ok(await _upload(client, exam["id"], code, {}))
    assert set(unread["flags"].values()) == {"unread"} and len(unread["flags"]) == 3

    not_enrolled = await client.patch(
        f"/api/scan-sheets/{unread['id']}",
        json={"student_id": it_env.users.classmate_id, "exam_session_id": session["id"]},
    )
    assert not_enrolled.status_code == 400
    several = await client.patch(
        f"/api/scan-sheets/{unread['id']}",
        json={"answers": {str(qcm[0]["id"]): [o["id"] for o in qcm[0]["options"][:2]]}},
    )
    assert several.status_code == 400

    await logout(client)
    await login(client, STUDENT_EMAIL)
    assert (await client.get(f"/api/scan-sheets/{unread['id']}/image")).status_code == 403
    assert (await client.get(f"/api/exams/{exam['id']}/scan-layout")).status_code == 403


@pytest.mark.asyncio
async def test_exam_with_scans_can_still_be_deleted(it_env: ItEnv):
    client = it_env.client
    await login(client, TEACHER_EMAIL)
    catalog_id, _ = await teacher_catalog_and_offering(client)
    exam = await create_draft_exam(client, catalog_id, title="טיוטה עם סריקה")
    await _questions(client, exam["id"])
    paper = await json_ok(await client.post(f"/api/exams/{exam['id']}/paper-sets", json={"version_count": 1}))
    await json_ok(await _upload(client, exam["id"], paper["versions"][0]["public_code"], {}))

    async with database.async_session_maker() as db:
        await db.execute(text("PRAGMA foreign_keys=ON"))
        await db.commit()
    try:
        deleted = await client.delete(f"/api/exams/{exam['id']}")
        assert deleted.status_code in (200, 204), deleted.text
    finally:
        async with database.async_session_maker() as db:
            await db.execute(text("PRAGMA foreign_keys=OFF"))
            await db.commit()
    async with database.async_session_maker() as db:
        assert (await db.scalar(select(func.count()).select_from(ExamScanSheet))) == 0
        assert (await db.scalar(select(func.count()).select_from(ExamScanImage))) == 0


async def _assigned(client, exam_id: int, code: str, sheet: dict, chosen: dict, student_id: int, session_id: int) -> dict:
    uploaded = await json_ok(await _upload(client, exam_id, code, _marks(sheet, chosen)))
    await json_ok(
        await client.patch(
            f"/api/scan-sheets/{uploaded['id']}", json={"student_id": student_id, "exam_session_id": session_id}
        )
    )
    return uploaded


@pytest.mark.asyncio
async def test_sheet_of_another_version_replaces_the_whole_copy(it_env: ItEnv):
    client = it_env.client
    users = it_env.users
    await login(client, TEACHER_EMAIL)
    catalog_id, offering_id = await teacher_catalog_and_offering(client)
    exam = await create_draft_exam(client, catalog_id, offering_id, title="שתי גרסאות")
    qcm, _ = await _questions(client, exam["id"])
    await enroll_student(client, offering_id, users.student_id)
    session = await activate_exam(client, exam["id"], offering_id)
    paper = await json_ok(await client.post(f"/api/exams/{exam['id']}/paper-sets", json={"version_count": 2}))
    layout = await json_ok(await client.get(f"/api/exams/{exam['id']}/scan-layout"))
    by_code = {v["public_code"]: v for v in layout["versions"]}
    code_a, code_b = (v["public_code"] for v in paper["versions"])

    all_right = {q["id"]: [_correct(q)] for q in qcm}
    first = await _assigned(client, exam["id"], code_a, by_code[code_a]["sheets"][0], all_right, users.student_id, session["id"])
    await json_ok(await client.post(f"/api/scan-sheets/{first['id']}/validate"))

    # La feuille B de l'élève (réponse vide à la première question) remplace la copie A en entier.
    only_two = {qid: ids for qid, ids in all_right.items() if qid != qcm[0]["id"]}
    second = await _assigned(client, exam["id"], code_b, by_code[code_b]["sheets"][0], only_two, users.student_id, session["id"])
    validated = await json_ok(await client.post(f"/api/scan-sheets/{second['id']}/validate"))
    assert validated["attempt_id"] == first["attempt_id"] or first["attempt_id"] is None

    listed = await json_ok(await client.get(f"/api/exams/{exam['id']}/scan-sheets"))
    assert [s["id"] for s in listed] == [second["id"]]
    grades = await json_ok(await client.get(f"/api/exams/{exam['id']}/paper-grades"))
    assert grades["rows"][0]["score"] == 4.0


@pytest.mark.asyncio
async def test_patch_with_only_one_identifier_is_refused(it_env: ItEnv):
    client = it_env.client
    users = it_env.users
    await login(client, TEACHER_EMAIL)
    catalog_id, offering_id = await teacher_catalog_and_offering(client)
    exam = await create_draft_exam(client, catalog_id, offering_id, title="מזהה אחד")
    await _questions(client, exam["id"])
    await enroll_student(client, offering_id, users.student_id)
    session = await activate_exam(client, exam["id"], offering_id)
    paper = await json_ok(await client.post(f"/api/exams/{exam['id']}/paper-sets", json={"version_count": 1}))
    layout = await json_ok(await client.get(f"/api/exams/{exam['id']}/scan-layout"))
    sheet = await _assigned(
        client, exam["id"], paper["versions"][0]["public_code"], layout["versions"][0]["sheets"][0], {},
        users.student_id, session["id"],
    )

    for body in ({"student_id": users.student_id}, {"exam_session_id": session["id"]}, {"student_id": None}):
        assert (await client.patch(f"/api/scan-sheets/{sheet['id']}", json=body)).status_code == 400
    kept = next(s for s in await json_ok(await client.get(f"/api/exams/{exam['id']}/scan-sheets")) if s["id"] == sheet["id"])
    assert (kept["student_id"], kept["exam_session_id"]) == (users.student_id, session["id"])

    cleared = await json_ok(
        await client.patch(f"/api/scan-sheets/{sheet['id']}", json={"student_id": None, "exam_session_id": None})
    )
    assert cleared["student_id"] is None and cleared["status"] == "student"
