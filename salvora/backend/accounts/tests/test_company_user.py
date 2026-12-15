from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from rest_framework.test import APIClient

from accounts.models import Company, CompanyLeader, User
from hr.models import EmployeeProfile, Service

User = get_user_model()

PASSWORD = "TestPass1234!"


def make_company(legal_name, acronym, is_active=True):
    director = CompanyLeader.objects.create(name=f"{legal_name} Director")
    company = Company.objects.create(
        legal_name=legal_name, acronym=acronym, legal_form=Company.LegalForm.SARL,
        country="CM", is_active=is_active, director=director, monthly_working_days=30,
    )
    director.company = company
    director.save(update_fields=["company"])
    return company


def make_user(email, role, company=None, password=PASSWORD, **extra):
    return User.objects.create_user(
        username=email, email=email, password=password, role=role, company=company, **extra
    )


class AuthClient(APIClient):
    """Client authentifié avec gestion du CSRF (session Django existante)."""

    def __init__(self, *args, **kwargs):
        super().__init__(enforce_csrf_checks=True, *args, **kwargs)
        self.token = None

    def login(self, email, password=PASSWORD):
        self.get("/api/auth/csrf/")
        self.token = self.cookies.get("csrftoken")
        if self.token:
            self.token = self.token.value
        r = self.post(
            "/api/auth/login/", {"email": email, "password": password},
            format="json", HTTP_X_CSRFTOKEN=self.token or "",
        )
        assert r.status_code == 200, r.content
        data = r.json()
        self.credentials(HTTP_X_CSRFTOKEN=data["csrfToken"])
        return data


class CompanyRoleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.comp_a = make_company("Entreprise A", "A")
        cls.comp_b = make_company("Entreprise B", "B")
        cls.super_admin = make_user("sa@plateforme.cm", User.Role.SUPER_ADMIN, company=None,
                                    is_superuser=True, is_staff=True)
        cls.admin_a = make_user("admin@a.cm", User.Role.COMPANY_ADMIN, cls.comp_a)
        cls.admin_b = make_user("admin@b.cm", User.Role.COMPANY_ADMIN, cls.comp_b)
        previous_leader_a = cls.comp_a.director
        previous_leader_b = cls.comp_b.director
        cls.leader_a = CompanyLeader.objects.create(company=cls.comp_a, user=cls.admin_a, name="Dirigeant A")
        cls.leader_b = CompanyLeader.objects.create(company=cls.comp_b, user=cls.admin_b, name="Dirigeant B")
        cls.comp_a.director = cls.leader_a
        cls.comp_a.save(update_fields=["director"])
        cls.comp_b.director = cls.leader_b
        cls.comp_b.save(update_fields=["director"])
        previous_leader_a.delete()
        previous_leader_b.delete()
        cls.service_a = Service.objects.create(name="Service A", company=cls.comp_a)
        cls.service_b = Service.objects.create(name="Service B", company=cls.comp_b)
        cls.emp_a = make_user("emp@a.cm", "", cls.comp_a)
        EmployeeProfile.objects.create(
            user=cls.emp_a, leader=cls.leader_a, service=cls.service_a
        )
        cls.payroll_manager_a = make_user("payroll@a.cm", User.Role.PAYROLL_MANAGER, cls.comp_a)

    def setUp(self):
        cache.clear()

    # --- authentification existante préservée ---------------------------------

    def test_existing_auth_still_works(self):
        c = AuthClient()
        data = c.login("emp@a.cm")
        self.assertIn("csrfToken", data)
        r = c.get("/api/auth/me/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["email"], "emp@a.cm")
        r = c.post("/api/auth/logout/", {}, format="json")
        self.assertEqual(r.status_code, 200)

    def test_login_uses_email_when_legacy_username_differs(self):
        User.objects.filter(pk=self.emp_a.pk).update(username="legacy-username")
        c = AuthClient()
        data = c.login("emp@a.cm")
        self.assertEqual(data["email"], "emp@a.cm")

    def test_user_save_keeps_email_and_username_canonical(self):
        user = make_user(" Mixed.Case@Example.CM ", "", self.comp_a)
        self.assertEqual(user.email, "mixed.case@example.cm")
        self.assertEqual(user.username, user.email)
        user.email = " Updated.Case@Example.CM "
        user.save(update_fields=["first_name"])
        user.refresh_from_db()
        self.assertEqual(user.email, "updated.case@example.cm")
        self.assertEqual(user.username, user.email)

    def test_login_payload_uses_company_logo_endpoint(self):
        client = AuthClient()
        with TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            self.comp_a.logo.save("brand.svg", ContentFile(b"<svg></svg>"), save=True)
            payload = client.login("emp@a.cm")
            self.assertEqual(payload["company_logo"], f"/api/companies/{self.comp_a.pk}/logo/")
            self.assertEqual(client.get("/api/auth/me/").json()["company_logo"], payload["company_logo"])

    def test_company_logo_is_private_and_scoped_to_company(self):
        url = f"/api/companies/{self.comp_a.pk}/logo/"
        with TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            self.comp_a.logo.save("brand.png", ContentFile(b"company logo"), save=True)

            client = APIClient()
            self.assertEqual(client.get(url).status_code, 403)

            client.force_authenticate(self.emp_a)
            response = client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Content-Type"], "image/png")
            self.assertEqual(response["Cache-Control"], "private, no-store")
            self.assertEqual(b"".join(response.streaming_content), b"company logo")

            client.force_authenticate(self.admin_b)
            self.assertEqual(client.get(url).status_code, 404)

            client.force_authenticate(self.super_admin)
            self.assertEqual(client.get(url).status_code, 200)

    def test_company_serializer_returns_private_logo_endpoint_without_storage_path(self):
        with TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            self.comp_a.logo.save("brand.svg", ContentFile(b"<svg></svg>"), save=True)
            client = AuthClient()
            client.login("admin@a.cm")

            response = client.get("/api/companies/me/")

            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["logo_url"], f"/api/companies/{self.comp_a.pk}/logo/")
            self.assertNotIn("logo", response.json())

    def test_company_logo_upload_rejects_non_image_files(self):
        client = APIClient()
        client.force_authenticate(self.admin_a)

        response = client.post(
            f"/api/companies/{self.comp_a.pk}/logo/",
            {"logo": SimpleUploadedFile("not-an-image.png", b"not an image", content_type="image/png")},
            format="multipart",
        )

        self.assertEqual(response.status_code, 400)

    def test_replacing_or_clearing_company_logo_deletes_old_file(self):
        with TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            company = Company.objects.get(pk=self.comp_a.pk)
            company.logo.save("brand.svg", ContentFile(b"<svg>old</svg>"), save=True)
            old_name = company.logo.name
            storage = company.logo.storage
            self.assertTrue(storage.exists(old_name))

            with self.captureOnCommitCallbacks(execute=True):
                company.logo.save("brand-new.svg", ContentFile(b"<svg>new</svg>"), save=True)

            replacement_name = company.logo.name
            self.assertNotEqual(replacement_name, old_name)
            self.assertFalse(storage.exists(old_name))
            self.assertTrue(storage.exists(replacement_name))

            with self.captureOnCommitCallbacks(execute=True):
                company.logo = None
                company.save(update_fields=["logo"])

            self.assertFalse(storage.exists(replacement_name))

    def test_deleting_company_deletes_its_logo_file(self):
        with TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            company = make_company("Entreprise à supprimer", "DEL")
            company.logo.save("brand.svg", ContentFile(b"<svg></svg>"), save=True)
            logo_name = company.logo.name
            storage = company.logo.storage

            with self.captureOnCommitCallbacks(execute=True):
                company.delete()

            self.assertFalse(storage.exists(logo_name))

    # --- entreprises ------------------------------------------------------------

    def test_superadmin_can_create_company(self):
        c = AuthClient()
        c.login("sa@plateforme.cm")
        director = CompanyLeader.objects.create(name="Dirigeant Entreprise C")
        r = c.post("/api/companies/", {"legal_name": "Entreprise C", "acronym": "C",
                                        "legal_form": "SARL", "country": "CM",
                                        "director": director.id, "monthly_working_days": 24}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        company = Company.objects.get(legal_name="Entreprise C")
        director.refresh_from_db()
        self.assertEqual(company.director_id, director.id)
        self.assertEqual(company.monthly_working_days, 24)
        self.assertEqual(director.company_id, company.id)

    def test_company_api_requires_monthly_working_days(self):
        c = AuthClient()
        c.login("sa@plateforme.cm")
        director = CompanyLeader.objects.create(name="Dirigeant Entreprise D")
        response = c.post(
            "/api/companies/",
            {"legal_name": "Entreprise D", "director": director.id},
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn("monthly_working_days", response.json())

    def test_company_api_rejects_an_unidentified_director(self):
        c = AuthClient()
        c.login("sa@plateforme.cm")
        director = CompanyLeader.objects.create()
        response = c.post(
            "/api/companies/",
            {"legal_name": "Entreprise sans dirigeant", "director": director.id},
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.content)
        self.assertFalse(Company.objects.filter(legal_name="Entreprise sans dirigeant").exists())

    def test_superadmin_company_list_contains_all_companies(self):
        c = AuthClient()
        c.login("sa@plateforme.cm")
        r = c.get("/api/companies/")
        self.assertEqual(r.status_code, 200, r.content)
        names = {company["legal_name"] for company in r.json()}
        self.assertIn(self.comp_a.legal_name, names)
        self.assertIn(self.comp_b.legal_name, names)
        company_a = next(company for company in r.json() if company["id"] == self.comp_a.id)
        self.assertEqual(company_a["leaders"][0]["display_name"], "Dirigeant A")

    def test_company_admin_cannot_create_company(self):
        c = AuthClient()
        c.login("admin@a.cm")
        r = c.post("/api/companies/", {"legal_name": "Entreprise C", "acronym": "C"}, format="json")
        self.assertEqual(r.status_code, 403, r.content)

    def test_company_admin_sees_only_own_company(self):
        c = AuthClient()
        c.login("admin@a.cm")
        r = c.get("/api/companies/")
        self.assertEqual(r.status_code, 200)
        ids = [x["id"] for x in r.json()]
        self.assertIn(self.comp_a.id, ids)
        self.assertNotIn(self.comp_b.id, ids)

    def test_company_admin_cannot_access_other_company(self):
        c = AuthClient()
        c.login("admin@a.cm")
        r = c.get(f"/api/companies/{self.comp_b.id}/")
        self.assertEqual(r.status_code, 403, r.content)
        r = c.patch(f"/api/companies/{self.comp_b.id}/", {"city": "Oran"}, format="json")
        self.assertEqual(r.status_code, 403, r.content)

    def test_superadmin_can_access_any_company(self):
        c = AuthClient()
        c.login("sa@plateforme.cm")
        r = c.get(f"/api/companies/{self.comp_b.id}/")
        self.assertEqual(r.status_code, 200, r.content)

    # --- utilisateurs -----------------------------------------------------------

    def test_superadmin_can_create_company_admin(self):
        c = AuthClient()
        c.login("sa@plateforme.cm")
        r = c.post("/api/accounts/users/", {"email": "ca@c.cm", "password": PASSWORD,
                                            "first_name": "Chef", "last_name": "EntrepriseC",
                                            "role": User.Role.COMPANY_ADMIN, "company": self.comp_c_id()}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        u = User.objects.get(email="ca@c.cm")
        self.assertEqual(u.role, User.Role.COMPANY_ADMIN)

    def test_superadmin_can_create_company_admin(self):
        company_c = make_company("Entreprise C", "C")
        c = AuthClient()
        c.login("sa@plateforme.cm")
        r = c.post("/api/accounts/users/", {"email": "ca@c.cm", "password": PASSWORD,
                                            "first_name": "Chef", "last_name": "EntrepriseC",
                                            "role": User.Role.COMPANY_ADMIN, "company": company_c.id}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        u = User.objects.get(email="ca@c.cm")
        self.assertEqual(u.role, User.Role.COMPANY_ADMIN)
        self.assertEqual(u.company_id, company_c.id)

    def test_superadmin_cannot_create_operational_account(self):
        c = AuthClient()
        c.login("sa@plateforme.cm")
        r = c.post("/api/accounts/users/", {"email": "comptable@b.cm", "password": PASSWORD,
                                            "first_name": "Compte", "last_name": "B",
                                            "role": User.Role.PAYROLL_MANAGER, "company": self.comp_b.id},
                   format="json")
        self.assertEqual(r.status_code, 400, r.content)
        self.assertFalse(User.objects.filter(email="comptable@b.cm").exists())

    def test_company_admin_can_create_employee_own_company(self):
        c = AuthClient()
        c.login("admin@a.cm")
        r = c.post("/api/employees/", {
            "email": "nouvel@a.cm",
            "first_name": "Nouvel",
            "last_name": "Employe",
            "service": self.service_a.id,
            "role": User.Role.PAYROLL_MANAGER,
        }, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        u = User.objects.get(email="nouvel@a.cm")
        self.assertEqual(u.role, User.Role.PAYROLL_MANAGER)
        self.assertEqual(u.company_id, self.comp_a.id)
        self.assertEqual(u.employee_profile.leader_id, self.leader_a.id)
        self.assertEqual(u.employee_profile.role, User.Role.PAYROLL_MANAGER)

    def test_company_admin_cannot_assign_company_admin_or_superadmin_to_employee(self):
        c = AuthClient()
        c.login("admin@a.cm")
        for role, email in (
            (User.Role.COMPANY_ADMIN, "employee-admin@a.cm"),
            (User.Role.SUPER_ADMIN, "employee-superadmin@a.cm"),
        ):
            response = c.post("/api/employees/", {
                "email": email,
                "first_name": "Employé",
                "last_name": "Interdit",
                "service": self.service_a.id,
                "leader": self.leader_a.id,
                "role": role,
            }, format="json")
            self.assertEqual(response.status_code, 400, response.content)
            self.assertFalse(User.objects.filter(email=email).exists())

    def test_superadmin_can_assign_company_admin_and_operational_roles_to_employee(self):
        client = AuthClient()
        client.login("sa@plateforme.cm")
        for role, email in (
            (User.Role.HR_MANAGER, "employee-hr@a.cm"),
            (User.Role.PAYROLL_MANAGER, "employee-payroll@a.cm"),
        ):
            response = client.post("/api/employees/", {
                "email": email,
                "first_name": "Employé",
                "last_name": "Autorisé",
                "service": self.service_a.id,
                "leader": self.leader_a.id,
                "role": role,
            }, format="json")
            self.assertEqual(response.status_code, 201, response.content)
            self.assertEqual(User.objects.get(email=email).role, role)

        response = client.post("/api/employees/", {
            "email": "employee-admin@a.cm",
            "first_name": "Employé",
            "last_name": "Admin",
            "service": self.service_a.id,
            "leader": self.leader_a.id,
            "role": User.Role.COMPANY_ADMIN,
        }, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(User.objects.get(email="employee-admin@a.cm").role, User.Role.COMPANY_ADMIN)

    def test_employee_profile_role_updates_linked_user(self):
        client = AuthClient()
        client.login("admin@a.cm")
        response = client.patch(
            f"/api/employees/{self.emp_a.employee_profile.pk}/",
            {"role": User.Role.HR_MANAGER},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.emp_a.refresh_from_db()
        self.emp_a.employee_profile.refresh_from_db()
        self.assertEqual(self.emp_a.role, User.Role.HR_MANAGER)
        self.assertEqual(self.emp_a.employee_profile.role, User.Role.HR_MANAGER)

    def test_account_role_update_updates_employee_profile(self):
        client = AuthClient()
        client.login("admin@a.cm")
        response = client.patch(
            f"/api/accounts/users/{self.emp_a.pk}/",
            {"role": User.Role.PAYROLL_MANAGER},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.emp_a.refresh_from_db()
        self.emp_a.employee_profile.refresh_from_db()
        self.assertEqual(self.emp_a.role, User.Role.PAYROLL_MANAGER)
        self.assertEqual(self.emp_a.employee_profile.role, User.Role.PAYROLL_MANAGER)

    def test_company_admin_cannot_assign_account_to_another_company(self):
        c = AuthClient()
        c.login("admin@a.cm")
        r = c.post("/api/accounts/users/", {"email": "employee@forced-a.cm", "password": PASSWORD,
                                            "first_name": "Employé", "last_name": "A",
                                            "role": User.Role.HR_MANAGER, "company": self.comp_b.id},
                   format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(User.objects.get(email="employee@forced-a.cm").company_id, self.comp_a.id)

    def test_company_admin_can_create_hr_manager(self):
        c = AuthClient()
        c.login("admin@a.cm")
        r = c.post("/api/accounts/users/", {"email": "hr@a.cm", "password": PASSWORD,
                                            "first_name": "RH", "last_name": "Manager",
                                            "role": User.Role.HR_MANAGER}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        u = User.objects.get(email="hr@a.cm")
        self.assertEqual(u.role, User.Role.HR_MANAGER)
        self.assertEqual(u.company_id, self.comp_a.id)

    def test_company_admin_can_create_payroll_account(self):
        c = AuthClient()
        c.login("admin@a.cm")
        r = c.post("/api/accounts/users/", {"email": "comptable@a.cm", "password": PASSWORD,
                                            "first_name": "Comptable", "last_name": "A",
                                            "role": User.Role.PAYROLL_MANAGER}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        user = User.objects.get(email="comptable@a.cm")
        self.assertEqual(user.role, User.Role.PAYROLL_MANAGER)
        self.assertEqual(user.company_id, self.comp_a.id)

    def test_manager_creatable_roles_are_explicit(self):
        """Les rôles opérationnels créables par un administrateur sont limités à RH et paie."""
        self.assertEqual(
            User.COMPANY_ADMIN_CREATABLE_ROLES,
            (
                User.Role.HR_MANAGER,
                User.Role.PAYROLL_MANAGER,
            ),
        )
        self.assertEqual(set(self.admin_a.ordinary_roles), set(User.COMPANY_ADMIN_CREATABLE_ROLES))

    def test_company_admin_can_create_the_two_operational_roles(self):
        c = AuthClient()
        c.login("admin@a.cm")
        for role, email in (
            (User.Role.HR_MANAGER, "rh@a.cm"),
            (User.Role.PAYROLL_MANAGER, "compta@a.cm"),
        ):
            r = c.post("/api/accounts/users/", {"email": email, "password": PASSWORD,
                                                "first_name": "X", "last_name": "Y",
                                                "role": role}, format="json")
            self.assertEqual(r.status_code, 201, r.content)
            u = User.objects.get(email=email)
            self.assertEqual(u.role, role)
            self.assertEqual(u.company_id, self.comp_a.id)

    def test_company_admin_cannot_create_removed_roles(self):
        c = AuthClient()
        c.login("admin@a.cm")
        for role, email in (
            ("auditor", "aud2@a.cm"),
            ("hr", "legacy-hr@a.cm"),
            ("employee", "legacy-employee@a.cm"),
            ("manager", "legacy-manager@a.cm"),
        ):
            r = c.post("/api/accounts/users/", {"email": email, "password": PASSWORD,
                                                "role": role}, format="json")
            self.assertEqual(r.status_code, 400, r.content)
            self.assertFalse(User.objects.filter(email=email).exists())

    def test_company_admin_cannot_create_company_admin_or_superadmin(self):
        c = AuthClient()
        c.login("admin@a.cm")
        for role, email in ((User.Role.COMPANY_ADMIN, "ca2@a.cm"),
                            (User.Role.SUPER_ADMIN, "sa2@a.cm")):
            r = c.post("/api/accounts/users/", {"email": email, "password": PASSWORD,
                                                "first_name": "X", "last_name": "Y",
                                                "role": role}, format="json")
            self.assertEqual(r.status_code, 400, r.content)
            self.assertFalse(User.objects.filter(email=email).exists())

    def test_superadmin_creates_company_admin_via_api(self):
        company_c = make_company("Entreprise C", "C")
        c = AuthClient()
        c.login("sa@plateforme.cm")
        r = c.post("/api/accounts/users/", {"email": "ca@c.cm", "password": PASSWORD,
                                            "first_name": "Chef", "last_name": "EntrepriseC",
                                            "role": User.Role.COMPANY_ADMIN,
                                            "company": company_c.id}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        u = User.objects.get(email="ca@c.cm")
        self.assertEqual(u.role, User.Role.COMPANY_ADMIN)
        self.assertEqual(u.company_id, company_c.id)
        self.assertFalse(u.is_superuser)

    def test_superadmin_cannot_link_manager_to_leader_of_another_company(self):
        c = AuthClient()
        c.login("sa@plateforme.cm")
        response = c.post(
            "/api/accounts/users/",
            {
                "email": "linked-manager@b.cm",
                "password": PASSWORD,
                "first_name": "Manager",
                "last_name": "B",
                "role": User.Role.COMPANY_ADMIN,
                "company": self.comp_b.id,
                "company_leader": self.leader_a.id,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.content)
        self.assertFalse(User.objects.filter(email="linked-manager@b.cm").exists())

    def test_company_leader_profile_can_exist_without_login_user(self):
        leader = CompanyLeader(company=self.comp_a, name="Dirigeant sans compte")
        leader.full_clean()

    def test_company_leader_records_are_read_only_through_the_api(self):
        leader = self.leader_a
        c = AuthClient()
        c.login("admin@a.cm")
        response = c.post(
            f"/api/companies/{self.comp_a.id}/leaders/",
            {"name": "Autre dirigeant"},
            format="json",
        )
        self.assertEqual(response.status_code, 405, response.content)
        response = c.patch(
            f"/api/companies/{self.comp_a.id}/leaders/{leader.id}/",
            {"name": "Modifié"},
            format="json",
        )
        self.assertEqual(response.status_code, 405, response.content)
        response = c.delete(f"/api/companies/{self.comp_a.id}/leaders/{leader.id}/")
        self.assertEqual(response.status_code, 405, response.content)

    def test_company_leader_can_deactivate_and_reactivate_only_linked_managers(self):
        leader_account = make_user("leader@a.cm", User.Role.COMPANY_ADMIN, self.comp_a)
        unlinked_manager = make_user("unlinked@a.cm", User.Role.COMPANY_ADMIN, self.comp_a)
        leader = CompanyLeader.objects.create(
            company=self.comp_a, user=leader_account, name="Dirigeant A"
        )

        superadmin_client = AuthClient()
        superadmin_client.login("sa@plateforme.cm")
        create_response = superadmin_client.post(
            "/api/accounts/users/",
            {
                "email": "linked@a.cm",
                "password": PASSWORD,
                "first_name": "Manager",
                "last_name": "A",
                "role": User.Role.COMPANY_ADMIN,
                "company": self.comp_a.id,
                "company_leader": leader.id,
            },
            format="json",
        )
        self.assertEqual(create_response.status_code, 201, create_response.content)
        linked_manager = User.objects.get(email="linked@a.cm")
        self.assertEqual(linked_manager.company_leader_id, leader.id)

        leader_client = AuthClient()
        leader_payload = leader_client.login("leader@a.cm")
        self.assertTrue(leader_payload["is_company_leader"])
        self.assertEqual(leader_payload["company_leader_profile_id"], leader.id)

        users_response = leader_client.get("/api/accounts/users/")
        self.assertEqual(users_response.status_code, 200, users_response.content)
        linked_payload = next(row for row in users_response.json() if row["id"] == linked_manager.id)
        self.assertEqual(linked_payload["company_leader_id"], leader.id)

        manager_client = AuthClient()
        manager_client.login("linked@a.cm")
        response = manager_client.post(
            f"/api/accounts/users/{leader_account.id}/deactivate/", {}, format="json"
        )
        self.assertEqual(response.status_code, 403, response.content)

        response = leader_client.post(
            f"/api/accounts/users/{linked_manager.id}/deactivate/", {}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        linked_manager.refresh_from_db()
        self.assertFalse(linked_manager.is_active)

        response = leader_client.post(
            f"/api/accounts/users/{linked_manager.id}/activate/", {}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        linked_manager.refresh_from_db()
        self.assertTrue(linked_manager.is_active)

        response = leader_client.post(
            f"/api/accounts/users/{unlinked_manager.id}/deactivate/", {}, format="json"
        )
        self.assertEqual(response.status_code, 403, response.content)

    def test_superadmin_links_company_leader_to_login_in_django_admin(self):
        leader_account = make_user("leader-admin@a.cm", User.Role.COMPANY_ADMIN, self.comp_a)
        client = Client()
        client.force_login(self.super_admin)
        response = client.post(
            "/admin/accounts/companyleader/add/",
            {
                "company": self.comp_a.id,
                "user": leader_account.id,
                "name": "Dirigeant",
                "position": "Directeur",
            },
        )
        self.assertEqual(response.status_code, 302, response.content)
        leader = CompanyLeader.objects.get(user=leader_account)
        self.assertEqual(leader.company_id, self.comp_a.id)

    def test_company_leader_admin_form_rejects_manager_from_another_company(self):
        foreign_admin = make_user("foreign@b.cm", User.Role.COMPANY_ADMIN, self.comp_b)
        leaders_before = CompanyLeader.objects.count()
        client = Client()
        client.force_login(self.super_admin)
        response = client.post(
            "/admin/accounts/companyleader/add/",
            {
                "company": self.comp_a.id,
                "user": foreign_admin.id,
                "name": "Dirigeant",
            },
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertContains(response, "Le compte du dirigeant doit appartenir à la même entreprise.")
        self.assertEqual(CompanyLeader.objects.count(), leaders_before)

    def test_manager_has_no_module_permission_on_django_admin(self):
        """Le manager n'a aucun droit sur le module User de l'admin Django."""
        from django.contrib.admin import AdminSite
        from django.test import RequestFactory

        from accounts.admin import HRUserAdmin

        factory = RequestFactory()
        request = factory.get("/admin/accounts/user/")
        request.user = self.admin_a
        site = AdminSite()
        admin = HRUserAdmin(User, site)
        self.assertFalse(admin.has_module_permission(request))
        self.assertFalse(admin.has_view_permission(request))
        self.assertFalse(admin.has_add_permission(request))
        self.assertFalse(admin.has_change_permission(request))
        self.assertFalse(admin.has_delete_permission(request))

    def test_superadmin_accesses_django_admin_user_module(self):
        client = Client()
        client.force_login(self.super_admin)
        response = client.get("/admin/accounts/user/add/")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertContains(response, 'name="role"')
        self.assertContains(response, 'name="company"')
        self.assertContains(response, 'name="company_leader"')
        # Le formulaire Django expose tous les rôles disponibles.
        self.assertContains(response, 'value="company_admin"')
        self.assertContains(response, 'value="employee"')

    def test_company_admin_cannot_create_superadmin(self):
        c = AuthClient()
        c.login("admin@a.cm")
        r = c.post("/api/accounts/users/", {"email": "sa2@a.cm", "password": PASSWORD,
                                            "first_name": "X", "last_name": "Y",
                                            "role": User.Role.SUPER_ADMIN}, format="json")
        self.assertEqual(r.status_code, 400, r.content)
        self.assertFalse(User.objects.filter(email="sa2@a.cm").exists())

    def test_employee_cannot_create_account(self):
        c = AuthClient()
        c.login("emp@a.cm")
        r = c.post("/api/accounts/users/", {"email": "x@a.cm", "password": PASSWORD,
                                            "role": User.Role.HR_MANAGER}, format="json")
        self.assertEqual(r.status_code, 403, r.content)

    def test_payroll_manager_cannot_create_account(self):
        c = AuthClient()
        c.login("payroll@a.cm")
        r = c.post("/api/accounts/users/", {"email": "x@a.cm", "password": PASSWORD,
                                            "role": User.Role.HR_MANAGER}, format="json")
        self.assertEqual(r.status_code, 403, r.content)

    def test_payroll_manager_uses_unified_payroll_and_accounting_role(self):
        self.assertNotIn("accountant", User.Role.values)
        c = AuthClient()
        c.login("payroll@a.cm")
        r = c.get("/api/payslips/")
        self.assertEqual(r.status_code, 200, r.content)

    def test_admin_cannot_view_users_of_other_company(self):
        c = AuthClient()
        c.login("admin@a.cm")
        r = c.get("/api/accounts/users/")
        self.assertEqual(r.status_code, 200, r.content)
        emails = [u["email"] for u in r.json()]
        self.assertIn("emp@a.cm", emails)
        self.assertNotIn("emp@b.cm", emails)
        self.assertNotIn("admin@b.cm", emails)

    def test_admin_cannot_modify_user_of_other_company(self):
        # crée un employé chez B
        c = AuthClient()
        c.login("admin@b.cm")
        r = c.post("/api/accounts/users/", {"email": "empb@b.cm", "password": PASSWORD,
                                            "role": User.Role.HR_MANAGER}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        emp_b = User.objects.get(email="empb@b.cm")

        c2 = AuthClient()
        c2.login("admin@a.cm")
        r = c2.patch(f"/api/accounts/users/{emp_b.id}/", {"first_name": "Hack"}, format="json")
        self.assertEqual(r.status_code, 403, r.content)

    # --- activation / désactivation -------------------------------------------

    def test_disabled_company_user_cannot_login(self):
        c = AuthClient()
        self.comp_a.is_active = False
        self.comp_a.save()
        try:
            r = c.post("/api/auth/login/", {"email": "emp@a.cm", "password": PASSWORD},
                       format="json", HTTP_X_CSRFTOKEN=self._csrf(c))
            self.assertEqual(r.status_code, 400, r.content)
            self.assertEqual(r.json()["code"], "company_disabled")
        finally:
            self.comp_a.is_active = True
            self.comp_a.save()

    def _csrf(self, client):
        client.get("/api/auth/csrf/")
        tok = client.cookies.get("csrftoken")
        return tok.value if tok else ""

    def test_disabled_user_cannot_login(self):
        c = AuthClient()
        tok = self._csrf(c)
        self.emp_a.is_active = False
        self.emp_a.save()
        try:
            r = c.post("/api/auth/login/", {"email": "emp@a.cm", "password": PASSWORD},
                       format="json", HTTP_X_CSRFTOKEN=tok)
            self.assertEqual(r.status_code, 400, r.content)
            self.assertEqual(r.json()["code"], "account_disabled")
        finally:
            self.emp_a.is_active = True
            self.emp_a.save()

    def test_admin_can_deactivate_and_activate_own_company_user(self):
        c = AuthClient()
        c.login("admin@a.cm")
        r = c.post(f"/api/accounts/users/{self.emp_a.id}/deactivate/", {}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.emp_a.refresh_from_db()
        self.assertFalse(self.emp_a.is_active)
        r = c.post(f"/api/accounts/users/{self.emp_a.id}/activate/", {}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.emp_a.refresh_from_db()
        self.assertTrue(self.emp_a.is_active)

    def test_superadmin_cannot_deactivate_the_last_superuser(self):
        c = AuthClient()
        c.login("sa@plateforme.cm")
        r = c.post(f"/api/accounts/users/{self.super_admin.id}/deactivate/", {}, format="json")
        self.assertEqual(r.status_code, 400, r.content)
        self.assertEqual(r.json()["code"], "last_super_admin")
        self.super_admin.refresh_from_db()
        self.assertTrue(self.super_admin.is_active)

    def test_superadmin_cannot_assign_superadmin_role_through_api(self):
        c = AuthClient()
        c.login("sa@plateforme.cm")
        r = c.patch(f"/api/accounts/users/{self.admin_a.id}/",
                    {"role": User.Role.SUPER_ADMIN}, format="json")
        self.assertEqual(r.status_code, 400, r.content)
        self.admin_a.refresh_from_db()
        self.assertEqual(self.admin_a.role, User.Role.COMPANY_ADMIN)

    def test_superadmin_cannot_assign_operational_role_through_api(self):
        c = AuthClient()
        c.login("sa@plateforme.cm")
        r = c.patch(f"/api/accounts/users/{self.admin_a.id}/",
                    {"role": User.Role.HR_MANAGER}, format="json")
        self.assertEqual(r.status_code, 400, r.content)
        self.admin_a.refresh_from_db()
        self.assertEqual(self.admin_a.role, User.Role.COMPANY_ADMIN)

    def test_django_admin_cannot_delete_last_superuser(self):
        client = Client()
        client.force_login(self.super_admin)
        response = client.get(f"/admin/accounts/user/{self.super_admin.pk}/delete/")
        self.assertEqual(response.status_code, 403)

    def test_admin_cannot_deactivate_self_if_last_admin(self):
        c = AuthClient()
        c.login("admin@a.cm")
        r = c.post(f"/api/accounts/users/{self.admin_a.id}/deactivate/", {}, format="json")
        self.assertEqual(r.status_code, 400, r.content)
        self.assertEqual(r.json()["code"], "last_admin")
        self.admin_a.refresh_from_db()
        self.assertTrue(self.admin_a.is_active)

    # --- élévation de privilèges ---------------------------------------------

    def test_user_cannot_change_own_role_or_company(self):
        # Un administrateur d'entreprise ne peut pas s'auto-élever (ni changer d'entreprise).
        c = AuthClient()
        c.login("admin@a.cm")
        r = c.patch(f"/api/accounts/users/{self.admin_a.id}/",
                    {"role": User.Role.SUPER_ADMIN, "company": self.comp_b.id}, format="json")
        self.assertEqual(r.status_code, 403, r.content)
        self.admin_a.refresh_from_db()
        self.assertEqual(self.admin_a.role, User.Role.COMPANY_ADMIN)
        self.assertEqual(self.admin_a.company_id, self.comp_a.id)

    # --- profil professionnel lié à son compte --------------------------------

    def test_employee_user_relation_preserved(self):
        u = make_user("z@x.cm", "", self.comp_a, first_name="Z", last_name="Z")
        emp = EmployeeProfile.objects.create(
            user=u, leader=self.leader_a, service=self.service_a
        )
        self.assertEqual(u.employee_profile.pk, emp.id)
        self.assertEqual(u.company_id, self.comp_a.id)

    def test_superuser_manager_forces_platform_role(self):
        user = User.objects.create_superuser(
            username="root@platform.cm",
            email="root@platform.cm",
            password=PASSWORD,
            role="",
            company=self.comp_a,
        )
        self.assertEqual(user.role, User.Role.SUPER_ADMIN)
        self.assertTrue(user.is_superuser)
        self.assertTrue(user.is_staff)
        self.assertIsNone(user.company_id)

    def test_django_admin_add_form_includes_role_and_company(self):
        client = Client()
        client.force_login(self.super_admin)
        response = client.get("/admin/accounts/user/add/")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertContains(response, 'name="role"')
        self.assertContains(response, 'name="company"')
        self.assertNotContains(response, 'name="username"')
        self.assertContains(response, 'value="company_admin"')
        self.assertContains(response, 'value="employee"')

    def test_django_admin_change_form_hides_duplicate_username(self):
        client = Client()
        client.force_login(self.super_admin)
        response = client.get(f"/admin/accounts/user/{self.emp_a.pk}/change/")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertNotContains(response, 'name="username"')
