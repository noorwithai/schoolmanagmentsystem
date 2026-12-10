from __future__ import annotations

import io

from conftest import SESSION_START
from openpyxl import Workbook


def test_admission_generates_numbers_and_roll(client, admin, make):
    sec = make.section("Class 4")
    a = make.student(sec["id"], guardian={"full_name": "Kashif Mirza", "phone": "0300-1112223",
                                          "cnic": "35202-1111111-1", "relation": "Father"})
    b = make.student(sec["id"])
    assert a["admission_no"].startswith(f"SMS-{SESSION_START.year}-")
    assert a["admission_no"] != b["admission_no"]
    assert a["gr_no"] != b["gr_no"]
    assert b["roll_no"] == a["roll_no"] + 1
    assert a["class_name"] == "Class 4" and a["section_name"] == "A"


def test_siblings_linked_through_guardian(client, admin, make):
    sec = make.section("Class 5")
    g = {"full_name": "Naveed Abbasi", "phone": "0301-5556667", "cnic": "35202-2222222-2"}
    a = make.student(sec["id"], guardian=g)
    b = make.student(make.section("Class 1")["id"], guardian=g)
    detail = client.get(f"/api/v1/students/{b['id']}", headers=admin).json()
    assert [s["id"] for s in detail["siblings"]] == [a["id"]]


def test_duplicate_gr_and_bform_rejected(client, admin, make):
    sec = make.section("Class 6")
    make.student(sec["id"], gr_no="GR-777", b_form_no="35202-3333333-3")
    body = {"first_name": "Dup", "father_name": "Dup Father", "date_of_birth": "2015-01-01",
            "gender": "female", "section_id": sec["id"]}
    assert client.post("/api/v1/students", headers=admin, json={**body, "gr_no": "GR-777"}).status_code == 409
    assert client.post("/api/v1/students", headers=admin,
                       json={**body, "b_form_no": "35202-3333333-3"}).status_code == 409


def test_validation_errors(client, admin, make):
    sec = make.section("Class 6")
    bad = {"first_name": "", "father_name": "X", "date_of_birth": "2999-01-01", "gender": "robot",
           "section_id": sec["id"], "parent_phone": "abc"}
    r = client.post("/api/v1/students", headers=admin, json=bad)
    assert r.status_code == 422


def test_capacity_enforced(client, admin, make):
    cls = next(c for c in make.classes() if c["name"] == "Class 9")
    r = client.post(f"/api/v1/classes/{cls['id']}/sections", headers=admin,
                    json={"name": "Tiny", "capacity": 1})
    assert r.status_code == 201
    sec_id = r.json()["id"]
    make.student(sec_id)
    r = client.post("/api/v1/students", headers=admin, json={
        "first_name": "Over", "father_name": "Flow", "date_of_birth": "2012-01-01",
        "gender": "male", "section_id": sec_id})
    assert r.status_code == 409


def test_search_filter_and_soft_delete(client, admin, make):
    sec = make.section("Class 7")
    st = make.student(sec["id"], first_name="Zubaida")
    res = client.get("/api/v1/students?q=Zubaida", headers=admin).json()
    assert res["total"] == 1
    assert client.delete(f"/api/v1/students/{st['id']}", headers=admin).status_code == 204
    assert client.get("/api/v1/students?q=Zubaida", headers=admin).json()["total"] == 0
    assert client.get(f"/api/v1/students/{st['id']}", headers=admin).status_code == 404


