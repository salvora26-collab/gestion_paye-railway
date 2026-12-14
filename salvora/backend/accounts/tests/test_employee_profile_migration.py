from datetime import date

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class EmployeeProfileMigrationTests(TransactionTestCase):
    migrate_from = [
        ("accounts", "0017_role"),
        ("hr", "0003_service_unique_per_company"),
    ]
    migrate_to = [
        ("accounts", "0032_employee_role_code"),
        ("hr", "0025_employee_role_code"),
    ]

    def setUp(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_from)
        old_apps = executor.loader.project_state(self.migrate_from).apps
        Company = old_apps.get_model("accounts", "Company")
        CompanyLeader = old_apps.get_model("accounts", "CompanyLeader")
        User = old_apps.get_model("accounts", "User")
        Service = old_apps.get_model("hr", "Service")
        Employee = old_apps.get_model("hr", "Employee")
        Contract = old_apps.get_model("hr", "Contract")

        company = Company.objects.create(legal_name="Migration Test Company")
        director = User.objects.create(
            username="director@example.test",
            email="director@example.test",
            password="!",
            first_name="Company",
            last_name="Director",
            role="company_admin",
            company=company,
        )
        leader = CompanyLeader.objects.create(
            company=company, user=director, name="Company Director"
        )
        service = Service.objects.create(name="HR", company=company)
        Employee.objects.create(
            first_name="Employee",
            last_name="Identity",
            email="director@example.test",
            service=service,
            company=company,
        )
        linked_employee = Employee.objects.create(
            first_name="Linked",
            last_name="Employee",
            email="linked@example.test",
            service=service,
            company=company,
        )
        legacy_user = User.objects.create(
            username="linked@example.test",
            email="linked@example.test",
            password="!",
            first_name="Outdated",
            last_name="Identity",
            role="employee",
            employee=linked_employee,
        )
        Employee.objects.create(
            first_name="No",
            last_name="Account",
            email="no-account@example.test",
            service=service,
            company=company,
        )
        Contract.objects.create(
            employee=linked_employee,
            type="CDI",
            start_date=date(2020, 1, 1),
            monthly_salary=1000,
        )

        self.legacy_user_id = legacy_user.pk
        self.director_user_id = director.pk
        self.leader_id = leader.pk
        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_to)
        self.apps = executor.loader.project_state(self.migrate_to).apps

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def test_existing_and_missing_accounts_are_backfilled_without_losing_history(self):
        User = self.apps.get_model("accounts", "User")
        EmployeeProfile = self.apps.get_model("hr", "EmployeeProfile")
        Contract = self.apps.get_model("hr", "Contract")

        director = User.objects.get(pk=self.director_user_id)
        director_profile = EmployeeProfile.objects.get(user_id=director.pk)
        self.assertEqual(director.role, "company_admin")
        self.assertEqual((director.first_name, director.last_name), ("Employee", "Identity"))
        self.assertEqual(director_profile.leader_id, self.leader_id)

        linked_user = User.objects.get(pk=self.legacy_user_id)
        self.assertEqual(linked_user.role, "employee")
        self.assertEqual(linked_user.first_name, "Linked")
        self.assertEqual(linked_user.last_name, "Employee")
        linked_profile = EmployeeProfile.objects.get(user_id=linked_user.pk)
        self.assertEqual(linked_profile.role, "employee")
        self.assertEqual(linked_profile.leader_id, self.leader_id)
        self.assertTrue(Contract.objects.filter(employee_id=linked_profile.pk).exists())

        new_profile = EmployeeProfile.objects.get(user__email="no-account@example.test")
        self.assertEqual(new_profile.role, "employee")
        self.assertEqual(new_profile.user.role, "employee")
        self.assertEqual(new_profile.leader_id, self.leader_id)
        self.assertTrue(new_profile.user.password.startswith("!"))
        self.assertTrue(new_profile.user.must_change_password)
