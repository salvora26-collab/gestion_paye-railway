import secrets
from collections import Counter
from datetime import date, datetime, timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action, api_view, parser_classes, permission_classes, throttle_classes
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle

from accounts.permissions import CanManageHR, CanManagePayroll

from . import rules
from accounts.models import CompanyLeader

from .models import Attendance, Contract, ContractAdjustment, EmployeeProfile, Leave, Payslip, Service
from .serializers import (AttendanceSerializer, ContractSerializer, EmployeeProfileSerializer,
                          LeaveSerializer, MyLeaveSerializer, PayslipSerializer, ServiceSerializer)

User = get_user_model()


# ------------------------------------------------------------------------------ permissions
class IsHR(BasePermission):
    def has_permission(self, request, view):
        user = getattr(request, "user", None)
        if not (user and user.is_authenticated):
            return False
        if user.is_super_admin or user.is_superuser:
            return True
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return bool(
                user.is_company_admin
                or user.is_hr_manager
                or user.is_payroll_manager
            )
        return bool(
            user.is_company_admin
            or user.is_hr_manager
            or getattr(user, "is_hr", False)
        )


class IsEmployee(BasePermission):
    def has_permission(self, request, view):
        user = getattr(request, "user", None)
        if not (user and user.is_authenticated and user.has_employee_profile):
            return False
        return bool(
            user.is_superuser
            or user.role in (
                User.Role.SUPER_ADMIN,
                User.Role.COMPANY_ADMIN,
                User.Role.HR_MANAGER,
                User.Role.PAYROLL_MANAGER,
                User.Role.EMPLOYEE,
            )
        )


class HROrReadOnly(BasePermission):
    def has_permission(self, request, view):
        return CanManageHR().has_permission(request, view)


def parse_month(value: str | None) -> date:
    """'2026-03' -> date(2026, 3, 1); default: the current month."""
    if not value:
        return timezone.localdate().replace(day=1)
    try:
        return datetime.strptime(value[:7], "%Y-%m").date()
    except ValueError:
        raise ValidationError({"period": "Use the format YYYY-MM."})


def parse_day(value: str | None) -> date:
    if not value:
        return timezone.localdate()
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValidationError({"date": "Use the format YYYY-MM-DD."})


def new_password() -> str:
    return secrets.token_urlsafe(9)


def company_id(request) -> int | None:
    """Id de l'entreprise de l'utilisateur connecté, ou None pour un superadministrateur (pas de cloisonnement)."""
    user = request.user
    if not (user and user.is_authenticated):
        return None
    if user.is_super_admin or user.is_superuser:
        return None
    return user.company_id


def on_leave_ids(on: date | None = None, company_id: int | None = None) -> set:
    on = on or timezone.localdate()
    qs = Leave.objects.filter(status=Leave.Status.APPROVED, start_date__lte=on, end_date__gte=on)
    if company_id is not None:
        qs = qs.filter(employee__user__company_id=company_id)
    return set(qs.values_list("employee_id", flat=True))


# ------------------------------------------------------------------------------ services
class ServiceViewSet(viewsets.ModelViewSet):
    serializer_class = ServiceSerializer
    permission_classes = [HROrReadOnly]

    def get_queryset(self):
        qs = Service.objects.select_related("manager__user").annotate(
            employee_count=Count("employees", filter=Q(employees__status="active")),
        )
        cid = company_id(self.request)
        if cid is not None:
            qs = qs.filter(company_id=cid)
        return qs

    def perform_create(self, serializer):
        cid = company_id(self.request)
        if cid is None:
            cid = serializer.validated_data["manager"].company_id
        serializer.save(company_id=cid)

    def perform_update(self, serializer):
        cid = company_id(self.request)
        if cid is not None and serializer.instance.company_id != cid:
            raise ValidationError({"detail": "Service appartenant à une autre entreprise."})
        manager = serializer.validated_data.get("manager", serializer.instance.manager)
        target_company_id = cid if cid is not None else (
            manager.company_id if manager else serializer.instance.company_id
        )
        serializer.save(company_id=target_company_id)


