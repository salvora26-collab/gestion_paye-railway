from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from accounts.models import Company, CompanyLeader, User
from hr import rules
from hr.models import (
    Attendance,
    Contract,
    ContractAdjustment,
    EmployeeProfile,
    Leave,
    Payslip,
    Service,
)


def make_employee(**kw):
    monthly_working_days = kw.pop("monthly_working_days", 30)
    company = Company.objects.filter(legal_name="Test Company").first()
    if company is None:
        leader = CompanyLeader.objects.create(name="Company Director")
        company = Company.objects.create(
            legal_name="Test Company", director=leader, monthly_working_days=monthly_working_days,
        )
        leader.company = company
        leader.save(update_fields=["company"])
    leader = company.director
    director, _ = User.objects.get_or_create(
        username="director@test.cm",
        defaults={
            "email": "director@test.cm",
            "first_name": "Company",
            "last_name": "Director",
            "role": User.Role.COMPANY_ADMIN,
            "company": company,
        },
    )
    if leader.user_id is None:
        leader.user = director
        leader.save(update_fields=["user"])
    service = Service.objects.get_or_create(name=kw.pop("service", "Informatique"), company=company)[0]
    first_name = kw.pop("first_name", "Test")
    last_name = kw.pop("last_name", "User")
    email = kw.pop("email", f"t{EmployeeProfile.objects.count()}@x.cm")
    user = User.objects.create_user(
        username=email, email=email, password="TestPass1234!", first_name=first_name, last_name=last_name,
        company=company,
    )
    defaults = dict(leader=leader, service=service, hire_date=date(2020, 1, 1))
    defaults.update(kw)
    return EmployeeProfile.objects.create(user=user, **defaults)


class CalendarTests(TestCase):
    def test_friday_and_saturday_are_off(self):
        # 2026-10-11 is a Sunday: Sunday-Thursday = 5 working days, Friday and Saturday excluded
        self.assertEqual(rules.working_days(date(2026, 10, 11), date(2026, 10, 17)), 5)
        self.assertFalse(rules.is_working_day(date(2026, 10, 16)))   # Friday
        self.assertEqual(rules.working_days(date(2026, 10, 16), date(2026, 10, 17)), 0)

    def test_months_worked(self):
        self.assertEqual(rules.months_worked(date(2026, 1, 1), date(2026, 10, 12)), 9)
        self.assertEqual(rules.months_worked(date(2026, 3, 15), date(2026, 4, 14)), 0)
        self.assertEqual(rules.months_worked(date(2026, 3, 15), date(2026, 4, 15)), 1)


class LeaveTests(TestCase):
    def setUp(self):
        self.emp = make_employee(hire_date=date(2015, 5, 1))
        self.today = timezone.localdate()

    def test_balance_accrues_two_and_a_half_days_per_month(self):
        b = rules.leave_balance(self.emp, 2026, today=date(2026, 10, 12))
        self.assertEqual(b.entitlement, Decimal("22.5"))
        late = make_employee(hire_date=date(2026, 8, 20))
        self.assertEqual(rules.leave_balance(late, 2026, today=date(2026, 10, 12)).entitlement, Decimal("2.5"))
        self.assertEqual(rules.leave_balance(self.emp, 2025, today=date(2026, 10, 12)).entitlement, Decimal("30"))

    def future_period(self, offset, n):
        start = self.today + timedelta(days=offset)
        return start, start + timedelta(days=n)

    def test_overlap_and_sick_reason(self):
        s, e = self.future_period(30, 2)
        Leave.objects.create(employee=self.emp, type="sick", start_date=s, end_date=e, reason="x", status="approved",
                             days=rules.working_days(s, e))
        with self.assertRaises(rules.RuleError) as ctx:
            rules.validate_leave(Leave(employee=self.emp, type="unpaid", start_date=e, end_date=e + timedelta(days=2)))
        self.assertEqual(ctx.exception.code, "leave_overlap")
        with self.assertRaises(rules.RuleError) as ctx:
            rules.validate_leave(Leave(employee=self.emp, type="sick", start_date=e + timedelta(days=10), end_date=e + timedelta(days=11)))
        self.assertEqual(ctx.exception.code, "reason_required")

    def test_insufficient_balance_and_limits(self):
        y = self.today.year
        start = max(self.today + timedelta(days=1), date(y, 1, 1))
        long = Leave(employee=self.emp, type="annual", start_date=start, end_date=date(y, 12, 31))
        if rules.working_days(start, date(y, 12, 31)) > float(rules.leave_balance(self.emp).available):
            with self.assertRaises(rules.RuleError) as ctx:
                rules.validate_leave(long)
            self.assertEqual(ctx.exception.code, "insufficient_balance")
        s, _ = self.future_period(40, 0)
        with self.assertRaises(rules.RuleError) as ctx:
            rules.validate_leave(Leave(employee=self.emp, type="paternity", start_date=s, end_date=s + timedelta(days=10)))
        self.assertEqual(ctx.exception.code, "too_long")
        with self.assertRaises(rules.RuleError) as ctx:
            rules.validate_leave(Leave(employee=self.emp, type="annual", start_date=self.today - timedelta(days=3),
                                       end_date=self.today), by_employee=True)
        self.assertEqual(ctx.exception.code, "leave_in_past")

    def test_approval_happens_once_and_counts_once(self):
        s = self.today + timedelta(days=60)
        while not rules.is_working_day(s) or s.year != (s + timedelta(days=3)).year:
            s -= timedelta(days=1)
        e = s
        lv = Leave(employee=self.emp, type="annual", start_date=s, end_date=e)
        rules.validate_leave(lv)
        lv.save()
        before = rules.leave_balance(self.emp, s.year)
        self.assertEqual(before.pending, lv.days)
        lv = rules.decide_leave(lv, True, None)
        after = rules.leave_balance(self.emp, s.year)
        self.assertEqual((after.taken, after.pending), (lv.days, 0))
        self.assertEqual(after.available, before.available)           # reserved, then taken: counted once
        with self.assertRaises(rules.RuleError):
            rules.decide_leave(lv, True, None)                        # the bug of the 2025 version: deducted on every save
        lv.save()
        self.assertEqual(rules.leave_balance(self.emp, s.year).taken, lv.days)

    def test_state_on_leave(self):
        Leave.objects.create(employee=self.emp, type="sick", start_date=self.today, end_date=self.today, reason="x",
                             status="approved", days=1)
        self.assertEqual(rules.employee_state(self.emp), "on_leave")


