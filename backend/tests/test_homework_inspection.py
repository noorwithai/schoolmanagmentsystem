"""Phase 6: homework & diary (teacher scope, submissions, Urdu diary PDF, parent messages),
inspections, student observations, teacher performance and printable monitoring sheets."""
from __future__ import annotations

from datetime import timedelta

from app.core.database import SessionLocal
from app.models import OutboxMessage
from app.services.urdu import has_urdu, shape, visual
from tests.conftest import TODAY
from tests.test_staff import PDF, employee, linked_teacher
from tests.test_timetable import _subjects

API = "/api/v1"


def test_urdu_shaping():
    assert has_urdu("سبق یاد کریں") and not has_urdu("Learn lesson 5")
    # پاکستان: pe in its initial form, noon in its final form
    shaped = shape("پاکستان")
    assert shaped[0] == "ﭘ" and shaped[-1] == "ﻥ"
    v = visual("سبق 5 یاد کریں")
    assert "5" in v and v.index("5") > 0  # digits stay left-to-right inside the right-to-left line


def test_homework_scope_submissions_and_diary(client, admin, make):
    sec = make.section("Class 6", "A")
    mine_subj, other_subj = _subjects(client, admin, sec["class_id"], 2)
    a, b = (make.student(sec["id"], parent_phone=f"0300{n:07d}") for n in (1234561, 1234562))
    emp, _, th = linked_teacher(client, admin, make)
    assert client.post(f"{API}/teacher-assignments", headers=admin, json={
        "employee_id": emp["id"], "section_id": sec["id"], "subject_id": mine_subj}).status_code == 201
    body = {"section_id": sec["id"], "subject_id": mine_subj, "kind": "homework", "title": "Exercise 4.2",
            "details": "Solve questions 1 to 10 in the notebook.", "assigned_on": str(TODAY),
            "due_date": str(TODAY + timedelta(days=1)), "requires_submission": True}
    r = client.post(f"{API}/homework", headers=th, json=body)
    assert r.status_code == 201, r.text
    hw = r.json()
    assert hw["teacher"] == emp["full_name"] and hw["can_edit"]
    # a subject the teacher does not teach, a class they are not assigned to, and a general note are refused
    assert client.post(f"{API}/homework", headers=th, json={**body, "subject_id": other_subj}).status_code == 403
    assert client.post(f"{API}/homework", headers=th, json={**body, "subject_id": None}).status_code == 403
    other_sec = make.section("Class 7", "A")
    assert client.post(f"{API}/homework", headers=th, json={**body, "section_id": other_sec["id"]}).status_code == 403
    assert client.post(f"{API}/homework", headers=th, json={**body, "due_date": str(TODAY - timedelta(days=1))}).status_code == 422
    # Urdu homework by the administrator for the other subject
    ur = client.post(f"{API}/homework", headers=admin, json={
        **body, "subject_id": other_subj, "language": "ur", "title": "سبق نمبر 3", "details": "سبق یاد کریں اور لکھیں",
        "requires_submission": False}).json()
    # attachment
    r = client.post(f"{API}/homework/{hw['id']}/attachments", headers=th, files={"file": ("sheet.pdf", PDF, "application/pdf")})
    assert r.status_code == 201
    att = r.json()["id"]
    assert client.get(f"{API}/homework/{hw['id']}/attachments/{att}", headers=th).content.startswith(b"%PDF")
    # submissions with feedback; students from another class are refused
    rows = [{"student_id": a["id"], "status": "submitted", "feedback": "Neat work"},
            {"student_id": b["id"], "status": "not_submitted"}]
    r = client.put(f"{API}/homework/{hw['id']}/submissions", headers=th, json=rows)
    assert r.status_code == 200 and r.json()["changed"] == 2
    got = {x["student_id"]: x for x in r.json()["rows"]}
    assert got[a["id"]]["feedback"] == "Neat work" and got[b["id"]]["status"] == "not_submitted"
    stranger = make.student(other_sec["id"])
    assert client.put(f"{API}/homework/{hw['id']}/submissions", headers=th,
                      json=[{"student_id": stranger["id"], "status": "submitted"}]).status_code == 422
    # the teacher cannot edit the administrator's Urdu item; listing is limited to their sections
    assert client.put(f"{API}/homework/{ur['id']}", headers=th, json={**body, "subject_id": other_subj}).status_code == 403
    items = client.get(f"{API}/homework", headers=th).json()["items"]
    assert {i["section_id"] for i in items} == {sec["id"]}
    # diary: printable (with Urdu) and sent to parents once per student per day
    day = client.get(f"{API}/homework/diary/day?section_id={sec['id']}&on={TODAY}", headers=admin).json()
    assert {i["id"] for i in day["items"]} >= {hw["id"], ur["id"]}
    pdf = client.get(f"{API}/homework/diary/pdf?section_id={sec['id']}&date_from={TODAY}", headers=admin)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert client.post(f"{API}/homework/diary/send", headers=th, json={"section_id": sec["id"], "on": str(TODAY)}).status_code == 403
    q1 = client.post(f"{API}/homework/diary/send", headers=admin, json={"section_id": sec["id"], "on": str(TODAY)}).json()["queued"]
    q2 = client.post(f"{API}/homework/diary/send", headers=admin, json={"section_id": sec["id"], "on": str(TODAY)}).json()["queued"]
    assert q1 >= 2 and q2 == 0
    with SessionLocal() as db:
        msg = db.query(OutboxMessage).filter(OutboxMessage.template_code == "homework_diary",
                                             OutboxMessage.related_id == sec["id"]).first()
        assert "Exercise 4.2" in msg.body
    # deleting: own items yes (attachments go too), others' no
    assert client.delete(f"{API}/homework/{ur['id']}", headers=th).status_code == 403
    assert client.delete(f"{API}/homework/{hw['id']}", headers=th).status_code == 204


