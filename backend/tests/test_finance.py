"""Accounts: automatic posting (no double counting), manual entries, transfers, bills,
reversals, statements and exports; fee refunds and installment plans."""
from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.core.database import SessionLocal
from app.models import FinanceEntry
from app.services import fees as fee_svc
from tests.conftest import TODAY

PERIOD = TODAY.strftime("%Y-%m")
MONTH_START = TODAY.replace(day=1)


def key() -> str:
    return uuid.uuid4().hex


@pytest.fixture(scope="module")
def fin(client, admin):
    accounts = {a["code"]: a for a in client.get("/api/v1/finance/accounts", headers=admin).json()}
    cats = {c["code"]: c for c in client.get("/api/v1/finance/categories", headers=admin).json()}
    heads = {h["code"]: h for h in client.get("/api/v1/fees/heads", headers=admin).json()}
    classes = {c["name"]: c for c in client.get("/api/v1/classes", headers=admin).json()}
    r = client.put("/api/v1/fees/structures", headers=admin, json={
        "class_id": classes["Class 2"]["id"],
        "lines": [{"fee_head_id": heads["TUITION"]["id"], "amount": "3000"}]})
    assert r.status_code == 200, r.text
    return accounts, cats


def _student_with_voucher(client, admin, make, **voucher):
    sec = make.section("Class 2")
    st = make.student(sec["id"])
    client.post("/api/v1/fees/invoices/generate", headers=admin,
                json={"period": PERIOD, "student_ids": [st["id"]], **voucher})
    inv = client.get(f"/api/v1/fees/invoices?student_id={st['id']}&period={PERIOD}",
                     headers=admin).json()["items"][0]
    return st, inv


def _sources(source_type: str, source_id: int) -> list[FinanceEntry]:
    with SessionLocal() as db:
        return list(db.scalars(select(FinanceEntry).where(FinanceEntry.source_type == source_type,
                                                          FinanceEntry.source_id == source_id)))


def _ie(client, h, start=MONTH_START, end=TODAY) -> dict:
    return client.get(f"/api/v1/finance/reports/income-expenditure?start={start}&end={end}", headers=h).json()


def _cat_amount(report: dict, section: str, name: str) -> Decimal:
    return next((Decimal(r["amount"]) for r in report[section] if r["name"] == name), Decimal("0"))


def test_defaults_created_per_campus(client, admin, fin):
    accounts, cats = fin
    assert {"CASH", "PETTY", "BANK", "WALLET"} <= set(accounts)
    assert cats["FEE_INCOME"]["is_system"] and cats["SALARY"]["is_system"]
    assert "easypaisa" in accounts["WALLET"]["receives_methods"]


def test_fee_payment_posts_exactly_once_and_reversal_nets_out(client, admin, make, fin):
    accounts, _ = fin
    st, inv = _student_with_voucher(client, admin, make)
    before = _ie(client, admin)
    k = key()
    body = {"student_id": st["id"], "amount": "3000", "method": "easypaisa", "reference": f"EP-{k[:10]}",
            "idempotency_key": k}
    pay = client.post("/api/v1/fees/payments", headers=admin, json=body).json()
    assert client.post("/api/v1/fees/payments", headers=admin, json=body).json()["duplicate"] is True
    rows = _sources("fee_payment", pay["id"])
    assert len(rows) == 1 and rows[0].amount_in == Decimal("3000.00")
    assert rows[0].account_id == accounts["WALLET"]["id"]  # method -> account mapping
    mid = _ie(client, admin)
    assert _cat_amount(mid, "income", "Fee income") - _cat_amount(before, "income", "Fee income") == 3000
    # receipts posted by the fee module can only be corrected in the fee module
    r = client.post(f"/api/v1/finance/entries/{rows[0].id}/reverse", headers=admin, json={"reason": "test"})
    assert r.status_code == 409
    client.post(f"/api/v1/fees/payments/{pay['id']}/reverse", headers=admin, json={"reason": "Wrong student"})
    rows = _sources("fee_payment", pay["id"])
    assert rows[0].status == "reversed" and len(_sources("reversal", rows[0].id)) == 1
    after = _ie(client, admin)
    assert _cat_amount(after, "income", "Fee income") == _cat_amount(before, "income", "Fee income")


