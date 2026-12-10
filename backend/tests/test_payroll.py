"""Payroll: payslip maths (attendance, lates, components, loans, bonus tiers, proration),
maker-checker approval, payments, reopening, and posting to accounts."""
from __future__ import annotations

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.core.database import SessionLocal
from app.models import Payslip
from app.services import payroll as svc
from tests.conftest import TEST_BACKEND, TODAY

LAST = (TODAY.replace(day=1) - timedelta(days=1))
PERIOD = LAST.strftime("%Y-%m")
P_START = LAST.replace(day=1)
DAYS = LAST.day


def key() -> str:
    return uuid.uuid4().hex


def _employee(client, admin, **kw) -> dict:
    body = {"full_name": f"Teacher {uuid.uuid4().hex[:5]}", "gender": "female", "designation": "Teacher",
            "employee_type": "teaching", "joining_date": "2020-01-15", "basic_salary": "30000", **kw}
    r = client.post("/api/v1/employees", headers=admin, json=body)
    assert r.status_code in (200, 201), r.text
    return r.json()


def _mark(client, admin, emp_id: int, day: int, status: str) -> None:
    r = client.post("/api/v1/attendance/employees", headers=admin, json={
        "date": str(P_START + timedelta(days=day - 1)), "records": [{"employee_id": emp_id, "status": status}]})
    assert r.status_code == 200, r.text


def _slip(run: dict, emp_id: int) -> dict:
    return next(s for s in run["payslips"] if s["employee_id"] == emp_id)


def _line(slip: dict, code: str) -> Decimal:
    return sum((Decimal(x["amount"]) for x in slip["lines"] if x["code"] == code), Decimal("0"))


@pytest.fixture(scope="module")
def payroll_setup(client, admin):
    from tests.conftest import Factory
    make = Factory(client, admin)
    emp = _employee(client, admin)
    newcomer = _employee(client, admin, joining_date=str(P_START + timedelta(days=15)), basic_salary="31000")
    r = client.put(f"/api/v1/payroll/structures/{emp['id']}", headers=admin, json={
        "basic_salary": "30000", "components": [
            {"name": "House rent allowance", "kind": "allowance", "amount": "5000"},
            {"name": "EOBI", "kind": "deduction", "amount": "370"}]})
    assert r.status_code == 200 and r.json()["monthly_gross"] == "35000.00"
    for day, status in [(2, "absent"), (3, "absent"), (4, "late"), (5, "late"), (6, "late"),
                        (7, "half_day"), (8, "present"), (9, "present"), (10, "leave")]:
        _mark(client, admin, emp["id"], day, status)
    accounts = {a["name"]: a for a in client.get("/api/v1/payroll/accounts", headers=admin).json()}
    cash = accounts["Cash in hand"]["id"]
    adv = client.post("/api/v1/payroll/loans", headers=admin, json={
        "employee_id": emp["id"], "kind": "advance", "amount": "4000", "issued_on": str(P_START + timedelta(days=11)),
        "account_id": cash, "idempotency_key": key()})
    assert adv.status_code == 201, adv.text
    loan = client.post("/api/v1/payroll/loans", headers=admin, json={
        "employee_id": emp["id"], "kind": "loan", "amount": "12000", "installment_amount": "3000",
        "issued_on": str(P_START + timedelta(days=1)), "account_id": cash, "idempotency_key": key()})
    assert loan.status_code == 201 and loan.json()["loan_no"].startswith("LN-")
    scheme = next(s for s in client.get("/api/v1/payroll/bonus-schemes", headers=admin).json()
                  if s["name"] == "Result performance bonus")
    assert [t["threshold_percent"] for t in scheme["tiers"]] == ["60.00", "80.00", "100.00"]
    r = client.put(f"/api/v1/payroll/bonus-schemes/{scheme['id']}/scores", headers=admin, json={
        "period": PERIOD, "scores": [{"employee_id": emp["id"], "score": "85", "remarks": "Class 5 result"},
                                     {"employee_id": newcomer["id"], "score": "95"}]})
    assert r.status_code == 200
    _, principal = make.user("principal")
    _, accountant = make.user("accountant")
    return {"emp": emp, "newcomer": newcomer, "adv": adv.json(), "loan": loan.json(), "cash": cash,
            "scheme": scheme, "principal": principal, "accountant": accountant}


