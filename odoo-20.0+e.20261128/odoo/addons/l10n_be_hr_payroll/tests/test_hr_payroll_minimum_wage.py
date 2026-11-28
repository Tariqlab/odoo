# Part of Odoo. See LICENSE file for full copyright and licensing details.
from datetime import date

from dateutil.relativedelta import relativedelta
from freezegun import freeze_time

from odoo import fields
from odoo.tests import tagged

from odoo.addons.l10n_be_hr_payroll.tests.common import TestPayrollCommon


@tagged('post_install_l10n', 'post_install', '-at_install')
class TestHrContractMinWage(TestPayrollCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        today = date.today()

        cls.job = cls.env['hr.job'].create({
            'name': 'Test Job',
        })

        cls.employee_with_job = cls.create_employee({
            'name': 'Job Employee',
            'date_version': date(today.year - 2, 1, 1),
            'contract_date_start': date(today.year - 2, 1, 1),
            'contract_date_end': date(today.year + 2, 12, 31),
            'job_id': cls.job.id,
        })
        cls.contract_with_job = cls.employee_with_job.version_id

        cls.employee_without_job = cls.create_employee({
            'name': 'No Job Employee',
            'date_version': date(today.year - 2, 1, 1),
            'contract_date_start': date(today.year - 2, 1, 1),
            'contract_date_end': date(today.year + 2, 12, 31),
        })
        cls.contract_without_job = cls.employee_without_job.version_id

        cls.student_emp = cls.create_employee({
            'name': 'Student 19yo',
            'birthday': today - relativedelta(years=19),
            'employee_type_id': cls.env.ref('hr.contract_type_student').id,
            'date_version': date(today.year - 2, 1, 1),
            'contract_date_start': date(today.year - 2, 1, 1),
            'contract_date_end': date(today.year + 2, 12, 31),
            'job_id': cls.job.id,
        })
        cls.contract_student = cls.student_emp.version_id

    def check_warnings(self, warning_ids, warning_name, expected_employee, assertion):
        applicable_warnings = []
        for warning_id in warning_ids:
            warnings = self.env['hr.payroll.warning'].get_payroll_dashboard_warning_cards([warning_id])
            for warning in warnings:
                if warning['name'] == warning_name:
                    applicable_warnings.append(warning)
        if not expected_employee:
            self.assertEqual(applicable_warnings, [])
        else:
            self.assertEqual(expected_employee in applicable_warnings[0]['warning_records'], assertion)

    def test_above_min_wage_with_job(self):
        """
        Test that a contract above minimum wage with a job title will not show the warning
        """

        contract = self.contract_with_job
        contract.wage = 4000
        warning_ids = self.env['hr.payroll.warning'].get_payroll_dashboard_data()['warning_ids']
        self.check_warnings(warning_ids, 'Employees Under Minimum Wage', contract.employee_id, False)

    def test_below_min_wage_with_job(self):
        """
        Test that a contract below minimum wage with a job title will show the warning
        """

        contract = self.contract_with_job
        contract.wage = 1000
        warning_ids = self.env['hr.payroll.warning'].get_payroll_dashboard_data()['warning_ids']
        self.check_warnings(warning_ids, 'Employees Under Minimum Wage', contract.employee_id, True)

    def test_above_min_wage_no_job(self):
        """
        Test that a contract above minimum wage without a job will not show the warning
        """

        contract = self.contract_without_job
        warning_ids = self.env['hr.payroll.warning'].get_payroll_dashboard_data()['warning_ids']
        self.check_warnings(warning_ids, 'Employees Under Minimum Wage', contract.employee_id, False)

    def test_below_min_wage_no_job(self):
        """
        Test that a contract below minimum wage without a job will show the warning
        """

        contract = self.contract_without_job
        contract.wage = 1000
        warning_ids = self.env['hr.payroll.warning'].get_payroll_dashboard_data()['warning_ids']
        self.check_warnings(warning_ids, 'Employees Under Minimum Wage', contract.employee_id, True)

    def test_hourly_min_wage(self):
        """
        Test that a contract with an hourly wage below the minimum will show the warning
        """

        contract = self.contract_with_job
        contract.write({
            'wage_type': 'monthly',
            'l10n_be_joint_committee_id': self.env.ref('l10n_be_hr_payroll.l10n_be_joint_committee_200').id,
            'wage': 2000,
            'employee_type_id': self.env.ref('hr.contract_type_employee').id,
        })
        company_seniority = relativedelta(fields.Date.context_today(self), contract.employee_id._get_first_version_date()).years
        seniority = contract.l10n_be_scale_seniority + company_seniority
        hours_per_week = contract.resource_calendar_id.hours_per_week
        min_monthly_wage = contract._get_employee_min_wage(
            salary_scale=contract.l10n_be_salary_scale_id.code,
            company_seniority=company_seniority,
            seniority=seniority,
            wage_type='monthly',
            hours_per_week=hours_per_week,
        )
        min_hourly_wage = contract._get_employee_min_wage(
            salary_scale=contract.l10n_be_salary_scale_id.code,
            company_seniority=company_seniority,
            seniority=seniority,
            wage_type='hourly',
            hours_per_week=hours_per_week,
        )
        self.assertAlmostEqual(min_hourly_wage, (min_monthly_wage * 3) / 13 / hours_per_week, places=2)

        # Both wages below their respective minimums → warning expected
        contract.write({
            'wage_type': 'monthly',
            'wage': min_monthly_wage - 1,
        })
        warning_ids = self.env['hr.payroll.warning'].get_payroll_dashboard_data()['warning_ids']
        self.check_warnings(warning_ids, 'Employees Under Minimum Wage', contract.employee_id, True)

        contract.wage_type = 'hourly'
        contract.hourly_wage = min_hourly_wage - 1
        warning_ids = self.env['hr.payroll.warning'].get_payroll_dashboard_data()['warning_ids']
        self.check_warnings(warning_ids, 'Employees Under Minimum Wage', contract.employee_id, True)

        # Hourly wage above its minimum, but monthly wage still below → warning still expected
        contract.hourly_wage = min_hourly_wage + 1
        contract.wage_type = 'monthly'
        contract.wage = min_monthly_wage - 1
        warning_ids = self.env['hr.payroll.warning'].get_payroll_dashboard_data()['warning_ids']
        self.check_warnings(warning_ids, 'Employees Under Minimum Wage', contract.employee_id, True)

        # Monthly wage set above hourly min but below monthly min → still triggers warning
        # (each type must be compared against its own minimum, not the other type's)
        above_hourly_but_below_monthly = min_hourly_wage + 1
        self.assertLess(
            above_hourly_but_below_monthly,
            min_monthly_wage,
            "Precondition: the chosen wage must be below the monthly minimum to validate the comparison logic.",
        )
        contract.wage = above_hourly_but_below_monthly
        warning_ids = self.env['hr.payroll.warning'].get_payroll_dashboard_data()['warning_ids']
        self.check_warnings(
            warning_ids, 'Employees Under Minimum Wage', contract.employee_id, True,
        )

        # Both wages above their respective minimums → no warning
        contract.wage = min_monthly_wage + 1
        contract.wage_type = 'hourly'
        contract.hourly_wage = min_hourly_wage + 1
        warning_ids = self.env['hr.payroll.warning'].get_payroll_dashboard_data()['warning_ids']
        self.check_warnings(warning_ids, 'Employees Under Minimum Wage', contract.employee_id, False)

    def test_adjust_wages_keeps_new_version_in_active_contract(self):
        """ Test that adjusting wages must create a new version inside the active contract (not starting a new). """
        employee = self.employee_with_job
        original_version = self.contract_with_job

        # Set wage below CP200 minimum for triggering the warning's adjust action.
        original_version.wage = 1000
        original_start = original_version.contract_date_start
        original_end = original_version.contract_date_end

        employee.l10n_be_action_adjust_min_wages()

        # The new active version must inherit the active contract's boundaries.
        new_version = employee.version_id
        self.assertNotEqual(new_version, original_version, "A new version must be created by the adjust-wages action.")
        self.assertEqual(new_version.contract_date_start, original_start, "The new version must inherit the active contract's start date.")
        self.assertEqual(new_version.contract_date_end, original_end, "The new version must inherit the active contract's end date (no new contract).")
        self.assertEqual(original_version.contract_date_end, original_end, "The previous version's contract_date_end must remain unchanged (not terminated to yesterday).")

    def test_student_above_min_wage(self):
        """
        Test that a contract above minimum wage with a job title will not show the warning
        """

        contract = self.contract_student
        contract.wage = 4000
        warning_ids = self.env['hr.payroll.warning'].get_payroll_dashboard_data()['warning_ids']
        self.check_warnings(warning_ids, 'Employees Under Minimum Wage', contract.employee_id, False)

    def test_student_below_min_wage(self):
        """
        Test that a contract below minimum wage with a job title will show the warning
        """

        contract = self.contract_student
        contract.wage = 1000
        warning_ids = self.env['hr.payroll.warning'].get_payroll_dashboard_data()['warning_ids']
        self.check_warnings(warning_ids, 'Employees Under Minimum Wage', contract.employee_id, True)

    def test_student_without_salary_scale(self):
        """
        Test that a contract without a salary scale for a student will not show the warning, even if the wage is below the minimum for their age
        """

        self.student_emp.l10n_be_salary_scale_id = None
        contract = self.contract_student
        contract.wage = 1000
        warning_ids = self.env['hr.payroll.warning'].get_payroll_dashboard_data()['warning_ids']
        self.check_warnings(warning_ids, 'Employees Under Minimum Wage', contract.employee_id, False)

    def test_not_applicable_salary_scale(self):
        """
        Test that a contract with the "Not Applicable" salary scale has no minimum wage, hence no warning
        """
        self.employee_without_job.l10n_be_salary_scale_id = self.env.ref('l10n_be_hr_payroll.salary_scale_na')
        contract = self.contract_without_job
        contract.wage = 1000
        self.assertEqual(contract._get_l10n_be_min_wage(), (0, False, 0))
        warning_ids = self.env['hr.payroll.warning'].get_payroll_dashboard_data()['warning_ids']
        self.check_warnings(warning_ids, 'Employees Under Minimum Wage', contract.employee_id, False)

    def test_equal_min_wage_no_warning(self):
        """
        Test that a contract with wage exactly equal to the minimum wage does not show the warning
        """
        contract = self.contract_with_job
        min_wage, _, _ = contract._get_l10n_be_min_wage()
        contract.wage = min_wage

        warning_ids = self.env['hr.payroll.warning'].get_payroll_dashboard_data()['warning_ids']
        self.check_warnings(warning_ids, 'Employees Under Minimum Wage', contract.employee_id, False)

    def test_adjust_wage_removes_warning(self):
        """
        Test that clicking 'Adjust Wage' sets the wage to the minimum and removes the warning
        """
        contract = self.contract_with_job
        contract.wage = 1000

        warning_ids = self.env['hr.payroll.warning'].get_payroll_dashboard_data()['warning_ids']
        self.check_warnings(warning_ids, 'Employees Under Minimum Wage', contract.employee_id, True)

        contract.employee_id.l10n_be_action_adjust_min_wages()

        warning_ids = self.env['hr.payroll.warning'].get_payroll_dashboard_data()['warning_ids']
        self.check_warnings(warning_ids, 'Employees Under Minimum Wage', contract.employee_id, False)

    def test_min_wage_contract_template(self):
        """ A CP200 contract template (a version without employee) has the minimum of its scale without seniority. """
        template = self.env['hr.version'].create({
            'name': 'CP200 Template',
            'company_id': self.belgian_company.id,
            'structure_type_id': self.env.ref('hr.structure_type_employee_cp200').id,
            'l10n_be_joint_committee_id': self.env.ref('l10n_be_hr_payroll.l10n_be_joint_committee_200').id,
            'l10n_be_salary_scale_id': self.env.ref('l10n_be_hr_payroll.cp200_b').id,
            'contract_date_start': date(2026, 1, 1),
            'wage': 100,
        })
        self.assertFalse(template.employee_id)
        min_wage = template._get_l10n_be_min_wage()[0]
        self.assertTrue(min_wage)
        self.assertLess(template.wage, min_wage)

    @freeze_time('2026-03-15')
    def test_cp200_min_wage_part_time_not_rounded(self):
        """ Ensure that a 13h/40h minimum wage is prorated with 0.325, not the rounded work time rate 0.33. """
        calendar_13h = self.env['resource.calendar'].create({
            'name': '13h/40h',
            'company_id': self.belgian_company.id,
            'reference_calendar_id': self.resource_calendar_40.id,
            # Monday 8h and Tuesday 5h, so 13 hours per week
            'attendance_ids': [
                (0, 0, {'dayofweek': '0', 'hour_from': 8, 'hour_to': 12}),
                (0, 0, {'dayofweek': '0', 'hour_from': 13, 'hour_to': 17}),
                (0, 0, {'dayofweek': '1', 'hour_from': 8, 'hour_to': 12}),
                (0, 0, {'dayofweek': '1', 'hour_from': 13, 'hour_to': 14}),
            ],
        })
        self.assertEqual(calendar_13h.hours_per_week, 13)
        employee = self.create_employee({
            'name': 'Part-time 13h/40h',
            'date_version': date(2026, 1, 1),
            'contract_date_start': date(2026, 1, 1),
            'resource_calendar_id': calendar_13h.id,
            'l10n_be_salary_scale_id': self.env.ref('l10n_be_hr_payroll.cp200_a').id,
            'wage': 700,
        })
        version = employee.version_id
        self.assertEqual(version.work_time_rate, 0.33, "The displayed work time rate stays rounded")
        min_wage, wage_type, seniority = version._get_l10n_be_min_wage()
        # Scale I, class A, 0 year in 2026, so 2242.81 * 13 / 40 (not 2242.81 * 0.33 = 740.13)
        self.assertAlmostEqual(min_wage, 728.91, places=2, msg="The minimum wage should be prorated with 13/40")
        self.assertEqual((wage_type, seniority), ('monthly', 0), "The minimum wage should be monthly, at 0 year")

        employee.l10n_be_action_adjust_min_wages()
        self.assertAlmostEqual(employee.version_id.wage, 728.91, places=2, msg="The wage should be adjusted to 728.91")
        self.assertNotIn(employee, self.env['hr.employee']._get_l10n_be_min_wage_invalid_employees(),
            "Once adjusted, the wage shouldn't be under the minimum wage anymore")

    def _create_cp200_class_c_employee(self, birthday, contract_date_start, **vals):
        return self.create_employee({
            'name': 'CP200 Class C',
            'birthday': birthday,
            'date_version': contract_date_start,
            'contract_date_start': contract_date_start,
            'l10n_be_salary_scale_id': self.env.ref('l10n_be_hr_payroll.cp200_c').id,
            'wage': 3000,
            **vals,
        }).version_id

    @freeze_time('2026-03-15')
    def test_cp200_min_wage_in_service_before_october_2009(self):
        """ Ensure that an employee in service before 01/10/2009 gets an experience based on their age. """
        version = self._create_cp200_class_c_employee(date(1991, 10, 1), date(2009, 1, 1))
        self.assertEqual(version._l10n_be_get_cp200_seniority(date(2026, 3, 15)), (13, 5), "34 years old and 5 months")
        self.assertEqual(version.l10n_be_computed_seniority_years, 13, "The experience should be 13 years")
        min_wage, wage_type, seniority = version._get_l10n_be_min_wage()
        # Scale II (more than 1 year in the company), class C, 13 years (34 - 21), not 17 years since 2009 (3163.20)
        self.assertAlmostEqual(min_wage, 3010.43, places=2, msg="The minimum wage should be the one of 13 years")
        self.assertEqual((wage_type, seniority), ('monthly', 13), "The experience should be 13 years")
        self.assertEqual(version._get_seniority_change_date(), date(2025, 10, 1), "The experience should change on birthdays")

        # The experience changes on the birthday
        self.assertEqual(version._l10n_be_get_cp200_seniority(date(2026, 9, 30))[0], 13, "Still 34 years old")
        self.assertEqual(version._l10n_be_get_cp200_seniority(date(2026, 10, 1))[0], 14, "35 years old on 01/10/2026")
        with freeze_time('2026-10-01'):
            version.invalidate_recordset(['l10n_be_computed_seniority_years'])
            self.assertAlmostEqual(version._get_l10n_be_min_wage()[0], 3048.53, places=2, msg="Scale II, class C, 14 years")

        # The experience recognized at hiring doesn't count, the experience is only based on the age
        version.l10n_be_scale_seniority = 5
        self.assertEqual(version._l10n_be_get_cp200_seniority(date(2026, 3, 15)), (13, 5), "The experience is based on the age")

    @freeze_time('2026-03-15')
    def test_cp200_min_wage_in_service_before_october_2009_boundaries(self):
        """ Ensure that only the employees in service before 01/10/2009 get the experience based on their age. """
        birthday = date(1991, 10, 1)
        reference_date = date(2026, 3, 15)
        version_before = self._create_cp200_class_c_employee(birthday, date(2009, 9, 30))
        self.assertEqual(version_before._l10n_be_get_cp200_seniority(reference_date), (13, 5), "In service on 30/09/2009")
        version_on = self._create_cp200_class_c_employee(birthday, date(2009, 10, 1), l10n_be_scale_seniority=1)
        self.assertEqual(version_on._l10n_be_get_cp200_seniority(reference_date), (17, 5), "Hired on 01/10/2009: 16 years of seniority + 1")

        # The experience stops at 26 years, from 47 years old
        version_47 = self._create_cp200_class_c_employee(date(1979, 3, 15), date(2009, 1, 1))
        self.assertEqual(version_47._l10n_be_get_cp200_seniority(reference_date), (26, 0), "47 years old on 15/03/2026")
        version_46 = self._create_cp200_class_c_employee(date(1979, 3, 16), date(2009, 1, 1))
        self.assertEqual(version_46._l10n_be_get_cp200_seniority(reference_date), (25, 11), "Still 46 years old on 15/03/2026")
        version_60 = self._create_cp200_class_c_employee(date(1965, 6, 1), date(2009, 1, 1))
        self.assertEqual(version_60.l10n_be_computed_seniority_years, 26, "The experience stops at 26 years")
        self.assertAlmostEqual(version_60._get_l10n_be_min_wage()[0], 3262.72, places=2, msg="Scale II, class C, 26 years")

        # Without birthday, the seniority in the company is used
        version_no_birthday = self._create_cp200_class_c_employee(False, date(2009, 1, 1))
        self.assertEqual(version_no_birthday._l10n_be_get_cp200_seniority(reference_date), (17, 2), "No birthday, 17 years of seniority")

        # The employees who left and came back after 01/10/2009 lose the experience based on their age
        version_rehired = self._create_cp200_class_c_employee(birthday, date(2005, 1, 1), contract_date_end=date(2008, 12, 31))
        version_rehired = version_rehired.employee_id.create_version({
            'date_version': date(2015, 1, 1),
            'contract_date_start': date(2015, 1, 1),
            'contract_date_end': False,
        })
        self.assertEqual(version_rehired._l10n_be_get_cp200_seniority(reference_date), (11, 2), "Hired again on 01/01/2015")

        # Transferred with their seniority from before 01/10/2009 (fictive hire date): experience based on the age
        version_transferred = self._create_cp200_class_c_employee(birthday, date(2015, 1, 1))
        version_transferred.employee_id.l10n_be_fictive_hire_date = date(2008, 6, 1)
        self.assertEqual(version_transferred._l10n_be_get_cp200_seniority(reference_date), (13, 5), "Fictive hire date on 01/06/2008")
        version_transferred.employee_id.l10n_be_fictive_hire_date = date(2009, 10, 1)
        self.assertEqual(version_transferred._l10n_be_get_cp200_seniority(reference_date), (16, 5), "Fictive hire date on 01/10/2009")

    def test_cp200_min_wage_scale_ii_month_after_one_year(self):
        """ The CP200 salary scale II applies from the first day of the month following the month in which the
        employee has been active for 1 year in the company, not on the anniversary. """
        def check(version, check_date, expected_min_wage, expected_change_date, msg):
            version.invalidate_recordset()
            with freeze_time(check_date):
                self.assertEqual(version._get_l10n_be_min_wage()[0], expected_min_wage, msg)
                self.assertEqual(version._get_seniority_change_date(), expected_change_date, msg)
                invalid_employees = self.env['hr.employee']._get_l10n_be_min_wage_invalid_employees()
                self.assertEqual(version.employee_id in invalid_employees, version.wage < expected_min_wage, msg)

        with freeze_time('2025-02-15'):
            version_1st = self.create_employee({
                'name': 'Hired on 01/02/2025',
                'date_version': date(2025, 2, 1),
                'contract_date_start': date(2025, 2, 1),
                'l10n_be_salary_scale_id': self.env.ref('l10n_be_hr_payroll.cp200_a').id,
                'wage': 2249.57,
            }).version_id
            version_mid_month = self.create_employee({
                'name': 'Hired on 15/02/2025',
                'date_version': date(2025, 2, 15),
                'contract_date_start': date(2025, 2, 15),
                'l10n_be_salary_scale_id': self.env.ref('l10n_be_hr_payroll.cp200_a').id,
                'wage': 2249.57,
            }).version_id
        self.assertEqual(self.env['hr.version']._l10n_be_get_cp200_scale_ii_date(date(2025, 2, 1)), date(2026, 2, 1))
        self.assertEqual(self.env['hr.version']._l10n_be_get_cp200_scale_ii_date(date(2025, 2, 15)), date(2026, 3, 1))
        self.assertEqual(self.env['hr.version']._l10n_be_get_cp200_scale_ii_date(date(2025, 1, 31)), date(2026, 2, 1))

        # 2026 salary scales, class A: scale I 0 year 2242.81, 1 year 2249.57, scale II 1 year 2310.30
        check(version_1st, '2026-01-31', 2242.81, False, "Scale I, 0 year on 31/01/2026")
        check(version_1st, '2026-02-01', 2310.30, date(2026, 2, 1), "Scale II, 1 year on 01/02/2026")
        check(version_mid_month, '2026-02-14', 2242.81, False, "Scale I, 0 year on 14/02/2026")
        check(version_mid_month, '2026-02-15', 2249.57, date(2026, 2, 15), "Scale I, 1 year on 15/02/2026")
        check(version_mid_month, '2026-02-28', 2249.57, date(2026, 2, 15), "Still scale I on 28/02/2026")
        check(version_mid_month, '2026-03-01', 2310.30, date(2026, 3, 1), "Scale II, 1 year on 01/03/2026")

    def test_flexi_min_wage_from_parameter(self):
        """ The flexi minimum hourly wage is the dated rule parameter min_hourly_wage_flexi, at the
        current date or at the start of a version starting later """
        def flexi_version(date_from, date_to):
            return self.create_employee({
                'name': f'Flexi {date_from}',
                'date_version': date_from,
                'contract_date_start': date_from,
                'contract_date_end': date_to,
                'l10n_be_dimona_category': 'flx',
                'wage_type': 'hourly',
            }).version_id

        version = flexi_version(date(2025, 6, 1), date(2025, 6, 30))
        with freeze_time('2025-06-15'):
            self.assertEqual(version._get_l10n_be_min_wage(), (11.64, 'hourly', 0))
        with freeze_time('2026-04-15'):
            self.assertEqual(version._get_l10n_be_min_wage(), (11.87, 'hourly', 0))
        future_version = flexi_version(date(2027, 2, 1), date(2027, 3, 31))
        with freeze_time('2026-09-15'):
            self.assertEqual(version._get_l10n_be_min_wage(), (12.11, 'hourly', 0))
            self.assertEqual(future_version._get_l10n_be_min_wage(), (12.11, 'hourly', 0))
            self.env['hr.rule.parameter.value'].create({
                'rule_parameter_id': self.env.ref('l10n_be_hr_payroll.rule_parameter_min_hourly_wage_flexi').id,
                'date_from': date(2027, 1, 1),
                'parameter_value': '12.5',
            })
            self.assertEqual(version._get_l10n_be_min_wage(), (12.11, 'hourly', 0))
            self.assertEqual(future_version._get_l10n_be_min_wage(), (12.5, 'hourly', 0))
