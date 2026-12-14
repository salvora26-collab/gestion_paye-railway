import secrets
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework import serializers

from . import rules
from accounts.models import CompanyLeader

from .models import (Attendance, Contract, ContractAdjustment, EmployeeProfile, Leave, Payslip,
                     PayslipAdjustment, Service)

User = get_user_model()


class ServiceSerializer(serializers.ModelSerializer):
    employee_count = serializers.IntegerField(read_only=True, default=0)
    company_id = serializers.IntegerField(read_only=True)
    manager = serializers.PrimaryKeyRelatedField(
        queryset=EmployeeProfile.objects.all(), required=False, allow_null=True,
    )
    manager_name = serializers.SerializerMethodField()

    class Meta:
        model = Service
        fields = ["id", "name", "description", "employee_count", "company_id", "manager", "manager_name"]

    def get_fields(self):
        fields = super().get_fields()
        request = self.context.get("request")
        company_id = getattr(getattr(request, "user", None), "company_id", None)
        if company_id is not None:
            fields["manager"].queryset = EmployeeProfile.objects.filter(user__company_id=company_id)
        return fields

    def get_manager_name(self, obj):
        return obj.manager.full_name if obj.manager_id else ""

    def validate(self, attrs):
        request = self.context.get("request")
        manager = attrs.get("manager", self.instance.manager if self.instance else None)
        company_id = self.instance.company_id if self.instance else getattr(
            getattr(request, "user", None), "company_id", None,
        )
        if company_id is None and manager:
            company_id = manager.company_id
        service = self.instance or Service()
        service.company_id = company_id
        service.manager = manager
        try:
            service.clean()
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict) from exc
        return attrs


class ContractSummary(serializers.ModelSerializer):
    class Meta:
        model = Contract
        fields = ["id", "type", "start_date", "end_date", "monthly_salary", "irpp_ts_rate", "audiovisual_fee",
                  "tdl_amount", "transport_allowance"]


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
                  "company_id", "leader", "leader_name", "role", "position", "matricule", "cnps_number",
                  "professional_category", "bank_name", "payment_method", "hire_date", "status", "state", "skills", "has_account",
                  "contract", "created_at"]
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
                requester and (requester.is_company_admin or requester.is_super_admin or requester.is_superuser)
            ):
                raise serializers.ValidationError(
                    {"role": "Seul un administrateur peut attribuer les rôles RH et paie."}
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

class ContractAdjustmentSerializer(serializers.ModelSerializer):
    label = serializers.CharField(max_length=100, allow_blank=False, trim_whitespace=True)
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0.01"))

    class Meta:
        model = ContractAdjustment
        fields = ["id", "label", "kind", "amount"]
        read_only_fields = ["id"]


class ContractSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="employee.full_name", read_only=True)
    daily_salary = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    state = serializers.SerializerMethodField()
    custom_adjustments = ContractAdjustmentSerializer(many=True, required=False)

    class Meta:
        model = Contract
        fields = ["id", "employee", "employee_name", "type", "start_date", "end_date", "monthly_salary", "daily_salary",
                  "transport_allowance", "irpp_ts_rate", "audiovisual_fee", "tdl_amount", "archived", "notes", "state",
                  "custom_adjustments", "created_at"]
        read_only_fields = ["irpp_ts_rate", "audiovisual_fee", "tdl_amount", "archived", "created_at"]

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


class PayslipAdjustmentSerializer(serializers.ModelSerializer):
    label = serializers.CharField(max_length=100, allow_blank=False, trim_whitespace=True)
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0.01"))

    class Meta:
        model = PayslipAdjustment
        fields = ["id", "label", "kind", "amount"]
        read_only_fields = ["id"]


class PayslipSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="employee.full_name", read_only=True)
    service_name = serializers.CharField(source="employee.service.name", read_only=True)
    position = serializers.CharField(source="employee.position", read_only=True)
    hire_date = serializers.DateField(source="employee.hire_date", read_only=True)
    company_name = serializers.CharField(source="employee.user.company.legal_name", read_only=True, default="")
    company_acronym = serializers.CharField(source="employee.user.company.acronym", read_only=True, default="")
    company_city = serializers.CharField(source="employee.user.company.city", read_only=True, default="")
    company_email = serializers.CharField(source="employee.user.company.email", read_only=True, default="")
    company_localisation = serializers.CharField(source="employee.user.company.localisation", read_only=True, default="")
    company_niu = serializers.CharField(source="employee.user.company.tax_identification_number", read_only=True, default="")
    company_postal_box = serializers.CharField(source="employee.user.company.postal_box", read_only=True, default="")
    company_cnps_number = serializers.CharField(source="employee.user.company.cnps_employer_number", read_only=True, default="")
    company_rccm = serializers.CharField(source="employee.user.company.rccm", read_only=True, default="")
    company_logo = serializers.SerializerMethodField()
    social_security_rate = serializers.SerializerMethodField()
    currency = serializers.SerializerMethodField()
    custom_adjustments = PayslipAdjustmentSerializer(many=True, read_only=True)

    class Meta:
        model = Payslip
        fields = ["id", "employee", "employee_name", "service_name", "position", "hire_date", "company_name",
                  "company_acronym", "company_city", "company_email", "company_localisation", "company_niu",
                  "company_postal_box", "company_cnps_number", "company_rccm", "company_logo", "period",
                  "payment_method", "paid_at", "contract_type",
                  "base_salary", "prorata_days", "bonus", "advance", "absence_days", "unpaid_leave_days",
                  "monthly_working_days", "transport_allowance",
                  "absence_deduction", "gross", "social_security", "social_security_rate", "audiovisual_fee",
                  "irpp_ts_rate", "irpp_ts_amount", "cac_irpp", "tdl_amount", "net", "currency", "status",
                  "custom_adjustments", "created_at", "validated_at"]
        read_only_fields = [f for f in fields if f not in ("bonus", "advance", "paid_at")]

    def get_social_security_rate(self, obj):
        return float(obj.social_security_rate)

    def get_company_logo(self, obj):
        company = obj.employee.user.company
        if not company or not company.logo:
            return None
        logo_url = company.logo.url
        request = self.context.get("request")
        return request.build_absolute_uri(logo_url) if request else logo_url

    def get_currency(self, obj):
        return settings.HR_RULES["CURRENCY"]

    def validate(self, attrs):
        if "custom_adjustments" in self.initial_data:
            raise serializers.ValidationError({
                "custom_adjustments": "Configure the custom lines on the employee's contract."
            })
        return attrs
