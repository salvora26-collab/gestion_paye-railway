import secrets

from django.conf import settings
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework import serializers

from . import rules
from accounts.models import CompanyLeader

from .models import Application, Attendance, Contract, EmployeeProfile, JobOffer, Leave, Payslip, Service

User = get_user_model()


class ServiceSerializer(serializers.ModelSerializer):
    employee_count = serializers.IntegerField(read_only=True, default=0)
    company_id = serializers.IntegerField(read_only=True)

    class Meta:
        model = Service
        fields = ["id", "name", "description", "employee_count", "company_id"]


class ContractSummary(serializers.ModelSerializer):
    class Meta:
        model = Contract
        fields = ["id", "type", "start_date", "end_date", "monthly_salary"]


class EmployeeProfileSerializer(serializers.ModelSerializer):
    first_name = serializers.CharField(source="user.first_name")
    last_name = serializers.CharField(source="user.last_name")
    email = serializers.EmailField(source="user.email")
    leader = serializers.PrimaryKeyRelatedField(queryset=CompanyLeader.objects.all(), required=False)
    service_name = serializers.CharField(source="service.name", read_only=True)
    company_id = serializers.IntegerField(source="user.company_id", read_only=True)
    leader_name = serializers.SerializerMethodField()
    state = serializers.SerializerMethodField()
    has_account = serializers.BooleanField(read_only=True, default=True)
    contract = serializers.SerializerMethodField()

    class Meta:
        model = EmployeeProfile
        fields = ["id", "first_name", "last_name", "email", "phone", "address", "birth_date", "service", "service_name",
                  "company_id", "leader", "leader_name", "role", "position", "hire_date", "status", "state", "skills",
                  "has_account", "contract", "created_at"]
        read_only_fields = ["created_at"]

    def validate_email(self, value):
        email = value.strip().lower()
        user = self.instance.user if self.instance else None
        conflicts = User.objects.filter(email__iexact=email)
        username_conflicts = User.objects.filter(username__iexact=email)
        if user:
            conflicts = conflicts.exclude(pk=user.pk)
            username_conflicts = username_conflicts.exclude(pk=user.pk)
        if conflicts.exists() or username_conflicts.exists():
            raise serializers.ValidationError("A user account already uses this email.")
        return email

    def get_state(self, obj):
        on_leave = self.context.get("on_leave_ids")
        if on_leave is not None:
            return "inactive" if obj.status == EmployeeProfile.Status.INACTIVE else ("on_leave" if obj.id in on_leave else "active")
        return rules.employee_state(obj)

    def get_leader_name(self, obj):
        if obj.leader.user_id:
            return obj.leader.user.get_full_name().strip() or obj.leader.user.email
        return obj.leader.name

    def get_contract(self, obj):
        c = rules.active_contract(obj)
        return ContractSummary(c).data if c else None

    def validate(self, data):
        role = data.get("role", self.instance.role if self.instance else EmployeeProfile.Role.EMPLOYEE)
        current_role = self.instance.role if self.instance else EmployeeProfile.Role.EMPLOYEE
        requester = getattr(self.context.get("request"), "user", None)
        if role != current_role:
            if role == EmployeeProfile.Role.SUPER_ADMIN:
                raise serializers.ValidationError(
                    {"role": "Le rôle superadministrateur est réservé à l'administration de la plateforme."}
                )
            if role == EmployeeProfile.Role.COMPANY_ADMIN and not (
                requester and (requester.is_super_admin or requester.is_superuser)
            ):
                raise serializers.ValidationError(
                    {"role": "Seul le superadministrateur peut attribuer le rôle d'administrateur d'entreprise."}
                )
            if role in (EmployeeProfile.Role.HR_MANAGER, EmployeeProfile.Role.PAYROLL_MANAGER) and not (
                requester and requester.is_company_admin
            ):
                raise serializers.ValidationError(
                    {"role": "Seul un administrateur d'entreprise peut attribuer les rôles RH et paie."}
                )

        service = data.get("service", self.instance.service if self.instance else None)
        if self.instance is None and service is not None and service.company_id is not None:
            leader = None
            if requester and requester.company_id == service.company_id:
                leader = CompanyLeader.objects.filter(user=requester, company_id=service.company_id).first()
            if leader is None:
                leader = service.company.director
            if leader is None or leader.company_id != service.company_id:
                raise serializers.ValidationError(
                    {"leader": "Configure a director for this company before creating employees."}
                )
            data["leader"] = leader
        leader = data.get("leader", self.instance.leader if self.instance else None)
        if service is not None and (service.company_id is None or leader is None or leader.company_id != service.company_id):
            raise serializers.ValidationError({"leader": "Choose a director from the service's company."})
        if leader and leader.user_id and not leader.user.is_active and (
            self.instance is None or leader.pk != self.instance.leader_id
        ):
            raise serializers.ValidationError({"leader": "Choose an active director."})
        if self.instance and service and service.company_id != self.instance.user.company_id:
            raise serializers.ValidationError({"service": "An employee cannot be moved to another company."})
        birth = data.get("birth_date")
        if birth and birth > timezone.localdate():
            raise serializers.ValidationError({"birth_date": "The date of birth is in the future."})
        return data

    def create(self, validated_data):
        user_data = validated_data.pop("user")
        service = validated_data["service"]
        role = validated_data.get("role", EmployeeProfile.Role.EMPLOYEE)
        password = secrets.token_urlsafe(12)
        email = user_data["email"]
        username_conflict = User.objects.filter(username__iexact=email).exists()
        if username_conflict:
            raise serializers.ValidationError({"email": "A login already uses this email."})
        user = User.objects.create_user(
            username=email,
            email=email,
            password=password,
            first_name=user_data["first_name"],
            last_name=user_data["last_name"],
            role=role,
            company=service.company,
            must_change_password=True,
        )
        self.temporary_password = password
        return EmployeeProfile.objects.create(user=user, **validated_data)

    def update(self, instance, validated_data):
        user_data = validated_data.pop("user", {})
        for field, value in user_data.items():
            setattr(instance.user, field, value)
        if "email" in user_data:
            instance.user.username = user_data["email"]
        if user_data:
            instance.user.save()
        return super().update(instance, validated_data)

class ContractSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="employee.full_name", read_only=True)
    daily_salary = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    state = serializers.SerializerMethodField()

    class Meta:
        model = Contract
        fields = ["id", "employee", "employee_name", "type", "start_date", "end_date", "monthly_salary", "daily_salary",
                  "archived", "notes", "state", "created_at"]
        read_only_fields = ["archived", "created_at"]

    def get_state(self, obj):
        return obj.state()


class LeaveSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="employee.full_name", read_only=True)
    service_name = serializers.CharField(source="employee.service.name", read_only=True)
    decided_by_name = serializers.SerializerMethodField()

    class Meta:
        model = Leave
        fields = ["id", "employee", "employee_name", "service_name", "type", "start_date", "end_date", "days", "reason",
                  "status", "decided_by_name", "decided_at", "decision_comment", "created_at"]
        read_only_fields = ["days", "status", "decided_at", "decision_comment", "created_at"]

    def get_decided_by_name(self, obj):
        u = obj.decided_by
        return None if u is None else (f"{u.first_name} {u.last_name}".strip() or u.email)


class MyLeaveSerializer(LeaveSerializer):
    class Meta(LeaveSerializer.Meta):
        read_only_fields = LeaveSerializer.Meta.read_only_fields + ["employee"]


class AttendanceSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="employee.full_name", read_only=True)
    hours = serializers.FloatField(read_only=True)

    class Meta:
        model = Attendance
        fields = ["id", "employee", "employee_name", "date", "status", "check_in", "check_out", "hours", "note"]


class PayslipSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="employee.full_name", read_only=True)
    service_name = serializers.CharField(source="employee.service.name", read_only=True)
    position = serializers.CharField(source="employee.position", read_only=True)
    hire_date = serializers.DateField(source="employee.hire_date", read_only=True)
    social_security_rate = serializers.SerializerMethodField()
    currency = serializers.SerializerMethodField()

    class Meta:
        model = Payslip
        fields = ["id", "employee", "employee_name", "service_name", "position", "hire_date", "period", "contract_type",
                  "base_salary", "prorata_days", "bonus", "advance", "absence_days", "unpaid_leave_days",
                  "monthly_working_days",
                  "absence_deduction", "gross", "social_security", "social_security_rate", "net", "currency",
                  "status", "created_at", "validated_at"]
        read_only_fields = [f for f in fields if f not in ("bonus", "advance")]

    def get_social_security_rate(self, obj):
        return float(settings.HR_RULES["SOCIAL_SECURITY_RATE"])

    def get_currency(self, obj):
        return settings.HR_RULES["CURRENCY"]


class JobOfferSerializer(serializers.ModelSerializer):
    service_name = serializers.CharField(source="service.name", read_only=True, default=None)
    is_open = serializers.BooleanField(read_only=True)
    applications_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = JobOffer
        fields = ["id", "title", "service", "service_name", "contract_type", "location", "description", "requirements",
                  "deadline", "status", "is_open", "applications_count", "created_at"]
        read_only_fields = ["created_at"]


class PublicJobOfferSerializer(serializers.ModelSerializer):
    service_name = serializers.CharField(source="service.name", read_only=True, default=None)

    class Meta:
        model = JobOffer
        fields = ["id", "title", "service_name", "contract_type", "location", "description", "requirements", "deadline"]


class ApplicationSerializer(serializers.ModelSerializer):
    offer_title = serializers.CharField(source="offer.title", read_only=True)
    has_cv = serializers.SerializerMethodField()

    class Meta:
        model = Application
        fields = ["id", "offer", "offer_title", "first_name", "last_name", "email", "phone", "cover_letter", "has_cv",
                  "status", "interview_at", "hr_notes", "employee", "created_at"]
        read_only_fields = ["offer", "first_name", "last_name", "email", "phone", "cover_letter", "employee", "created_at"]

    def get_has_cv(self, obj):
        return bool(obj.cv)


class PublicApplicationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Application
        fields = ["first_name", "last_name", "email", "phone", "cover_letter", "cv"]

    def validate_email(self, value):
        return value.strip().lower()

    def validate_cv(self, f):
        if f.size > settings.HR_RULES["CV_MAX_BYTES"]:
            raise serializers.ValidationError("The CV must be a PDF of 2 MB at most.")
        head = f.read(5)
        f.seek(0)
        if head != b"%PDF-" or not f.name.lower().endswith(".pdf"):
            raise serializers.ValidationError("The CV must be a PDF file.")
        return f
