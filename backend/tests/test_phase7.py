"""Phase 7: library (circulation, fines posted to accounts once), transport (capacity, one route
per student, transport fee on vouchers, vehicle expenses), inventory (locked running stock,
average cost, paid purchases) and the communication centre (broadcasts, dispatcher, settings)."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select

from app.core.database import SessionLocal
from app.models import FeeHead, FeeInvoice, FinanceCategory, FinanceEntry, OutboxMessage
from app.services import dispatcher
from tests.conftest import TODAY
from tests.test_staff import employee

API = "/api/v1"


def _posted(source_type: str, source_id: int) -> list[FinanceEntry]:
    with SessionLocal() as db:
        return list(db.scalars(select(FinanceEntry).where(FinanceEntry.source_type == source_type,
                                                          FinanceEntry.source_id == source_id)))


# ---------------------------------------------------------------- library
def test_library_circulation_fines_and_accounts(client, admin, make):
    sec = make.section("Class 4", "A")
    a = make.student(sec["id"], parent_phone="03001112233")
    b = make.student(sec["id"])
    assert client.post(f"{API}/library/books", headers=admin, json={"title": "Bad", "isbn": "9780306406150"}).status_code == 422
    r = client.post(f"{API}/library/books", headers=admin, json={
        "title": "Science for Class 4", "author": "PTB", "isbn": "978-0-306-40615-7", "price": "450",
        "copies": {"count": 3}})
    assert r.status_code == 201, r.text
    book = r.json()
    assert book["isbn"] == "9780306406157" and book["copies_total"] == 3 and book["copies_available"] == 3
    assert client.post(f"{API}/library/books", headers=admin, json={"title": "Dup", "isbn": "9780306406157"}).status_code == 409
    copies = client.get(f"{API}/library/books/{book['id']}", headers=admin).json()["copies"]
    acc = [c["accession_no"] for c in copies]
    # explicit accession numbers must be unique
    assert client.post(f"{API}/library/books/{book['id']}/copies", headers=admin,
                       json={"accession_nos": [acc[0]]}).status_code == 409

    # issue 20 days ago -> due 14 days later -> 6 days overdue
    issued = str(TODAY - timedelta(days=20))
    r = client.post(f"{API}/library/loans", headers=admin, json={"accession_no": acc[0], "student_id": a["id"], "issued_on": issued})
    assert r.status_code == 201, r.text
    loan = r.json()
    assert loan["status"] == "overdue" and loan["days_overdue"] == 6 and loan["estimated_fine"] == "30.00"
    # the same copy cannot go out twice; an overdue borrower is blocked unless overridden
    assert client.post(f"{API}/library/loans", headers=admin, json={"accession_no": acc[0], "student_id": b["id"]}).status_code == 409
    assert client.post(f"{API}/library/loans", headers=admin, json={"accession_no": acc[1], "student_id": a["id"]}).status_code == 409
    # an overdue book cannot be renewed
    assert client.post(f"{API}/library/loans/{loan['id']}/renew", headers=admin).status_code == 409

    # overdue reminder: once per loan per day
    q1 = client.post(f"{API}/library/reminders", headers=admin).json()["queued"]
    q2 = client.post(f"{API}/library/reminders", headers=admin).json()["queued"]
    assert q1 >= 1 and q2 == 0

    r = client.post(f"{API}/library/loans/{loan['id']}/return", headers=admin, json={"condition": "fair"})
    assert r.status_code == 200, r.text
    fines = r.json()["fines"]
    assert [(f["kind"], f["amount"], f["days"]) for f in fines] == [("late", "30.00", 6)]
    assert client.post(f"{API}/library/loans/{loan['id']}/return", headers=admin, json={}).status_code == 409
    # unpaid fine blocks the next loan
    assert client.post(f"{API}/library/loans", headers=admin, json={"accession_no": acc[1], "student_id": a["id"]}).status_code == 409
    fine = fines[0]
    r = client.post(f"{API}/library/fines/{fine['id']}/pay", headers=admin, json={"method": "cash"})
    assert r.status_code == 200 and r.json()["status"] == "paid"
    assert client.post(f"{API}/library/fines/{fine['id']}/pay", headers=admin, json={"method": "cash"}).status_code == 409
    posted = _posted("library_fine", fine["id"])
    assert len(posted) == 1 and posted[0].amount_in == Decimal("30.00")
    with SessionLocal() as db:
        assert db.get(FinanceCategory, posted[0].category_id).code == "LIBRARY_FINE"

    # renew within limit, then the limit stops it
    r = client.post(f"{API}/library/loans", headers=admin, json={"accession_no": acc[1], "student_id": a["id"]})
    assert r.status_code == 201, r.text
    l2 = r.json()
    r = client.post(f"{API}/library/loans/{l2['id']}/renew", headers=admin)
    assert r.status_code == 200 and r.json()["renewals"] == 1
    assert client.post(f"{API}/library/loans/{l2['id']}/renew", headers=admin).status_code == 409
    # student limit is 2 by default
    r = client.post(f"{API}/library/loans", headers=admin, json={"accession_no": acc[2], "student_id": a["id"]})
    assert r.status_code == 201
    other = client.post(f"{API}/library/books", headers=admin, json={"title": "Urdu Reader", "copies": {"count": 1}}).json()
    oc = client.get(f"{API}/library/books/{other['id']}", headers=admin).json()["copies"][0]["accession_no"]
    assert client.post(f"{API}/library/loans", headers=admin, json={"accession_no": oc, "student_id": a["id"]}).status_code == 409

    # lost: replacement fine defaults to the book's price; the copy is marked lost
    r = client.post(f"{API}/library/loans/{l2['id']}/lost", headers=admin, json={})
    assert r.status_code == 200
    lost = [f for f in r.json()["fines"] if f["kind"] == "lost"][0]
    assert lost["amount"] == "450.00"
    detail = client.get(f"{API}/library/books/{book['id']}", headers=admin).json()
    assert {c["accession_no"]: c["status"] for c in detail["copies"]}[acc[1]] == "lost"
    # waiving needs library.approve (a librarian has it, a receptionist does not see the library at all)
    _, rec = make.user("receptionist")
    assert client.post(f"{API}/library/fines/{lost['id']}/waive", headers=rec, json={"reason": "Found later"}).status_code == 403
    _, lib = make.user("librarian")
    r = client.post(f"{API}/library/fines/{lost['id']}/waive", headers=lib, json={"reason": "Poor family, approved"})
    assert r.status_code == 200 and r.json()["status"] == "waived"
    assert _posted("library_fine", lost["id"]) == []

    # staff borrower and exports
    emp = employee(client, admin)
    r = client.post(f"{API}/library/loans", headers=lib, json={"accession_no": oc, "employee_id": emp["id"]})
    assert r.status_code == 201 and r.json()["borrower"]["type"] == "employee"
    assert client.get(f"{API}/library/borrowers?q={emp['full_name'][:8]}", headers=lib).json()[0]["open_loans"] == 1
    for path in ("export/catalogue.xlsx", "export/loans.xlsx?status=all"):
        assert client.get(f"{API}/library/{path}", headers=lib).content[:2] == b"PK"
    s = client.get(f"{API}/library/summary", headers=lib).json()
    assert s["issued"] >= 2 and s["copies_by_status"].get("lost", 0) >= 1


# ---------------------------------------------------------------- transport
def test_transport_capacity_fee_and_expenses(client, admin, make):
    sec = make.section("Class 4", "A")
    s1, s2, s3 = (make.student(sec["id"]) for _ in range(3))
    r = client.post(f"{API}/transport/vehicles", headers=admin, json={
        "reg_no": "lea 1234", "vehicle_type": "van", "capacity": 2, "driver_name": "Driver One",
        "driver_cnic": "35202-1234567-1", "fitness_expiry": str(TODAY + timedelta(days=10))})
    assert r.status_code == 201, r.text
    van = r.json()
    assert van["reg_no"] == "LEA 1234" and van["documents"][0]["document"] == "Fitness certificate"
    assert client.post(f"{API}/transport/vehicles", headers=admin, json={"reg_no": "LEA 1234", "capacity": 5}).status_code == 409
    r = client.post(f"{API}/transport/routes", headers=admin, json={
        "name": "Route A – Model Town", "vehicle_id": van["id"], "monthly_fee": "2500", "morning_departure": "06:45",
        "stops": [{"name": "Link Road", "pickup_time": "07:00", "monthly_fee": "3000"}, {"name": "Main Market", "pickup_time": "07:10"}]})
    assert r.status_code == 201, r.text
    route = r.json()
    far, near = route["stops"]
    assert client.post(f"{API}/transport/routes", headers=admin, json={"name": "Bad", "monthly_fee": "1", "morning_departure": "7am"}).status_code == 422

    def assign(st, stop=None, **kw):
        return client.post(f"{API}/transport/assignments", headers=admin, json={
            "student_id": st["id"], "route_id": route["id"], "stop_id": stop, "start_date": str(TODAY.replace(day=1)), **kw})

    r = assign(s1, far["id"])
    assert r.status_code == 201 and r.json()["monthly_fee"] == "3000.00"  # stop fee overrides the route fee
    assert assign(s1, near["id"]).status_code == 409  # one active route per student
    r = assign(s2, near["id"])
    assert r.json()["monthly_fee"] == "2500.00"
    assert assign(s3).status_code == 409  # van full
    # capacity cannot drop below riders; a stop in use cannot be removed
    assert client.put(f"{API}/transport/vehicles/{van['id']}", headers=admin, json={"reg_no": "LEA 1234", "capacity": 1}).status_code == 409
    assert client.put(f"{API}/transport/routes/{route['id']}", headers=admin, json={
        "name": route["name"], "vehicle_id": van["id"], "monthly_fee": "2500", "stops": [{"id": near["id"], "name": "Main Market"}]}).status_code == 409

    # transport fee appears on the monthly voucher
    period = TODAY.strftime("%Y-%m")
    r = client.post(f"{API}/fees/invoices/generate", headers=admin, json={"period": period, "student_ids": [s1["id"], s3["id"]]})
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 1  # s3 has no transport and Class 4 has no fee structure here
    with SessionLocal() as db:
        inv = db.scalar(select(FeeInvoice).where(FeeInvoice.student_id == s1["id"], FeeInvoice.period == period))
        assert [(db.get(FeeHead, i.fee_head_id).code, i.amount) for i in inv.items] == [("TRANSPORT", Decimal("3000.00"))]

    # change route: the old assignment ends the day before
    r2 = client.post(f"{API}/transport/routes", headers=admin, json={"name": "Route B", "monthly_fee": "1800"}).json()
    a1 = client.get(f"{API}/transport/assignments?route_id={route['id']}", headers=admin).json()["items"]
    a1 = [x for x in a1 if x["student_id"] == s1["id"]][0]
    r = client.post(f"{API}/transport/assignments/{a1['id']}/change", headers=admin,
                    json={"route_id": r2["id"], "on": str(TODAY + timedelta(days=1))})
    assert r.status_code == 200 and r.json()["route"] == "Route B" and r.json()["monthly_fee"] == "1800.00"
    hist = client.get(f"{API}/transport/students/{s1['id']}", headers=admin).json()
    assert [h["status"] for h in hist] == ["active", "ended"]
    assert assign(s3).status_code == 201  # a seat is free again

    # vehicle expense posts to accounts; cancelling reverses it
    accounts = client.get(f"{API}/finance/accounts", headers=admin).json()
    cash = [x for x in (accounts["items"] if isinstance(accounts, dict) else accounts) if x["code"] == "CASH"][0]
    r = client.post(f"{API}/transport/expenses", headers=admin, json={
        "vehicle_id": van["id"], "expense_date": str(TODAY), "kind": "fuel", "description": "Diesel", "amount": "6000",
        "litres": "20", "account_id": cash["id"]})
    assert r.status_code == 201, r.text
    exp = r.json()
    assert len(_posted("vehicle_expense", exp["id"])) == 1
    r = client.post(f"{API}/transport/expenses/{exp['id']}/cancel", headers=admin, json={"reason": "Entered twice"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert [e.status for e in _posted("vehicle_expense", exp["id"])] == ["reversed"]

    # printouts and summary
    assert client.get(f"{API}/transport/riders.pdf?route_id={route['id']}", headers=admin).content.startswith(b"%PDF")
    assert client.get(f"{API}/transport/riders.xlsx", headers=admin).content[:2] == b"PK"
    s = client.get(f"{API}/transport/summary", headers=admin).json()
    assert s["riders"] >= 3 and any(x["reg_no"] == "LEA 1234" for x in s["expiring"])


# ---------------------------------------------------------------- inventory
def test_inventory_stock_cost_and_purchase(client, admin, make):
    cats = client.get(f"{API}/inventory/categories", headers=admin).json()
    stationery = [c for c in cats if c["name"] == "Stationery"][0]
    r = client.post(f"{API}/inventory/items", headers=admin, json={
        "name": "A4 paper ream", "category_id": stationery["id"], "unit": "ream", "reorder_level": "8",
        "opening_quantity": "10", "opening_unit_cost": "50"})
    assert r.status_code == 201, r.text
    item = r.json()
    assert item["code"].startswith("ITM-") and item["quantity"] == "10.00" and item["avg_cost"] == "50.00"
    emp = employee(client, admin)

    def move(**kw):
        return client.post(f"{API}/inventory/movements", headers=admin, json={"item_id": item["id"], **kw})

    r = move(reason="issue", quantity="4", issued_to_type="employee", employee_id=emp["id"])
    assert r.status_code == 201 and r.json()["balance_after"] == "6.00" and r.json()["issued_to"] == emp["full_name"]
    assert move(reason="issue", quantity="7", issued_to_type="other", issued_to="Office").status_code == 409
    assert move(reason="issue", quantity="1").status_code == 422  # must say who receives it
    assert move(reason="damaged", quantity="1").status_code == 422  # write-off needs a reason
    got = client.get(f"{API}/inventory/items?low=true", headers=admin).json()["items"]
    assert any(i["id"] == item["id"] for i in got)

    accounts = client.get(f"{API}/finance/accounts", headers=admin).json()
    cash = [x for x in (accounts["items"] if isinstance(accounts, dict) else accounts) if x["code"] == "CASH"][0]
    r = move(reason="purchase", quantity="10", unit_cost="80", supplier="City Stationers", account_id=cash["id"])
    assert r.status_code == 201, r.text
    purchase = r.json()
    posted = _posted("inventory_purchase", purchase["id"])
    assert len(posted) == 1 and posted[0].amount_out == Decimal("800.00")
    detail = client.get(f"{API}/inventory/items/{item['id']}", headers=admin).json()
    assert detail["quantity"] == "16.00" and detail["avg_cost"] == "68.75" and not detail["low"]
    # stock count: counted 15 -> adjustment of -1
    r = move(reason="count", quantity="15", notes="Annual stock count")
    assert r.status_code == 201 and r.json()["quantity"] == "-1.00"
    assert move(reason="count", quantity="15", notes="again").status_code == 422
    # account payment only for purchases
    assert move(reason="donation", quantity="1", unit_cost="10", account_id=cash["id"]).status_code == 422
    # a store keeper without finance rights cannot pay from an account
    _, keeper = make.user("store_keeper")
    assert client.post(f"{API}/inventory/movements", headers=keeper, json={
        "item_id": item["id"], "reason": "purchase", "quantity": "1", "unit_cost": "70", "account_id": cash["id"]}).status_code == 403
    assert client.post(f"{API}/inventory/movements", headers=keeper, json={
        "item_id": item["id"], "reason": "purchase", "quantity": "1", "unit_cost": "70"}).status_code == 201
    # cannot deactivate while stock remains
    assert client.put(f"{API}/inventory/items/{item['id']}", headers=admin, json={
        "name": "A4 paper ream", "unit": "ream", "is_active": False}).status_code == 409
    assert client.get(f"{API}/inventory/count-sheet.pdf", headers=keeper).content.startswith(b"%PDF")
    assert client.get(f"{API}/inventory/export/stock.xlsx", headers=keeper).content[:2] == b"PK"
    assert client.get(f"{API}/inventory/export/movements.xlsx?date_from={TODAY}&date_to={TODAY}", headers=keeper).content[:2] == b"PK"
    assert Decimal(client.get(f"{API}/inventory/summary", headers=keeper).json()["stock_value"]) > 0


# ---------------------------------------------------------------- communication
def test_broadcast_templates_settings_and_dispatcher(client, admin, make):
    sec = make.section("Class 5", "A")
    # two siblings share one parent phone: a general notice reaches the parent once
    make.student(sec["id"], parent_phone="03211234567")
    make.student(sec["id"], parent_phone="03211234567")
    make.student(sec["id"], parent_phone="03337654321")
    body = {"audience": {"type": "sections", "ids": [sec["id"]]}, "body": "School closed tomorrow. {school_name}"}
    p = client.post(f"{API}/communication/compose/preview", headers=admin, json=body).json()
    assert p["by_channel"] == {"sms": 2} and p["unconfigured"] == ["sms"]
    personal = {**body, "body": "Dear parent of {student_name} ({class_name}): PTM on Saturday."}
    assert client.post(f"{API}/communication/compose/preview", headers=admin, json=personal).json()["count"] == 3
    assert client.post(f"{API}/communication/compose/preview", headers=admin,
                       json={**body, "body": "Hi {nonsense}"}).status_code == 422
    r = client.post(f"{API}/communication/compose", headers=admin, json=personal)
    assert r.status_code == 201 and r.json()["queued"] == 3
    # a receptionist may message a class but not the whole school
    _, rec = make.user("receptionist")
    assert client.post(f"{API}/communication/compose", headers=rec, json={**body, "audience": {"type": "all_students"}}).status_code == 403
    assert client.post(f"{API}/communication/compose", headers=rec, json=body).status_code == 201

    # templates: override with a valid placeholder, reject an unknown one, reset to default
    t = "/communication/templates/absence_alert/en"
    assert client.put(f"{API}{t}", headers=admin, json={"title": "Absent", "body": "{student_name} absent on {date} {foo}"}).status_code == 422
    assert client.put(f"{API}{t}", headers=admin, json={"title": "Absent", "body": "{student_name} was {status} on {date}."}).status_code == 200
    tpl = [x for x in client.get(f"{API}/communication/templates", headers=admin).json()
           if x["code"] == "absence_alert" and x["language"] == "en"][0]
    assert tpl["is_custom"] and tpl["body"].endswith("on {date}.")
    assert client.delete(f"{API}{t}", headers=admin).status_code == 204

    # settings: secrets are never returned; null keeps them
    cfg = {"enabled": False,
           "sms": {"provider": "http", "method": "GET", "url": "https://sms.example.test/send?to={to}&text={message}",
                   "auth_header": "X-Api-Key: secret123"},
           "whatsapp": {"provider": "none"}, "email": {"provider": "none"}}
    r = client.put(f"{API}/communication/settings", headers=admin, json=cfg)
    assert r.status_code == 200, r.text
    assert "secret123" not in r.text and r.json()["sms"]["auth_header_set"] is True
    r = client.put(f"{API}/communication/settings", headers=admin, json={**cfg, "sms": {**cfg["sms"], "auth_header": None}})
    assert r.json()["sms"]["auth_header_set"] is True
    assert client.put(f"{API}/communication/settings", headers=admin, json={
        **cfg, "sms": {"provider": "http", "url": "https://x.test/send"}}).status_code == 422
    assert client.get(f"{API}/communication/settings", headers=rec).status_code == 403
    assert dispatcher.international("0321-1234567", "92") == "923211234567"

    # dispatcher: success, retry with back-off, failure after five attempts, never sent twice
    with SessionLocal() as db:
        cid = db.scalar(select(OutboxMessage.campus_id).where(OutboxMessage.related_type == "broadcast").limit(1))
        ids = list(db.scalars(select(OutboxMessage.id).where(OutboxMessage.campus_id == cid, OutboxMessage.status == "queued")))
        target = [i for i in ids if db.get(OutboxMessage, i).recipient == "03337654321"][0]
        sent: list[int] = []

        def fake(cfg, m):
            if m.id == target:
                raise dispatcher.SendError("Gateway busy")
            sent.append(m.id)
            return f"ref-{m.id}"

        now = datetime.now(UTC)
        r = dispatcher.dispatch_campus(db, cid, now=now, send=fake, limit=10_000, force=True)
        assert r["retry"] == 1 and r["sent"] == len(ids) - 1
        m = db.get(OutboxMessage, target)
        db.refresh(m)
        assert m.status == "queued" and m.attempts == 1 and m.last_error == "Gateway busy"
        # not due yet: nothing is sent again
        again = dispatcher.dispatch_campus(db, cid, now=now, send=fake, limit=10_000, force=True)
        assert again["sent"] == 0 and again["retry"] == 0 and len(sent) == len(ids) - 1
        for k in range(4):
            dispatcher.dispatch_campus(db, cid, now=now + timedelta(hours=2 * (k + 1)), send=fake, force=True)
        db.refresh(m)
        assert m.status == "failed" and m.attempts == 5
        # disabled campus + no injected sender: nothing happens
        assert dispatcher.dispatch_campus(db, cid)["sent"] == 0
    with SessionLocal() as db:
        msg = db.get(OutboxMessage, sent[0])
        assert msg.status == "sent" and msg.provider_ref == f"ref-{msg.id}"

    # bulk actions: retry the failed one, then mark it sent (needs approval rights)
    r = client.post(f"{API}/communication/outbox/bulk", headers=admin, json={"ids": [target], "action": "retry"})
    assert r.json()["changed"] == 1
    assert client.post(f"{API}/communication/outbox/bulk", headers=rec, json={"ids": [target], "action": "mark_sent"}).status_code == 403
    assert client.post(f"{API}/communication/outbox/bulk", headers=admin, json={"ids": [target], "action": "mark_sent"}).json()["changed"] == 1
    assert client.get(f"{API}/communication/outbox/export.xlsx?status=sent", headers=admin).content[:2] == b"PK"
    s = client.get(f"{API}/communication/summary", headers=admin).json()
    assert s["by_status"]["sent"] >= 3 and s["configured"]["sms"] is True


def test_unknown_api_path_is_404_not_the_app_page(client, admin):
    """The built frontend's catch-all must not answer unknown API paths with index.html (HTTP 200)."""
    r = client.get("/api/v1/no-such-endpoint", headers=admin)
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/json")
