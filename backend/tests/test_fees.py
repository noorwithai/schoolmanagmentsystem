"""Financial correctness: no duplicates, exact balances, auditable reversals."""
from __future__ import annotations

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.database import SessionLocal
from app.models import FeeInvoice, FeePayment, FeePaymentAllocation, Student
from app.services import fees as svc
from tests.conftest import TEST_BACKEND

TODAY = date.today()
PERIOD = TODAY.strftime("%Y-%m")


def key() -> str:
    return uuid.uuid4().hex


@pytest.fixture(scope="module")
def fee_setup(client, admin):
    heads = {h["code"]: h for h in client.get("/api/v1/fees/heads", headers=admin).json()}
    classes = {c["name"]: c for c in client.get("/api/v1/classes", headers=admin).json()}
    for name in ("Playgroup", "Class 1"):
        r = client.put("/api/v1/fees/structures", headers=admin, json={
            "class_id": classes[name]["id"],
            "lines": [{"fee_head_id": heads["TUITION"]["id"], "amount": "4000"},
                      {"fee_head_id": heads["COMPUTER"]["id"], "amount": "500"},
                      {"fee_head_id": heads["ADM"]["id"], "amount": "5000"}]})
        assert r.status_code == 200, r.text
    return heads, classes


def _invoice(client, admin, student_id: int, period: str = PERIOD) -> dict:
    items = client.get(f"/api/v1/fees/invoices?student_id={student_id}&period={period}",
                       headers=admin).json()["items"]
    assert len(items) == 1
    return items[0]


def _check_invariant(student_id: int) -> None:
    with SessionLocal() as db:
        ledger = svc.ledger_balance(db, student_id)
        open_total = sum((i.balance for i in db.scalars(select(FeeInvoice).where(
            FeeInvoice.student_id == student_id))), Decimal("0"))
        credit = svc.student_credit(db, student_id)
        assert ledger == open_total - credit, (ledger, open_total, credit)


def test_generation_is_idempotent_and_monthly_only(client, admin, make, fee_setup):
    sec = make.section("Playgroup")
    st = make.student(sec["id"])
    r1 = client.post("/api/v1/fees/invoices/generate", headers=admin,
                     json={"period": PERIOD, "section_ids": [sec["id"]]}).json()
    r2 = client.post("/api/v1/fees/invoices/generate", headers=admin,
                     json={"period": PERIOD, "section_ids": [sec["id"]]}).json()
    assert r1["created"] >= 1 and r2["created"] == 0 and r2["skipped_existing"] >= 1
    inv = _invoice(client, admin, st["id"])
    # admission fee is one-time, so not on the monthly voucher
    assert inv["net_amount"] == "4500.00" and len(inv["items"]) == 2
    _check_invariant(st["id"])


def test_discount_and_sibling_discount(client, admin, make, fee_setup):
    prof = client.get("/api/v1/settings/profile", headers=admin).json()
    prof["sibling_discount_percent"] = 10
    assert client.put("/api/v1/settings/profile", headers=admin, json=prof).status_code == 200
    sec = make.section("Class 1")
    g = {"full_name": "Sibling Father", "phone": "0345-9998887", "cnic": "35202-4444444-4"}
    elder = make.student(sec["id"], guardian=g)
    younger = make.student(sec["id"], guardian=g, discount_percent="20")
    client.post("/api/v1/fees/invoices/generate", headers=admin,
                json={"period": PERIOD, "student_ids": [elder["id"], younger["id"]]})
    assert _invoice(client, admin, elder["id"])["net_amount"] == "4500.00"
    inv = _invoice(client, admin, younger["id"])
    # 20% personal + 10% sibling = 30% on 4500 (both heads discountable)
    assert inv["discount_amount"] == "1350.00" and inv["net_amount"] == "3150.00"
    prof["sibling_discount_percent"] = 0
    client.put("/api/v1/settings/profile", headers=admin, json=prof)


