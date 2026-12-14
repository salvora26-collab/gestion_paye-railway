"""Règles de gestion du HRMS (section 2.1.2 du rapport 2025), en un seul endroit.

Chaque fonction est du Python pur manipulant les modèles, elle est donc utilisée
par l'API, l'administration, le seeding de démonstration et les tests de la même
façon. Les violations de règles lèvent une RuleError avec un code stable que le
frontend traduit.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from .models import Attendance, Contract, EmployeeProfile, Leave, Payslip, PayslipAdjustment

CENT = Decimal("0.01")


class RuleError(Exception):
    def __init__(self, code: str, message: str, field: str | None = None, **params):
        super().__init__(message)
        self.code, self.message, self.field, self.params = code, message, field, params


def R(key):
    return settings.HR_RULES[key]


def money(x) -> Decimal:
    return Decimal(x).quantize(CENT, rounding=ROUND_HALF_UP)


# ------------------------------------------------------------------------------- calendrier
def is_working_day(d: date) -> bool:
    return d.weekday() not in R("WEEKEND")


def working_days(start: date, end: date) -> int:
    """Jours ouvrés entre start et end, inclus (vendredi et samedi chômés par défaut)."""
    if end < start:
        return 0
    return sum(1 for i in range((end - start).days + 1) if is_working_day(start + timedelta(days=i)))


def month_bounds(period: date) -> tuple[date, date]:
    first = period.replace(day=1)
    return first, first.replace(day=calendar.monthrange(first.year, first.month)[1])


def overlap(a1: date, a2: date | None, b1: date, b2: date | None) -> bool:
    """Les plages de dates [a1, a2] et [b1, b2] se chevauchent-elles ? None signifie sans date de fin."""
    return (a2 is None or b1 <= a2) and (b2 is None or a1 <= b2)


# ------------------------------------------------------------------------------- employés
def employee_state(emp: EmployeeProfile, on: date | None = None) -> str:
    """'inactive', 'on_leave' (un congé approuvé couvre le jour) ou 'active'."""
    on = on or timezone.localdate()
    if emp.status == EmployeeProfile.Status.INACTIVE:
        return "inactive"
    if emp.leaves.filter(status=Leave.Status.APPROVED, start_date__lte=on, end_date__gte=on).exists():
        return "on_leave"
    return "active"


# ------------------------------------------------------------------------------- contrats
def validate_contract(c: Contract) -> None:
    """Un seul contrat actif à la fois : les contrats d'un employé ne peuvent pas se chevaucher."""
    if c.type == Contract.Type.CDI:
        pass                                   # un CDI peut avoir une date de fin en cas de rupture
    elif c.end_date is None:
        raise RuleError("contract_end_required", "A fixed-term contract, internship or temporary contract needs an end date.", "end_date")
    if c.end_date and c.end_date < c.start_date:
        raise RuleError("end_before_start", "The end date is before the start date.", "end_date")
    others = Contract.objects.filter(employee=c.employee, archived=False).exclude(pk=c.pk)
    for o in others:
        if overlap(c.start_date, c.end_date, o.start_date, o.end_date):
            raise RuleError("contract_overlap", "This employee already has a contract over these dates.", "start_date",
                            other=f"{o.type} {o.start_date}" + (f" → {o.end_date}" if o.end_date else ""))


def active_contract(emp: EmployeeProfile, on: date | None = None) -> Contract | None:
    on = on or timezone.localdate()
    return (emp.contracts.filter(archived=False, start_date__lte=on).filter(Q(end_date__isnull=True) | Q(end_date__gte=on))
            .order_by("-start_date").first())


# ------------------------------------------------------------------------------- congés
def months_worked(start: date, end: date) -> int:
    """Mois complets entre start et end (embauché le 15 mars : un mois le 15 avril)."""
    if end < start:
        return 0
    months = (end.year - start.year) * 12 + (end.month - start.month)
    if end.day < start.day:
        months -= 1
    return max(months, 0)