# ------------------------------------------------------------------------------ employees
class EmployeeViewSet(viewsets.ModelViewSet):
    serializer_class = EmployeeProfileSerializer
    permission_classes = [IsHR]

    def get_queryset(self):
        qs = EmployeeProfile.objects.select_related("service", "user", "leader__user").prefetch_related(
            "contracts__custom_adjustments",
        )
        cid = company_id(self.request)
        if cid is not None:
            qs = qs.filter(user__company_id=cid)
        p = self.request.query_params
        if p.get("q"):
            q = p["q"].strip()
            qs = qs.filter(
                Q(user__first_name__icontains=q) | Q(user__last_name__icontains=q)
                | Q(user__email__icontains=q) | Q(position__icontains=q)
            )
        if p.get("service"):
            qs = qs.filter(service_id=p["service"])
        if p.get("status") in ("active", "inactive"):
            qs = qs.filter(status=p["status"])
        return qs

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "on_leave_ids": on_leave_ids()}

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        cid = company_id(request)
        service = ser.validated_data["service"]
        if cid is not None and service.company_id != cid:
            raise ValidationError({"service": "Ce service appartient à une autre entreprise."})
        emp = ser.save()
        data = dict(self.get_serializer(emp).data)
        data["temporary_password"] = ser.temporary_password
        return Response(data, status=status.HTTP_201_CREATED)

    def retrieve(self, request, *args, **kwargs):
        emp = self.get_object()
        data = dict(self.get_serializer(emp).data)
        today = timezone.localdate()
        month_start = today.replace(day=1)
        att = Attendance.objects.filter(employee=emp, date__gte=month_start, date__lte=today)
        data.update({
            "contracts": ContractSerializer(emp.contracts.all(), many=True).data,
            "leaves": LeaveSerializer(emp.leaves.all()[:20], many=True).data,
            "balance": rules.leave_balance(emp).as_dict(),
            "attendance_month": {"present": att.filter(status="present").count(), "absent": att.filter(status="absent").count()},
            "payslips": PayslipSerializer(emp.payslips.all()[:12], many=True).data,
        })
        return Response(data)

    def destroy(self, request, *args, **kwargs):
        emp = self.get_object()
        if emp.contracts.exists() or emp.payslips.exists():
            raise rules.RuleError("has_history", "This employee has contracts or payslips: deactivate instead of deleting.")
        emp.user.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["post"])
    def deactivate(self, request, pk=None):
        emp = self.get_object()
        emp.status = EmployeeProfile.Status.INACTIVE
        emp.save()
        emp.user.is_active = False
        emp.user.save()
        return Response(self.get_serializer(emp).data)

    @action(detail=True, methods=["post"])
    def reactivate(self, request, pk=None):
        emp = self.get_object()
        emp.status = EmployeeProfile.Status.ACTIVE
        emp.save()
        emp.user.is_active = True
        emp.user.save()
        return Response(self.get_serializer(emp).data)

    @action(detail=True, methods=["post"], url_path="reset-password")
    def reset_password(self, request, pk=None):
        emp = self.get_object()
        password = new_password()
        emp.user.set_password(password)
        emp.user.must_change_password = True
        emp.user.save()
        return Response({"temporary_password": password})


