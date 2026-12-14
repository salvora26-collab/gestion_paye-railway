"""Data model, following the conceptual model (MCD) of the 2025 report:
SERVICE, EMPLOYE, CONTRAT, CONGE, SALAIRE (payslips), POINTAGE (attendance), OFFRE and CANDIDATURE.
The business rules live in hr/rules.py so that they can be tested without the API.
"""

from datetime import date
from decimal import Decimal

from django.conf import settings
from django.apps import apps
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone


def cv_path(instance, filename):
    return f"cvs/{timezone.now():%Y/%m}/application-{instance.offer_id}-{timezone.now():%H%M%S%f}.pdf"


class Service(models.Model):
    company = models.ForeignKey("accounts.Company", null=True, blank=True, on_delete=models.PROTECT,
                                related_name="services")
    manager = models.ForeignKey("EmployeeProfile", null=True, blank=True, on_delete=models.PROTECT,
                                related_name="managed_services")
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["company", "name"], name="unique_service_name_per_company")
        ]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        if not self.company_id:
            raise ValidationError({"company": "A service must belong to a company."})
        if self.manager_id:
            if self.manager.company_id != self.company_id:
                raise ValidationError({"manager": "The service manager must belong to the same company."})
        elif EmployeeProfile.objects.filter(user__company_id=self.company_id).exists():
            raise ValidationError({"manager": "Choose an employee from this company as the service manager."})