def test_bonus_tiers_and_formulas():
    from app.models import BonusScheme, BonusTier, Employee
    s = BonusScheme(name="t", metric="teacher_attendance", applies_to="all", formula="step",
                    amount_type="fixed", min_service_months=0, min_attendance_percent=0, is_active=True)
    s.tiers = [BonusTier(threshold_percent=Decimal(t), amount=Decimal(a)) for t, a in ((60, 1000), (80, 2000), (100, 5000))]
    e = Employee(employee_type="teaching", joining_date=date(2020, 1, 1), basic_salary=Decimal("40000"))
    full = {"present": 20, "late": 0, "half_day": 0, "absent": 0, "leave": 0, "holiday": 0}
    with SessionLocal() as db:
        assert svc.bonus_for(db, s, e, "2026-01", date(2026, 1, 31), full)[0] == Decimal("5000.00")
        assert svc.bonus_for(db, s, e, "2026-01", date(2026, 1, 31), {**full, "present": 17, "absent": 3})[0] \
            == Decimal("2000.00")  # 85% -> 80% tier
        assert svc.bonus_for(db, s, e, "2026-01", date(2026, 1, 31), {**full, "present": 11, "absent": 9}) is None
        s.formula = "linear"  # 85% x 2000
        assert svc.bonus_for(db, s, e, "2026-01", date(2026, 1, 31), {**full, "present": 17, "absent": 3})[0] \
            == Decimal("1700.00")
        s.formula, s.amount_type = "step", "percent_of_basic"
        s.tiers = [BonusTier(threshold_percent=Decimal(60), amount=Decimal(5))]
        assert svc.bonus_for(db, s, e, "2026-01", date(2026, 1, 31), full)[0] == Decimal("2000.00")
        s.min_service_months = 120  # eligibility rule
        assert svc.bonus_for(db, s, e, "2026-01", date(2026, 1, 31), full) is None


def test_payroll_generation_maths(client, admin, payroll_setup):
    ps = payroll_setup
    future = (TODAY.replace(day=28) + timedelta(days=10)).strftime("%Y-%m")
    assert client.post("/api/v1/payroll/runs", headers=admin, json={"period": future}).status_code == 422
    r = client.post("/api/v1/payroll/runs", headers=admin, json={"period": PERIOD})
    assert r.status_code == 201, r.text
    run = r.json()
    assert client.post("/api/v1/payroll/runs", headers=admin, json={"period": PERIOD}).status_code == 409
    s = _slip(run, ps["emp"]["id"])
    # per-day rate = 30000 / 30 = 1000
    assert _line(s, "BASIC") == 30000 and _line(s, "ALLOW") == 5000
    assert _line(s, "BONUS") == 3000  # 85% -> 80% tier -> 10% of basic
    assert _line(s, "ABSENT") == 2000 and _line(s, "HALFDAY") == 500
    assert _line(s, "LATE") == 1000  # 3 lates = 1 day
    assert _line(s, "COMP") == 370
    assert _line(s, "LOAN") == 7000  # advance 4000 in full + loan installment 3000
    assert s["gross_amount"] == "38000.00" and s["deduction_amount"] == "10870.00"
    assert s["net_amount"] == "27130.00" and s["leave_days"] == 1
    # joined on day 16 -> basic prorated by days employed
    n = _slip(run, ps["newcomer"]["id"])
    employed = DAYS - 15
    assert n["employed_days"] == employed
    assert Decimal(n["gross_amount"]) >= (Decimal(31000) * employed / DAYS).quantize(Decimal("0.01"))
    assert _line(n, "BONUS") == 0  # min 3 months of service not met