def test_manual_entries_rules_and_reversal(client, admin, make, fin):
    accounts, cats = fin
    k = key()
    exp = {"kind": "expense", "account_id": accounts["CASH"]["id"], "category_id": cats["UTILITIES"]["id"],
           "amount": "12500", "description": "Electricity bill November", "party": "LESCO",
           "idempotency_key": k}
    e = client.post("/api/v1/finance/entries", headers=admin, json=exp)
    assert e.status_code == 201 and e.json()["voucher_no"].startswith("PV-")
    assert client.post("/api/v1/finance/entries", headers=admin, json=exp).json()["duplicate"] is True
    # reserved categories cannot be used by hand (prevents double counting)
    bad = client.post("/api/v1/finance/entries", headers=admin,
                      json={**exp, "category_id": cats["FEE_INCOME"]["id"], "kind": "income",
                            "idempotency_key": key()})
    assert bad.status_code == 422 and "automatically" in bad.json()["detail"]
    wrong_type = client.post("/api/v1/finance/entries", headers=admin,
                             json={**exp, "kind": "income", "idempotency_key": key()})
    assert wrong_type.status_code == 422
    future = client.post("/api/v1/finance/entries", headers=admin,
                         json={**exp, "entry_date": str(TODAY + timedelta(days=2)), "idempotency_key": key()})
    assert future.status_code == 422
    # accountant may record but not reverse
    _, acc = make.user("accountant")
    assert client.post("/api/v1/finance/entries", headers=acc,
                       json={**exp, "amount": "800", "idempotency_key": key()}).status_code == 201
    eid = e.json()["id"]
    assert client.post(f"/api/v1/finance/entries/{eid}/reverse", headers=acc,
                       json={"reason": "duplicate"}).status_code == 403
    before = _ie(client, admin)
    r = client.post(f"/api/v1/finance/entries/{eid}/reverse", headers=admin, json={"reason": "Entered twice"})
    assert r.status_code == 200 and r.json()["reversals"][0]["amount_in"] == "12500.00"
    assert client.post(f"/api/v1/finance/entries/{eid}/reverse", headers=admin,
                       json={"reason": "again"}).status_code == 409
    after = _ie(client, admin)
    assert _cat_amount(before, "expenses", cats["UTILITIES"]["name"]) - \
        _cat_amount(after, "expenses", cats["UTILITIES"]["name"]) == 12500


def test_transfer_moves_money_without_touching_income(client, admin, fin):
    accounts, _ = fin
    bal = {a["code"]: Decimal(a["balance"]) for a in client.get("/api/v1/finance/accounts", headers=admin).json()}
    ie = _ie(client, admin)
    k = key()
    body = {"from_account_id": accounts["CASH"]["id"], "to_account_id": accounts["BANK"]["id"],
            "amount": "5000", "description": "Cash deposited at bank", "idempotency_key": k}
    r = client.post("/api/v1/finance/transfers", headers=admin, json=body)
    assert r.status_code == 201 and len(r.json()["entries"]) == 2
    assert client.post("/api/v1/finance/transfers", headers=admin, json=body).json()["duplicate"] is True
    same = client.post("/api/v1/finance/transfers", headers=admin,
                       json={**body, "to_account_id": accounts["CASH"]["id"], "idempotency_key": key()})
    assert same.status_code == 422
    now = {a["code"]: Decimal(a["balance"]) for a in client.get("/api/v1/finance/accounts", headers=admin).json()}
    assert now["CASH"] == bal["CASH"] - 5000 and now["BANK"] == bal["BANK"] + 5000
    assert sum(now.values()) == sum(bal.values())
    assert _ie(client, admin)["surplus"] == ie["surplus"]
    # reversing one leg reverses both
    leg = r.json()["entries"][0]["id"]
    assert len(client.post(f"/api/v1/finance/entries/{leg}/reverse", headers=admin,
                           json={"reason": "wrong account"}).json()["reversals"]) == 2


def test_bills_payable_lifecycle(client, admin, fin):
    accounts, cats = fin
    b = client.post("/api/v1/finance/bills", headers=admin, json={
        "vendor": "City Stationers", "description": "Exam answer sheets", "category_id": cats["STATIONERY"]["id"],
        "amount": "18000", "bill_date": str(TODAY), "due_date": str(TODAY + timedelta(days=15))}).json()
    assert b["status"] == "unpaid" and b["bill_no"].startswith("BILL-")
    rp = client.get("/api/v1/finance/reports/receivables-payables", headers=admin).json()
    assert any(x["id"] == b["id"] for x in rp["payable"]["bill_list"])
    pay = {"account_id": accounts["BANK"]["id"], "amount": "8000", "method": "cheque", "reference": "CHQ-1001",
           "idempotency_key": key()}
    r = client.post(f"/api/v1/finance/bills/{b['id']}/pay", headers=admin, json=pay).json()
    assert r["bill"]["status"] == "partial" and r["bill"]["balance"] == "10000.00"
    over = client.post(f"/api/v1/finance/bills/{b['id']}/pay", headers=admin,
                       json={**pay, "amount": "10001", "idempotency_key": key()})
    assert over.status_code == 422
    assert client.post(f"/api/v1/finance/bills/{b['id']}/cancel", headers=admin,
                       json={"reason": "not needed"}).status_code == 409
    # reversing the bill payment re-opens the bill
    client.post(f"/api/v1/finance/entries/{r['entry_id']}/reverse", headers=admin, json={"reason": "cheque bounced"})
    bill = client.get("/api/v1/finance/bills?status=open", headers=admin).json()["items"]
    assert next(x for x in bill if x["id"] == b["id"])["balance"] == "18000.00"
    done = client.post(f"/api/v1/finance/bills/{b['id']}/pay", headers=admin,
                       json={**pay, "amount": "18000", "idempotency_key": key()}).json()
    assert done["bill"]["status"] == "paid"