class EmployeeProfile(models.Model):
    class Role(models.TextChoices):
        EMPLOYEE = "employee", "Collaborateur"
        SUPER_ADMIN = "super_admin", "Administrateur de la plateforme"
        COMPANY_ADMIN = "company_admin", "Administrateur de compte entreprise"
        HR_MANAGER = "hr_manager", "Responsable Capital Humain"
        PAYROLL_MANAGER = "payroll_manager", "Responsable Paie et Conformité"

    class PaymentMethod(models.TextChoices):
        BANK_TRANSFER = "bank_transfer", "Virement bancaire"
        CASH = "cash", "Espèces"
        CHEQUE = "cheque", "Chèque"
        MOBILE_MONEY = "mobile_money", "Mobile Money"
        POSTAL_ORDER = "postal_order", "Mandat postal"
        OTHER = "other", "Autre"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive"   # left the company; kept for history

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="employee_profile")
    leader = models.ForeignKey("accounts.CompanyLeader", on_delete=models.PROTECT, related_name="employees")
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.EMPLOYEE)
    birth_date = models.DateField(null=True, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    address = models.TextField(blank=True)
    service = models.ForeignKey(Service, on_delete=models.PROTECT, related_name="employees")  # rule: every employee has a service
    position = models.CharField(max_length=120, blank=True)
    matricule = models.CharField(max_length=50, blank=True)
    cnps_number = models.CharField(max_length=50, blank=True)
    professional_category = models.CharField(max_length=100, blank=True)
    bank_name = models.CharField(max_length=120, blank=True)
    payment_method = models.CharField(max_length=20, choices=PaymentMethod.choices, blank=True, default="")
    hire_date = models.DateField(default=date.today)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    skills = models.CharField(max_length=300, blank=True, help_text="comma-separated")
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        update_fields = kwargs.get("update_fields")
        if update_fields is None or "role" in update_fields:
            User = apps.get_model(settings.AUTH_USER_MODEL)
            User.objects.filter(pk=self.user_id).exclude(role=self.role).update(role=self.role)

    class Meta:
        ordering = ["user__last_name", "user__first_name"]

    def __str__(self):
        return self.full_name

    @property
    def full_name(self):
        return f"{self.user.first_name} {self.user.last_name}"

    @property
    def first_name(self):
        return self.user.first_name

    @property
    def last_name(self):
        return self.user.last_name

    @property
    def email(self):
        return self.user.email

    @property
    def company(self):
        return self.user.company

    @property
    def company_id(self):
        return self.user.company_id







class Contract(models.Model):
    class Type(models.TextChoices):
        CDI = "CDI", "CDI"            # permanent
        CDD = "CDD", "CDD"            # fixed-term
        INTERNSHIP = "STAGE", "Stage"
        TEMPORARY = "INTERIM", "Intérim"

    employee = models.ForeignKey(EmployeeProfile, on_delete=models.CASCADE, related_name="contracts")
    type = models.CharField(max_length=10, choices=Type.choices)
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)      # empty for a CDI
    monthly_salary = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0"))])
    transport_allowance = models.DecimalField(
        "Transport mensuel",
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0"))],
    )
    irpp_ts_rate = models.DecimalField(
        "IRPP/TS",
        max_digits=4,
        decimal_places=2,
        default=Decimal("10.00"),
        editable=False,
        help_text="Impôt sur le revenu des personnes physiques (IRPP/TS), taux déterminé automatiquement selon le salaire mensuel.",
    )
    audiovisual_fee = models.DecimalField(
        "Redevance Audiovisuelle",
        max_digits=8,
        decimal_places=2,
        default=Decimal("0.00"),
        editable=False,
        help_text="Montant déterminé automatiquement selon le salaire mensuel.",
    )
    tdl_amount = models.DecimalField(
        "TDL",
        max_digits=8,
        decimal_places=2,
        default=Decimal("0.00"),
        editable=False,
        help_text="Montant déterminé automatiquement selon le salaire mensuel.",
    )
    archived = models.BooleanField(default=False)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-start_date"]

    def __str__(self):
        return f"{self.type} – {self.employee}"

    def _irpp_ts_rate_for_salary(self) -> Decimal:
        salary = Decimal(str(self.monthly_salary))
        if salary <= Decimal("2000000"):
            return Decimal("10.00")
        if salary <= Decimal("3000000"):
            return Decimal("15.00")
        if salary <= Decimal("5000000"):
            return Decimal("25.00")
        return Decimal("35.00")

    def _audiovisual_fee_for_salary(self) -> Decimal:
        salary = Decimal(str(self.monthly_salary))
        brackets = (
            (Decimal("62000"), Decimal("0.00")),
            (Decimal("100000"), Decimal("750.00")),
            (Decimal("200000"), Decimal("1950.00")),
            (Decimal("300000"), Decimal("3250.00")),
            (Decimal("400000"), Decimal("4550.00")),
            (Decimal("500000"), Decimal("5850.00")),
            (Decimal("600000"), Decimal("7150.00")),
            (Decimal("700000"), Decimal("8450.00")),
            (Decimal("800000"), Decimal("9750.00")),
            (Decimal("900000"), Decimal("11050.00")),
            (Decimal("1000000"), Decimal("12350.00")),
        )
        for upper_limit, amount in brackets:
            if salary <= upper_limit:
                return amount
        return Decimal("13000.00")

    def _tdl_amount_for_salary(self) -> Decimal:
        salary = Decimal(str(self.monthly_salary))
        if salary < Decimal("62000"):
            return Decimal("0.00")
        brackets = (
            (Decimal("75000"), Decimal("3000.00")),
            (Decimal("100000"), Decimal("6000.00")),
            (Decimal("125000"), Decimal("9000.00")),
            (Decimal("150000"), Decimal("12000.00")),
            (Decimal("200000"), Decimal("15000.00")),
            (Decimal("250000"), Decimal("18000.00")),
            (Decimal("300000"), Decimal("24000.00")),
            (Decimal("500000"), Decimal("27000.00")),
        )
        for upper_limit, amount in brackets:
            if salary <= upper_limit:
                return amount
        return Decimal("30000.00")

    def save(self, *args, **kwargs):
        self.irpp_ts_rate = self._irpp_ts_rate_for_salary()
        self.audiovisual_fee = self._audiovisual_fee_for_salary()
        self.tdl_amount = self._tdl_amount_for_salary()
        update_fields = kwargs.get("update_fields")
        if update_fields:
            kwargs["update_fields"] = set(update_fields) | {"irpp_ts_rate", "audiovisual_fee", "tdl_amount"}
        return super().save(*args, **kwargs)

    @property
    def daily_salary(self) -> Decimal:
        days = Decimal(self.employee.company.monthly_working_days)
        return (self.monthly_salary / days).quantize(Decimal("0.01"))

    def state(self, on: date | None = None) -> str:
        on = on or timezone.localdate()
        if self.archived:
            return "archived"
        if self.start_date > on:
            return "upcoming"
        if self.end_date and self.end_date < on:
            return "ended"
        return "active"


class ContractAdjustment(models.Model):
    class Kind(models.TextChoices):
        SUPPLEMENT = "supplement", "Surplus"
        DEDUCTION = "deduction", "Retenue"

    contract = models.ForeignKey(Contract, on_delete=models.CASCADE, related_name="custom_adjustments")
    label = models.CharField(max_length=100)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )

    class Meta:
        ordering = ["id"]
        verbose_name = "ajustement personnalisé du contrat"
        verbose_name_plural = "ajustements personnalisés du contrat"

    def __str__(self):
        return f"{self.label} ({self.get_kind_display()})"







