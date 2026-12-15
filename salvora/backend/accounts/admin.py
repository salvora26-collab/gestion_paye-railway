from django import forms
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import UserChangeForm, UserCreationForm
from django.core.exceptions import ValidationError

from .models import Company, CompanyLeader, User


admin.site.site_header = "Salvora administration"
admin.site.site_title = "Salvora administration"
admin.site.index_title = "Salvora administration"




def _validate_account_company(form):
    role = form.cleaned_data.get("role")
    company = form.cleaned_data.get("company")
    if role != User.Role.SUPER_ADMIN and not company:
        form.add_error("company", ValidationError("Un compte doit être rattaché à une entreprise."))
    instance = form.instance
    leader = form.cleaned_data.get("company_leader")
    if leader and role != User.Role.COMPANY_ADMIN:
        form.add_error("company_leader", ValidationError("Seul un manager d'entreprise peut être rattaché à un dirigeant."))
    if leader and (company is None or leader.company_id != company.pk):
        form.add_error("company_leader", ValidationError("Le dirigeant et le manager doivent appartenir à la même entreprise."))
    if instance.pk:
        profile = CompanyLeader.objects.filter(user_id=instance.pk).first()
        if profile and (role != User.Role.COMPANY_ADMIN or company is None or profile.company_id != company.pk):
            form.add_error("company", ValidationError("Le compte lié à une fiche dirigeant doit rester manager de la même entreprise."))
    if (
        instance.pk
        and instance.is_superuser
        and (role != User.Role.SUPER_ADMIN or not form.cleaned_data.get("is_active", True))
        and not User.objects.filter(is_superuser=True, is_active=True).exclude(pk=instance.pk).exists()
    ):
        form.add_error("role", ValidationError("Le dernier superutilisateur actif ne peut pas être désactivé ou rétrogradé."))


def _role_choices():
    return User.Role.choices