def test_cashbook_and_statements(client, admin, fin):
    accounts, _ = fin
    cb = client.get(f"/api/v1/finance/reports/cashbook?start={MONTH_START}&end={TODAY}"
                    f"&account_id={accounts['CASH']['id']}", headers=admin).json()
    assert Decimal(cb["opening_balance"]) + Decimal(cb["total_in"]) - Decimal(cb["total_out"]) == \
        Decimal(cb["closing_balance"])
    live = next(a for a in client.get("/api/v1/finance/accounts", headers=admin).json() if a["code"] == "CASH")
    assert cb["closing_balance"] == live["balance"]
    for url in (f"/api/v1/finance/reports/cashbook?start={MONTH_START}&end={TODAY}&format=xlsx",
                f"/api/v1/finance/reports/income-expenditure?start={MONTH_START}&end={TODAY}&format=xlsx",
                "/api/v1/finance/reports/annual?format=xlsx"):
        r = client.get(url, headers=admin)
        assert r.status_code == 200 and r.content[:2] == b"PK", url
    pdf = client.get(f"/api/v1/finance/reports/income-expenditure?start={MONTH_START}&end={TODAY}&format=pdf",
                     headers=admin)
    assert pdf.content.startswith(b"%PDF")
    entry = client.get("/api/v1/finance/entries?page_size=1", headers=admin).json()["items"][0]
    assert client.get(f"/api/v1/finance/entries/{entry['id']}/voucher.pdf", headers=admin).content.startswith(b"%PDF")
    annual = client.get("/api/v1/finance/reports/annual", headers=admin).json()
    assert len(annual["months"]) == 12
    ms = client.get(f"/api/v1/finance/reports/monthly-statement?period={PERIOD}", headers=admin).json()
    assert {a["name"] for a in ms["accounts"]} >= {"Cash in hand"}
    # regression: the receipts list used dict() on a raw result and failed once it had rows
    lst = client.get("/api/v1/fees/payments?page_size=5", headers=admin)
    assert lst.status_code == 200 and lst.json()["items"][0]["received_by"] == "Test Admin"
    dash = client.get("/api/v1/dashboard", headers=admin).json()["finance"]
    s = client.get("/api/v1/finance/reports/summary", headers=admin).json()
    assert dash["total_expenses"] == s["month"]["expenses"]


def test_permissions_for_finance(client, make, fin):
    _, rec = make.user("receptionist")
    assert client.get("/api/v1/finance/accounts", headers=rec).status_code == 403
    _, vp = make.user("vice_principal")
    assert client.get("/api/v1/finance/accounts", headers=vp).status_code == 200
    assert client.get(f"/api/v1/finance/reports/cashbook?start={MONTH_START}&end={TODAY}&format=xlsx",
                      headers=vp).status_code == 403


def test_refund_of_advance_credit(client, admin, make, fin):
    st, inv = _student_with_voucher(client, admin, make)
    pay = client.post("/api/v1/fees/payments", headers=admin, json={
        "student_id": st["id"], "amount": "5000", "method": "cash", "idempotency_key": key()}).json()
    assert pay["student_balance"] == "-2000.00"  # 2000 advance credit
    body = {"student_id": st["id"], "amount": "2500", "method": "cash", "reason": "Leaving school",
            "idempotency_key": key()}
    assert client.post("/api/v1/fees/refunds", headers=admin, json=body).status_code == 422  # > credit
    _, acc = make.user("accountant")
    assert client.post("/api/v1/fees/refunds", headers=acc, json={**body, "amount": "1500"}).status_code == 403
    r = client.post("/api/v1/fees/refunds", headers=admin, json={**body, "amount": "1500"})
    assert r.status_code == 201 and r.json()["student_balance"] == "-500.00"
    again = client.post("/api/v1/fees/refunds", headers=admin, json={**body, "amount": "1500"})
    assert again.json()["duplicate"] is True
    out = _sources("fee_refund", r.json()["id"])
    assert len(out) == 1 and out[0].amount_out == Decimal("1500.00")
    acct = client.get(f"/api/v1/fees/students/{st['id']}/account", headers=admin).json()
    assert acct["advance_credit"] == "500.00" and acct["ledger"][-1]["type"] == "refund"
    # a payment that has been partly refunded cannot be reversed; its receipt still prints
    assert client.post(f"/api/v1/fees/payments/{pay['id']}/reverse", headers=admin,
                       json={"reason": "bounced"}).status_code == 409
    assert client.get(f"/api/v1/fees/payments/{pay['id']}/receipt.pdf", headers=admin).content.startswith(b"%PDF")