class Leave(models.Model):
    class Type(models.TextChoices):
        ANNUAL = "annual", "Annual"
        SICK = "sick", "Sick"
        MATERNITY = "maternity", "Maternity"
        PATERNITY = "paternity", "Paternity"
        UNPAID = "unpaid", "Unpaid"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        CANCELLED = "cancelled", "Cancelled"

    employee = models.ForeignKey(EmployeeProfile, on_delete=models.CASCADE, related_name="leaves")
    type = models.CharField(max_length=10, choices=Type.choices)
    start_date = models.DateField()
    end_date = models.DateField()
    days = models.PositiveIntegerField(default=0)            # working days, computed by the rules
    reason = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_comment = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-start_date"]
        verbose_name = "Gestion des congés et absences"
        verbose_name_plural = "Gestion des congés et absences"

    def __str__(self):
        return f"{self.get_type_display()} {self.employee} ({self.start_date} → {self.end_date})"


class Attendance(models.Model):
    class Status(models.TextChoices):
        PRESENT = "present", "Present"
        ABSENT = "absent", "Absent"

    employee = models.ForeignKey(EmployeeProfile, on_delete=models.CASCADE, related_name="attendance")
    date = models.DateField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PRESENT)
    check_in = models.TimeField(null=True, blank=True)
    check_out = models.TimeField(null=True, blank=True)
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-date"]
        verbose_name = "Présences et absences"
        verbose_name_plural = "Présences et absences"
        constraints = [models.UniqueConstraint(fields=["employee", "date"], name="one_attendance_per_day")]

    @property
    def hours(self) -> float | None:
        if not (self.check_in and self.check_out):
            return None
        minutes = (self.check_out.hour * 60 + self.check_out.minute) - (self.check_in.hour * 60 + self.check_in.minute)
        return round(max(minutes, 0) / 60, 2)


class Payslip(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        VALIDATED = "validated", "Validated"

    employee = models.ForeignKey(EmployeeProfile, on_delete=models.CASCADE, related_name="payslips")
    period = models.DateField(help_text="first day of the month")
    contract_type = models.CharField(max_length=10, blank=True)
    base_salary = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    transport_allowance = models.DecimalField("Transport", max_digits=12, decimal_places=2, default=0)
    prorata_days = models.PositiveIntegerField(default=0)
    monthly_working_days = models.PositiveSmallIntegerField("Jours de référence par mois")
    bonus = models.DecimalField(max_digits=12, decimal_places=2, default=0, validators=[MinValueValidator(Decimal("0"))])
    advance = models.DecimalField(max_digits=12, decimal_places=2, default=0, validators=[MinValueValidator(Decimal("0"))],
                                  help_text="salary advance deducted this month")
    absence_days = models.PositiveIntegerField(default=0)
    unpaid_leave_days = models.PositiveIntegerField(default=0)
    absence_deduction = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    gross = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    social_security = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    social_security_rate = models.DecimalField(max_digits=5, decimal_places=4, default=Decimal("0.0420"))
    audiovisual_fee = models.DecimalField(
        "Redevance audiovisuelle", max_digits=12, decimal_places=2, null=True, blank=True, default=None,
    )
    irpp_ts_rate = models.DecimalField(
        "Taux IRPP/TS (%)", max_digits=4, decimal_places=2, null=True, blank=True, default=None,
    )
    irpp_ts_amount = models.DecimalField(
        "Montant IRPP/TS", max_digits=12, decimal_places=2, null=True, blank=True, default=None,
    )
    cac_irpp = models.DecimalField("CAC IRPP", max_digits=12, decimal_places=2, null=True, blank=True, default=None)
    tdl_amount = models.DecimalField("TDL", max_digits=12, decimal_places=2, null=True, blank=True, default=None)
    payment_method = models.CharField(
        max_length=20, choices=EmployeeProfile.PaymentMethod.choices, blank=True, default="",
    )
    paid_at = models.DateField(null=True, blank=True)
    net = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    created_at = models.DateTimeField(auto_now_add=True)
    validated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "bulletin_paie"
        verbose_name_plural = "bulletin_paie"
        ordering = ["-period", "employee__user__last_name"]
        constraints = [models.UniqueConstraint(fields=["employee", "period"], name="one_payslip_per_month")]


class PayslipAdjustment(models.Model):
    class Kind(models.TextChoices):
        SUPPLEMENT = "supplement", "Surplus"
        DEDUCTION = "deduction", "Retenue"

    payslip = models.ForeignKey(Payslip, on_delete=models.CASCADE, related_name="custom_adjustments")
    label = models.CharField(max_length=100)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )

    class Meta:
        ordering = ["id"]
        verbose_name = "ajustement personnalisé du bulletin"
        verbose_name_plural = "ajustements personnalisés du bulletin"

    def __str__(self):
        return f"{self.label} ({self.get_kind_display()})"



