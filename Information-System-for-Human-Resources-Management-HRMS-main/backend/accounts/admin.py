from django import forms
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import UserChangeForm, UserCreationForm
from django.core.exceptions import ValidationError

from .models import Company, CompanyLeader, User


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
    if leader and instance.pk and leader.user_id == instance.pk:
        form.add_error("company_leader", ValidationError("Le compte du dirigeant ne peut pas être son propre manager."))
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


class HRUserCreationForm(UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = User
        fields = (
            "username", "email", "first_name", "last_name", "role", "company",
            "company_leader", "must_change_password",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["role"].choices = [(User.Role.COMPANY_ADMIN, User.Role.COMPANY_ADMIN.label)]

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
        self.fields["user"].required = self.instance._state.adding

    def clean(self):
        cleaned_data = super().clean()
        user = cleaned_data.get("user")
        company = cleaned_data.get("company")
        if user and user.role != User.Role.COMPANY_ADMIN:
            self.add_error("user", ValidationError("Le dirigeant doit être lié à un compte Manager d’entreprise."))
        if user and (company is None or user.company_id != company.pk):
            self.add_error("user", ValidationError("Le compte du dirigeant doit appartenir à la même entreprise."))
        if user and not user.is_active:
            self.add_error("user", ValidationError("Le compte du dirigeant doit être actif."))
        if user and user.company_leader_id:
            self.add_error("user", ValidationError("Un manager rattaché à un dirigeant ne peut pas devenir dirigeant."))
        return cleaned_data


class HRUserChangeForm(UserChangeForm):
    class Meta(UserChangeForm.Meta):
        model = User
        fields = "__all__"

    def clean(self):
        cleaned_data = super().clean()
        _validate_account_company(self)
        return cleaned_data


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    list_display = ("legal_name", "acronym", "legal_form", "is_active", "city", "country", "created_at")
    list_filter = ("is_active", "legal_form", "country", "created_at")
    search_fields = ("legal_name", "acronym", "tax_identification_number", "city")
    readonly_fields = ("created_at", "updated_at")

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


@admin.register(CompanyLeader)
class CompanyLeaderAdmin(admin.ModelAdmin):
    form = CompanyLeaderAdminForm
    list_display = ("first_name", "last_name", "position", "company", "user", "created_at")
    list_filter = ("company", "created_at")
    search_fields = ("first_name", "last_name", "position", "company__legal_name", "user__email")

    def has_module_permission(self, request):
        return bool(request.user.is_superuser or getattr(request.user, "is_super_admin", False))


@admin.register(User)
class HRUserAdmin(UserAdmin):
    form = HRUserChangeForm
    add_form = HRUserCreationForm
    list_display = ("email", "first_name", "last_name", "role", "company", "company_leader", "employee", "is_active")
    list_filter = ("role", "company", "is_active")
    search_fields = ("email", "first_name", "last_name")
    fieldsets = UserAdmin.fieldsets + (
        ("HRMS", {"fields": ("role", "company", "company_leader", "employee", "must_change_password")}),
    )
    add_fieldsets = (
        (None, {"classes": ("wide",), "fields": ("username", "email", "first_name", "last_name", "password1", "password2")}),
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