@dataclass
class Balance:
    year: int
    entitlement: Decimal
    taken: int
    pending: int

    @property
    def available(self) -> Decimal:
        return self.entitlement - self.taken - self.pending

    def as_dict(self):
        return {"year": self.year, "entitlement": float(self.entitlement), "taken": self.taken,
                "pending": self.pending, "available": float(self.available)}


def leave_balance(emp: EmployeeProfile, year: int | None = None, today: date | None = None, exclude: Leave | None = None) -> Balance:
    """Le congé annuel s'acquiert à raison de 2,5 jours par mois complet travaillé dans l'année (30 jours par an),
    à compter de la date d'embauche. Le congé annuel approuvé est pris ; les demandes en attente sont réservées."""
    today = today or timezone.localdate()
    year = year or today.year
    start = max(emp.hire_date, date(year, 1, 1))
    if year > today.year:
        end = date(year, 12, 31)                    # année future : droit annuel complet
    else:
        end = min(today, date(year + 1, 1, 1))      # une année complète passée compte 12 mois
    accrued = Decimal(R("ANNUAL_LEAVE_DAYS_PER_MONTH")) * months_worked(start, end) if start <= end else Decimal(0)
    entitlement = min(accrued, Decimal(R("ANNUAL_LEAVE_MAX")))
    qs = emp.leaves.filter(type=Leave.Type.ANNUAL, start_date__year=year)
    if exclude is not None and exclude.pk:
        qs = qs.exclude(pk=exclude.pk)
    taken = qs.filter(status=Leave.Status.APPROVED).aggregate(s=Sum("days"))["s"] or 0
    pending = qs.filter(status=Leave.Status.PENDING).aggregate(s=Sum("days"))["s"] or 0
    return Balance(year, entitlement, taken, pending)


def validate_leave(lv: Leave, by_employee: bool = False) -> None:
    """Vérifie une demande de congé et remplit lv.days (jours ouvrés). Lève RuleError."""
    if lv.end_date < lv.start_date:
        raise RuleError("end_before_start", "The end date is before the start date.", "end_date")
    if by_employee and lv.start_date < timezone.localdate():
        raise RuleError("leave_in_past", "A leave request cannot start in the past.", "start_date")
    if lv.employee.status != EmployeeProfile.Status.ACTIVE:
        raise RuleError("employee_inactive", "This employee is no longer active.")
    lv.days = working_days(lv.start_date, lv.end_date)
    clash = (Leave.objects.filter(employee=lv.employee, status__in=[Leave.Status.PENDING, Leave.Status.APPROVED])
             .exclude(pk=lv.pk).filter(start_date__lte=lv.end_date, end_date__gte=lv.start_date).first())
    if clash:
        raise RuleError("leave_overlap", "Another leave already covers part of these dates.", "start_date",
                        other=f"{clash.start_date} → {clash.end_date}")
    if lv.days == 0:
        raise RuleError("no_working_day", "The period contains no working day.", "end_date")
    if lv.type == Leave.Type.SICK and not lv.reason.strip():
        raise RuleError("reason_required", "Sick leave needs a reason or a medical certificate reference.", "reason")
    limits = R("MAX_LEAVE_DAYS")
    if lv.type == Leave.Type.MATERNITY and (lv.end_date - lv.start_date).days + 1 > limits["maternity"]:
        raise RuleError("too_long", "Maternity leave is limited to {max} calendar days.", "end_date", max=limits["maternity"])
    if lv.type == Leave.Type.PATERNITY and lv.days > limits["paternity"]:
        raise RuleError("too_long", "Paternity leave is limited to {max} working days.", "end_date", max=limits["paternity"])
    if lv.type == Leave.Type.ANNUAL:
        if lv.start_date.year != lv.end_date.year:
            raise RuleError("cross_year", "Split annual leave that spans two years into two requests.", "end_date")
        bal = leave_balance(lv.employee, lv.start_date.year, exclude=lv)
        if lv.days > bal.available:
            raise RuleError("insufficient_balance", "Not enough annual leave: {available} days available.", "end_date",
                            available=float(bal.available))


