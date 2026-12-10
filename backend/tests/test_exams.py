"""Phase 5: examinations, results, report cards, annual results."""
from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal

from app.services.exams import band_for, competition_rank
from tests.conftest import TODAY

API = "/api/v1"


def _subjects(client, admin, class_id: int, n: int = 3) -> list[int]:
    ids = []
    for i in range(n):
        code = f"S{uuid.uuid4().hex[:6]}"
        r = client.post(f"{API}/subjects", headers=admin, json={"name": f"Subject {code}", "code": code})
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])
    r = client.put(f"{API}/classes/{class_id}/subjects", headers=admin, json={"subject_ids": ids})
    assert r.status_code == 204, r.text
    return ids


def _exam(client, admin, class_id: int, name: str | None = None, **kw) -> dict:
    types = client.get(f"{API}/exams/types", headers=admin).json()
    assert {t["code"] for t in types} >= {"WEEKLY", "MONTHLY", "FIRST_TERM", "MIDTERM", "FINAL_TERM", "ANNUAL"}
    start = TODAY - timedelta(days=10)
    body = {"name": name or f"Exam {uuid.uuid4().hex[:6]}", "exam_type_id": types[2]["id"],
            "start_date": start.isoformat(), "end_date": (start + timedelta(days=5)).isoformat(),
            "class_ids": [class_id], "theory_max": 100, **kw}
    r = client.post(f"{API}/exams", headers=admin, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _marks(client, h, exam_id, section_id, subject_id, rows):
    return client.put(f"{API}/exams/{exam_id}/marks", headers=h,
                      json={"section_id": section_id, "subject_id": subject_id, "rows": rows})


def test_rank_and_bands_helpers():
    assert competition_rank([(1, Decimal(90)), (2, Decimal(80)), (3, Decimal(90)), (4, Decimal(70))]) == \
        {1: 1, 3: 1, 2: 3, 4: 4}

    class B:  # minimal grade band
        def __init__(self, m, g):
            self.min_percent, self.grade = Decimal(m), g
    bands = [B(0, "F"), B(33, "E"), B(80, "A1")]
    assert band_for(bands, Decimal("79.99")).grade == "E"
    assert band_for(bands, Decimal("80")).grade == "A1"
    assert band_for(bands, Decimal("12")).grade == "F"


def test_full_exam_workflow(client, admin, make):
    sec = make.section("Class 6")
    cls_id = sec["class_id"]
    s1, s2, s3 = _subjects(client, admin, cls_id)
    a, b, c = (make.student(sec["id"]) for _ in range(3))
    exam = _exam(client, admin, cls_id, max_grace_marks=5)
    eid = exam["id"]
    assert exam["papers"] == 3 and exam["status"] == "open"

    # date sheet: subject 2 gets 75 theory + 25 practical, pass 40; a paper date outside the exam is refused
    papers = [{"subject_id": s1, "theory_max": 100, "pass_marks": 33,
               "paper_date": exam["start_date"], "start_time": "09:00", "end_time": "12:00"},
              {"subject_id": s2, "theory_max": 75, "practical_max": 25, "pass_marks": 40},
              {"subject_id": s3, "theory_max": 50, "pass_marks": 17}]
    bad = [dict(papers[0], paper_date=(TODAY + timedelta(days=40)).isoformat())] + papers[1:]
    assert client.put(f"{API}/exams/{eid}/papers", headers=admin,
                      json={"class_id": cls_id, "papers": bad}).status_code == 422
    r = client.put(f"{API}/exams/{eid}/papers", headers=admin, json={"class_id": cls_id, "papers": papers})
    assert r.status_code == 200, r.text

    # marks above the maximum are refused; marks for a paper part that does not exist are refused
    assert _marks(client, admin, eid, sec["id"], s1, [{"student_id": a["id"], "theory": 101}]).status_code == 422
    assert _marks(client, admin, eid, sec["id"], s3, [{"student_id": a["id"], "theory": 10, "practical": 2}]).status_code == 422

    _marks(client, admin, eid, sec["id"], s1, [
        {"student_id": a["id"], "theory": 90}, {"student_id": b["id"], "theory": 80},
        {"student_id": c["id"], "theory": 31}])
    _marks(client, admin, eid, sec["id"], s2, [
        {"student_id": a["id"], "theory": 60, "practical": 20}, {"student_id": b["id"], "theory": 70, "practical": 20},
        {"student_id": c["id"], "theory": 50, "practical": 20}])
    r = _marks(client, admin, eid, sec["id"], s3, [{"student_id": a["id"], "theory": 45},
                                                    {"student_id": b["id"], "theory": 45}])
    assert r.json()["saved"] == 2

    # compile refuses while a student has no mark in a subject
    r = client.post(f"{API}/exams/{eid}/compile", headers=admin)
    assert r.status_code == 409 and "missing" in r.json()["detail"].lower()
    _marks(client, admin, eid, sec["id"], s3, [{"student_id": c["id"], "is_absent": True}])

    # grace marks: need a reason, respect the exam limit and the paper maximum, never for an absent student
    g = {"section_id": sec["id"], "subject_id": s1, "student_id": c["id"], "grace": 2}
    assert client.put(f"{API}/exams/{eid}/grace", headers=admin, json=g).status_code == 422
    assert client.put(f"{API}/exams/{eid}/grace", headers=admin,
                      json={**g, "grace": 6, "reason": "Borderline case"}).status_code == 422
    assert client.put(f"{API}/exams/{eid}/grace", headers=admin,
                      json={**g, "subject_id": s3, "reason": "x" * 5}).status_code == 409
    r = client.put(f"{API}/exams/{eid}/grace", headers=admin, json={**g, "reason": "Borderline, approved"})
    assert r.status_code == 200 and r.json()["obtained"] == "33.00"
    _, th = make.user("subject_teacher")
    assert client.put(f"{API}/exams/{eid}/grace", headers=th, json={**g, "reason": "Borderline"}).status_code == 403

    r = client.post(f"{API}/exams/{eid}/compile", headers=admin)
    assert r.status_code == 200, r.text
    assert r.json() == {"students": 3, "passed": 2, "status": "compiled"}
    res = {x["student_id"]: x for x in client.get(f"{API}/exams/{eid}/results?section_id={sec['id']}", headers=admin).json()}
    # A: 90 + 80 + 45 = 215/250 = 86%; B: 80 + 90 + 45 = 215/250 = 86% (tie); C: 33 + 70 + ABS
    assert res[a["id"]]["percentage"] == res[b["id"]]["percentage"] == "86.00"
    assert res[a["id"]]["section_position"] == res[b["id"]]["section_position"] == 1
    assert res[a["id"]]["grade"] == "A1" and res[a["id"]]["gpa"] is not None
    assert res[c["id"]]["result"] == "fail" and res[c["id"]]["failed_subjects"] == 1
    assert res[c["id"]]["section_position"] is None  # failed students are not ranked by default
    assert res[c["id"]]["total_obtained"] == "103.00"
    s1_c = next(s for s in res[c["id"]]["subjects"] if s["subject_id"] == s1)
    assert s1_c["passed"] and s1_c["grace"] == "2.00"
    s2_pos = {x["student_id"]: next(s for s in x["subjects"] if s["subject_id"] == s2)["position"] for x in res.values()}
    assert s2_pos == {b["id"]: 1, a["id"]: 2, c["id"]: 3}

    # marks are locked once compiled
    assert _marks(client, admin, eid, sec["id"], s1, [{"student_id": a["id"], "theory": 91}]).status_code == 409

    # remarks; the person who compiled cannot approve
    rid = res[a["id"]]["id"]
    r = client.put(f"{API}/exams/{eid}/results/{rid}/remarks", headers=admin,
                   json={"teacher_remarks": "Hard-working", "principal_remarks": "Keep it up"})
    assert r.json()["principal_remarks"] == "Keep it up"
    assert client.post(f"{API}/exams/{eid}/approve", headers=admin).status_code == 409
    assert client.post(f"{API}/exams/{eid}/publish", headers=admin, json={}).status_code == 409
    _, ph = make.user("principal")
    assert client.post(f"{API}/exams/{eid}/approve", headers=ph).json()["status"] == "approved"
    r = client.post(f"{API}/exams/{eid}/publish", headers=ph, json={"notify": True})
    assert r.status_code == 200 and r.json()["status"] == "published"

    # QR verification of a published result is public and shows only card-level facts
    from app.core.database import SessionLocal
    from app.models import ExamResult
    with SessionLocal() as db:
        code = db.get(ExamResult, rid).verification_code
    v = client.get(f"{API}/verify/{code}").json()
    assert v["status"] == "valid" and v["kind"] == "result" and v["percentage"] == "86.00"
    assert "subjects" not in v and "admission_no" not in v
    assert client.get(f"{API}/verify/NOSUCHCODE12").json() == {"found": False}

    # printable outputs
    for url in (f"/exams/{eid}/report-cards?section_id={sec['id']}", f"/exams/{eid}/report-cards?student_id={a['id']}&orientation=landscape",
                f"/exams/{eid}/date-sheet", f"/exams/{eid}/roll-slips?section_id={sec['id']}"):
        r = client.get(API + url, headers=admin)
        assert r.status_code == 200 and r.content[:4] == b"%PDF", url
    r = client.get(f"{API}/exams/{eid}/results/export", headers=admin)
    assert r.status_code == 200 and r.content[:2] == b"PK"

    an = client.get(f"{API}/exams/{eid}/analysis", headers=admin).json()
    assert an["students"] == 3 and an["passed"] == 2
    s3_row = next(x for x in an["subjects"] if x["max_marks"] == "50.00")
    assert s3_row["absent"] == 1 and s3_row["highest"] == "45.00"
    hist = client.get(f"{API}/exams/students/{a['id']}/history", headers=admin).json()
    assert hist[-1]["exam_id"] == eid and hist[-1]["section_position"] == 1

    # reopening needs a reason; recompiling keeps the verification code and the remarks
    assert client.post(f"{API}/exams/{eid}/reopen", headers=ph, json={"reason": ""}).status_code == 422
    assert client.post(f"{API}/exams/{eid}/reopen", headers=admin, json={"reason": "Re-check paper"}).json()["status"] == "open"
    assert client.get(f"{API}/verify/{code}").json()["status"] == "not_published"
    assert _marks(client, admin, eid, sec["id"], s1, [{"student_id": a["id"], "theory": 91}]).status_code == 200
    client.post(f"{API}/exams/{eid}/compile", headers=admin)
    res2 = {x["student_id"]: x for x in client.get(f"{API}/exams/{eid}/results", headers=admin).json()}
    assert res2[a["id"]]["section_position"] == 1 and res2[b["id"]]["section_position"] == 2
    assert res2[a["id"]]["teacher_remarks"] == "Hard-working"
    with SessionLocal() as db:
        from sqlalchemy import select
        assert db.scalar(select(ExamResult.verification_code).where(ExamResult.exam_id == eid,
                                                                    ExamResult.student_id == a["id"])) == code
    # an exam with marks cannot be deleted
    client.post(f"{API}/exams/{eid}/reopen", headers=admin, json={"reason": "Check delete"})
    assert client.delete(f"{API}/exams/{eid}", headers=admin).status_code == 409


def test_teacher_marks_scope(client, admin, make):
    sec = make.section("Class 7")
    s1, s2 = _subjects(client, admin, sec["class_id"], 2)
    st = make.student(sec["id"])
    exam = _exam(client, admin, sec["class_id"])
    user, h = make.user("subject_teacher")
    r = client.post(f"{API}/employees", headers=admin, json={
        "full_name": "Fictional Teacher", "gender": "female", "designation": "Teacher",
        "joining_date": "2021-08-01"})
    emp = r.json()
    from app.core.database import SessionLocal
    from app.models import Employee
    with SessionLocal() as db:
        db.get(Employee, emp["id"]).user_id = user["id"]
        db.commit()
    assert client.post(f"{API}/teacher-assignments", headers=admin, json={
        "employee_id": emp["id"], "section_id": sec["id"], "subject_id": s1}).status_code == 201
    row = [{"student_id": st["id"], "theory": 50}]
    assert _marks(client, h, exam["id"], sec["id"], s1, row).status_code == 200
    assert _marks(client, h, exam["id"], sec["id"], s2, row).status_code == 403
    sheet = client.get(f"{API}/exams/{exam['id']}/marks?section_id={sec['id']}&subject_id={s2}", headers=h).json()
    assert sheet["can_edit"] is False
    prog = client.get(f"{API}/exams/{exam['id']}/progress", headers=h).json()
    assert [p["section_id"] for p in prog] == [sec["id"]]
    # the teacher cannot compile or see the school-wide analysis
    assert client.post(f"{API}/exams/{exam['id']}/compile", headers=h).status_code == 403


def test_grading_scales_and_settings(client, admin):
    bad = {"name": "No zero", "bands": [{"min_percent": 50, "grade": "P"}, {"min_percent": 40, "grade": "F"}]}
    assert client.post(f"{API}/exams/grading-scales", headers=admin, json=bad).status_code == 422
    dup = {"name": "Dup", "bands": [{"min_percent": 0, "grade": "F"}, {"min_percent": 50, "grade": "F"}]}
    assert client.post(f"{API}/exams/grading-scales", headers=admin, json=dup).status_code == 422
    name = f"Pass-fail {uuid.uuid4().hex[:4]}"
    r = client.post(f"{API}/exams/grading-scales", headers=admin, json={
        "name": name, "bands": [{"min_percent": 0, "grade": "F", "is_fail": True}, {"min_percent": 40, "grade": "P"}]})
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    assert r.json()["gpa"] is False
    scales = client.get(f"{API}/exams/grading-scales", headers=admin).json()
    default = next(s for s in scales if s["is_default"])
    assert [b["grade"] for b in default["bands"]][:2] == ["A1", "A"]
    assert client.delete(f"{API}/exams/grading-scales/{default['id']}", headers=admin).status_code == 409
    assert client.delete(f"{API}/exams/grading-scales/{sid}", headers=admin).status_code == 204
    s = client.put(f"{API}/exams/report-card-settings", headers=admin,
                   json={"orientation": "landscape", "title": "Progress Report", "show_subject_position": True}).json()
    assert s["orientation"] == "landscape" and s["show_photo"] is True
    client.put(f"{API}/exams/report-card-settings", headers=admin, json={})
    t = client.post(f"{API}/exams/types", headers=admin, json={"name": f"Quiz {uuid.uuid4().hex[:4]}"})
    assert t.status_code == 201 and t.json()["is_system"] is False


def test_annual_combined_result(client, admin, make):
    sec = make.section("Class 8")
    s1, s2 = _subjects(client, admin, sec["class_id"], 2)
    a, b = make.student(sec["id"]), make.student(sec["id"])
    _, ph = make.user("exam_controller")
    exams = []
    for marks in (({a["id"]: 60, b["id"]: 90}), ({a["id"]: 90, b["id"]: 30})):
        e = _exam(client, admin, sec["class_id"])
        for s in (s1, s2):
            _marks(client, admin, e["id"], sec["id"], s, [{"student_id": k, "theory": v} for k, v in marks.items()])
        assert client.post(f"{API}/exams/{e['id']}/compile", headers=ph).status_code == 200
        exams.append(e["id"])
    body = {"class_id": sec["class_id"], "exams": [{"exam_id": exams[0], "weight": 40}, {"exam_id": exams[1], "weight": 50}]}
    assert client.post(f"{API}/exams/annual", headers=admin, json=body).status_code == 422
    body["exams"][1]["weight"] = 60
    data = client.post(f"{API}/exams/annual", headers=admin, json={**body, "section_id": sec["id"]}).json()
    rows = {r["student_id"]: r for r in data["students"]}
    assert rows[a["id"]]["percentage"] == "78.00"   # 60*0.4 + 90*0.6
    assert rows[b["id"]]["percentage"] == "54.00"   # 90*0.4 + 30*0.6 — each subject still above 33%
    assert rows[a["id"]]["class_position"] == 1 and rows[b["id"]]["class_position"] == 2
    r = client.post(f"{API}/exams/annual/report-cards", headers=admin, json={**body, "section_id": sec["id"]})
    assert r.status_code == 200 and r.content[:4] == b"%PDF"


def test_compile_needs_open_and_papers(client, admin, make):
    sec = make.section("Class 4")
    _subjects(client, admin, sec["class_id"], 1)
    types = client.get(f"{API}/exams/types", headers=admin).json()
    r = client.post(f"{API}/exams", headers=admin, json={
        "name": f"Empty {uuid.uuid4().hex[:5]}", "exam_type_id": types[0]["id"],
        "start_date": TODAY.isoformat(), "end_date": (TODAY - timedelta(days=1)).isoformat()})
    assert r.status_code == 422
    r = client.post(f"{API}/exams", headers=admin, json={
        "name": f"Empty {uuid.uuid4().hex[:5]}", "exam_type_id": types[0]["id"],
        "start_date": TODAY.isoformat(), "end_date": TODAY.isoformat()})
    eid = r.json()["id"]
    assert client.post(f"{API}/exams/{eid}/compile", headers=admin).status_code == 409
    assert client.post(f"{API}/exams/{eid}/papers/generate", headers=admin,
                       json={"class_ids": [sec["class_id"]]}).json()["papers"] == 1
    assert client.delete(f"{API}/exams/{eid}", headers=admin).status_code == 204