def test_adjustments_approval_and_payment(client, admin, payroll_setup):
    ps = payroll_setup
    run = next(r for r in client.get("/api/v1/payroll/runs", headers=admin).json() if r["period"] == PERIOD)
    slip = _slip(client.get(f"/api/v1/payroll/runs/{run['id']}", headers=admin).json(), ps["emp"]["id"])
    r = client.put(f"/api/v1/payroll/payslips/{slip['id']}", headers=admin, json={
        "overtime_hours": "0", "remarks": "Exam duty",
        "manual_lines": [{"kind": "earning", "description": "Exam duty allowance", "amount": "1500"},
                         {"kind": "deduction", "description": "Lost library book", "amount": "500"}]})
    assert r.status_code == 200 and r.json()["net_amount"] == "28130.00"
    client.post(f"/api/v1/payroll/runs/{run['id']}/recalculate", headers=admin)  # manual lines survive
    slip = _slip(client.get(f"/api/v1/payroll/runs/{run['id']}", headers=admin).json(), ps["emp"]["id"])
    assert slip["net_amount"] == "28130.00"
    # no paying before approval; preparer cannot approve; accountant lacks approval permission
    pay = {"payslip_id": slip["id"], "method": "cash", "idempotency_key": key()}
    assert client.post("/api/v1/payroll/payments", headers=admin, json=pay).status_code == 409
    assert client.post(f"/api/v1/payroll/runs/{run['id']}/approve", headers=admin).status_code == 409
    assert client.post(f"/api/v1/payroll/runs/{run['id']}/approve", headers=ps["accountant"]).status_code == 403
    a = client.post(f"/api/v1/payroll/runs/{run['id']}/approve", headers=ps["principal"])
    assert a.status_code == 200 and a.json()["status"] == "approved"
    loans = {x["id"]: x for x in client.get(f"/api/v1/payroll/loans?employee_id={ps['emp']['id']}",
                                            headers=admin).json()}
    assert loans[ps["adv"]["id"]]["status"] == "closed"
    assert loans[ps["loan"]["id"]]["outstanding"] == "9000.00"
    # frozen once approved
    assert client.put(f"/api/v1/payroll/payslips/{slip['id']}", headers=admin,
                      json={"overtime_hours": "2"}).status_code == 409
    # partial, then the rest; overpay refused; replay is idempotent
    p1 = client.post("/api/v1/payroll/payments", headers=ps["accountant"],
                     json={**pay, "amount": "10000"})
    assert p1.status_code == 201 and p1.json()["payslip"]["status"] == "partial"
    assert client.post("/api/v1/payroll/payments", headers=ps["accountant"],
                       json={**pay, "amount": "10000"}).json()["duplicate"] is True
    assert client.post("/api/v1/payroll/payments", headers=admin,
                       json={**pay, "amount": "20000", "idempotency_key": key()}).status_code == 422
    p2 = client.post("/api/v1/payroll/payments", headers=admin,
                     json={"payslip_id": slip["id"], "method": "bank", "reference": "IBFT-77",
                           "idempotency_key": key()})
    assert p2.json()["amount"] == "18130.00" and p2.json()["payslip"]["status"] == "paid"
    assert client.get(f"/api/v1/payroll/payslips/{slip['id']}/pdf", headers=admin).content.startswith(b"%PDF")
    x = client.get(f"/api/v1/payroll/runs/{run['id']}/export", headers=admin)
    assert x.status_code == 200 and x.content[:2] == b"PK"
    # salary expense in accounts = cash paid + advance recovered from salary (7000)
    start, end = P_START, LAST
    ie = client.get(f"/api/v1/finance/reports/income-expenditure?start={start}&end={TODAY}", headers=admin).json()
    salaries = next(Decimal(c["amount"]) for c in ie["expenses"] if c["name"] == "Salaries & wages")
    assert salaries >= Decimal("28130.00") + Decimal("7000.00")
    # cannot reopen while payments exist; reverse them first (needs approval permission)
    assert client.post(f"/api/v1/payroll/runs/{run['id']}/reopen", headers=ps["principal"],
                       json={"reason": "fix attendance"}).status_code == 409
    assert client.post(f"/api/v1/payroll/payments/{p1.json()['id']}/reverse", headers=ps["accountant"],
                       json={"reason": "wrong amount"}).status_code == 403
    for p in (p1.json()["id"], p2.json()["id"]):
        assert client.post(f"/api/v1/payroll/payments/{p}/reverse", headers=ps["principal"],
                           json={"reason": "Paid to wrong account"}).status_code == 200
    ro = client.post(f"/api/v1/payroll/runs/{run['id']}/reopen", headers=ps["principal"],
                     json={"reason": "Attendance correction"})
    assert ro.status_code == 200 and ro.json()["status"] == "draft"
    loans = {x["id"]: x for x in client.get(f"/api/v1/payroll/loans?employee_id={ps['emp']['id']}",
                                            headers=admin).json()}
    assert loans[ps["adv"]["id"]]["status"] == "active" and loans[ps["adv"]["id"]]["outstanding"] == "4000.00"
    ie2 = client.get(f"/api/v1/finance/reports/income-expenditure?start={start}&end={TODAY}", headers=admin).json()
    salaries2 = next((Decimal(c["amount"]) for c in ie2["expenses"] if c["name"] == "Salaries & wages"),
                     Decimal("0"))
    assert salaries - salaries2 == Decimal("35130.00")  # payments + recovery all reversed
    # re-approve so later tests see an approved run
    assert client.post(f"/api/v1/payroll/runs/{run['id']}/approve", headers=ps["principal"]).status_code == 200