class HRUserCreationForm(UserCreationForm):
    username = None
    role = forms.ChoiceField(
        choices=[],
        required=True,
        label="Rôle",
        help_text="Sélectionnez le rôle de l'utilisateur.",
    )

    class Meta(UserCreationForm.Meta):
        model = User
        fields = (
            "email", "first_name", "last_name", "role", "company",
            "company_leader", "must_change_password",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["role"].choices = _role_choices()

    def clean(self):
        cleaned_data = super().clean()
        _validate_account_company(self)
        return cleaned_data


class CompanyLeaderAdminForm(forms.ModelForm):
    class Meta:
        model = CompanyLeader
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["user"].queryset = User.objects.filter(role=User.Role.COMPANY_ADMIN)
        self.fields["user"].required = False

    def clean(self):
        cleaned_data = super().clean()
        user = cleaned_data.get("user")
        company = cleaned_data.get("company")
        name = (cleaned_data.get("name") or "").strip()
        if user and user.role != User.Role.COMPANY_ADMIN:
            self.add_error("user", ValidationError("Le dirigeant doit être lié à un compte Manager d’entreprise."))
        if user and (company is None or user.company_id != company.pk):
            self.add_error("user", ValidationError("Le compte du dirigeant doit appartenir à la même entreprise."))
        if user and not user.is_active:
            self.add_error("user", ValidationError("Le compte du dirigeant doit être actif."))
        if not user and not name:
            self.add_error("name", ValidationError("Le nom du dirigeant est obligatoire sans compte utilisateur."))
        return cleaned_data


class CompanyAdminForm(forms.ModelForm):
    class Meta:
        model = Company
        fields = "__all__"

    def clean(self):
        cleaned_data = super().clean()
        director = cleaned_data.get("director")
        company_id = self.instance.pk
        if director and not director.user_id and not director.name.strip():
            self.add_error("director", ValidationError("Le dirigeant doit avoir un nom ou un compte utilisateur."))
        if director and director.company_id not in (None, company_id):
            self.add_error("director", ValidationError("Le dirigeant appartient déjà à une autre entreprise."))
        if director and director.user_id:
            user = director.user
            if user.role != User.Role.COMPANY_ADMIN or not user.is_active:
                self.add_error("director", ValidationError("Le compte du dirigeant doit être un administrateur actif."))
            if user.company_id not in (None, company_id):
                self.add_error("director", ValidationError("Le compte du dirigeant appartient à une autre entreprise."))
        return cleaned_data


class HRUserChangeForm(UserChangeForm):
    role = forms.ChoiceField(
        choices=[],
        required=False,
        label="Rôle",
        help_text="Sélectionnez le rôle de l'utilisateur.",
    )

    class Meta(UserChangeForm.Meta):
        model = User
        fields = "__all__"
        exclude = ("username",)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["role"].choices = _role_choices()

    def clean(self):
        cleaned_data = super().clean()
        _validate_account_company(self)
        return cleaned_data


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    form = CompanyAdminForm
    list_display = (
        "legal_name", "acronym", "legal_form", "director", "monthly_working_days",
        "is_active", "localisation", "country", "created_at",
    )
    list_filter = ("is_active", "legal_form", "country", "created_at")
    search_fields = (
        "legal_name", "acronym", "tax_identification_number", "rccm", "localisation",
        "director__name", "director__user__first_name", "director__user__last_name", "director__user__email",
    )
    readonly_fields = ("created_at", "updated_at")
    fieldsets = (
        (None, {"fields": ("legal_name", "acronym", "legal_form", "director", "is_active")}),
        ("Paramètres de paie", {"fields": ("monthly_working_days", "cnps_rate")}),
        ("Informations complémentaires", {"fields": ("activity_sector", "official_description", "nationality", "tax_identification_number", "rccm", "cnps_employer_number", "phone", "email", "country", "city", "localisation", "postal_box", "website", "logo")}),
        ("Dates", {"fields": ("legal_creation_date", "created_at", "updated_at"), "classes": ("collapse",)}),
    )

    def has_module_permission(self, request):
        return bool(request.user.is_superuser or getattr(request.user, "is_super_admin", False))

    def has_view_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_change_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_add_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_delete_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        director = obj.director
        if director.company_id is None:
            director.company = obj
            director.save(update_fields=["company"])
        if director.user_id and director.user.company_id is None:
            director.user.company = obj
            director.user.save(update_fields=["company"])


@admin.register(CompanyLeader)
class CompanyLeaderAdmin(admin.ModelAdmin):
    form = CompanyLeaderAdminForm
    list_display = ("display_name", "company", "position", "created_at")
    list_filter = ("company", "created_at")
    search_fields = ("name", "company__legal_name", "user__email", "user__first_name", "user__last_name", "position")

    @admin.display(description="Dirigeant", ordering="name")
    def display_name(self, obj):
        return str(obj)

    def has_module_permission(self, request):
        return bool(request.user.is_superuser or getattr(request.user, "is_super_admin", False))


@admin.register(User)
class HRUserAdmin(UserAdmin):
    form = HRUserChangeForm
    add_form = HRUserCreationForm
    list_display = ("email", "first_name", "last_name", "role", "company", "company_leader", "has_employee_profile", "is_active")
    list_filter = ("role", "company", "is_active")
    search_fields = ("email", "first_name", "last_name")
    fieldsets = tuple(
        (title, {**options, "fields": tuple(field for field in options["fields"] if field != "username")})
        for title, options in UserAdmin.fieldsets
    ) + (
        ("HRMS", {"fields": ("role", "company", "company_leader", "must_change_password")}),
    )
    add_fieldsets = (
        (None, {"classes": ("wide",), "fields": ("email", "first_name", "last_name", "password1", "password2")}),
        ("HRMS", {"fields": ("role", "company", "company_leader", "must_change_password")}),
    )

    def has_module_permission(self, request):
        return bool(request.user.is_superuser or getattr(request.user, "is_super_admin", False))

    def has_view_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_change_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_add_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_delete_permission(self, request, obj=None):
        if not self.has_module_permission(request):
            return False
        if obj and obj.is_superuser:
            return User.objects.filter(is_superuser=True, is_active=True).exclude(pk=obj.pk).exists()
        # Un manager (ou tout rôle opérationnel) ne peut pas supprimer un company_admin
        if obj and obj.role == User.Role.COMPANY_ADMIN:
            requester = request.user
            if not (getattr(requester, "is_super_admin", False) or requester.is_superuser):
                return False
        return True

    def get_actions(self, request):
        actions = super().get_actions(request)
        actions.pop("delete_selected", None)
        return actions

    def save_model(self, request, obj, form, change):
        if obj.role == User.Role.SUPER_ADMIN:
            obj.is_superuser = True
            obj.is_staff = True
            obj.company = None
        else:
            obj.is_superuser = False
            obj.is_staff = False
        super().save_model(request, obj, form, change)
