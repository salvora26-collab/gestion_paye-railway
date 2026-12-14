from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import Company
from hr.models import ContractAdjustment, EmployeeProfile, Leave, Payslip

User = get_user_model()


@override_settings(MEDIA_ROOT="/tmp/hrms-test-media")
class ApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", verbosity=0)

    def setUp(self):
        cache.clear()                     # the login throttle (10 per minute) is shared between tests

    def login(self, email, password="demo1234"):
        c = APIClient(enforce_csrf_checks=True)
        token = c.get("/api/auth/csrf/").json()["csrfToken"]
        r = c.post("/api/auth/login/", {"email": email, "password": password}, format="json", HTTP_X_CSRFTOKEN=token)
        self.assertEqual(r.status_code, 200, r.content)
        c.credentials(HTTP_X_CSRFTOKEN=r.json()["csrfToken"])
        return c

    def test_login_requires_csrf_and_valid_password(self):
        c = APIClient(enforce_csrf_checks=True)
        self.assertEqual(c.post("/api/auth/login/", {"email": "hr@demo.cm", "password": "demo1234"}, format="json").status_code, 403)
        token = c.get("/api/auth/csrf/").json()["csrfToken"]
        r = c.post("/api/auth/login/", {"email": "hr@demo.cm", "password": "wrong"}, format="json", HTTP_X_CSRFTOKEN=token)
        self.assertEqual(r.json()["code"], "invalid_credentials")
        self.assertEqual(APIClient().get("/api/employees/").status_code, 403)

    def test_roles(self):
        hr = self.login("hr@demo.cm")
        emp = self.login("employe@demo.cm")
        self.assertEqual(hr.get("/api/auth/me/").json()["role"], "hr_manager")
        self.assertIsNone(APIClient().get("/api/auth/me/").json())                # a visitor
        self.assertEqual(emp.get("/api/auth/me/").json()["role"], "employee")
        self.assertEqual(
            EmployeeProfile.objects.get(user__email="employe@demo.cm").role,
            EmployeeProfile.Role.EMPLOYEE,
        )
        payroll = self.login("payroll@demo.cm")
        self.assertEqual(payroll.get("/api/auth/me/").json()["role"], "payroll_manager")
        for url in ("/api/employees/", "/api/leaves/", "/api/payslips/", "/api/dashboard/"):
            self.assertEqual(hr.get(url).status_code, 200, url)
            self.assertEqual(payroll.get(url).status_code, 200, url)
            self.assertEqual(emp.get(url).status_code, 403, url)
        self.assertEqual(hr.post("/api/payslips/generate/", {"period": timezone.localdate().strftime("%Y-%m")}, format="json").status_code, 403)
        self.assertEqual(payroll.post("/api/services/", {"name": "X"}, format="json").status_code, 403)
        self.assertEqual(emp.get("/api/services/").status_code, 403)
        self.assertEqual(emp.post("/api/services/", {"name": "X"}, format="json").status_code, 403)
        self.assertEqual(hr.get("/api/me/profile/").status_code, 200)            # the HR manager is also an employee

        employee_user = User.objects.get(email="employe@demo.cm")
        employee_user.role = User.Role.MANAGER
        employee_user.save()
        manager = self.login("employe@demo.cm")
        self.assertEqual(manager.get("/api/me/profile/").status_code, 403)

    def test_employee_only_sees_own_data(self):
        emp = self.login("employe@demo.cm")
        me = emp.get("/api/me/profile/").json()
        self.assertEqual(me["email"], EmployeeProfile.objects.get(user__first_name="Yasmine").email)
        other = Payslip.objects.exclude(employee__user__first_name="Yasmine").first()
        self.assertEqual(emp.get(f"/api/me/payslips/{other.id}/").status_code, 404)
        r = emp.patch("/api/me/profile/", {"phone": "+237 555 00 00 00", "service": 1, "position": "CEO"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["phone"], "+237 555 00 00 00")
        self.assertNotEqual(r.json()["position"], "CEO")                       # only phone and address are editable
        self.assertEqual(r.json()["cnps_number"], "")
        r = emp.patch("/api/me/profile/", {"cnps_number": "001234567"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["cnps_number"], "")

    def test_leave_request_flow(self):
        emp = self.login("employe@demo.cm")
        hr = self.login("hr@demo.cm")
        start = timezone.localdate() + timedelta(days=45)
        if start.year != (start + timedelta(days=1)).year:
            start += timedelta(days=3)
        r = emp.post("/api/me/leaves/", {"type": "annual", "start_date": start.isoformat(),
                                         "end_date": (start + timedelta(days=1)).isoformat()}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        lv = r.json()
        self.assertEqual(lv["status"], "pending")
        r = emp.post("/api/me/leaves/", {"type": "sick", "start_date": start.isoformat(), "end_date": start.isoformat(),
                                         "reason": "x"}, format="json")
        self.assertEqual(r.json()["code"], "leave_overlap")
        self.assertEqual(hr.post(f"/api/leaves/{lv['id']}/approve/", {}, format="json").json()["status"], "approved")
        self.assertEqual(hr.post(f"/api/leaves/{lv['id']}/approve/", {}, format="json").json()["code"], "not_pending")
        self.assertEqual(emp.post(f"/api/me/leaves/{lv['id']}/cancel/").json()["code"], "not_pending")

    def test_contract_rule_through_api(self):
        hr = self.login("hr@demo.cm")
        contracts = hr.get("/api/contracts/").json()
        self.assertTrue(contracts)
        self.assertIn("irpp_ts_rate", contracts[0])
        self.assertIn("audiovisual_fee", contracts[0])
        self.assertIn("tdl_amount", contracts[0])
        self.assertIn("transport_allowance", contracts[0])
        custom_adjustments = [
            {"label": "Indemnité repas", "kind": "supplement", "amount": "15000.00"},
            {"label": "Retenue prêt", "kind": "deduction", "amount": "5000.00"},
        ]
        updated = hr.patch(
            f"/api/contracts/{contracts[0]['id']}/",
            {"transport_allowance": "12000", "custom_adjustments": custom_adjustments},
            format="json",
        )
        self.assertEqual(updated.status_code, 200, updated.content)
        self.assertEqual(float(updated.json()["transport_allowance"]), 12000)
        self.assertEqual(
            [(item["label"], item["kind"], item["amount"]) for item in updated.json()["custom_adjustments"]],
            [(item["label"], item["kind"], item["amount"]) for item in custom_adjustments],
        )
        employee_to_recontract = EmployeeProfile.objects.exclude(user__first_name="Yasmine").filter(
            contracts__archived=False,
        ).distinct().first()
        self.assertIsNotNone(employee_to_recontract)
        old_contract = employee_to_recontract.contracts.filter(archived=False).order_by("-start_date").first()
        self.assertIsNotNone(old_contract)
        archived = hr.post(f"/api/contracts/{old_contract.id}/archive/", {}, format="json")
        self.assertEqual(archived.status_code, 200, archived.content)
        created = hr.post(
            "/api/contracts/",
            {
                "employee": employee_to_recontract.id,
                "type": "CDI",
                "start_date": timezone.localdate().isoformat(),
                "monthly_salary": "100000",
                "custom_adjustments": custom_adjustments,
            },
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.content)
        self.assertEqual(
            [(item["label"], item["kind"], item["amount"]) for item in created.json()["custom_adjustments"]],
            [(item["label"], item["kind"], item["amount"]) for item in custom_adjustments],
        )
        emp = EmployeeProfile.objects.get(user__first_name="Yasmine")
        r = hr.post("/api/contracts/", {"employee": emp.id, "type": "CDD", "start_date": timezone.localdate().isoformat(),
                                        "end_date": (timezone.localdate() + timedelta(days=90)).isoformat(),
                                        "monthly_salary": "100000"}, format="json")
        self.assertEqual((r.status_code, r.json()["code"]), (400, "contract_overlap"))

    def test_create_employee_gives_a_temporary_password(self):
        hr = self.login("hr@demo.cm")
        service = hr.get("/api/services/").json()[0]["id"]
        company_leader = hr.get("/api/companies/me/").json()["leaders"][0]["id"]
        r = hr.post("/api/employees/", {"first_name": "Nouvel", "last_name": "Employé", "email": "Nouvel@Exemple.cm",
                                        "service": service, "position": "Analyste", "matricule": "EMP-001",
                                        "cnps_number": "001234567", "professional_category": "Cadre",
                                        "bank_name": "Banque Exemple"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["leader"], company_leader)
        self.assertEqual(
            (r.json()["matricule"], r.json()["cnps_number"], r.json()["professional_category"], r.json()["bank_name"]),
            ("EMP-001", "001234567", "Cadre", "Banque Exemple"),
        )
        pw = r.json()["temporary_password"]
        new = self.login("nouvel@exemple.cm", pw)
        self.assertTrue(new.get("/api/auth/me/").json()["must_change_password"])

    def test_service_manager_is_company_employee_and_can_lead_multiple_services(self):
        hr = self.login("hr@demo.cm")
        services = hr.get("/api/services/").json()
        self.assertTrue(all(service["manager"] for service in services))
        service = services[0]
        employee = hr.get("/api/employees/").json()[0]

        updated = hr.patch(
            f"/api/services/{service['id']}/", {"manager": employee["id"]}, format="json",
        )
        self.assertEqual(updated.status_code, 200, updated.content)
        self.assertEqual(updated.json()["manager"], employee["id"])
        self.assertEqual(
            updated.json()["manager_name"],
            f"{employee['first_name']} {employee['last_name']}",
        )

        second = hr.post(
            "/api/services/",
            {"name": "Service supervisé", "manager": employee["id"]},
            format="json",
        )
        self.assertEqual(second.status_code, 201, second.content)
        self.assertEqual(second.json()["manager"], employee["id"])

        missing_manager = hr.post(
            "/api/services/", {"name": "Service sans chef"}, format="json",
        )
        self.assertEqual(missing_manager.status_code, 400)
        self.assertIn("manager", missing_manager.json())

        company = User.objects.get(email="hr@demo.cm").company
        startup_company = Company.objects.create(
            legal_name="Entreprise en démarrage",
            monthly_working_days=24,
            director=company.director,
        )
        startup_admin = User.objects.create_user(
            username="startup.hr@example.com",
            email="startup.hr@example.com",
            password="demo1234",
            role=User.Role.HR_MANAGER,
            company=startup_company,
        )
        startup_hr = self.login(startup_admin.email)
        first_service = startup_hr.post(
            "/api/services/", {"name": "Premier service"}, format="json",
        )
        self.assertEqual(first_service.status_code, 201, first_service.content)
        self.assertIsNone(first_service.json()["manager"])

    def test_payroll_generation_and_validation(self):
        hr = self.login("hr@demo.cm")
        payroll = self.login("payroll@demo.cm")
        period = timezone.localdate().strftime("%Y-%m")
        res = payroll.post("/api/payslips/generate/", {"period": period}, format="json").json()
        self.assertGreater(res["created"], 20)
        p = payroll.get(f"/api/payslips/?period={period}").json()[0]
        self.assertIsNone(p["paid_at"])
        employee_id = p["employee"]
        employee = EmployeeProfile.objects.get(pk=employee_id)
        contract = employee.contracts.filter(archived=False).order_by("-start_date").first()
        contract.custom_adjustments.all().delete()
        contract.custom_adjustments.create(
            label="Prime personnalisée", kind=ContractAdjustment.Kind.SUPPLEMENT, amount=Decimal("10000.00"),
        )
        contract.custom_adjustments.create(
            label="Retenue personnalisée", kind=ContractAdjustment.Kind.DEDUCTION, amount=Decimal("5000.00"),
        )
        employee_update = hr.patch(
            f"/api/employees/{employee_id}/", {"payment_method": "mobile_money"}, format="json",
        )
        self.assertEqual(employee_update.status_code, 200)
        payroll.post("/api/payslips/generate/", {"period": period}, format="json")
        p = payroll.get(f"/api/payslips/?period={period}&employee={employee_id}").json()[0]
        self.assertEqual(p["payment_method"], "mobile_money")
        self.assertEqual(p["currency"], "XAF")
        self.assertEqual(p["monthly_working_days"], 30)
        self.assertEqual(
            [(item["label"], item["kind"], item["amount"]) for item in p["custom_adjustments"]],
            [
                ("Prime personnalisée", "supplement", "10000.00"),
                ("Retenue personnalisée", "deduction", "5000.00"),
            ],
        )
        company = EmployeeProfile.objects.get(pk=p["employee"]).user.company
        company.rccm = "RC/TEST/2026/A/001"
        company.email = "contact@test.cm"
        company.localisation = "Akwa"
        company.tax_identification_number = "P000000000000A"
        company.postal_box = "BP 0000"
        company.cnps_employer_number = "000-0000000-000"
        company.save(update_fields=[
            "rccm", "email", "localisation", "tax_identification_number", "postal_box", "cnps_employer_number",
        ])
        company.logo.save("payroll-logo.svg", ContentFile(b"<svg></svg>"), save=True)
        p = payroll.get(f"/api/payslips/?period={period}").json()[0]
        self.assertEqual(p["company_name"], company.legal_name)
        self.assertEqual(p["company_acronym"], company.acronym)
        self.assertEqual(p["company_city"], company.city)
        self.assertEqual(p["company_email"], company.email)
        self.assertEqual(p["company_localisation"], company.localisation)
        self.assertEqual(p["company_niu"], company.tax_identification_number)
        self.assertEqual(p["company_postal_box"], company.postal_box)
        self.assertEqual(p["company_cnps_number"], company.cnps_employer_number)
        self.assertEqual(p["company_rccm"], company.rccm)
        self.assertEqual(p["company_logo"], "http://testserver" + company.logo.url)
        self.assertEqual(float(p["social_security_rate"]), 0.042)
        self.assertEqual(float(p["transport_allowance"]), 0)
        self.assertIn("audiovisual_fee", p)
        self.assertIn("irpp_ts_rate", p)
        self.assertIn("irpp_ts_amount", p)
        self.assertIn("cac_irpp", p)
        self.assertIn("tdl_amount", p)
        self.assertEqual(hr.patch(f"/api/payslips/{p['id']}/", {"bonus": "5000"}, format="json").status_code, 403)
        r = payroll.patch(
            f"/api/payslips/{p['id']}/",
            {"custom_adjustments": []},
            format="json",
        )
        self.assertEqual(r.status_code, 400, r.content)
        self.assertEqual(
            hr.patch(
                f"/api/payslips/{p['id']}/",
                {"custom_adjustments": []},
                format="json",
            ).status_code,
            403,
        )
        r = payroll.patch(f"/api/payslips/{p['id']}/", {"bonus": "5000"}, format="json").json()
        self.assertEqual(float(r["bonus"]), 5000)
        self.assertEqual(
            payroll.patch(
                f"/api/payslips/{p['id']}/",
                {"custom_adjustments": [{"label": "Erreur", "kind": "deduction", "amount": "-1"}]},
                format="json",
            ).status_code,
            400,
        )
        self.assertEqual(payroll.post(f"/api/payslips/{p['id']}/validate/").json()["status"], "validated")
        self.assertEqual(payroll.patch(
            f"/api/payslips/{p['id']}/", {"paid_at": "2026-11-30"}, format="json",
        ).status_code, 400)
        r = payroll.post(
            "/api/payslips/validate-all/",
            {"period": period, "paid_at": "2026-11-30"},
            format="json",
        ).json()
        self.assertGreater(r["updated"], 1)
        self.assertGreater(r["validated"], 0)
        slips = hr.get(f"/api/payslips/?period={period}").json()
        self.assertTrue(all(s["paid_at"] == "2026-11-30" for s in slips))
        self.assertTrue(all(s["status"] == "validated" for s in slips))
        r = payroll.post(
            "/api/payslips/validate-all/",
            {"period": period, "paid_at": "2026-12-01"},
            format="json",
        ).json()
        self.assertEqual(r["validated"], 0)
        slips = hr.get(f"/api/payslips/?period={period}").json()
        self.assertTrue(all(s["paid_at"] == "2026-12-01" for s in slips))
        self.assertEqual(payroll.patch(f"/api/payslips/{p['id']}/", {"bonus": "1"}, format="json").json()["code"], "already_validated")

    def test_dashboard_and_clock(self):
        hr = self.login("hr@demo.cm")
        d = hr.get("/api/dashboard/").json()
        self.assertEqual(d["employees"], 28)
        self.assertEqual(d["on_leave"], 3)
        self.assertEqual(d["pending_leaves"], 4)
        self.assertGreaterEqual(len(d["contracts_ending"]), 2)
        emp = self.login("employe@demo.cm")
        first = emp.post("/api/me/attendance/clock/").json()
        self.assertIsNotNone(first["check_in"])
        self.assertIsNone(first["check_out"])
        self.assertIsNotNone(emp.post("/api/me/attendance/clock/").json()["check_out"])
        day = hr.get(f"/api/attendance/day/?date={timezone.localdate().isoformat()}").json()
        self.assertEqual(len(day["rows"]), 28)