def test_transfer_promote_withdraw(client, admin, make):
    a_sec = make.section("Class 8")
    cls8 = next(c for c in make.classes() if c["name"] == "Class 8")
    b = client.post(f"/api/v1/classes/{cls8['id']}/sections", headers=admin,
                    json={"name": "B", "capacity": 30}).json()
    st = make.student(a_sec["id"])
    r = client.post(f"/api/v1/students/{st['id']}/transfer", headers=admin, json={"section_id": b["id"]})
    assert r.status_code == 200 and r.json()["section_name"] == "B"
    # promotion into a new session
    ns = client.post("/api/v1/sessions", headers=admin, json={
        "name": f"{SESSION_START.year + 1}-{SESSION_START.year + 2}",
        "start_date": f"{SESSION_START.year + 1}-04-01", "end_date": f"{SESSION_START.year + 2}-03-31"}).json()
    nine = make.section("Class 9")
    r = client.post("/api/v1/students/promote", headers=admin, json={
        "student_ids": [st["id"]], "to_session_id": ns["id"], "to_section_id": nine["id"]})
    assert r.json()["promoted"] == 1
    # promoting twice is skipped, not duplicated
    r = client.post("/api/v1/students/promote", headers=admin, json={
        "student_ids": [st["id"]], "to_session_id": ns["id"], "to_section_id": nine["id"]})
    assert r.json()["promoted"] == 0
    detail = client.get(f"/api/v1/students/{st['id']}", headers=admin).json()
    assert [e["status"] for e in detail["enrollments"]] == ["active", "promoted", "transferred"]
    r = client.post(f"/api/v1/students/{st['id']}/withdraw", headers=admin,
                    json={"reason": "Family relocated to Karachi"})
    assert r.status_code == 200 and r.json()["slc_no"].startswith("SLC-")
    assert client.post(f"/api/v1/students/{st['id']}/withdraw", headers=admin,
                       json={"reason": "again"}).status_code == 409


def _xlsx(rows) -> bytes:
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_excel_import_all_or_nothing(client, admin, make):
    header = ["first_name", "last_name", "father_name", "date_of_birth", "gender", "class", "section",
              "parent_phone"]
    good = ["Imported", "One", "Asif Iqbal", "2015-02-03", "male", "Class 2", "A", "0302-1234567"]
    bad = ["Broken", "Row", "Someone", "2015-02-03", "male", "Class 99", "A", ""]
    files = {"file": ("s.xlsx", _xlsx([header, good, bad]),
                      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
    r = client.post("/api/v1/students/import", headers=admin, files=files)
    body = r.json()
    assert body["imported"] == 0 and body["errors"][0]["row"] == 3
    files = {"file": ("s.xlsx", _xlsx([header, good]),
                      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
    assert client.post("/api/v1/students/import", headers=admin, files=files).json()["imported"] == 1
    assert client.get("/api/v1/students?q=Imported", headers=admin).json()["total"] == 1


def test_export_xlsx(client, admin):
    r = client.get("/api/v1/students/export", headers=admin)
    assert r.status_code == 200 and r.content[:2] == b"PK"


def test_teacher_only_sees_assigned_section(client, admin, make):
    mine, other = make.section("Class 10"), make.section("Prep")
    s1, s2 = make.student(mine["id"]), make.student(other["id"])
    user, h = make.user("class_teacher")
    emp = client.post("/api/v1/employees", headers=admin, json={
        "full_name": "Teacher Scope", "gender": "female", "designation": "Teacher",
        "joining_date": "2020-01-01"}).json()
    from app.core.database import SessionLocal
    from app.models import Employee
    with SessionLocal() as db:
        db.get(Employee, emp["id"]).user_id = user["id"]
        db.commit()
    assert client.post("/api/v1/teacher-assignments", headers=admin, json={
        "employee_id": emp["id"], "section_id": mine["id"]}).status_code == 201
    ids = {s["id"] for s in client.get("/api/v1/students?page_size=200", headers=h).json()["items"]}
    assert s1["id"] in ids and s2["id"] not in ids
    assert client.get(f"/api/v1/students/{s2['id']}", headers=h).status_code == 403
    classes = client.get("/api/v1/classes", headers=h).json()
    assert [s["id"] for c in classes for s in c["sections"]] == [mine["id"]]


def test_campus_isolation(client, admin, make):
    sec = make.section("Class 3")
    st = make.student(sec["id"])
    r = client.post("/api/v1/campuses", headers=admin, json={"name": "North Campus", "code": "NORTH"})
    assert r.status_code == 201
    north = r.json()["id"]
    h2 = {**admin, "X-Campus-Id": str(north)}
    assert client.get(f"/api/v1/students/{st['id']}", headers=h2).status_code == 404
    assert client.get("/api/v1/students", headers=h2).json()["total"] == 0
    # a campus-bound user cannot hop campuses via the header
    _, h = make.user("receptionist")
    assert client.get("/api/v1/students", headers={**h, "X-Campus-Id": str(north)}).status_code == 403
