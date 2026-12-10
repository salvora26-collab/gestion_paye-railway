from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from rest_framework import serializers

from .models import Company, CompanyLeader, User

User = get_user_model()


class CompanyLeaderSerializer(serializers.ModelSerializer):
    login_user_id = serializers.IntegerField(source="user_id", read_only=True)
    login_user_active = serializers.SerializerMethodField()
    first_name = serializers.SerializerMethodField()
    last_name = serializers.SerializerMethodField()
    display_name = serializers.SerializerMethodField()

    class Meta:
        model = CompanyLeader
        fields = [
            "id", "company", "first_name", "last_name", "name", "display_name", "position", "created_at",
            "login_user_id", "login_user_active",
        ]
        read_only_fields = ["id", "company", "created_at"]

    def get_first_name(self, obj):
        if obj.user_id:
            return obj.user.first_name
        return obj.name.strip().split(maxsplit=1)[0] if obj.name.strip() else ""

    def get_last_name(self, obj):
        if obj.user_id:
            return obj.user.last_name
        parts = obj.name.strip().split(maxsplit=1)
        return parts[1] if len(parts) == 2 else ""

    def get_display_name(self, obj):
        if obj.user_id:
            return obj.user.get_full_name().strip() or obj.name or obj.user.email
        return obj.name

    def get_login_user_active(self, obj):
        return bool(obj.user_id and obj.user.is_active)


class CompanySerializer(serializers.ModelSerializer):
    leaders = CompanyLeaderSerializer(many=True, read_only=True)
    logo_url = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = Company
        fields = [
            "id", "legal_name", "acronym", "legal_form", "legal_creation_date", "created_at",
            "activity_sector", "official_description", "nationality", "tax_identification_number",
            "rccm", "country", "localisation", "postal_box", "website", "logo", "logo_url", "monthly_working_days",
            "director", "is_active", "updated_at", "leaders",
        ]
        read_only_fields = ["id", "created_at", "updated_at", "leaders", "logo_url"]

    def get_logo_url(self, obj):
        if obj.logo:
            request = self.context.get("request")
            if request is not None:
                return request.build_absolute_uri(obj.logo.url)
            return obj.logo.url
        return None

    def validate_tax_identification_number(self, value):
        if value:
            return value.strip().upper()
        return value

    def validate(self, data):
        director = data.get("director", self.instance.director if self.instance else None)
        company_id = self.instance.pk if self.instance else None
        if director is None:
            raise serializers.ValidationError({"director": "Un dirigeant doit être sélectionné."})
        if not director.user_id and not director.name.strip():
            raise serializers.ValidationError(
                {"director": "Le dirigeant doit avoir un nom ou un compte utilisateur."}
            )
        if director.company_id not in (None, company_id):
            raise serializers.ValidationError({"director": "Le dirigeant doit appartenir à cette entreprise."})
        if director.user_id:
            if director.user.role != User.Role.COMPANY_ADMIN or not director.user.is_active:
                raise serializers.ValidationError(
                    {"director": "Le compte du dirigeant doit être un administrateur actif."}
                )
            if director.user.company_id not in (None, company_id):
                raise serializers.ValidationError(
                    {"director": "Le compte du dirigeant doit appartenir à cette entreprise."}
                )
        return data

    def _attach_director(self, company):
        director = company.director
        if director.company_id is None:
            director.company = company
            director.save(update_fields=["company"])
        if director.user_id and director.user.company_id is None:
            director.user.company = company
            director.user.save(update_fields=["company"])

    @transaction.atomic
    def create(self, validated_data):
        company = super().create(validated_data)
        self._attach_director(company)
        return company

    @transaction.atomic
    def update(self, instance, validated_data):
        company = super().update(instance, validated_data)
        self._attach_director(company)
        return company


