"""Parent portal: a parent sees their own children and nothing else."""
from __future__ import annotations

import uuid
from datetime import date

from conftest import login

TODAY = date.today()
PERIOD = TODAY.strftime("%Y-%m")


def _family(client, admin, make, n_children: int = 2):
    """A guardian with n children (in different classes) and their parent sign-in."""
    phone = "0300-" + uuid.uuid4().hex[:7].translate(str.maketrans("abcdef", "123456"))
    g = {"full_name": f"Parent {uuid.uuid4().hex[:5]}", "phone": phone, "relation": "Father"}
    kids = [make.student(make.section(name)["id"], guardian=g) for name in ("Class 2", "Class 6")[:n_children]]
    gid = client.get(f"/api/v1/students/{kids[0]['id']}", headers=admin).json()["guardians"][0]["id"]
    r = client.post(f"/api/v1/portal-accounts/{gid}", headers=admin, json={})
    assert r.status_code == 201, r.text
    acc = r.json()
    return gid, kids, acc, login(client, acc["account"]["username"], acc["temporary_password"])


def test_parent_sees_only_own_children(client, admin, make):
    _, kids, acc, h = _family(client, admin, make)
    assert acc["account"]["must_change_password"] is True
    _, other_kids, _, other_h = _family(client, admin, make, 1)
    stranger = make.student(make.section("Class 3")["id"])

    me = client.get("/api/v1/portal/me", headers=h).json()
    assert sorted(c["id"] for c in me["children"]) == sorted(k["id"] for k in kids)
    assert me["must_change_password"] is True
    assert {c["class_name"] for c in me["children"]} == {"Class 2 A", "Class 6 A"}

    for sid in (other_kids[0]["id"], stranger["id"], 999999):
        for path in ("attendance", "fees", "results", "homework", "timetable", "transport", "library"):
            assert client.get(f"/api/v1/portal/children/{sid}/{path}", headers=h).status_code == 404, (sid, path)
    # the other parent cannot see these children either
    assert client.get(f"/api/v1/portal/children/{kids[0]['id']}/fees", headers=other_h).status_code == 404

    # parents cannot use any staff screen
    for path in ("/api/v1/students", f"/api/v1/students/{kids[0]['id']}", "/api/v1/fees/invoices",
                 "/api/v1/users", "/api/v1/dashboard/summary"):
        assert client.get(path, headers=h).status_code in (403, 404), path
    # staff without portal.view cannot use the portal; the super admin may, but has no children there
    _, teacher = make.user("class_teacher")
    assert client.get("/api/v1/portal/me", headers=teacher).status_code == 403
    assert client.get("/api/v1/portal/me", headers=admin).json()["children"] == []


