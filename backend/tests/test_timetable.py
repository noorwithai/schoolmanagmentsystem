"""Phase 6: bell schedule, allocations, clash-free generation, manual editing, teacher view,
substitutions and printing."""
from __future__ import annotations

import uuid
from collections import Counter
from datetime import timedelta

from tests.conftest import TODAY
from tests.test_staff import employee, linked_teacher

API = "/api/v1"


def _subjects(client, admin, class_id: int, n: int) -> list[int]:
    ids = []
    for _ in range(n):
        code = f"T{uuid.uuid4().hex[:6]}"
        r = client.post(f"{API}/subjects", headers=admin, json={"name": f"Subject {code}", "code": code})
        ids.append(r.json()["id"])
    assert client.put(f"{API}/classes/{class_id}/subjects", headers=admin, json={"subject_ids": ids}).status_code == 204
    return ids


def test_bell_schedule(client, admin):
    s = client.get(f"{API}/timetable/settings", headers=admin).json()
    kinds = Counter(b["kind"] for b in s["bell"])
    assert kinds["period"] == 8 and kinds["assembly"] == 1 and kinds["break"] == 1  # default created at start-up
    assert s["working_days"] == [0, 1, 2, 3, 4, 5]
    prev = client.post(f"{API}/timetable/bell/preview", headers=admin, json={
        "start": "07:45", "assembly_minutes": 10, "period_minutes": 40, "periods": 6, "break_after": 3,
        "break_minutes": 20}).json()
    assert [p["kind"] for p in prev] == ["assembly", "period", "period", "period", "break", "period", "period", "period"]
    assert prev[0]["start_time"] == "07:45" and prev[-1]["end_time"] == "12:15"
    bad = [{"label": "P1", "kind": "period", "start_time": "08:00", "end_time": "08:40"},
           {"label": "P2", "kind": "period", "start_time": "08:30", "end_time": "09:10"}]
    r = client.put(f"{API}/timetable/bell", headers=admin, json=bad)
    assert r.status_code == 422 and "before the previous" in r.json()["detail"]
    # saving the same schedule back (ids kept) is accepted
    same = [{k: b[k] for k in ("id", "label", "kind", "start_time", "end_time")} for b in s["bell"]]
    assert client.put(f"{API}/timetable/bell", headers=admin, json=same).status_code == 200


def test_generate_is_clash_free_and_respects_locks(client, admin, make):
    s1, s2 = make.section("Class 4", "A"), make.section("Class 5", "A")
    subj4 = _subjects(client, admin, s1["class_id"], 6)
    subj5 = _subjects(client, admin, s2["class_id"], 6)
    teachers = [employee(client, admin) for _ in range(4)]
    room = client.post(f"{API}/timetable/rooms", headers=admin, json={"name": f"Lab-{uuid.uuid4().hex[:4]}",
                                                                     "kind": "lab", "capacity": 30}).json()
    # one shared teacher teaches in both sections, and both use the lab for one subject
    alloc4 = [{"subject_id": s, "employee_id": teachers[i % 3]["id"], "periods_per_week": 8} for i, s in enumerate(subj4)]
    alloc5 = [{"subject_id": s, "employee_id": teachers[(i % 3) + 1]["id"], "periods_per_week": 8} for i, s in enumerate(subj5)]
    alloc4[0]["room_id"] = alloc5[0]["room_id"] = room["id"]
    for sec, al in ((s1, alloc4), (s2, alloc5)):
        r = client.put(f"{API}/timetable/allocations/{sec['id']}", headers=admin, json=al)
        assert r.status_code == 200 and r.json()["total"] == 48 and r.json()["warning"] is None
    settings = client.get(f"{API}/timetable/settings", headers=admin).json()
    period = next(b for b in settings["bell"] if b["kind"] == "period")
    brk = next(b for b in settings["bell"] if b["kind"] == "break")
    # a lesson placed by hand and locked survives generation
    r = client.put(f"{API}/timetable/cell", headers=admin, json={
        "section_id": s1["id"], "weekday": 0, "period_id": period["id"], "subject_id": subj4[1],
        "employee_id": teachers[1]["id"], "locked": True})
    assert r.status_code == 200, r.text
    assert client.put(f"{API}/timetable/cell", headers=admin, json={
        "section_id": s1["id"], "weekday": 0, "period_id": brk["id"], "subject_id": subj4[1]}).status_code == 422
    r = client.post(f"{API}/timetable/generate", headers=admin, json={"section_ids": [s1["id"], s2["id"]]})
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["kept"] == 1
    entries = client.get(f"{API}/timetable/grid?section_id={s1['id']}", headers=admin).json()["entries"] + \
        client.get(f"{API}/timetable/grid?section_id={s2['id']}", headers=admin).json()["entries"]
    assert len(entries) == res["placed"] + res["kept"]
    assert sum(u["periods"] for u in res["unplaced"]) + len(entries) == 96
    # no teacher, room or section is ever in two places at once
    for key in ("employee_id", "room_id", "section_id"):
        slots = Counter((e[key], e["weekday"], e["period_id"]) for e in entries if e[key])
        assert max(slots.values()) == 1, key
    locked = [e for e in entries if e["locked"]]
    assert len(locked) == 1 and locked[0]["weekday"] == 0 and locked[0]["period_id"] == period["id"]
    # at most two periods of a subject per day
    per_day = Counter((e["section_id"], e["subject_id"], e["weekday"]) for e in entries)
    assert max(per_day.values()) <= 2
    # a manual edit that would double-book a teacher is refused with the reason
    busy = next(e for e in entries if e["section_id"] == s2["id"] and e["employee_id"])
    r = client.put(f"{API}/timetable/cell", headers=admin, json={
        "section_id": s1["id"], "weekday": busy["weekday"], "period_id": busy["period_id"],
        "subject_id": subj4[2], "employee_id": busy["employee_id"]})
    assert r.status_code == 409 and "already teaches" in r.json()["detail"]
    # teacher view, overview and printing
    tv = client.get(f"{API}/timetable/grid?employee_id={teachers[1]['id']}", headers=admin).json()["entries"]
    assert tv and all(e["employee_id"] == teachers[1]["id"] for e in tv)
    ov = {s["id"]: s for s in client.get(f"{API}/timetable/overview", headers=admin).json()["sections"]}
    assert ov[s1["id"]]["allocated"] == 48
    for kind, ids in (("class", s1["id"]), ("teacher", teachers[0]["id"]), ("room", room["id"])):
        r = client.get(f"{API}/timetable/pdf?kind={kind}&ids={ids}", headers=admin)
        assert r.status_code == 200 and r.content.startswith(b"%PDF"), kind
    # clearing keeps locked lessons unless asked
    assert client.post(f"{API}/timetable/clear", headers=admin, json={"section_ids": [s1["id"]]}).json()["removed"] == \
        len([e for e in entries if e["section_id"] == s1["id"]]) - 1
    assert client.delete(f"{API}/timetable/rooms/{room['id']}", headers=admin).status_code == 409


