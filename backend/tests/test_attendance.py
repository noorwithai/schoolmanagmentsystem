from __future__ import annotations

from collections import Counter
from datetime import date, timedelta

from app.api.v1.attendance import attendance_percentage

TODAY = date.today()


def _last_weekday(before: date) -> date:
    d = before - timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def test_percentage_formula():
    assert attendance_percentage(Counter()) is None
    assert attendance_percentage(Counter(present=8, absent=2)) == 80.0
    assert attendance_percentage(Counter(present=3, late=1, half_day=2, holiday=5)) == 83.3


def test_bulk_mark_and_alerts(client, admin, make):
    sec = make.section("Nursery")
    a = make.student(sec["id"], guardian={"full_name": "Alert Parent", "phone": "0333-1234567"})
    b = make.student(sec["id"])
    r = client.post("/api/v1/attendance/students", headers=admin, json={
        "section_id": sec["id"], "date": TODAY.isoformat(),
        "records": [{"student_id": a["id"], "status": "absent"},
                    {"student_id": b["id"], "status": "present"}]})
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 2 and r.json()["alerts_queued"] == 1
    # re-submitting does not duplicate rows or alerts
    r = client.post("/api/v1/attendance/students", headers=admin, json={
        "section_id": sec["id"], "date": TODAY.isoformat(),
        "records": [{"student_id": a["id"], "status": "absent"}]})
    assert r.json()["created"] == 0 and r.json()["alerts_queued"] == 0
    day = client.get(f"/api/v1/attendance/students?section_id={sec['id']}&date={TODAY}", headers=admin).json()
    statuses = {s["student_id"]: s["status"] for s in day["students"]}
    assert statuses[a["id"]] == "absent" and statuses[b["id"]] == "present"


def test_future_date_and_foreign_student_rejected(client, admin, make):
    sec, other = make.section("Class 1"), make.section("Class 2")
    st = make.student(other["id"])
    r = client.post("/api/v1/attendance/students", headers=admin, json={
        "section_id": sec["id"], "date": (TODAY + timedelta(days=1)).isoformat(),
        "records": [{"student_id": st["id"], "status": "present"}]})
    assert r.status_code == 422
    r = client.post("/api/v1/attendance/students", headers=admin, json={
        "section_id": sec["id"], "date": TODAY.isoformat(),
        "records": [{"student_id": st["id"], "status": "present"}]})
    assert r.status_code == 422


def test_past_lock_and_correction_workflow(client, admin, make):
    sec = make.section("Class 1")
    st = make.student(sec["id"])
    past = _last_weekday(TODAY)
    r = client.post("/api/v1/attendance/students", headers=admin, json={
        "section_id": sec["id"], "date": past.isoformat(),
        "records": [{"student_id": st["id"], "status": "absent"}]})
    assert r.status_code == 200
    # a class teacher (no approve permission) cannot overwrite the past record
    user, h = make.user("class_teacher")
    from app.core.database import SessionLocal
    from app.models import Employee, Section
    with SessionLocal() as db:
        e = Employee(campus_id=1, employee_no=f"T-{user['id']}", full_name="CT", gender="male",
                     designation="Teacher", joining_date=date(2020, 1, 1), user_id=user["id"])
        db.add(e)
        db.flush()
        db.get(Section, sec["id"]).class_teacher_id = e.id
        db.commit()
    r = client.post("/api/v1/attendance/students", headers=h, json={
        "section_id": sec["id"], "date": past.isoformat(),
        "records": [{"student_id": st["id"], "status": "present"}]})
    assert r.status_code == 409
    day = client.get(f"/api/v1/attendance/students?section_id={sec['id']}&date={past}", headers=h).json()
    att_id = next(s["attendance_id"] for s in day["students"] if s["student_id"] == st["id"])
    r = client.post("/api/v1/attendance/corrections", headers=h, json={
        "kind": "student", "attendance_id": att_id, "new_status": "present", "reason": "Was on time"})
    assert r.status_code == 201
    cid = r.json()["id"]
    assert client.post(f"/api/v1/attendance/corrections/{cid}/review", headers=h,
                       json={"approve": True}).status_code == 403
    r = client.post(f"/api/v1/attendance/corrections/{cid}/review", headers=admin, json={"approve": True})
    assert r.json()["status"] == "approved"
    day = client.get(f"/api/v1/attendance/students?section_id={sec['id']}&date={past}", headers=admin).json()
    assert next(s["status"] for s in day["students"] if s["student_id"] == st["id"]) == "present"


def test_monthly_register_and_pdf(client, admin, make):
    sec = make.section("Class 5")
    st = make.student(sec["id"])
    client.post("/api/v1/attendance/students", headers=admin, json={
        "section_id": sec["id"], "date": TODAY.isoformat(),
        "records": [{"student_id": st["id"], "status": "late"}]})
    reg = client.get(f"/api/v1/attendance/students/monthly?section_id={sec['id']}"
                     f"&year={TODAY.year}&month={TODAY.month}", headers=admin).json()
    row = next(r for r in reg["students"] if r["student_id"] == st["id"])
    assert row["days"][str(TODAY.day)] == "late" and row["percentage"] == 100.0
    r = client.get(f"/api/v1/attendance/students/register.pdf?section_id={sec['id']}"
                   f"&year={TODAY.year}&month={TODAY.month}&from_day=1&to_day=15", headers=admin)
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    r = client.get(f"/api/v1/attendance/students/register.pdf?section_id={sec['id']}"
                   f"&year={TODAY.year}&month={TODAY.month}&blank=true", headers=admin)
    assert r.content.startswith(b"%PDF")


def test_employee_attendance(client, admin):
    emp = client.post("/api/v1/employees", headers=admin, json={
        "full_name": "Staff Member", "gender": "female", "designation": "Clerk",
        "employee_type": "non_teaching", "joining_date": "2021-01-01"}).json()
    r = client.post("/api/v1/attendance/employees", headers=admin, json={
        "date": TODAY.isoformat(), "records": [{"employee_id": emp["id"], "status": "late",
                                                 "check_in": "08:25"}]})
    assert r.status_code == 200
    m = client.get(f"/api/v1/attendance/employees/monthly?year={TODAY.year}&month={TODAY.month}",
                   headers=admin).json()
    row = next(e for e in m["employees"] if e["employee_id"] == emp["id"])
    assert row["totals"]["late"] == 1