class UserSerializer(serializers.ModelSerializer):
    employee = serializers.SerializerMethodField()
    company = CompanySerializer(read_only=True)
    company_id = serializers.PrimaryKeyRelatedField(
        queryset=Company.objects.all(), source="company", write_only=True, required=False, allow_null=True
    )

    class Meta:
        model = User
        fields = [
            "id", "email", "first_name", "last_name", "role", "company", "company_id",
            "employee", "company_leader_id", "is_company_leader", "is_active", "is_staff", "is_superuser",
            "must_change_password", "date_joined",
        ]
        read_only_fields = ["id", "employee", "is_staff", "is_superuser", "date_joined"]

    company_leader_id = serializers.IntegerField(read_only=True)
    is_company_leader = serializers.BooleanField(read_only=True)

    def get_employee(self, obj):
        return obj.employee_profile.pk if obj.has_employee_profile else None

    def validate(self, data):
        request = self.context.get("request")
        requester = getattr(request, "user", None)
        if not requester:
            return data

        role = data.get("role", getattr(self.instance, "role", None))
        company = data.get("company", getattr(self.instance, "company", None))
        leader = data.get("company_leader", getattr(self.instance, "company_leader", None))

        if leader and role != User.Role.COMPANY_ADMIN:
            raise serializers.ValidationError(
                {"company_leader_id": "Seul un manager d'entreprise peut être rattaché à un dirigeant."}
            )
        if leader and (company is None or leader.company_id != company.pk):
            raise serializers.ValidationError(
                {"company_leader_id": "Le dirigeant et le manager doivent appartenir à la même entreprise."}
            )
        if leader and (not leader.user_id or not leader.user.is_active):
            raise serializers.ValidationError(
                {"company_leader_id": "Le dirigeant doit avoir un compte actif pour gérer ses managers."}
            )
        if self.instance and self.instance.is_company_leader:
            profile = self.instance.company_leader_profile
            if role != User.Role.COMPANY_ADMIN or company is None or profile.company_id != company.pk:
                raise serializers.ValidationError(
                    {"company": "Le compte lié à une fiche dirigeant doit rester manager de la même entreprise."}
                )

        if self.instance and self.instance.pk == requester.pk:
            for field in ("role", "company", "company_id", "is_active"):
                if field in data:
                    raise serializers.ValidationError(
                        "Vous ne pouvez pas modifier votre propre rôle, votre entreprise ou votre activation."
                    )

        if role == User.Role.SUPER_ADMIN and not (self.instance and self.instance.is_superuser):
            raise serializers.ValidationError(
                {"role": "Le rôle superadministrateur doit être attribué depuis l'administration Django."}
            )
        if self.instance and self.instance.is_superuser and role != User.Role.SUPER_ADMIN:
            raise serializers.ValidationError({"role": "Un superutilisateur doit conserver son rôle."})

        if (
            self.instance
            and (requester.is_super_admin or requester.is_superuser)
            and role != self.instance.role
            and role != User.Role.COMPANY_ADMIN
        ):
            raise serializers.ValidationError(
                {"role": "Le superutilisateur peut attribuer le rôle de manager d'entreprise ; les autres rôles sont gérés par ce manager."}
            )

        if not (requester.is_super_admin or requester.is_superuser):
            if requester.is_company_admin:
                if role in (User.Role.SUPER_ADMIN, User.Role.COMPANY_ADMIN):
                    raise serializers.ValidationError({"role": "Ce rôle ne peut pas être attribué par un administrateur d'entreprise."})
                if role not in requester.ordinary_roles:
                    raise serializers.ValidationError({"role": "Rôle non autorisé."})
                if company and company.pk != requester.company_id:
                    raise serializers.ValidationError({"company": "Rattachement à une autre entreprise interdit."})

        return data


class UserCreateSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, required=True)
    company_leader = serializers.PrimaryKeyRelatedField(
        queryset=CompanyLeader.objects.all(), required=False, allow_null=True
    )

    class Meta:
        model = User
        fields = [
            "email", "password", "first_name", "last_name", "role", "company",
            "company_leader", "must_change_password",
        ]

    def __init__(self, *args, **kwargs):
        self.creator = None
        super().__init__(*args, **kwargs)
        if self.creator is None:
            self.creator = self.context.get("creator")

    def validate_password(self, value):
        try:
            validate_password(value, self.instance)
        except ValidationError as exc:
            raise serializers.ValidationError(list(exc.messages))
        return value

    def validate(self, data):
        creator = self.creator
        role = data.get("role")
        company = data.get("company")

        if creator is None:
            raise serializers.ValidationError({"detail": "Créateur requis."})

        if creator.is_super_admin or creator.is_superuser:
            if role != User.Role.COMPANY_ADMIN:
                raise serializers.ValidationError(
                    {"role": "Le superutilisateur crée les managers d'entreprise ; chaque manager crée les autres rôles."}
                )
            if not company:
                raise serializers.ValidationError({"company": "Un administrateur d'entreprise doit être rattaché."})
            leader = data.get("company_leader")
            if leader and leader.company_id != company.pk:
                raise serializers.ValidationError(
                    {"company_leader": "Le dirigeant doit appartenir à la même entreprise que le manager."}
                )
            if leader and (not leader.user_id or not leader.user.is_active):
                raise serializers.ValidationError(
                    {"company_leader": "Le dirigeant doit avoir un compte actif pour gérer ses managers."}
                )
            return data

        if creator.is_company_admin:
            # Seul le SUPER_ADMIN crée des entreprises et des COMPANY_ADMIN / SUPER_ADMIN.
            if role in (User.Role.SUPER_ADMIN, User.Role.COMPANY_ADMIN):
                raise serializers.ValidationError({"role": "Ce rôle ne peut pas être créé par un administrateur d'entreprise."})
            if data.get("company_leader"):
                raise serializers.ValidationError(
                    {"company_leader": "Seul le superadministrateur peut rattacher un manager à un dirigeant."}
                )
            if role not in creator.ordinary_roles:
                raise serializers.ValidationError({"role": "Rôle non autorisé pour un administrateur d'entreprise."})
            # L'utilisateur est rattaché à l'entreprise du créateur, jamais à une entreprise choisie frontalement.
            data["company"] = creator.company
            if not data["company"]:
                raise serializers.ValidationError({"detail": "Votre compte n'est rattaché à aucune entreprise."})
            return data

        raise serializers.ValidationError({"detail": "Vous n'êtes pas autorisé à créer des comptes."})

    def create(self, validated_data):
        password = validated_data.pop("password")
        validated_data.setdefault("username", validated_data.get("email"))
        user = User.objects.create_user(**validated_data)
        user.set_password(password)
        user.save()
        return user