# ------------------------------------------------------------------------------ contracts
class ContractViewSet(viewsets.ModelViewSet):
    serializer_class = ContractSerializer
    permission_classes = [IsHR]

    def get_queryset(self):
        qs = Contract.objects.select_related("employee__user__company").prefetch_related("custom_adjustments")
        cid = company_id(self.request)
        if cid is not None:
            qs = qs.filter(employee__user__company_id=cid)
        p = self.request.query_params
        if p.get("employee"):
            qs = qs.filter(employee_id=p["employee"])
        if p.get("type"):
            qs = qs.filter(type=p["type"])
        return qs

    def list(self, request, *args, **kwargs):
        items = list(self.get_queryset())
        state = request.query_params.get("state")
        if state:
            today = timezone.localdate()
            items = [c for c in items if c.state(today) == state]
        return Response(self.get_serializer(items, many=True).data)

    @transaction.atomic
    def perform_create(self, serializer):
        custom_adjustments = serializer.validated_data.pop("custom_adjustments", None)
        c = Contract(**serializer.validated_data)
        cid = company_id(self.request)
        if cid is not None and c.employee.company_id != cid:
            raise ValidationError({"employee": "Cet employé appartient à une autre entreprise."})
        rules.validate_contract(c)
        c.save()
        if custom_adjustments is not None:
            ContractAdjustment.objects.bulk_create(
                ContractAdjustment(contract=c, **item) for item in custom_adjustments
            )
        serializer.instance = c

    @transaction.atomic
    def perform_update(self, serializer):
        c = serializer.instance
        custom_adjustments = serializer.validated_data.pop("custom_adjustments", None)
        cid = company_id(self.request)
        for k, v in serializer.validated_data.items():
            setattr(c, k, v)
        if cid is not None and c.employee.company_id != cid:
            raise ValidationError({"employee": "Cet employé appartient à une autre entreprise."})
        rules.validate_contract(c)
        c.save()
        if custom_adjustments is not None:
            c.custom_adjustments.all().delete()
            ContractAdjustment.objects.bulk_create(
                ContractAdjustment(contract=c, **item) for item in custom_adjustments
            )
            if hasattr(c, "_prefetched_objects_cache"):
                c._prefetched_objects_cache.pop("custom_adjustments", None)

    @action(detail=True, methods=["post"])
    def archive(self, request, pk=None):
        c = self.get_object()
        c.archived = True
        c.save()
        return Response(self.get_serializer(c).data)


# ------------------------------------------------------------------------------ leave
class LeaveViewSet(viewsets.ModelViewSet):
    serializer_class = LeaveSerializer
    permission_classes = [IsHR]
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_queryset(self):
        qs = Leave.objects.select_related("employee__service", "employee__user", "employee__leader__user", "decided_by")
        cid = company_id(self.request)
        if cid is not None:
            qs = qs.filter(employee__user__company_id=cid)
        p = self.request.query_params
        for key in ("status", "type"):
            if p.get(key):
                qs = qs.filter(**{key: p[key]})
        if p.get("employee"):
            qs = qs.filter(employee_id=p["employee"])
        if p.get("year"):
            qs = qs.filter(start_date__year=p["year"])
        return qs

    def perform_create(self, serializer):
        lv = Leave(**serializer.validated_data)
        cid = company_id(self.request)
        if cid is not None and lv.employee.company_id != cid:
            raise ValidationError({"employee": "Cet employé appartient à une autre entreprise."})
        rules.validate_leave(lv)
        lv.save()
        serializer.instance = lv

    def perform_update(self, serializer):
        lv = serializer.instance
        if lv.status != Leave.Status.PENDING:
            raise rules.RuleError("not_pending", "Only pending requests can be modified.")
        for k, v in serializer.validated_data.items():
            setattr(lv, k, v)
        cid = company_id(self.request)
        if cid is not None and lv.employee.company_id != cid:
            raise ValidationError({"employee": "Cet employé appartient à une autre entreprise."})
        rules.validate_leave(lv)
        lv.save()

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        lv = rules.decide_leave(self.get_object(), True, request.user, str(request.data.get("comment", "")))
        return Response(self.get_serializer(lv).data)

    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        lv = rules.decide_leave(self.get_object(), False, request.user, str(request.data.get("comment", "")))
        return Response(self.get_serializer(lv).data)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        lv = rules.cancel_leave(self.get_object(), by_employee=False)
        return Response(self.get_serializer(lv).data)