def test_installment_plan_drives_due_date_and_defaulters(client, admin, make, fin):
    st, inv = _student_with_voucher(client, admin, make, issue_date=str(TODAY - timedelta(days=40)),
                                    due_date=str(TODAY - timedelta(days=30)))
    url = f"/api/v1/fees/invoices/{inv['id']}/installments"
    d1, d2, d3 = TODAY - timedelta(days=30), TODAY + timedelta(days=10), TODAY + timedelta(days=40)
    bad = client.put(url, headers=admin, json={"installments": [
        {"due_date": str(d1), "amount": "1000"}, {"due_date": str(d2), "amount": "1000"}]})
    assert bad.status_code == 422  # does not add up to 3000
    unordered = client.put(url, headers=admin, json={"installments": [
        {"due_date": str(d2), "amount": "1500"}, {"due_date": str(d1), "amount": "1500"}]})
    assert unordered.status_code == 422
    plan = client.put(url, headers=admin, json={"installments": [
        {"due_date": str(d1), "amount": "1000"}, {"due_date": str(d2), "amount": "1000"},
        {"due_date": str(d3), "amount": "1000"}]}).json()
    assert plan["due_date"] == str(d1) and len(plan["installments"]) == 3
    d = client.get("/api/v1/fees/reports/defaulters", headers=admin).json()
    row = next(x for x in d["students"] if x["student_id"] == st["id"])
    assert row["overdue_amount"] == "1000.00"  # only the first installment is overdue
    client.post("/api/v1/fees/payments", headers=admin, json={
        "student_id": st["id"], "amount": "1000", "method": "cash", "idempotency_key": key()})
    plan = client.get(url, headers=admin).json()
    assert plan["due_date"] == str(d2) and plan["installments"][0]["status"] == "paid"
    d = client.get("/api/v1/fees/reports/defaulters", headers=admin).json()
    assert all(x["student_id"] != st["id"] for x in d["students"])
    # removing the plan makes the whole balance due from the earliest installment date
    gone = client.put(url, headers=admin, json={"installments": []}).json()
    assert gone["installments"] == [] and gone["due_date"] == str(d1)
    d = client.get("/api/v1/fees/reports/defaulters", headers=admin).json()
    assert next(x for x in d["students"] if x["student_id"] == st["id"])["overdue_amount"] == "2000.00"
    for url_x in (f"/api/v1/fees/reports/defaulters?format=xlsx",
                  f"/api/v1/fees/reports/collection?start={MONTH_START}&end={TODAY}&format=xlsx"):
        r = client.get(url_x, headers=admin)
        assert r.status_code == 200 and r.content[:2] == b"PK"
    with SessionLocal() as db:
        ledger = fee_svc.ledger_balance(db, st["id"])
        assert ledger == Decimal("2000.00")


def test_backfill_posts_old_receipts_once(client, admin, make, fin):
    """Receipts recorded before the accounts module are posted on start-up, exactly once."""
    from app.services.finance import backfill_fee_payments
    st, _ = _student_with_voucher(client, admin, make)
    pay = client.post("/api/v1/fees/payments", headers=admin, json={
        "student_id": st["id"], "amount": "1000", "method": "cash", "idempotency_key": key()}).json()
    with SessionLocal() as db:  # simulate a pre-accounts receipt by removing its posting
        db.query(FinanceEntry).filter(FinanceEntry.source_type == "fee_payment",
                                      FinanceEntry.source_id == pay["id"]).delete()
        db.commit()
        campus = db.scalar(select(func.min(FinanceEntry.campus_id)))
        assert backfill_fee_payments(db, campus) == 1
        assert backfill_fee_payments(db, campus) == 0
        db.commit()
    assert len(_sources("fee_payment", pay["id"])) == 1