def test_loan_rules(client, admin, payroll_setup):
    ps = payroll_setup
    body = {"employee_id": ps["emp"]["id"], "kind": "loan", "amount": "5000", "installment_amount": "6000",
            "account_id": ps["cash"], "idempotency_key": key()}
    assert client.post("/api/v1/payroll/loans", headers=admin, json=body).status_code == 422
    k = key()
    ok = client.post("/api/v1/payroll/loans", headers=admin,
                     json={**body, "installment_amount": "1000", "idempotency_key": k}).json()
    dup = client.post("/api/v1/payroll/loans", headers=admin,
                      json={**body, "installment_amount": "1000", "idempotency_key": k}).json()
    assert dup["duplicate"] is True and dup["id"] == ok["id"]
    c = client.post(f"/api/v1/payroll/loans/{ok['id']}/cancel", headers=ps["principal"],
                    json={"reason": "Issued in error"})
    assert c.status_code == 200 and c.json()["status"] == "cancelled"
    hist = client.get(f"/api/v1/payroll/employees/{ps['emp']['id']}/history", headers=admin).json()
    assert hist["payslips"] and any(x["status"] == "cancelled" for x in hist["loans"])


@pytest.mark.skipif(TEST_BACKEND != "postgresql", reason="row locking needs PostgreSQL")
def test_concurrent_salary_payments_cannot_overpay(client, admin, payroll_setup):
    run = next(r for r in client.get("/api/v1/payroll/runs", headers=admin).json() if r["period"] == PERIOD)
    slip = _slip(client.get(f"/api/v1/payroll/runs/{run['id']}", headers=admin).json(),
                 payroll_setup["newcomer"]["id"])
    barrier = threading.Barrier(6)

    def pay_full(_):
        with SessionLocal() as db:
            s = db.get(Payslip, slip["id"])
            barrier.wait()
            try:
                svc.pay_slip(db, s, amount=None, method="cash", account_id=None, paid_on=TODAY,
                             reference=None, idempotency_key=key(), user_id=None)
                db.commit()
                return "ok"
            except HTTPException as e:
                db.rollback()
                return e.status_code

    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(pay_full, range(6)))
    assert results.count("ok") == 1, results
    with SessionLocal() as db:
        s = db.get(Payslip, slip["id"])
        assert s.paid_amount == s.net_amount and s.status == "paid"