# ------------------------------------------------------------------------------ attendance
class AttendanceViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = AttendanceSerializer
    permission_classes = [IsHR]

    def get_queryset(self):
        qs = Attendance.objects.select_related("employee__user", "employee__service")
        cid = company_id(self.request)
        if cid is not None:
            qs = qs.filter(employee__user__company_id=cid)
        p = self.request.query_params
        if p.get("employee"):
            qs = qs.filter(employee_id=p["employee"])
        if p.get("month"):
            first, last = rules.month_bounds(parse_month(p["month"]))
            qs = qs.filter(date__gte=first, date__lte=last)
        return qs

    @action(detail=False, methods=["get"])
    def day(self, request):
        on = parse_day(request.query_params.get("date"))
        cid = company_id(request)
        rows = rules.day_sheet(on, cid)
        counts = Counter(r["state"] for r in rows)
        return Response({
            "date": on.isoformat(), "working_day": rules.is_working_day(on), "counts": counts,
            "rows": [{"employee": r["employee"].id, "employee_name": r["employee"].full_name,
                      "service_name": r["employee"].service.name, "state": r["state"],
                      "attendance": AttendanceSerializer(r["attendance"]).data if r["attendance"] else None} for r in rows],
        })

    @action(detail=False, methods=["post"])
    def mark(self, request):
        cid = company_id(request)
        qs = EmployeeProfile.objects.all() if cid is None else EmployeeProfile.objects.filter(user__company_id=cid)
        emp = get_object_or_404(qs, pk=request.data.get("employee"))
        on = parse_day(request.data.get("date"))
        state = request.data.get("status")
        if state not in ("present", "absent"):
            raise ValidationError({"status": "present or absent"})
        if on > timezone.localdate():
            raise rules.RuleError("future_date", "Attendance cannot be recorded in the future.")
        rec, _ = Attendance.objects.get_or_create(employee=emp, date=on)
        ser = AttendanceSerializer(rec, data={**request.data, "employee": emp.id, "date": on.isoformat(), "status": state}, partial=True)
        ser.is_valid(raise_exception=True)
        ser.save()
        if state == "absent":
            rec.refresh_from_db()
            rec.check_in = rec.check_out = None
            rec.save()
        return Response(AttendanceSerializer(rec).data)


# ------------------------------------------------------------------------------ payroll
class PayslipViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    serializer_class = PayslipSerializer
    permission_classes = [CanManagePayroll]
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_queryset(self):
        qs = Payslip.objects.select_related("employee__service", "employee__user__company").prefetch_related(
            "custom_adjustments"
        )
        cid = company_id(self.request)
        if cid is not None:
            qs = qs.filter(employee__user__company_id=cid)
        p = self.request.query_params
        if p.get("period"):
            qs = qs.filter(period=parse_month(p["period"]))
        if p.get("employee"):
            qs = qs.filter(employee_id=p["employee"])
        if p.get("status"):
            qs = qs.filter(status=p["status"])
        return qs

    @transaction.atomic
    def perform_update(self, serializer):
        p = serializer.instance
        if "paid_at" in serializer.validated_data:
            raise ValidationError({"paid_at": "Set this date for the selected payroll period."})
        if p.status == Payslip.Status.VALIDATED:
            raise rules.RuleError("already_validated", "A validated payslip cannot be changed.")
        for k, v in serializer.validated_data.items():
            setattr(p, k, v)
        rules.compute_payslip(p).save()

    @action(detail=False, methods=["post"])
    def generate(self, request):
        return Response(rules.generate_payroll(parse_month(request.data.get("period")), company_id(request)))

    @action(detail=True, methods=["post"])
    def validate(self, request, pk=None):
        return Response(self.get_serializer(rules.validate_payslip(self.get_object())).data)

    @action(detail=False, methods=["post"], url_path="validate-all")
    @transaction.atomic
    def validate_all(self, request):
        period = parse_month(request.data.get("period"))
        all_slips = Payslip.objects.filter(period=period)
        cid = company_id(request)
        if cid is not None:
            all_slips = all_slips.filter(employee__user__company_id=cid)

        updated = 0
        paid_at = None
        if "paid_at" in request.data:
            raw_paid_at = request.data.get("paid_at")
            if raw_paid_at in (None, ""):
                paid_at = None
            elif isinstance(raw_paid_at, str):
                try:
                    paid_at = date.fromisoformat(raw_paid_at)
                except ValueError:
                    raise ValidationError({"paid_at": "Use the format YYYY-MM-DD or null."})
            else:
                raise ValidationError({"paid_at": "Use the format YYYY-MM-DD or null."})

            if cid is None:
                company_ids = set(all_slips.values_list("employee__user__company_id", flat=True).distinct())
                if len(company_ids) != 1 or None in company_ids:
                    raise ValidationError({"company": "A payment date can only be applied to one company at a time."})
            if not all_slips.exists():
                raise ValidationError({"period": "Generate payslips for this month before setting a payment date."})
            updated = all_slips.update(paid_at=paid_at)

        n = 0
        drafts = all_slips.filter(status=Payslip.Status.DRAFT)
        for p in drafts:
            rules.validate_payslip(p)
            n += 1
        return Response({
            "validated": n,
            "updated": updated,
            "paid_at": paid_at.isoformat() if paid_at else None,
        })


