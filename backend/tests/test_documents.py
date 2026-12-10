"""Phase 5: certificates, ID cards, templates, verification, other printable documents."""
from __future__ import annotations

import re
from datetime import date, timedelta

from app.services.documents import date_in_words, render
from tests.conftest import TODAY

API = "/api/v1"


def test_wording_helpers():
    assert date_in_words(date(2016, 5, 10)) == "Tenth May Two Thousand Sixteen"
    assert date_in_words(date(2019, 11, 23)) == "Twenty-Third November Two Thousand Nineteen"
    assert date_in_words(date(2012, 2, 1)) == "First February Two Thousand Twelve"
    # templates may only use plain names; attribute or index access never reaches Python objects
    out = render("{student_name} {student_name.__class__} {x[0]} {unknown}", {"student_name": "Ali"})
    assert out.startswith("Ali ") and "class" not in out and "{unknown}" in out
    # a missing father's name drops the relation clause rather than printing "daughter of ,"
    body = "This is to certify that {n}, {son_daughter} of {father_name}, CNIC No. 1, has served."
    assert render(body, {"n": "Sana", "son_daughter": "daughter", "father_name": ""}) == \
        "This is to certify that Sana, CNIC No. 1, has served."
    assert "daughter of Ali," in render(body, {"n": "Sana", "son_daughter": "daughter", "father_name": "Ali"})
    assert render("Left for a reason of the son.", {}) == "Left for a reason of the son."


def test_templates_validation_and_reset(client, admin):
    data = client.get(f"{API}/documents/templates", headers=admin).json()
    assert [t["doc_type"] for t in data["templates"]] == ["slc", "character", "bonafide", "experience"]
    assert "student_name" in data["placeholders"]["student"]
    bona = next(t for t in data["templates"] if t["doc_type"] == "bonafide")
    bad = {**bona, "body": "This certifies {student_name} and {salary} for some purpose today."}
    r = client.put(f"{API}/documents/templates/bonafide", headers=admin, json=bad)
    assert r.status_code == 422 and "{salary}" in r.json()["detail"]
    r = client.put(f"{API}/documents/templates/bonafide", headers=admin,
                   json={**bona, "body": "Certified that {student_name} studies in {class_name} at {school_name}.",
                         "orientation": "landscape"})
    assert r.status_code == 200 and r.json()["is_default"] is False
    r = client.post(f"{API}/documents/templates/bonafide/reset", headers=admin)
    assert r.json()["is_default"] is True
    client.put(f"{API}/documents/templates/bonafide", headers=admin, json={**r.json(), "orientation": "portrait"})


def test_bonafide_issue_reprint_verify_revoke(client, admin, make):
    sec = make.section("Class 2")
    st = make.student(sec["id"], gender="female")
    body = {"doc_type": "bonafide", "student_id": st["id"], "purpose": "passport application"}
    pv = client.post(f"{API}/documents/certificates/preview", headers=admin, json=body).json()
    assert "daughter of" in pv["body"] and "passport application" in pv["body"] and "{" not in pv["body"]
    r = client.post(f"{API}/documents/certificates", headers=admin, json=body)
    assert r.status_code == 201, r.text
    doc = r.json()
    assert re.fullmatch(rf"BON-{TODAY.year}-\d{{4}}", doc["serial_no"])
    r2 = client.post(f"{API}/documents/certificates", headers=admin, json=body).json()
    assert int(r2["serial_no"][-4:]) == int(doc["serial_no"][-4:]) + 1  # serial numbers never repeat
    for _ in range(2):
        p = client.get(f"{API}/documents/issued/{doc['id']}/pdf", headers=admin)
        assert p.status_code == 200 and p.content[:4] == b"%PDF"
    lst = client.get(f"{API}/documents/issued?q={doc['serial_no']}", headers=admin).json()
    assert lst["total"] == 1 and lst["items"][0]["print_count"] == 2
    v = client.get(f"{API}/verify/{doc['verification_code']}").json()
    assert v["status"] == "valid" and v["serial_no"] == doc["serial_no"] and v["name"] == st["full_name"]
    # a receptionist can print but not revoke; revoking needs a reason
    _, rh = make.user("receptionist")
    assert client.post(f"{API}/documents/issued/{doc['id']}/revoke", headers=rh, json={"reason": "Wrong"}).status_code == 403
    assert client.post(f"{API}/documents/issued/{doc['id']}/revoke", headers=admin, json={"reason": ""}).status_code == 422
    r = client.post(f"{API}/documents/issued/{doc['id']}/revoke", headers=admin, json={"reason": "Issued in error"})
    assert r.json()["status"] == "revoked"
    v = client.get(f"{API}/verify/{doc['verification_code']}").json()
    assert v["status"] == "revoked" and v["revoked_reason"] == "Issued in error"
    assert client.post(f"{API}/documents/issued/{doc['id']}/revoke", headers=admin,
                       json={"reason": "Again"}).status_code == 409