@transaction.atomic
def decide_leave(lv: Leave, approve: bool, user, comment: str = "") -> Leave:
    """Approuver ou rejeter une demande en attente, exactement une fois (le solde ne peut pas être déduit deux fois)."""
    lv = Leave.objects.select_for_update().get(pk=lv.pk)
    if lv.status != Leave.Status.PENDING:
        raise RuleError("not_pending", "This request has already been processed.")
    if approve:
        validate_leave(lv)                     # les dates peuvent être devenues invalides depuis la demande
        lv.status = Leave.Status.APPROVED
    else:
        lv.status = Leave.Status.REJECTED
    lv.decided_by, lv.decided_at, lv.decision_comment = user, timezone.now(), comment
    lv.save()
    return lv


def cancel_leave(lv: Leave, by_employee: bool) -> Leave:
    if by_employee and lv.status != Leave.Status.PENDING:
        raise RuleError("not_pending", "Only pending requests can be cancelled; ask HR for an approved leave.")
    if lv.status not in (Leave.Status.PENDING, Leave.Status.APPROVED):
        raise RuleError("not_cancellable", "This leave cannot be cancelled.")
    if lv.status == Leave.Status.APPROVED and lv.start_date <= timezone.localdate():
        raise RuleError("already_started", "This leave has already started.")
    lv.status = Leave.Status.CANCELLED
    lv.save()
    return lv


# ------------------------------------------------------------------------------- pointage
def clock(emp: EmployeeProfile, now: datetime | None = None) -> Attendance:
    """Premier appel de la journée enregistre l'arrivée, le second le départ."""
    now = timezone.localtime(now) if now else timezone.localtime()
    today = now.date()
    if employee_state(emp, today) == "on_leave":
        raise RuleError("on_leave", "You are on leave today.")
    rec, created = Attendance.objects.get_or_create(employee=emp, date=today,
                                                    defaults={"status": Attendance.Status.PRESENT, "check_in": now.time()})
    if created:
        return rec
    if rec.status == Attendance.Status.ABSENT or rec.check_in is None:
        rec.status, rec.check_in = Attendance.Status.PRESENT, now.time()
    elif rec.check_out is None:
        rec.check_out = now.time()
    else:
        raise RuleError("already_clocked_out", "You have already clocked out today.")
    rec.save()
    return rec


def day_sheet(on: date, company_id: int | None = None) -> list[dict]:
    """Pointage de chaque employé actif sur une journée : présent / absent / en congé / non pointé."""
    qs = EmployeeProfile.objects.filter(status=EmployeeProfile.Status.ACTIVE, hire_date__lte=on).select_related("service", "user")
    if company_id is not None:
        qs = qs.filter(user__company_id=company_id)
    emps = qs
    recs = {a.employee_id: a for a in Attendance.objects.filter(date=on)}
    on_leave = set(Leave.objects.filter(status=Leave.Status.APPROVED, start_date__lte=on, end_date__gte=on)
                   .values_list("employee_id", flat=True))
    rows = []
    for e in emps:
        a = recs.get(e.id)
        state = "on_leave" if e.id in on_leave else (a.status if a else "not_recorded")
        rows.append({"employee": e, "attendance": a, "state": state})
    return rows