def test_plans_show_in_diary_through_their_period(client, admin, make):
    sec = make.section("Class 3", "A")
    plan = client.post(f"{API}/homework", headers=admin, json={
        "section_id": sec["id"], "kind": "weekly_plan", "title": "Week plan: fractions",
        "details": "Mon: halves; Tue: quarters", "assigned_on": str(TODAY),
        "due_date": str(TODAY + timedelta(days=6)), "requires_submission": True}).json()
    assert plan["requires_submission"] is False  # plans are not submitted
    later = client.get(f"{API}/homework/diary/day?section_id={sec['id']}&on={TODAY + timedelta(days=3)}",
                       headers=admin).json()
    assert plan["id"] in {i["id"] for i in later["items"]}
    assert client.post(f"{API}/homework", headers=admin, json={
        "section_id": sec["id"], "kind": "holiday", "title": "Winter work", "details": "Read two books",
        "assigned_on": str(TODAY)}).status_code == 422  # holiday homework needs an end date


def test_inspection_records_and_performance(client, admin, make):
    sec = make.section("Class 5", "A")
    teacher = employee(client, admin)
    tpls = {t["name"]: t for t in client.get(f"{API}/inspection/templates", headers=admin).json()}
    assert {"Daily classroom inspection", "Weekly inspection", "Monthly inspection"} <= set(tpls)
    daily, monthly = tpls["Daily classroom inspection"], tpls["Monthly inspection"]
    scores = {}
    for it in daily["items"]:
        scores[it["id"]] = {"score": 1 if it["kind"] == "yes_no" else it["max_score"]}
    first = daily["items"][0]
    scores[first["id"]] = {"score": None, "remark": "Not applicable today"}
    r = client.post(f"{API}/inspection/records", headers=admin, json={
        "template_id": daily["id"], "inspection_date": str(TODAY), "section_id": sec["id"],
        "employee_id": teacher["id"], "scores": scores, "remarks": "Good class"})
    assert r.status_code == 201, r.text
    rec = r.json()
    assert float(rec["percent"]) == 100.0  # the N/A item is left out
    rating = next(i for i in daily["items"] if i["kind"] == "rating")
    bad = {**scores, rating["id"]: {"score": rating["max_score"] + 1}}
    assert client.post(f"{API}/inspection/records", headers=admin, json={
        "template_id": daily["id"], "inspection_date": str(TODAY), "section_id": sec["id"], "scores": bad}).status_code == 422
    assert client.post(f"{API}/inspection/records", headers=admin, json={
        "template_id": daily["id"], "inspection_date": str(TODAY), "scores": scores}).status_code == 422
    # monthly, with the syllabus percentage
    syl = next(i for i in monthly["items"] if i["category"] == "syllabus")
    ms = {i["id"]: {"score": (1 if i["kind"] == "yes_no" else i["max_score"])} for i in monthly["items"]}
    ms[syl["id"]] = {"score": 60}
    r = client.post(f"{API}/inspection/records", headers=admin, json={
        "template_id": monthly["id"], "inspection_date": str(TODAY), "employee_id": teacher["id"], "scores": ms})
    assert r.status_code == 201, r.text
    perf = client.get(f"{API}/inspection/performance?date_from={TODAY - timedelta(days=30)}&date_to={TODAY}"
                      f"&employee_id={teacher['id']}", headers=admin).json()[0]
    assert perf["inspections"] == 2 and perf["syllabus_avg"] == 60.0
    for url in (f"/inspection/records/{rec['id']}/pdf",
                f"/inspection/performance/pdf?date_from={TODAY - timedelta(days=30)}&date_to={TODAY}"):
        r = client.get(API + url, headers=admin)
        assert r.status_code == 200 and r.content.startswith(b"%PDF"), url
    # editing a checklist item that already has scores cannot change its scale
    items = [{**i, "kind": "rating", "max_score": 10} if i["id"] == rating["id"] else i for i in daily["items"]]
    r = client.put(f"{API}/inspection/templates/{daily['id']}", headers=admin, json={**daily, "items": items})
    assert r.status_code == 409
    # removing a used item retires it instead of deleting it
    keep = [i for i in daily["items"] if i["id"] != rating["id"]]
    r = client.put(f"{API}/inspection/templates/{daily['id']}", headers=admin, json={**daily, "items": keep})
    assert r.status_code == 200
    retired = next(i for i in r.json()["items"] if i["id"] == rating["id"])
    assert retired["is_active"] is False
    client.put(f"{API}/inspection/templates/{daily['id']}", headers=admin,
               json={**daily, "items": [{**i, "is_active": True} for i in r.json()["items"]]})