def test_slc_rules(client, admin, make):
    sec = make.section("Class 9")
    st = make.student(sec["id"])
    body = {"doc_type": "slc", "student_id": st["id"], "conduct": "very good"}
    assert client.post(f"{API}/documents/certificates", headers=admin, json=body).status_code == 409  # still on roll
    r = client.post(f"{API}/students/{st['id']}/withdraw", headers=admin,
                    json={"leaving_date": TODAY.isoformat(), "reason": "Family relocation", "issue_slc": True})
    assert r.status_code == 200, r.text
    slc_no = client.get(f"{API}/students/{st['id']}", headers=admin).json()["slc_no"]
    assert slc_no
    r = client.post(f"{API}/documents/certificates", headers=admin, json=body)
    assert r.status_code == 201, r.text
    assert r.json()["serial_no"] == slc_no
    pv = client.post(f"{API}/documents/certificates/preview", headers=admin, json=body).json()
    assert "Family relocation" in pv["body"] and "very good" in pv["body"]
    # one valid SLC per student; the bonafide certificate is only for students on the roll
    assert client.post(f"{API}/documents/certificates", headers=admin, json=body).status_code == 409
    assert client.post(f"{API}/documents/certificates", headers=admin,
                       json={"doc_type": "bonafide", "student_id": st["id"]}).status_code == 409
    client.post(f"{API}/documents/issued/{r.json()['id']}/revoke", headers=admin, json={"reason": "Spelling mistake"})
    again = client.post(f"{API}/documents/certificates", headers=admin, json=body)
    assert again.status_code == 201 and again.json()["serial_no"].startswith(f"{slc_no}-R")


def test_id_cards_reuse_serials(client, admin, make):
    sec = make.section("Class 10")
    a, b = make.student(sec["id"]), make.student(sec["id"])
    r = client.get(f"{API}/documents/id-cards/students?section_id={sec['id']}", headers=admin)
    assert r.status_code == 200 and r.content[:4] == b"%PDF"
    first = client.get(f"{API}/documents/issued?doc_type=student_id_card&subject_type=student&subject_id={a['id']}",
                       headers=admin).json()
    assert first["total"] == 1
    client.get(f"{API}/documents/id-cards/students?student_ids={a['id']},{b['id']}", headers=admin)
    again = client.get(f"{API}/documents/issued?doc_type=student_id_card&subject_type=student&subject_id={a['id']}",
                       headers=admin).json()
    assert again["total"] == 1 and again["items"][0]["print_count"] == 2
    emp = client.post(f"{API}/employees", headers=admin, json={
        "full_name": "Fictional Clerk", "father_name": "Fictional Father", "gender": "male",
        "designation": "Clerk", "joining_date": (TODAY - timedelta(days=800)).isoformat()}).json()
    r = client.get(f"{API}/documents/id-cards/employees?employee_ids={emp['id']}", headers=admin)
    assert r.status_code == 200 and r.content[:4] == b"%PDF"
    r = client.post(f"{API}/documents/certificates", headers=admin,
                    json={"doc_type": "experience", "employee_id": emp["id"], "conduct": "excellent"})
    assert r.status_code == 201
    pv = client.post(f"{API}/documents/certificates/preview", headers=admin,
                     json={"doc_type": "experience", "employee_id": emp["id"]}).json()
    assert "2 years" in pv["body"] and "Clerk" in pv["body"]
    # a class teacher cannot print staff cards
    _, th = make.user("class_teacher")
    assert client.get(f"{API}/documents/id-cards/employees?all_active=true", headers=th).status_code == 403


def test_forms_notices_letters(client, admin, make):
    sec = make.section("Class 1")
    st = make.student(sec["id"])
    for url in ("/documents/admission-form", f"/documents/admission-form?student_id={st['id']}",
                f"/documents/ptm-notice?section_id={sec['id']}&meeting_date={(TODAY + timedelta(days=3)).isoformat()}"
                "&time_text=10:00 am&venue=School hall"):
        r = client.get(API + url, headers=admin)
        assert r.status_code == 200 and r.content[:4] == b"%PDF", url
    assert client.get(f"{API}/documents/ptm-notice?section_id={sec['id']}&meeting_date=2001-01-01"
                      "&time_text=10am&venue=Hall", headers=admin).status_code == 422
    for body in ({}, {"ref_no": "SMS/1", "to": "The Director\nEducation Office", "subject": "Annual function",
                      "body": "Respected Sir,\n\nWe invite you.\n\nRegards"}):
        r = client.post(f"{API}/documents/letter", headers=admin, json=body)
        assert r.status_code == 200 and r.content[:4] == b"%PDF"