# ------------------------------------------------------------------------------- paie
def compute_payslip(p: Payslip) -> Payslip:
    """Remplit un bulletin de paie pour son employé et son mois.

    base     = salaire mensuel exact du contrat
    absences = (jours d'absence + jours de congé sans solde) x salaire mensuel / jours de référence de l'entreprise
    brut     = base + transport + prime + surplus - absences - retenues personnalisées
    net      = brut - CNPS - redevance - IRPP/TS - CAC IRPP - TDL - avance
    """
    first, last = month_bounds(p.period)
    p.period = first
    contract = (p.employee.contracts.filter(archived=False, start_date__lte=last)
                .filter(Q(end_date__isnull=True) | Q(end_date__gte=first)).order_by("-start_date").first())
    if contract is None:
        raise RuleError("no_contract", "No contract covers this month.")
    company = contract.employee.company
    if company is None:
        raise RuleError("company_required", "The employee must be attached to a company.")
    covered_from = max(first, contract.start_date)
    covered_to = min(last, contract.end_date) if contract.end_date else last
    covered = (covered_to - covered_from).days + 1
    p.contract_type = contract.type
    p.prorata_days = covered
    p.base_salary = contract.monthly_salary
    p.transport_allowance = contract.transport_allowance
    p.monthly_working_days = company.monthly_working_days
    contract_adjustments = list(contract.custom_adjustments.all())
    if p.pk:
        p.custom_adjustments.all().delete()
        PayslipAdjustment.objects.bulk_create(
            PayslipAdjustment(
                payslip=p,
                label=item.label,
                kind=item.kind,
                amount=item.amount,
            )
            for item in contract_adjustments
        )
        if hasattr(p, "_prefetched_objects_cache"):
            p._prefetched_objects_cache.pop("custom_adjustments", None)
    p.absence_days = Attendance.objects.filter(employee=p.employee, status=Attendance.Status.ABSENT,
                                               date__gte=covered_from, date__lte=covered_to).count()
    unpaid = 0
    for lv in p.employee.leaves.filter(type=Leave.Type.UNPAID, status=Leave.Status.APPROVED,
                                       start_date__lte=covered_to, end_date__gte=covered_from):
        unpaid += working_days(max(lv.start_date, covered_from), min(lv.end_date, covered_to))
    p.unpaid_leave_days = unpaid
    daily = contract.monthly_salary / Decimal(p.monthly_working_days)
    p.absence_deduction = money(daily * (p.absence_days + unpaid))
    custom_supplements = sum(
        (item.amount for item in contract_adjustments if item.kind == "supplement"),
        Decimal("0"),
    )
    custom_deductions = sum(
        (item.amount for item in contract_adjustments if item.kind == "deduction"),
        Decimal("0"),
    )
    p.gross = money(max(
        p.base_salary + p.transport_allowance + p.bonus + custom_supplements
        - p.absence_deduction - custom_deductions,
        Decimal(0),
    ))
    p.social_security_rate = company.cnps_rate / Decimal("100")
    p.social_security = money(p.gross * p.social_security_rate)
    p.audiovisual_fee = contract.audiovisual_fee
    p.irpp_ts_rate = contract.irpp_ts_rate
    p.irpp_ts_amount = money(p.gross * p.irpp_ts_rate / Decimal("100"))
    p.cac_irpp = money(p.irpp_ts_amount * Decimal("0.10"))
    p.tdl_amount = contract.tdl_amount
    p.net = money(
        p.gross
        - p.social_security
        - p.audiovisual_fee
        - p.irpp_ts_amount
        - p.cac_irpp
        - p.tdl_amount
        - p.advance
    )
    return p


@transaction.atomic
def generate_payroll(period: date, company_id: int | None = None) -> dict:
    """Crée ou rafraîchit les brouillons de bulletins de paie d'un mois pour chaque employé ayant un contrat."""
    first, last = month_bounds(period)
    created = updated = skipped = 0
    emps = EmployeeProfile.objects.filter(contracts__archived=False, contracts__start_date__lte=last).filter(
        Q(contracts__end_date__isnull=True) | Q(contracts__end_date__gte=first)).distinct()
    if company_id is not None:
        emps = emps.filter(user__company_id=company_id)
    for emp in emps:
        p = Payslip.objects.filter(employee=emp, period=first).first()
        if p and p.status == Payslip.Status.VALIDATED:
            skipped += 1
            continue
        is_new = p is None
        p = p or Payslip(
            employee=emp,
            period=first,
            monthly_working_days=emp.company.monthly_working_days,
        )
        if is_new:
            p.save()
        p.payment_method = emp.payment_method
        compute_payslip(p).save()
        created += is_new
        updated += not is_new
    return {"period": first.isoformat(), "created": created, "updated": updated, "skipped_validated": skipped}


def validate_payslip(p: Payslip) -> Payslip:
    if p.status == Payslip.Status.VALIDATED:
        raise RuleError("already_validated", "This payslip is already validated.")
    compute_payslip(p)
    p.status, p.validated_at = Payslip.Status.VALIDATED, timezone.now()
    p.save()
    return p