@api_view(["GET"])
@permission_classes([AllowAny])
def public_settings(request):
    r = settings.HR_RULES
    return Response({"currency": r["CURRENCY"], "weekend": r["WEEKEND"], "annual_leave_per_month": float(r["ANNUAL_LEAVE_DAYS_PER_MONTH"]),
                     "max_leave_days": r["MAX_LEAVE_DAYS"], "social_security_rate": float(r["SOCIAL_SECURITY_RATE"]),
                     "demo": bool(getattr(settings, "DEMO", False)), "today": timezone.localdate().isoformat()})


# ------------------------------------------------------------------------------ dashboard
@api_view(["GET"])
@permission_classes([IsHR])
def dashboard(request):
    today = timezone.localdate()
    cid = company_id(request)
    active = EmployeeProfile.objects.filter(status=EmployeeProfile.Status.ACTIVE)
    if cid is not None:
        active = active.filter(user__company_id=cid)
    leave_ids = on_leave_ids(today, cid) & set(active.values_list("id", flat=True))
    contracts_qs = Contract.objects.select_related("employee").filter(archived=False)
    if cid is not None:
        contracts_qs = contracts_qs.filter(employee__user__company_id=cid)
    contracts = [c for c in contracts_qs if c.state(today) == "active"]
    ending = sorted([c for c in contracts if c.end_date and c.end_date <= today + timedelta(days=45)], key=lambda c: c.end_date)
    sheet = rules.day_sheet(today, cid)
    last_period = Payslip.objects.order_by("-period").values_list("period", flat=True).first()
    payroll = None
    if last_period:
        payslips = Payslip.objects.filter(period=last_period)
        if cid is not None:
            payslips = payslips.filter(employee__user__company_id=cid)
        agg = payslips.aggregate(total=Sum("net"), n=Count("id"))
        payroll = {"period": last_period.isoformat(), "total_net": float(agg["total"] or 0), "count": agg["n"],
                   "validated": payslips.filter(status="validated").count()}
    hires = Counter()
    hires_qs = EmployeeProfile.objects.filter(hire_date__gte=today.replace(day=1) - timedelta(days=365))
    if cid is not None:
        hires_qs = hires_qs.filter(user__company_id=cid)
    for d in hires_qs.values_list("hire_date", flat=True):
        hires[d.strftime("%Y-%m")] += 1
    months = []
    m = today.replace(day=1)
    for _ in range(12):
        months.append(m.strftime("%Y-%m"))
        m = (m - timedelta(days=1)).replace(day=1)
    return Response({
        "today": today.isoformat(),
        "employees": active.count(),
        "on_leave": len(leave_ids),
        "services": (Service.objects.filter(company_id=cid) if cid is not None else Service.objects).count(),
        "pending_leaves": (Leave.objects.filter(employee__user__company_id=cid) if cid is not None else Leave.objects).filter(status=Leave.Status.PENDING).count(),
        "active_contracts": len(contracts),
        "contracts_by_type": dict(Counter(c.type for c in contracts)),
        "contracts_ending": [{"id": c.id, "employee": c.employee_id, "employee_name": c.employee.full_name, "type": c.type,
                              "end_date": c.end_date.isoformat()} for c in ending[:8]],
        "attendance_today": {"working_day": rules.is_working_day(today), **Counter(r["state"] for r in sheet)},
        "headcount_by_service": list((Service.objects.filter(company_id=cid) if cid is not None else Service.objects)
                                     .annotate(n=Count("employees", filter=Q(employees__status="active")))
                                     .values("id", "name", "n")),
        "leaves_by_type": dict((Leave.objects.filter(employee__user__company_id=cid) if cid is not None else Leave.objects)
                               .filter(status="approved", start_date__year=today.year)
                               .values_list("type").annotate(d=Sum("days")).values_list("type", "d")),
        "hires_by_month": [{"month": mm, "n": hires.get(mm, 0)} for mm in reversed(months)],
        "payroll": payroll,
        "pending_list": LeaveSerializer((Leave.objects.filter(employee__user__company_id=cid) if cid is not None else Leave.objects).filter(status="pending").select_related("employee__service", "employee__user")[:6], many=True).data,
    })


