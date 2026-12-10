"""Phase 6: staff profile, documents, leave (balances, approval → attendance, payroll lock,
cancellation), evaluations, resignation / termination."""
from __future__ import annotations

import uuid
from datetime import timedelta

from app.core.database import SessionLocal
from app.models import EmployeeAttendance, PayrollRun, User
from app.services import staff as staff_svc
from tests.conftest import TODAY

API = "/api/v1"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
PDF = b"%PDF-1.4\n%fictional test file\n"


def monday(weeks_ahead: int):
    return TODAY + timedelta(days=7 - TODAY.weekday() + 7 * (weeks_ahead - 1))


def employee(client, admin, **kw) -> dict:
    body = {"full_name": f"Staff {uuid.uuid4().hex[:5]}", "gender": "female", "designation": "Teacher",
            "employee_type": "teaching", "joining_date": "2020-08-01", **kw}
    r = client.post(f"{API}/employees", headers=admin, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def linked_teacher(client, admin, make, role: str = "subject_teacher") -> tuple[dict, dict, dict]:
    user, h = make.user(role)
    emp = employee(client, admin)
    r = client.put(f"{API}/employees/{emp['id']}/login", headers=admin, json={"user_id": user["id"]})
    assert r.status_code == 200, r.text
    return emp, user, h


def _types(client, h) -> dict:
    return {t["code"]: t for t in client.get(f"{API}/leave-types", headers=h).json()}


def test_leave_workflow(client, admin, make):
    emp, user, th = linked_teacher(client, admin, make)
    other = employee(client, admin)
    t = _types(client, th)
    assert {"CL", "SL", "ML", "UL"} <= set(t)
    mon = monday(2)
    # a teacher applies for their own leave (Mon–Wed = 3 working days)
    r = client.post(f"{API}/leave", headers=th, json={"leave_type_id": t["CL"]["id"], "start_date": str(mon),
                                                      "end_date": str(mon + timedelta(days=2)), "reason": "Family wedding"})
    assert r.status_code == 201, r.text
    app = r.json()
    assert app["days"] == 3 and app["status"] == "pending" and app["is_mine"]
    # but not for someone else, and not overlapping
    assert client.post(f"{API}/leave", headers=th, json={"employee_id": other["id"], "leave_type_id": t["CL"]["id"],
                                                         "start_date": str(mon), "end_date": str(mon),
                                                         "reason": "x" * 5}).status_code == 403
    r = client.post(f"{API}/leave", headers=th, json={"leave_type_id": t["SL"]["id"], "start_date": str(mon + timedelta(days=1)),
                                                      "end_date": str(mon + timedelta(days=4)), "reason": "Fever"})
    assert r.status_code == 409 and app["leave_no"] in r.json()["detail"]
    # more casual leave than remains (10 a session, 3 pending) is refused
    r = client.post(f"{API}/leave", headers=th, json={"leave_type_id": t["CL"]["id"], "start_date": str(monday(4)),
                                                      "end_date": str(monday(4) + timedelta(days=12)), "reason": "Travel"})
    assert r.status_code == 422 and "left" in r.json()["detail"]
    mine = client.get(f"{API}/leave/mine", headers=th).json()
    cl = next(b for b in mine["balances"] if b["code"] == "CL")
    assert cl["pending"] == 3 and cl["used"] == 0 and cl["remaining"] == 10
    # the teacher cannot approve; the administrator can
    assert client.post(f"{API}/leave/{app['id']}/approve", headers=th, json={}).status_code == 403
    r = client.post(f"{API}/leave/{app['id']}/approve", headers=admin, json={"note": "Approved"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "approved"
    with SessionLocal() as db:
        rows = db.query(EmployeeAttendance).filter_by(employee_id=emp["id"]).all()
        assert sorted((x.date, x.status) for x in rows) == [(mon + timedelta(days=i), "leave") for i in range(3)]
    cl = next(b for b in client.get(f"{API}/employees/{emp['id']}/leave", headers=admin).json()["balances"]
              if b["code"] == "CL")
    assert cl["used"] == 3 and cl["remaining"] == 7
    # a decided request cannot be decided again; the teacher cannot withdraw it any more
    assert client.post(f"{API}/leave/{app['id']}/reject", headers=admin, json={"note": "Not needed"}).status_code == 409
    assert client.post(f"{API}/leave/{app['id']}/cancel", headers=th, json={}).status_code == 403
    # cancelling approved leave restores the attendance exactly as it was
    r = client.post(f"{API}/leave/{app['id']}/cancel", headers=admin, json={"note": "Came back early"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    with SessionLocal() as db:
        assert db.query(EmployeeAttendance).filter_by(employee_id=emp["id"]).count() == 0


def _seed_attendance(emp_id: int, day, status: str) -> None:
    """Attendance cannot be marked ahead through the API; seed it directly for future test dates."""
    with SessionLocal() as db:
        db.add(EmployeeAttendance(campus_id=1, employee_id=emp_id, date=day, status=status))
        db.commit()


def test_unpaid_leave_marks_absent_and_respects_worked_days(client, admin, make):
    emp, _, th = linked_teacher(client, admin, make)
    t = _types(client, admin)
    day = monday(7)
    _seed_attendance(emp["id"], day, "present")  # attendance shows the teacher worked that day
    a = client.post(f"{API}/leave", headers=admin, json={"employee_id": emp["id"], "leave_type_id": t["UL"]["id"],
                                                         "start_date": str(day), "end_date": str(day + timedelta(days=1)),
                                                         "reason": "Personal work"}).json()
    r = client.post(f"{API}/leave/{a['id']}/approve", headers=admin, json={})
    assert r.status_code == 409 and "worked" in r.json()["detail"]
    client.post(f"{API}/leave/{a['id']}/reject", headers=admin, json={"note": "Was present"})
    # Tuesday only: unpaid = absent; a day already marked absent is logged and restored on cancel
    tue = day + timedelta(days=1)
    _seed_attendance(emp["id"], tue, "absent")
    b = client.post(f"{API}/leave", headers=th, json={"leave_type_id": t["UL"]["id"], "start_date": str(tue),
                                                      "end_date": str(tue), "reason": "Sick child"}).json()
    assert client.post(f"{API}/leave/{b['id']}/approve", headers=admin, json={}).status_code == 200
    with SessionLocal() as db:
        r = db.query(EmployeeAttendance).filter_by(employee_id=emp["id"], date=tue).one()
        assert r.status == "absent" and b["leave_no"] in r.remarks
    assert client.post(f"{API}/leave/{b['id']}/cancel", headers=admin, json={}).status_code == 200
    with SessionLocal() as db:
        r = db.query(EmployeeAttendance).filter_by(employee_id=emp["id"], date=tue).one()
        assert r.status == "absent" and r.remarks is None


def test_leave_blocked_by_approved_payroll(client, admin, make):
    emp = employee(client, admin)
    t = _types(client, admin)
    mon = monday(3)
    a = client.post(f"{API}/leave", headers=admin, json={"employee_id": emp["id"], "leave_type_id": t["SL"]["id"],
                                                         "start_date": str(mon), "end_date": str(mon),
                                                         "reason": "Medical check-up"}).json()
    period = f"{mon:%Y-%m}"
    with SessionLocal() as db:
        campus = db.get(User, 1).campus_id or 1
        existing = db.query(PayrollRun).filter_by(period=period).one_or_none()
        created = existing is None
        run = existing or PayrollRun(campus_id=campus, period=period, status="approved")
        old = run.status
        run.status = "approved"
        db.add(run)
        db.commit()
        run_id = run.id
    try:
        r = client.post(f"{API}/leave/{a['id']}/approve", headers=admin, json={})
        assert r.status_code == 409 and period in r.json()["detail"]
    finally:
        with SessionLocal() as db:
            run = db.get(PayrollRun, run_id)
            if created:
                db.delete(run)
            else:
                run.status = old
            db.commit()
    assert client.post(f"{API}/leave/{a['id']}/approve", headers=admin, json={}).status_code == 200


def test_working_days_skip_holidays_and_weekly_off(client, admin):
    mon = monday(6)
    assert client.get(f"{API}/leave/working-days?start_date={mon}&end_date={mon + timedelta(days=6)}",
                      headers=admin).json()["days"] == 6  # Monday–Saturday
    r = client.post(f"{API}/calendar", headers=admin, json={
        "title": "Fictional local holiday", "event_type": "holiday", "start_date": str(mon + timedelta(days=2)),
        "end_date": str(mon + timedelta(days=2)), "is_holiday": True})
    assert r.status_code == 201, r.text
    assert client.get(f"{API}/leave/working-days?start_date={mon}&end_date={mon + timedelta(days=6)}",
                      headers=admin).json()["days"] == 5
    with SessionLocal() as db:
        assert len(staff_svc.school_days(db, 1, mon, mon + timedelta(days=13))) == 11


def test_profile_documents_and_photo(client, admin, make):
    emp, user, th = linked_teacher(client, admin, make)
    p = client.get(f"{API}/employees/{emp['id']}/profile", headers=admin).json()
    assert p["login"]["username"] == user["username"] and p["has_photo"] is False
    assert {b["code"] for b in p["leave_balances"]} >= {"CL", "SL"}
    # a login can be linked to only one employee
    other = employee(client, admin)
    assert client.put(f"{API}/employees/{other['id']}/login", headers=admin,
                      json={"user_id": user["id"]}).status_code == 409
    r = client.post(f"{API}/employees/{emp['id']}/photo", headers=admin, files={"file": ("p.png", PNG, "image/png")})
    assert r.status_code == 204
    assert client.get(f"{API}/employees/{emp['id']}/photo", headers=admin).content.startswith(b"\x89PNG")
    # documents: only real PDF/images, and teachers cannot see staff files
    assert client.post(f"{API}/employees/{emp['id']}/documents", headers=admin, data={"doc_type": "degree"},
                       files={"file": ("x.exe", b"MZ\x90\x00", "application/octet-stream")}).status_code == 415
    r = client.post(f"{API}/employees/{emp['id']}/documents", headers=admin,
                    data={"doc_type": "degree", "title": "B.Ed degree"}, files={"file": ("deg.pdf", PDF, "application/pdf")})
    assert r.status_code == 201, r.text
    doc = r.json()["id"]
    docs = client.get(f"{API}/employees/{emp['id']}/documents", headers=admin).json()
    assert docs[0]["title"] == "B.Ed degree" and docs[0]["mime_type"] == "application/pdf"
    assert client.get(f"{API}/employees/{emp['id']}/documents", headers=th).status_code == 403
    assert client.get(f"{API}/employees/{emp['id']}/documents/{doc}", headers=admin).content.startswith(b"%PDF")
    assert client.delete(f"{API}/employees/{emp['id']}/documents/{doc}", headers=admin).status_code == 204


def test_evaluations(client, admin, make):
    emp = employee(client, admin)
    crit = client.get(f"{API}/evaluation-criteria", headers=admin).json()
    assert len(crit) == 7 and all(c["max"] == 5 for c in crit)
    scores = {c["key"]: 4 for c in crit}
    body = {"eval_date": str(TODAY), "period_label": "Term 1", "scores": scores, "strengths": "Clear explanations"}
    r = client.post(f"{API}/employees/{emp['id']}/evaluations", headers=admin, json=body)
    assert r.status_code == 201, r.text
    assert float(r.json()["percent"]) == 80.0
    bad = {**body, "scores": {**scores, crit[0]["key"]: 6}}
    assert client.post(f"{API}/employees/{emp['id']}/evaluations", headers=admin, json=bad).status_code == 422
    missing = {**body, "scores": {k: v for k, v in list(scores.items())[1:]}}
    assert client.post(f"{API}/employees/{emp['id']}/evaluations", headers=admin, json=missing).status_code == 422
    _, _, th = linked_teacher(client, admin, make)
    assert client.post(f"{API}/employees/{emp['id']}/evaluations", headers=th, json=body).status_code == 403
    # criteria are configurable; old evaluations keep the criteria they were scored on
    r = client.put(f"{API}/evaluation-criteria", headers=admin,
                   json=[{"label": "Subject knowledge", "max": 10}, {"label": "Punctuality", "max": 10}])
    assert r.status_code == 200 and [c["key"] for c in r.json()] == ["subject_knowledge", "punctuality"]
    r = client.post(f"{API}/employees/{emp['id']}/evaluations", headers=admin, json={
        **body, "period_label": "Term 2", "scores": {"subject_knowledge": 9, "punctuality": 6}})
    assert float(r.json()["percent"]) == 75.0
    hist = client.get(f"{API}/employees/{emp['id']}/evaluations", headers=admin).json()
    assert {len(h["scores"]) for h in hist} == {7, 2}
    client.put(f"{API}/evaluation-criteria", headers=admin, json=[{"key": c["key"], "label": c["label"], "max": c["max"]}
                                                                  for c in crit])


def test_separation_and_cancel(client, admin, make):
    emp, user, th = linked_teacher(client, admin, make, role="class_teacher")
    sec = make.section("Class 9")
    with SessionLocal() as db:
        from app.models import Section
        db.get(Section, sec["id"]).class_teacher_id = emp["id"]
        db.commit()
    t = _types(client, admin)
    future = client.post(f"{API}/leave", headers=th, json={"leave_type_id": t["CL"]["id"], "start_date": str(monday(5)),
                                                          "end_date": str(monday(5)), "reason": "Appointment"}).json()
    body = {"kind": "resignation", "notice_date": str(TODAY - timedelta(days=30)),
            "last_working_day": str(TODAY - timedelta(days=1)), "reason": "Moving to another city"}
    assert client.post(f"{API}/employees/{emp['id']}/separation", headers=th, json=body).status_code == 403
    r = client.post(f"{API}/employees/{emp['id']}/separation", headers=admin, json=body)
    assert r.status_code == 201, r.text
    eff = r.json()["effects"]
    assert eff["login_disabled"] and len(eff["class_teacher_of"]) == 1 and eff["pending_leave_cancelled"] == 1
    p = client.get(f"{API}/employees/{emp['id']}/profile", headers=admin).json()
    assert p["status"] == "resigned" and p["leaving_date"] == body["last_working_day"] and not p["login"]["is_active"]
    assert client.get(f"{API}/leave/mine", headers=th).status_code == 401  # tokens revoked
    assert client.post(f"{API}/employees/{emp['id']}/separation", headers=admin, json=body).status_code == 409
    assert client.get(f"{API}/leave", headers=admin, params={"q": future["leave_no"]}).json()["items"][0]["status"] == "cancelled"
    sep = client.get(f"{API}/employees/{emp['id']}/separations", headers=admin).json()[0]
    r = client.post(f"{API}/separations/{sep['id']}/cancel", headers=admin, json={"reason": "Withdrew resignation"})
    assert r.status_code == 200 and r.json()["note"]
    assert client.get(f"{API}/employees/{emp['id']}/profile", headers=admin).json()["status"] == "active"


def test_future_separation_finalised_after_last_day(client, admin, make):
    emp, user, _ = linked_teacher(client, admin, make)
    r = client.post(f"{API}/employees/{emp['id']}/separation", headers=admin, json={
        "kind": "termination", "notice_date": str(TODAY), "last_working_day": str(TODAY + timedelta(days=10)),
        "reason": "Contract terms not met"})
    assert r.status_code == 201 and not r.json()["effects"]["login_disabled"]
    with SessionLocal() as db:
        assert db.get(User, user["id"]).is_active
        staff_svc.finalize_separations(db, 1, TODAY + timedelta(days=11))
        db.commit()
        assert not db.get(User, user["id"]).is_active
    assert client.get(f"{API}/employees/{emp['id']}/profile", headers=admin).json()["status"] == "terminated"
