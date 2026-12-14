from decimal import Decimal

from django.apps import apps
from django.contrib.auth.models import AbstractUser, UserManager
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models


class Company(models.Model):
    """Une entreprise cliente du logiciel HRMS (multi-tenant)."""

    class LegalForm(models.TextChoices):
        SARL = "SARL", "SARL"
        SA = "SA", "SA"
        SAS = "SAS", "SAS"
        SNC = "SNC", "SNC"
        SCS = "SCS", "SCS"
        SOLE_PROPRIETORSHIP = "entreprise_individuelle", "Entreprise individuelle"
        OTHER = "autre", "Autre"

    # Identité juridique
    legal_name = models.CharField("dénomination sociale", max_length=200)
    acronym = models.CharField("sigle", max_length=20, blank=True)
    legal_form = models.CharField("forme juridique", max_length=30, choices=LegalForm.choices, default=LegalForm.OTHER)
    legal_creation_date = models.DateField("date de création juridique", null=True, blank=True)
    created_at = models.DateTimeField("enregistrée le", auto_now_add=True)

    # Informations générales
    activity_sector = models.CharField("secteur d'activité", max_length=100, blank=True)
    official_description = models.TextField("description officielle", blank=True)
    nationality = models.CharField("nationalité", max_length=100, blank=True)
    monthly_working_days = models.PositiveSmallIntegerField(
        "Nombre de jours de travail de référence par mois",
        validators=[MinValueValidator(1), MaxValueValidator(31)],
    )
    cnps_rate = models.DecimalField(
        "Taux CNPS (%)",
        max_digits=5,
        decimal_places=2,
        default=Decimal("4.20"),
        validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("100"))],
        help_text="Taux de cotisation CNPS appliqué aux bulletins de paie de cette entreprise.",
    )
    phone = models.CharField("téléphone", max_length=30, blank=True)
    email = models.EmailField("adresse e-mail", blank=True)

    # Informations administratives
    tax_identification_number = models.CharField(
        "NIU / numéro fiscal",
        max_length=50,
        blank=True,
        validators=[RegexValidator(r"^[A-Za-z0-9 \-/.]+$", "Numéro d'identification invalide.")],
        help_text="Format adapté au pays de l'entreprise.",
    )
    rccm = models.CharField("RCCM", max_length=50, blank=True)
    cnps_employer_number = models.CharField("numéro CNPS employeur", max_length=50, blank=True)

    # Localisation
    country = models.CharField("pays", max_length=100, blank=True)
    localisation = models.CharField("localisation", max_length=100, blank=True)
    city = models.CharField("ville", max_length=100, blank=True)
    postal_box = models.CharField("boîte postale", max_length=20, blank=True)

    # Présence numérique
    website = models.URLField("site Internet", blank=True)
    logo = models.ImageField("logo", upload_to="company_logos/", blank=True, null=True)

    # Dirigeant (sélectionné parmi les dirigeants existants)
    director = models.ForeignKey(
        "CompanyLeader",
        null=False,
        blank=False,
        on_delete=models.PROTECT,
        related_name="directed_companies",
        verbose_name="dirigeant",
        help_text="Sélectionnez un dirigeant existant dans la liste.",
    )

    # Gestion
    is_active = models.BooleanField("active", default=True)
    updated_at = models.DateTimeField("modifiée le", auto_now=True)

    class Meta:
        ordering = ["legal_name"]
        verbose_name = "entreprise"
        verbose_name_plural = "entreprises"

    def clean(self):
        if not self.director_id:
            return
        director = self.director
        if not director.user_id and not director.name.strip():
            raise ValidationError({"director": "Le dirigeant doit avoir un nom ou un compte utilisateur."})
        if director.company_id not in (None, self.pk):
            raise ValidationError({"director": "Le dirigeant doit appartenir à cette entreprise."})
        if director.user_id:
            if director.user.role != "company_admin" or not director.user.is_active:
                raise ValidationError({"director": "Le compte du dirigeant doit être un administrateur actif."})
            if director.user.company_id not in (None, self.pk):
                raise ValidationError({"director": "Le compte du dirigeant doit appartenir à cette entreprise."})

    def __str__(self):
        return self.legal_name or self.acronym or f"Entreprise #{self.pk}"