def test_partial_full_advance_and_idempotent_payment(client, admin, make, fee_setup):
    sec = make.section("Class 1")
    st = make.student(sec["id"])
    client.post("/api/v1/fees/invoices/generate", headers=admin,
                json={"period": PERIOD, "student_ids": [st["id"]]})
    k = key()
    pay = {"student_id": st["id"], "amount": "2000", "method": "cash", "idempotency_key": k}
    r1 = client.post("/api/v1/fees/payments", headers=admin, json=pay)
    r2 = client.post("/api/v1/fees/payments", headers=admin, json=pay)
    assert r1.status_code == 201 and r2.json()["duplicate"] is True
    assert r1.json()["receipt_no"] == r2.json()["receipt_no"]
    inv = _invoice(client, admin, st["id"])
    assert inv["status"] == "partial" and inv["balance"] == "2500.00"
    # same key, different amount -> conflict
    assert client.post("/api/v1/fees/payments", headers=admin,
                       json={**pay, "amount": "999"}).status_code == 409
    # overpay: 3000 clears 2500 and leaves 500 advance
    r = client.post("/api/v1/fees/payments", headers=admin, json={
        "student_id": st["id"], "amount": "3000", "method": "easypaisa", "reference": "EP-778899",
        "idempotency_key": key()})
    assert r.json()["student_balance"] == "-500.00"
    assert _invoice(client, admin, st["id"])["status"] == "paid"
    # duplicate wallet reference blocked
    assert client.post("/api/v1/fees/payments", headers=admin, json={
        "student_id": st["id"], "amount": "100", "method": "easypaisa", "reference": "EP-778899",
        "idempotency_key": key()}).status_code == 409
    # wallet payments need a reference
    assert client.post("/api/v1/fees/payments", headers=admin, json={
        "student_id": st["id"], "amount": "100", "method": "jazzcash",
        "idempotency_key": key()}).status_code == 422
    # next month's voucher automatically consumes the advance
    nxt = f"{TODAY.year + (TODAY.month == 12)}-{(TODAY.month % 12) + 1:02d}"
    client.post("/api/v1/fees/invoices/generate", headers=admin,
                json={"period": nxt, "student_ids": [st["id"]]})
    inv2 = _invoice(client, admin, st["id"], nxt)
    assert inv2["paid_amount"] == "500.00" and inv2["balance"] == "4000.00"
    acct = client.get(f"/api/v1/fees/students/{st['id']}/account", headers=admin).json()
    assert acct["balance"] == "4000.00" and acct["advance_credit"] == "0.00"
    _check_invariant(st["id"])


def test_reversal_and_cancellation_rules(client, admin, make, fee_setup):
    sec = make.section("Playgroup")
    st = make.student(sec["id"])
    client.post("/api/v1/fees/invoices/generate", headers=admin,
                json={"period": PERIOD, "student_ids": [st["id"]]})
    inv = _invoice(client, admin, st["id"])
    pay = client.post("/api/v1/fees/payments", headers=admin, json={
        "student_id": st["id"], "amount": "4500", "method": "cash", "idempotency_key": key()}).json()
    # cannot cancel a voucher with payments
    assert client.post(f"/api/v1/fees/invoices/{inv['id']}/cancel", headers=admin,
                       json={"reason": "mistake"}).status_code == 409
    # accountant cannot reverse (needs approval permission)
    _, acc = make.user("accountant")
    assert client.post(f"/api/v1/fees/payments/{pay['id']}/reverse", headers=acc,
                       json={"reason": "bounced"}).status_code == 403
    r = client.post(f"/api/v1/fees/payments/{pay['id']}/reverse", headers=admin,
                    json={"reason": "Cheque bounced"})
    assert r.json()["status"] == "reversed"
    assert client.post(f"/api/v1/fees/payments/{pay['id']}/reverse", headers=admin,
                       json={"reason": "again"}).status_code == 409
    assert _invoice(client, admin, st["id"])["status"] == "unpaid"
    r = client.post(f"/api/v1/fees/invoices/{inv['id']}/cancel", headers=admin,
                    json={"reason": "Issued in error"})
    assert r.json()["status"] == "cancelled"
    acct = client.get(f"/api/v1/fees/students/{st['id']}/account", headers=admin).json()
    assert acct["balance"] == "0.00"
    assert [e["type"] for e in acct["ledger"]] == ["invoice", "payment", "payment_reversal",
                                                   "invoice_cancel"]
    _check_invariant(st["id"])


def test_late_fines_and_waiver(client, admin, make, fee_setup):
    prof = client.get("/api/v1/settings/profile", headers=admin).json()
    prof["late_fee_per_day"] = 50
    client.put("/api/v1/settings/profile", headers=admin, json=prof)
    sec = make.section("Class 1")
    st = make.student(sec["id"])
    client.post("/api/v1/fees/invoices/generate", headers=admin, json={
        "period": PERIOD, "student_ids": [st["id"]], "issue_date": TODAY.isoformat(),
        "due_date": TODAY.isoformat()})
    inv = _invoice(client, admin, st["id"])
    as_of = date.fromordinal(TODAY.toordinal() + 3)
    client.post("/api/v1/fees/apply-fines", headers=admin, json={"as_of": as_of.isoformat()})
    inv = client.get(f"/api/v1/fees/invoices/{inv['id']}", headers=admin).json()
    assert inv["fine_amount"] == "150.00" and inv["balance"] == "4650.00"
    # applying again for the same date is a no-op
    client.post("/api/v1/fees/apply-fines", headers=admin, json={"as_of": as_of.isoformat()})
    assert client.get(f"/api/v1/fees/invoices/{inv['id']}", headers=admin).json()["fine_amount"] == "150.00"
    r = client.post(f"/api/v1/fees/invoices/{inv['id']}/waive-fine", headers=admin,
                    json={"amount": "100", "reason": "First delay"})
    assert r.json()["fine_amount"] == "50.00"
    prof["late_fee_per_day"] = 0
    client.put("/api/v1/settings/profile", headers=admin, json=prof)
    _check_invariant(st["id"])