def test_observations_and_monitoring_sheets(client, admin, make):
    sec = make.section("Class 1", "A")
    studs = [make.student(sec["id"]) for _ in range(3)]
    emp, _, th = linked_teacher(client, admin, make, role="class_teacher")
    with SessionLocal() as db:
        from app.models import Section
        db.get(Section, sec["id"]).class_teacher_id = emp["id"]
        db.commit()
    day = TODAY if TODAY.weekday() < 6 else TODAY - timedelta(days=1)
    rows = [{"student_id": studs[0]["id"], "rating": "good"}, {"student_id": studs[1]["id"], "rating": "poor",
                                                                "remark": "Pages missing"}]
    r = client.put(f"{API}/inspection/observations", headers=th, json={
        "section_id": sec["id"], "obs_date": str(day), "category": "notebook", "rows": rows})
    assert r.status_code == 200 and r.json()["changed"] == 2
    assert client.put(f"{API}/inspection/observations", headers=th, json={
        "section_id": sec["id"], "obs_date": str(day + timedelta(days=2)), "category": "notebook",
        "rows": rows}).status_code == 422  # future
    g = client.get(f"{API}/inspection/observations?section_id={sec['id']}&category=notebook&date_from={day}",
                   headers=th).json()
    marks = {r["student_id"]: r["marks"] for r in g["rows"]}
    assert marks[studs[1]["id"]][str(day)] == {"rating": "poor", "remark": "Pages missing"}
    prog = client.get(f"{API}/inspection/students/{studs[1]['id']}/progress?date_from={day}&date_to={day}",
                      headers=admin).json()
    assert prog["counts"]["notebook"]["poor"] == 1
    # a teacher of another class cannot see these
    _, _, th2 = linked_teacher(client, admin, make)
    assert client.get(f"{API}/inspection/observations?section_id={sec['id']}&category=notebook&date_from={day}",
                      headers=th2).status_code == 403
    # printable sheets: weekly, monthly, custom columns, filled or blank; at least 20 rows
    for q in (f"mode=week&start={day}", f"mode=month&start={day}&filled=true", f"mode=custom&start={day}&columns=10"):
        r = client.get(f"{API}/inspection/sheets/students?section_id={sec['id']}&category=notebook&{q}", headers=admin)
        assert r.status_code == 200 and r.content.startswith(b"%PDF"), q
    assert client.get(f"{API}/inspection/sheets/students?section_id={sec['id']}&category=notebook&start={day}"
                      f"&min_rows=10", headers=admin).status_code == 422
    tpl = client.get(f"{API}/inspection/templates", headers=admin).json()[1]
    r = client.get(f"{API}/inspection/sheets/checklist?template_id={tpl['id']}&start={day}&mode=month"
                   f"&employee_id={emp['id']}", headers=admin)
    assert r.status_code == 200 and r.content.startswith(b"%PDF")


def test_sheet_dates():
    from datetime import date

    from app.api.v1.inspection import sheet_dates

    class C:  # minimal context: default Mon–Sat week, no holidays in the year 2031
        campus_id = 10**6
        db = SessionLocal()
    try:
        week = sheet_dates(C, "week", date(2031, 3, 5), 0)
        assert week[0] == date(2031, 3, 3) and len(week) == 6
        month = sheet_dates(C, "month", date(2031, 3, 15), 0)
        assert len(month) == 26 and all(d.weekday() < 6 for d in month)
        assert len(sheet_dates(C, "custom", date(2031, 3, 1), 9)) == 9
        weeks = sheet_dates(C, "month", date(2031, 3, 15), 0, "weekly")
        assert weeks[0] == date(2031, 3, 1) and len(weeks) == 6
        # June 2031 starts on a Sunday (a weekly off day): that day gets no column of its own
        june = sheet_dates(C, "month", date(2031, 6, 20), 0, "weekly")
        assert june == [date(2031, 6, 2), date(2031, 6, 9), date(2031, 6, 16), date(2031, 6, 23), date(2031, 6, 30)]
        assert sheet_dates(C, "custom", date(2031, 3, 15), 3, "monthly") == [date(2031, 3, 1), date(2031, 4, 1),
                                                                            date(2031, 5, 1)]
    finally:
        C.db.close()