class CompanyLeader(models.Model):
    """Fiche de dirigeant liée à un compte utilisateur de l'entreprise."""

    company = models.ForeignKey(
        Company,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="leaders",
    )
    user = models.OneToOneField(
        "User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="company_leader_profile",
        verbose_name="compte email du propriétaire (connexion)",
    )
    name = models.CharField("nom complet", max_length=200, blank=True)
    position = models.CharField("fonction", max_length=100, blank=True)
    created_at = models.DateTimeField("enregistré le", auto_now_add=True)

    class Meta:
        verbose_name = "Dirigeant entreprise"
        verbose_name_plural = "Dirigeant entreprise"

    def clean(self):
        if self.user_id:
            if not self.company_id:
                raise ValidationError({"company": "Un dirigeant lié à un compte doit appartenir à une entreprise."})
            if self.user.company_id != self.company_id:
                raise ValidationError({"user": "Le compte du dirigeant et sa fiche doivent appartenir à la même entreprise."})
            if self.user.role != User.Role.COMPANY_ADMIN or not self.user.is_active:
                raise ValidationError({"user": "Le dirigeant doit avoir un compte administrateur actif."})
        elif not self.name.strip():
            raise ValidationError({"name": "Le nom du dirigeant est obligatoire sans compte utilisateur."})

    def __str__(self):
        if self.user_id:
            return self.user.get_full_name().strip() or self.name or self.user.email
        return self.name or f"Dirigeant #{self.pk or 'nouveau'}"


class HRMSUserManager(UserManager):
    def create_superuser(self, username, email=None, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields["role"] = "super_admin"
        extra_fields["company"] = None
        return super().create_superuser(username, email=email, password=password, **extra_fields)


class User(AbstractUser):
    """Un login. Rôles centralisés multi-entreprises. Un utilisateur ordinaire est rattaché à une entreprise."""

    class Role(models.TextChoices):
        SUPER_ADMIN = "super_admin", "Superadministrateur"
        COMPANY_ADMIN = "company_admin", "Administrateur d'entreprise"
        HR_MANAGER = "hr_manager", "Responsable Capital Humain (RH)"
        PAYROLL_MANAGER = "payroll_manager", "Responsable Paie et Conformité"
        MANAGER = "manager", "Responsable de département"
        EMPLOYEE = "employee", "Employé"

    COMPANY_ADMIN_CREATABLE_ROLES = (
        Role.HR_MANAGER,
        Role.PAYROLL_MANAGER,
    )

    email = models.EmailField(unique=True)
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.EMPLOYEE)
    company = models.ForeignKey(
        Company,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="users",
        verbose_name="entreprise",
    )
    company_leader = models.ForeignKey(
        CompanyLeader,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="managed_accounts",
        verbose_name="dirigeant entreprise",
    )
    must_change_password = models.BooleanField(default=False)
    objects = HRMSUserManager()

    @property
    def is_super_admin(self) -> bool:
        return self.role == self.Role.SUPER_ADMIN

    @property
    def is_company_admin(self) -> bool:
        return self.role == self.Role.COMPANY_ADMIN

    @property
    def is_hr_manager(self) -> bool:
        return self.role == self.Role.HR_MANAGER

    @property
    def is_payroll_manager(self) -> bool:
        return self.role == self.Role.PAYROLL_MANAGER

    @property
    def company_leader_profile_id(self):
        try:
            return self.company_leader_profile.pk
        except CompanyLeader.DoesNotExist:
            return None

    @property
    def is_company_leader(self) -> bool:
        return self.company_leader_profile_id is not None

    @property
    def is_hr(self) -> bool:
        return self.is_active and (
            self.is_hr_manager or self.is_company_admin or self.is_super_admin or self.is_superuser
        )

    @property
    def ordinary_roles(self):
        """Rôles qu'un COMPANY_ADMIN est autorisé à créer."""
        return self.COMPANY_ADMIN_CREATABLE_ROLES

    @property
    def has_employee_profile(self) -> bool:
        return hasattr(self, "employee_profile")

    def can_manage_user(self, other: "User") -> bool:
        """Règle d'élévation de privilèges : un compte ne gère que ses pairs de sa propre entreprise."""
        if self.is_super_admin or self.is_superuser:
            return True
        if self.is_company_admin:
            if other.role in (self.Role.SUPER_ADMIN, self.Role.COMPANY_ADMIN):
                return False
            return self.company_id is not None and other.company_id == self.company_id
        return False

    def can_manage_company_manager(self, other: "User") -> bool:
        """Un dirigeant ne peut gérer que les managers d'entreprise qui lui sont rattachés."""
        leader_id = self.company_leader_profile_id
        return bool(
            leader_id
            and other.role == self.Role.COMPANY_ADMIN
            and other.company_leader_id == leader_id
            and other.company_id == self.company_id
            and other.pk != self.pk
        )

    def save(self, *args, **kwargs):
        self.email = (self.email or "").strip().lower()
        self.username = self.email
        update_fields = kwargs.get("update_fields")
        if update_fields:
            kwargs["update_fields"] = set(update_fields) | {"email", "username"}
        super().save(*args, **kwargs)
        if self.pk and (update_fields is None or "role" in update_fields):
            EmployeeProfile = apps.get_model("hr", "EmployeeProfile")
            EmployeeProfile.objects.filter(user_id=self.pk).exclude(role=self.role).update(role=self.role)

    def __str__(self):
        return self.email or self.username