class ContractTests(TestCase):
    def test_tdl_amount_follows_monthly_salary_brackets(self):
        contract = Contract.objects.create(
            employee=make_employee(),
            type="CDI",
            start_date=date(2026, 1, 1),
            monthly_salary=Decimal("0"),
        )
        brackets = [
            ("0", "0.00"),
            ("61999.99", "0.00"),
            ("62000", "3000.00"),
            ("75000", "3000.00"),
            ("75000.01", "6000.00"),
            ("100000", "6000.00"),
            ("100000.01", "9000.00"),
            ("125000", "9000.00"),
            ("125000.01", "12000.00"),
            ("150000", "12000.00"),
            ("150000.01", "15000.00"),
            ("200000", "15000.00"),
            ("200000.01", "18000.00"),
            ("250000", "18000.00"),
            ("250000.01", "24000.00"),
            ("300000", "24000.00"),
            ("300000.01", "27000.00"),
            ("500000", "27000.00"),
            ("500000.01", "30000.00"),
        ]
        for salary, amount in brackets:
            with self.subTest(salary=salary):
                contract.monthly_salary = Decimal(salary)
                contract.save(update_fields=["monthly_salary"])
                contract.refresh_from_db()
                self.assertEqual(contract.tdl_amount, Decimal(amount))

    def test_audiovisual_fee_follows_monthly_salary_brackets(self):
        contract = Contract.objects.create(
            employee=make_employee(),
            type="CDI",
            start_date=date(2026, 1, 1),
            monthly_salary=Decimal("0"),
        )
        brackets = [
            ("0", "0.00"),
            ("62000", "0.00"),
            ("62000.01", "750.00"),
            ("100000", "750.00"),
            ("100000.01", "1950.00"),
            ("200000", "1950.00"),
            ("200000.01", "3250.00"),
            ("300000", "3250.00"),
            ("300000.01", "4550.00"),
            ("400000", "4550.00"),
            ("400000.01", "5850.00"),
            ("500000", "5850.00"),
            ("500000.01", "7150.00"),
            ("600000", "7150.00"),
            ("600000.01", "8450.00"),
            ("700000", "8450.00"),
            ("700000.01", "9750.00"),
            ("800000", "9750.00"),
            ("800000.01", "11050.00"),
            ("900000", "11050.00"),
            ("900000.01", "12350.00"),
            ("1000000", "12350.00"),
            ("1000000.01", "13000.00"),
        ]
        for salary, amount in brackets:
            with self.subTest(salary=salary):
                contract.monthly_salary = Decimal(salary)
                contract.save(update_fields=["monthly_salary"])
                contract.refresh_from_db()
                self.assertEqual(contract.audiovisual_fee, Decimal(amount))

    def test_irpp_ts_rate_follows_monthly_salary_brackets(self):
        contract = Contract.objects.create(
            employee=make_employee(),
            type="CDI",
            start_date=date(2026, 1, 1),
            monthly_salary=Decimal("2000000"),
        )
        brackets = [
            ("0", "10.00"),
            ("2000000", "10.00"),
            ("2000001", "15.00"),
            ("3000000", "15.00"),
            ("3000001", "25.00"),
            ("5000000", "25.00"),
            ("5000001", "35.00"),
        ]
        for salary, rate in brackets:
            with self.subTest(salary=salary):
                contract.monthly_salary = Decimal(salary)
                contract.save(update_fields=["monthly_salary"])
                contract.refresh_from_db()
                self.assertEqual(contract.irpp_ts_rate, Decimal(rate))

    def test_one_active_contract_at_a_time(self):
        emp = make_employee()
        Contract.objects.create(employee=emp, type="CDI", start_date=date(2020, 1, 1), monthly_salary=100000)
        with self.assertRaises(rules.RuleError) as ctx:
            rules.validate_contract(Contract(employee=emp, type="CDD", start_date=date(2027, 1, 1), end_date=date(2027, 6, 30),
                                             monthly_salary=1))
        self.assertEqual(ctx.exception.code, "contract_overlap")
        with self.assertRaises(rules.RuleError) as ctx:
            rules.validate_contract(Contract(employee=make_employee(), type="CDD", start_date=date(2027, 1, 1), monthly_salary=1))
        self.assertEqual(ctx.exception.code, "contract_end_required")

    def test_successive_contracts_are_fine(self):
        emp = make_employee()
        Contract.objects.create(employee=emp, type="CDD", start_date=date(2025, 1, 1), end_date=date(2025, 12, 31), monthly_salary=1)
        rules.validate_contract(Contract(employee=emp, type="CDI", start_date=date(2026, 1, 1), monthly_salary=2))