# ------------------------------------------------------------------------------ employee portal (/api/me/...)
def me_employee(request) -> EmployeeProfile:
    return request.user.employee_profile


@api_view(["GET", "PATCH"])
@permission_classes([IsEmployee])
def my_profile(request):
    emp = me_employee(request)
    if request.method == "PATCH":
        allowed = {k: v for k, v in request.data.items() if k in ("phone", "address")}
        ser = EmployeeProfileSerializer(emp, data=allowed, partial=True)
        ser.is_valid(raise_exception=True)
        ser.save()
    data = dict(EmployeeProfileSerializer(emp).data)
    c = rules.active_contract(emp)
    data["contract_detail"] = ContractSerializer(c).data if c else None
    data["balance"] = rules.leave_balance(emp).as_dict()
    return Response(data)


@api_view(["GET", "POST"])
@permission_classes([IsEmployee])
def my_leaves(request):
    emp = me_employee(request)
    if request.method == "POST":
        ser = MyLeaveSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        lv = Leave(employee=emp, **ser.validated_data)
        rules.validate_leave(lv, by_employee=True)
        lv.save()
        return Response(MyLeaveSerializer(lv).data, status=status.HTTP_201_CREATED)
    return Response({"balance": rules.leave_balance(emp).as_dict(),
                     "leaves": MyLeaveSerializer(emp.leaves.select_related("decided_by"), many=True).data})


@api_view(["POST"])
@permission_classes([IsEmployee])
def my_leave_cancel(request, pk):
    lv = get_object_or_404(Leave, pk=pk, employee=me_employee(request))
    return Response(MyLeaveSerializer(rules.cancel_leave(lv, by_employee=True)).data)


@api_view(["GET"])
@permission_classes([IsEmployee])
def my_attendance(request):
    emp = me_employee(request)
    first, last = rules.month_bounds(parse_month(request.query_params.get("month")))
    recs = Attendance.objects.filter(employee=emp, date__gte=first, date__lte=last)
    today = Attendance.objects.filter(employee=emp, date=timezone.localdate()).first()
    hours = sum(r.hours or 0 for r in recs)
    return Response({"month": first.strftime("%Y-%m"), "records": AttendanceSerializer(recs, many=True).data,
                     "today": AttendanceSerializer(today).data if today else None, "total_hours": round(hours, 2),
                     "present": recs.filter(status="present").count(), "absent": recs.filter(status="absent").count(),
                     "state": rules.employee_state(emp)})


@api_view(["POST"])
@permission_classes([IsEmployee])
def my_clock(request):
    return Response(AttendanceSerializer(rules.clock(me_employee(request))).data)


@api_view(["GET"])
@permission_classes([IsEmployee])
def my_payslips(request):
    qs = Payslip.objects.filter(employee=me_employee(request), status=Payslip.Status.VALIDATED).select_related("employee__service")
    return Response(PayslipSerializer(qs, many=True).data)


@api_view(["GET"])
@permission_classes([IsEmployee])
def my_payslip(request, pk):
    p = get_object_or_404(Payslip, pk=pk, employee=me_employee(request), status=Payslip.Status.VALIDATED)
    return Response(PayslipSerializer(p).data)