def test_reports_and_pdfs(client, admin, make, fee_setup):
    sec = make.section("Class 1")
    st = make.student(sec["id"])
    client.post("/api/v1/fees/invoices/generate", headers=admin,
                json={"period": PERIOD, "student_ids": [st["id"]]})
    inv = _invoice(client, admin, st["id"])
    pay = client.post("/api/v1/fees/payments", headers=admin, json={
        "student_id": st["id"], "amount": "1000", "method": "bank", "reference": "HBL-1",
        "idempotency_key": key()}).json()
    rep = client.get(f"/api/v1/fees/reports/collection?start={TODAY}&end={TODAY}", headers=admin).json()
    assert Decimal(rep["by_method"]["bank"]) >= Decimal("1000")
    d = client.get(f"/api/v1/fees/reports/defaulters?as_of={date.fromordinal(TODAY.toordinal() + 60)}",
                   headers=admin).json()
    assert any(r["student_id"] == st["id"] and r["overdue_amount"] == "3500.00" for r in d["students"])
    for url in (f"/api/v1/fees/invoices/{inv['id']}/voucher.pdf",
                f"/api/v1/fees/payments/{pay['id']}/receipt.pdf",
                f"/api/v1/fees/vouchers.pdf?period={PERIOD}&section_id={sec['id']}"):
        r = client.get(url, headers=admin)
        assert r.status_code == 200 and r.content.startswith(b"%PDF"), url
    assert client.post("/api/v1/fees/reminders", headers=admin).json()["queued"] >= 1


def _post_concurrently(jobs: list[dict]) -> list[str]:
    """Run record_payment for every job at the same instant, each in its own DB session
    and transaction (like separate cashier PCs). Returns 'ok' / 'duplicate' / error text."""
    barrier = threading.Barrier(len(jobs))

    def run(job: dict) -> str:
        with SessionLocal() as db:
            st = db.get(Student, job["student_id"])
            barrier.wait()
            try:
                _, created = svc.record_payment(
                    db, campus_id=st.campus_id, student=st, amount=Decimal(job["amount"]),
                    method=job.get("method", "cash"), reference=job.get("reference"),
                    paid_on=TODAY, idempotency_key=job["key"])
                db.commit()
                return "ok" if created else "duplicate"
            except HTTPException as e:
                db.rollback()
                return f"http {e.status_code}"
            except IntegrityError:
                db.rollback()
                return "integrity"

    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        return list(pool.map(run, jobs))


@pytest.mark.skipif(TEST_BACKEND != "postgresql", reason="row locking needs PostgreSQL")
def test_concurrent_payments_never_corrupt_balances(client, admin, make, fee_setup):
    sec = make.section("Class 1")
    st = make.student(sec["id"])
    client.post("/api/v1/fees/invoices/generate", headers=admin,
                json={"period": PERIOD, "student_ids": [st["id"]]})
    inv = _invoice(client, admin, st["id"])
    assert inv["net_amount"] == "4500.00"

    # 8 cashiers each post 1000 for the same student at the same moment
    results = _post_concurrently([{"student_id": st["id"], "amount": "1000", "key": key()}
                                  for _ in range(8)])
    assert results == ["ok"] * 8, results
    inv = _invoice(client, admin, st["id"])
    assert inv["paid_amount"] == "4500.00" and inv["status"] == "paid", inv
    with SessionLocal() as db:
        allocated = db.scalar(select(func.sum(FeePaymentAllocation.amount))
                              .where(FeePaymentAllocation.invoice_id == inv["id"]))
        assert allocated == Decimal("4500.00")
        assert svc.student_credit(db, st["id"]) == Decimal("3500.00")
        receipts = list(db.scalars(select(FeePayment.receipt_no)
                                   .where(FeePayment.student_id == st["id"])))
        assert len(receipts) == len(set(receipts)) == 8
    _check_invariant(st["id"])

    # double-click storm: the same idempotency key sent 8 times at once -> one payment
    k = key()
    results = _post_concurrently([{"student_id": st["id"], "amount": "250", "key": k}
                                  for _ in range(8)])
    assert results.count("ok") == 1, results
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(FeePayment)
                         .where(FeePayment.idempotency_key == k)) == 1

    # one Easypaisa transaction ID submitted for 6 different students at once -> one accepted
    others = [make.student(sec["id"]) for _ in range(6)]
    ref = f"EP-{uuid.uuid4().hex[:10]}"
    results = _post_concurrently([{"student_id": o["id"], "amount": "100", "key": key(),
                                   "method": "easypaisa", "reference": ref} for o in others])
    assert results.count("ok") == 1, results
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(FeePayment).where(
            FeePayment.reference == ref, FeePayment.status == "posted")) == 1
    _check_invariant(st["id"])


def test_ledger_invariant_for_every_student(client):
    with SessionLocal() as db:
        ids = list(db.scalars(select(Student.id)))
    for sid in ids:
        _check_invariant(sid)


def test_dashboard_reflects_database(client, admin):
    d = client.get("/api/v1/dashboard", headers=admin).json()
    assert d["counts"]["students"] > 0
    assert Decimal(d["finance"]["today_collection"]) > 0
    assert sum(c["students"] for c in d["class_distribution"]) <= d["counts"]["students"] + 5