class PayrollTests(TestCase):
    def setUp(self):
        self.emp = make_employee(hire_date=date(2024, 1, 1), monthly_working_days=24)
        self.contract = Contract.objects.create(
            employee=self.emp, type="CDI", start_date=date(2024, 1, 1), monthly_salary=Decimal("90000"),
        )

    def test_absences_unpaid_leave_bonus_advance(self):
        Attendance.objects.create(employee=self.emp, date=date(2026, 3, 2), status="absent")
        Attendance.objects.create(employee=self.emp, date=date(2026, 3, 3), status="present", check_in=time(8), check_out=time(16))
        Leave.objects.create(employee=self.emp, type="unpaid", start_date=date(2026, 3, 8), end_date=date(2026, 3, 9),
                             status="approved", days=2)
        p = rules.compute_payslip(Payslip(employee=self.emp, period=date(2026, 3, 1), bonus=Decimal("6000"), advance=Decimal("10000")))
        self.assertEqual((p.absence_days, p.unpaid_leave_days), (1, 2))
        self.assertEqual(p.base_salary, Decimal("90000.00"))
        self.assertEqual(p.monthly_working_days, 24)
        self.assertEqual(p.absence_deduction, Decimal("11250.00"))        # 3 days x 90000 / 24
        self.assertEqual(self.contract.daily_salary, Decimal("3750.00"))
        self.assertEqual(p.gross, Decimal("84750.00"))
        self.assertEqual(p.social_security_rate, Decimal("0.042"))
        self.assertEqual(p.social_security, Decimal("3559.50"))           # 4.2 %
        self.assertEqual(p.audiovisual_fee, Decimal("750.00"))
        self.assertEqual(p.irpp_ts_rate, Decimal("10.00"))
        self.assertEqual(p.irpp_ts_amount, Decimal("8475.00"))
        self.assertEqual(p.cac_irpp, Decimal("847.50"))
        self.assertEqual(p.tdl_amount, Decimal("6000.00"))
        self.assertEqual(p.net, Decimal("55118.00"))

    def test_company_cnps_rate_is_used_for_payroll(self):
        company = self.emp.user.company
        company.cnps_rate = Decimal("6.50")
        company.save(update_fields=["cnps_rate"])

        p = rules.compute_payslip(Payslip(employee=self.emp, period=date(2026, 3, 1)))

        self.assertEqual(p.social_security_rate, Decimal("0.065"))
        self.assertEqual(p.social_security, Decimal("5850.00"))
        self.assertEqual(p.irpp_ts_amount, Decimal("9000.00"))
        self.assertEqual(p.cac_irpp, Decimal("900.00"))
        self.assertEqual(p.net, Decimal("67500.00"))

    def test_contract_transport_allowance_is_added_to_gross(self):
        self.contract.transport_allowance = Decimal("10000")
        self.contract.save(update_fields=["transport_allowance"])

        p = rules.compute_payslip(Payslip(employee=self.emp, period=date(2026, 3, 1)))

        self.assertEqual(p.transport_allowance, Decimal("10000.00"))
        self.assertEqual(p.gross, Decimal("100000.00"))
        self.assertEqual(p.irpp_ts_amount, Decimal("10000.00"))
        self.assertEqual(p.net, Decimal("78050.00"))

    def test_custom_supplements_and_deductions_affect_gross_and_tax_calculations(self):
        ContractAdjustment.objects.create(
            contract=self.contract,
            label="Prime personnalisée",
            kind=ContractAdjustment.Kind.SUPPLEMENT,
            amount=Decimal("10000.00"),
        )
        ContractAdjustment.objects.create(
            contract=self.contract,
            label="Retenue personnalisée",
            kind=ContractAdjustment.Kind.DEDUCTION,
            amount=Decimal("5000.00"),
        )
        p = Payslip.objects.create(
            employee=self.emp,
            period=date(2026, 3, 1),
            monthly_working_days=24,
        )
        p = rules.compute_payslip(p)

        self.assertEqual(p.base_salary, Decimal("90000.00"))
        self.assertEqual(p.gross, Decimal("95000.00"))
        self.assertEqual(p.social_security, Decimal("3990.00"))
        self.assertEqual(p.irpp_ts_amount, Decimal("9500.00"))
        self.assertEqual(p.net, Decimal("73810.00"))
        self.assertEqual(
            list(p.custom_adjustments.values_list("label", "kind", "amount")),
            [
                ("Prime personnalisée", "supplement", Decimal("10000.00")),
                ("Retenue personnalisée", "deduction", Decimal("5000.00")),
            ],
        )

        rules.compute_payslip(p).save()
        self.assertEqual(p.custom_adjustments.count(), 2)

    def test_validated_payslip_keeps_the_applied_cnps_rate(self):
        p = rules.validate_payslip(Payslip(employee=self.emp, period=date(2026, 3, 1)))
        company = self.emp.user.company
        company.cnps_rate = Decimal("6.50")
        company.save(update_fields=["cnps_rate"])

        p.refresh_from_db()

        self.assertEqual(p.social_security_rate, Decimal("0.042"))
        self.assertEqual(p.social_security, Decimal("3780.00"))
        self.assertEqual(p.audiovisual_fee, Decimal("750.00"))
        self.assertEqual(p.irpp_ts_rate, Decimal("10.00"))
        self.assertEqual(p.irpp_ts_amount, Decimal("9000.00"))
        self.assertEqual(p.cac_irpp, Decimal("900.00"))
        self.assertEqual(p.tdl_amount, Decimal("6000.00"))

    def test_midmonth_contract_keeps_full_monthly_salary_and_generates_payroll(self):
        new = make_employee(hire_date=date(2026, 3, 16))
        Contract.objects.create(employee=new, type="CDD", start_date=date(2026, 3, 16), end_date=date(2026, 9, 15),
                                monthly_salary=Decimal("62000"))
        res = rules.generate_payroll(date(2026, 3, 1))
        self.assertEqual(res["created"], 2)
        p = Payslip.objects.get(employee=new)
        self.assertEqual(p.prorata_days, 16)
        self.assertEqual(p.monthly_working_days, 24)
        self.assertEqual(p.base_salary, Decimal("62000.00"))
        rules.validate_payslip(p)
        res = rules.generate_payroll(date(2026, 3, 1))
        self.assertEqual((res["updated"], res["skipped_validated"]), (1, 1))
        with self.assertRaises(rules.RuleError):
            rules.validate_payslip(p)


class ClockTests(TestCase):
    def test_clock_in_then_out(self):
        emp = make_employee()
        now = timezone.make_aware(datetime.combine(timezone.localdate(), time(8, 5)))
        a = rules.clock(emp, now)
        self.assertEqual((a.check_in, a.check_out), (time(8, 5), None))
        a = rules.clock(emp, now + timedelta(hours=8, minutes=30))
        self.assertEqual(a.hours, 8.5)
        with self.assertRaises(rules.RuleError):
            rules.clock(emp, now + timedelta(hours=9))