def test_suggested_allocations_and_teacher_scope(client, admin, make):
    sec = make.section("Class 2", "A")
    subj = _subjects(client, admin, sec["class_id"], 5)
    emp, user, th = linked_teacher(client, admin, make)
    assert client.post(f"{API}/teacher-assignments", headers=admin, json={
        "employee_id": emp["id"], "section_id": sec["id"], "subject_id": subj[0]}).status_code == 201
    assert client.post(f"{API}/timetable/allocations/suggest", headers=admin,
                       json={"section_ids": [sec["id"]]}).json()["added"] == 5
    al = client.get(f"{API}/timetable/allocations?section_id={sec['id']}", headers=admin).json()["items"]
    assert sum(a["periods_per_week"] for a in al) <= 48
    assert next(a for a in al if a["subject_id"] == subj[0])["employee_id"] == emp["id"]
    assert client.post(f"{API}/timetable/generate", headers=admin, json={"section_ids": [sec["id"]]}).status_code == 200
    mine = client.get(f"{API}/timetable/mine", headers=th).json()
    assert mine["employee"]["id"] == emp["id"] and mine["entries"]
    # teachers can view but not change the timetable
    assert client.post(f"{API}/timetable/generate", headers=th, json={"section_ids": [sec["id"]]}).status_code == 403


def test_substitutions(client, admin, make):
    sec = make.section("Class 8", "A")
    subj = _subjects(client, admin, sec["class_id"], 1)
    absent, sub, busy = (employee(client, admin) for _ in range(3))
    day = TODAY + timedelta(days=7 - TODAY.weekday() + 21)  # a Monday a few weeks ahead
    bell = client.get(f"{API}/timetable/settings", headers=admin).json()["bell"]
    p1 = next(b for b in bell if b["kind"] == "period")
    entry = client.put(f"{API}/timetable/cell", headers=admin, json={
        "section_id": sec["id"], "weekday": 0, "period_id": p1["id"], "subject_id": subj[0],
        "employee_id": absent["id"]}).json()
    entry_id = next(e["id"] for e in entry if e["period_id"] == p1["id"] and e["weekday"] == 0)
    other = make.section("Class 8", "B") if any(s["name"] == "B" for c in make.classes() if c["name"] == "Class 8"
                                                 for s in c["sections"]) else make.section("Class 10", "A")
    client.put(f"{API}/timetable/cell", headers=admin, json={
        "section_id": other["id"], "weekday": 0, "period_id": p1["id"], "subject_id": subj[0], "employee_id": busy["id"]})
    t = {x["code"]: x for x in client.get(f"{API}/leave-types", headers=admin).json()}
    a = client.post(f"{API}/leave", headers=admin, json={"employee_id": absent["id"], "leave_type_id": t["SL"]["id"],
                                                         "start_date": str(day), "end_date": str(day), "reason": "Unwell"}).json()
    assert client.post(f"{API}/leave/{a['id']}/approve", headers=admin, json={}).status_code == 200
    board = client.get(f"{API}/timetable/substitutions?on={day}", headers=admin).json()
    row = next(p for p in board["periods"] if p["entry_id"] == entry_id)
    free = {f["id"] for f in row["free_teachers"]}
    assert sub["id"] in free and busy["id"] not in free and absent["id"] not in free
    bad = client.post(f"{API}/timetable/substitutions", headers=admin, json={
        "on_date": str(day), "entry_id": entry_id, "substitute_id": busy["id"]})
    assert bad.status_code == 409
    r = client.post(f"{API}/timetable/substitutions", headers=admin, json={
        "on_date": str(day), "entry_id": entry_id, "substitute_id": sub["id"], "reason": "Leave"})
    assert r.status_code == 201, r.text
    board = client.get(f"{API}/timetable/substitutions?on={day}", headers=admin).json()
    assert next(p for p in board["periods"] if p["entry_id"] == entry_id)["substitute_id"] == sub["id"]
    pdf = client.get(f"{API}/timetable/substitutions/pdf?on={day}", headers=admin)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert client.get(f"{API}/timetable/substitutions?on={day + timedelta(days=6)}",
                      headers=admin).json()["working_day"] is False  # Sunday
