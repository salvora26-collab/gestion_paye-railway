from django import forms
from django.contrib import admin
from django.core.exceptions import ValidationError

from .models import Application, Attendance, Contract, EmployeeProfile, JobOffer, Leave, Payslip, Service


class SuperAdminOnly:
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


@admin.register(Service)
class ServiceAdmin(SuperAdminOnly, admin.ModelAdmin):
    search_fields = ["name"]


@admin.register(EmployeeProfile)
class EmployeeProfileAdmin(SuperAdminOnly, admin.ModelAdmin):
    class EmployeeProfileAdminForm(forms.ModelForm):
        class Meta:
            model = EmployeeProfile
            fields = "__all__"

        def clean(self):
            cleaned_data = super().clean()
            user = cleaned_data.get("user")
            service = cleaned_data.get("service")
            leader = cleaned_data.get("leader")
            if user and not user.company_id:
                self.add_error("user", ValidationError("Le compte employé doit être rattaché à une entreprise."))
            if user and service and service.company_id != user.company_id:
                self.add_error("service", ValidationError("Le service et l'employé doivent appartenir à la même entreprise."))
            if user and leader and leader.company_id != user.company_id:
                self.add_error("leader", ValidationError("Le dirigeant et l'employé doivent appartenir à la même entreprise."))
            if leader and leader.user_id and not leader.user.is_active:
                self.add_error("leader", ValidationError("Le compte du dirigeant doit être actif."))
            return cleaned_data

    form = EmployeeProfileAdminForm
    list_display = ["user", "leader", "service", "position", "status", "hire_date"]
    list_filter = ["service", "status"]
    search_fields = ["user__first_name", "user__last_name", "user__email"]


@admin.register(Contract)
class ContractAdmin(SuperAdminOnly, admin.ModelAdmin):
    list_display = ["employee", "type", "start_date", "end_date", "monthly_salary", "archived"]
    list_filter = ["type", "archived"]


@admin.register(Leave)
class LeaveAdmin(SuperAdminOnly, admin.ModelAdmin):
    list_display = ["employee", "type", "start_date", "end_date", "days", "status"]
    list_filter = ["type", "status"]


@admin.register(Attendance)
class AttendanceAdmin(SuperAdminOnly, admin.ModelAdmin):
    list_display = ["employee", "date", "status", "check_in", "check_out"]
    list_filter = ["status", "date"]


@admin.register(Payslip)
class PayslipAdmin(SuperAdminOnly, admin.ModelAdmin):
    list_display = ["employee", "period", "gross", "net", "status"]
    list_filter = ["period", "status"]


@admin.register(JobOffer)
class JobOfferAdmin(SuperAdminOnly, admin.ModelAdmin):
    list_display = ["title", "service", "contract_type", "deadline", "status"]


@admin.register(Application)
class ApplicationAdmin(SuperAdminOnly, admin.ModelAdmin):
    list_display = ["last_name", "first_name", "offer", "status", "created_at"]
    list_filter = ["status", "offer"]