def test_attendance_fees_and_vouchers(client, admin, make):
    _, kids, _, h = _family(client, admin, make, 1)
    kid = kids[0]
    sec_id = client.get(f"/api/v1/students/{kid['id']}", headers=admin).json()["section_id"]
    r = client.post("/api/v1/attendance/students", headers=admin, json={
        "section_id": sec_id, "date": TODAY.isoformat(), "records": [{"student_id": kid["id"], "status": "absent"}]})
    assert r.status_code in (200, 201), r.text

    att = client.get(f"/api/v1/portal/children/{kid['id']}/attendance?month={PERIOD}", headers=h).json()
    assert [d["status"] for d in att["days"]] == ["absent"]
    assert att["summary"]["percentage"] == 0.0
    me = client.get("/api/v1/portal/me", headers=h).json()
    assert me["children"][0]["today"] == "absent"

    heads = {x["code"]: x for x in client.get("/api/v1/fees/heads", headers=admin).json()}
    classes = {c["name"]: c for c in client.get("/api/v1/classes", headers=admin).json()}
    client.put("/api/v1/fees/structures", headers=admin, json={
        "class_id": classes["Class 2"]["id"], "lines": [{"fee_head_id": heads["TUITION"]["id"], "amount": "3000"}]})
    client.post("/api/v1/fees/invoices/generate", headers=admin, json={"period": PERIOD, "student_ids": [kid["id"]]})
    client.post("/api/v1/fees/payments", headers=admin, json={
        "student_id": kid["id"], "amount": "1000", "method": "cash", "idempotency_key": uuid.uuid4().hex})

    f = client.get(f"/api/v1/portal/children/{kid['id']}/fees", headers=h).json()
    assert f["total_due"] == "2000.00"
    inv = f["invoices"][0]
    assert inv["status"] == "partial" and inv["balance"] == "2000.00"
    assert len(f["payments"]) == 1
    r = client.get(f"/api/v1/portal/children/{kid['id']}/fees/{inv['id']}/voucher.pdf", headers=h)
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    r = client.get(f"/api/v1/portal/children/{kid['id']}/fees/receipts/{f['payments'][0]['id']}.pdf", headers=h)
    assert r.status_code == 200 and r.content.startswith(b"%PDF")

    # another family's voucher through this child's path is refused
    _, other, _, _ = _family(client, admin, make, 1)
    client.post("/api/v1/fees/invoices/generate", headers=admin, json={"period": PERIOD, "student_ids": [other[0]["id"]]})
    other_inv = client.get(f"/api/v1/fees/invoices?student_id={other[0]['id']}", headers=admin).json()["items"][0]
    assert client.get(f"/api/v1/portal/children/{kid['id']}/fees/{other_inv['id']}/voucher.pdf",
                      headers=h).status_code == 404


def test_homework_and_calendar(client, admin, make):
    _, kids, _, h = _family(client, admin, make, 1)
    kid = kids[0]
    sec_id = client.get(f"/api/v1/students/{kid['id']}", headers=admin).json()["section_id"]
    r = client.post("/api/v1/homework", headers=admin, json={
        "section_id": sec_id, "title": "Read chapter 3", "details": "Pages 20-24", "assigned_on": TODAY.isoformat()})
    assert r.status_code == 201, r.text
    hw = client.get(f"/api/v1/portal/children/{kid['id']}/homework", headers=h).json()
    assert [x["title"] for x in hw] == ["Read chapter 3"]
    assert client.get("/api/v1/portal/calendar", headers=h).status_code == 200
    assert client.get(f"/api/v1/portal/children/{kid['id']}/timetable", headers=h).json()["entries"] == []
    assert client.get(f"/api/v1/portal/children/{kid['id']}/transport", headers=h).json() is None
    assert client.get(f"/api/v1/portal/children/{kid['id']}/library", headers=h).json() == []
    assert client.get(f"/api/v1/portal/children/{kid['id']}/results", headers=h).json() == []


def test_account_reset_and_disable(client, admin, make):
    gid, _, acc, h = _family(client, admin, make, 1)
    first_pw = acc["temporary_password"]
    # a teacher may not create parent sign-ins
    _, teacher = make.user("class_teacher")
    assert client.post(f"/api/v1/portal-accounts/{gid}", headers=teacher, json={}).status_code == 403

    again = client.post(f"/api/v1/portal-accounts/{gid}", headers=admin, json={}).json()
    assert again["account"]["username"] == acc["account"]["username"]
    assert again["temporary_password"] != first_pw
    # the old password and the old session stop working
    assert client.get("/api/v1/portal/me", headers=h).status_code == 401
    assert client.post("/api/v1/auth/login", json={"username": acc["account"]["username"],
                                                   "password": first_pw}).status_code == 401
    h2 = login(client, acc["account"]["username"], again["temporary_password"])
    assert client.get("/api/v1/portal/me", headers=h2).status_code == 200

    assert client.delete(f"/api/v1/portal-accounts/{gid}", headers=admin).status_code == 204
    assert client.get("/api/v1/portal/me", headers=h2).status_code == 401
    assert client.get(f"/api/v1/portal-accounts/{gid}", headers=admin).json()["account"]["is_active"] is False
