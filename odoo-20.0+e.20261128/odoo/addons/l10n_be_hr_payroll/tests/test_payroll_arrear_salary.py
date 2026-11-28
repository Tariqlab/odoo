# Part of Odoo. See LICENSE file for full copyright and licensing details.

from datetime import date
from dateutil.relativedelta import relativedelta
from freezegun import freeze_time

from odoo.exceptions import ValidationError
from odoo import Command
from odoo.tests import tagged

from .common import TestPayrollCommon


@tagged('post_install_l10n', 'post_install', '-at_install', 'payroll_arrear_salary')
class TestPayrollArrearSalary(TestPayrollCommon):

    _minimal_payroll_setup = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        with freeze_time('2025-01-01'):
            cls.arrear_employee = cls.create_employee({
                'name': 'Arrear Declaration Employee',
                'date_version': date(2024, 1, 1),
                'contract_date_start': date(2024, 1, 1),
                'contract_date_end': False,
                'wage': 2500.0,
                'niss': '/',
                'private_street': 'Rue du Test 1',
                'private_zip': '1000',
                'private_city': 'Brussels',
            })
            version = cls.arrear_employee.version_id
            structure = cls.env.ref(
                'l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_salary'
            )

            cls.arrear_regular_slips = cls.env['hr.payslip']
            for month in range(1, 4):
                date_from = date(2025, month, 1)
                date_to = date_from + relativedelta(months=1, day=1, days=-1)
                slip = cls.env['hr.payslip'].create({
                    'name': f'Payslip {month:02d}/2025 - Arrear Declaration',
                    'employee_id': cls.arrear_employee.id,
                    'struct_id': structure.id,
                    'version_id': version.id,
                    'date_from': date_from,
                    'date_to': date_to,
                })
                slip.compute_sheet()
                slip.action_payslip_done()
                cls.arrear_regular_slips |= slip

        with freeze_time('2026-04-15'):
            cls.arrear_slip = cls.env['hr.payslip'].create({
                'name': 'Arrear Salary Jul 2025 (paid Apr 2026)',
                'employee_id': cls.arrear_employee.id,
                'company_id': cls.arrear_employee.company_id.id,
                'version_id': cls.arrear_employee.version_id.id,
                'date_from': date(2025, 7, 1),
                'date_to': date(2025, 7, 31),
                'l10n_be_arrear_salary': True,
            })
            cls.arrear_slip.compute_sheet()
            cls.arrear_slip.action_payslip_done()

    def test_arrear_salary_validation_error_same_year(self):
        """
        Validation error is raised when l10n_be_arrear_salary is set to True on a
        payslip whose period is in the same calendar year as its creation date.
        """
        current_year = date.today().year
        employee = self.create_employee({
            'name': 'Arrear Validation Test Employee',
            'date_version': date(current_year - 1, 1, 1),
            'contract_date_start': date(current_year - 1, 1, 1),
            'contract_date_end': False,
        })
        payslip = self.env['hr.payslip'].create({
            'employee_id': employee.id,
            'company_id': employee.company_id.id,
            'version_id': employee.version_id.id,
            'date_from': date(current_year, 1, 1),
            'date_to': date(current_year, 1, 31),
        })
        with self.assertRaises(ValidationError):
            payslip.write({'l10n_be_arrear_salary': True})

    def test_arrear_salary_withholding_tax(self):
        """
        Arrear salary payslips must apply the dedicated P.P.ARREAR withholding-tax
        rule instead of the standard P.P rule.

        The tax amount is a flat rate of the termination fees scale in force at payment (2026),
        found from the reference salary. No payslip exists in 2024, the year preceding the
        arrears, so the reference salary is 0 and nothing is withheld.
        """

        with freeze_time('2026-04-15'):

            line_values = self.arrear_slip._get_line_values(['P.P', 'P.P.ARREAR'])
            pp_value = line_values['P.P'][self.arrear_slip.id]['total']
            pp_arrear_value = line_values['P.P.ARREAR'][self.arrear_slip.id]['total']

            self.assertEqual(
                pp_value, 0.0,
                msg="P.P (regular withholding tax) must be 0 for an arrear salary payslip",
            )

            self.assertEqual(
                self.arrear_slip._get_l10n_be_arrear_reference_salary(), 0.0,
                msg="Without pay in 2024, the reference salary is 0",
            )
            self.assertEqual(
                pp_arrear_value, 0.0,
                msg="P.P.ARREAR must be 0 without a reference salary",
            )

    def test_arrear_salary_reference_salary_previous_year(self):
        """
        The reference salary is the taxable pay of the year preceding the one the arrears
        relate to: arrears for July 2025 take the GROSS of the 2024 payslips.
        """
        structure = self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_salary')
        reference_slips = self.env['hr.payslip']
        with freeze_time('2025-01-01'):
            for month in range(1, 4):
                date_from = date(2024, month, 1)
                slip = self.env['hr.payslip'].create({
                    'name': f'Payslip {month:02d}/2024 - Arrear Declaration',
                    'employee_id': self.arrear_employee.id,
                    'struct_id': structure.id,
                    'version_id': self.arrear_employee.version_id.id,
                    'date_from': date_from,
                    'date_to': date_from + relativedelta(months=1, day=1, days=-1),
                })
                slip.compute_sheet()
                slip.action_payslip_done()
                reference_slips |= slip
        gross_2024 = reference_slips._get_line_values(['GROSS'], compute_sum=True)['GROSS']['sum']['total']
        self.assertAlmostEqual(self.arrear_slip._get_l10n_be_arrear_reference_salary(), gross_2024, 2)

    def test_arrear_salary_withholding_tax_amount(self):
        """
        With a reference salary, the arrears are taxed at the flat rate of the scale in force
        when they are paid (Annex III n° 58). A wage of 3500 in 2024 gives a reference salary
        between 34790.01 and 42695 in the 2026 scale, taxed at 29.93%.
        """
        with freeze_time('2025-01-01'):
            employee = self.create_employee({
                'name': 'Arrear Withholding Tax Employee',
                'date_version': date(2024, 1, 1),
                'contract_date_start': date(2024, 1, 1),
                'contract_date_end': False,
                'wage': 3500.0,
            })
            structure = self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_salary')
            reference_slips = self.env['hr.payslip']
            for month in range(1, 13):
                date_from = date(2024, month, 1)
                slip = self.env['hr.payslip'].create({
                    'name': f'Payslip {month:02d}/2024 - Arrear Withholding Tax',
                    'employee_id': employee.id,
                    'struct_id': structure.id,
                    'version_id': employee.version_id.id,
                    'date_from': date_from,
                    'date_to': date_from + relativedelta(months=1, day=1, days=-1),
                })
                slip.compute_sheet()
                slip.action_payslip_done()
                reference_slips |= slip

        with freeze_time('2026-04-15'):
            arrear_slip = self.env['hr.payslip'].create({
                'name': 'Arrear Salary Jul 2025 (paid Apr 2026)',
                'employee_id': employee.id,
                'company_id': employee.company_id.id,
                'version_id': employee.version_id.id,
                'date_from': date(2025, 7, 1),
                'date_to': date(2025, 7, 31),
                'l10n_be_arrear_salary': True,
            })
            arrear_slip.compute_sheet()

            reference_salary = reference_slips._get_line_values(['GROSS'], compute_sum=True)['GROSS']['sum']['total']
            self.assertAlmostEqual(arrear_slip._get_l10n_be_arrear_reference_salary(), reference_salary, 2)
            self.assertTrue(34790.01 <= reference_salary <= 42695, "The reference salary must fall in the 29.93% bracket")

            pp_arrear_line = arrear_slip.line_ids.filtered(lambda line: line.code == 'P.P.ARREAR')
            arrear_gross = arrear_slip._get_line_values(['GROSS'])['GROSS'][arrear_slip.id]['total']
            self.assertAlmostEqual(pp_arrear_line.rate, -29.93, 2)
            self.assertAlmostEqual(pp_arrear_line.total, -arrear_gross * 0.2993, 2)

    def test_arrear_salary_given_reference_salary(self):
        """
        Annex III n° 59: without normal activity the year preceding the arrears, the reference salary is the one of
        the last year of normal activity, given as the ARREAR.REF input: it sets the rate, the warning is gone.
        """
        with freeze_time('2026-04-15'):
            arrear_slip = self.env['hr.payslip'].create({
                'name': 'Arrear Salary Aug 2025 (paid Apr 2026)',
                'employee_id': self.arrear_employee.id,
                'company_id': self.arrear_employee.company_id.id,
                'version_id': self.arrear_employee.version_id.id,
                'date_from': date(2025, 8, 1),
                'date_to': date(2025, 8, 31),
                'l10n_be_arrear_salary': True,
                'input_line_ids': [Command.create({
                    'salary_rule_id': self.env.ref('l10n_be_hr_payroll.cp200_employees_arrear_reference_salary').id,
                    'amount': 40000.0,
                })],
            })
            arrear_slip.compute_sheet()
            self.assertEqual(arrear_slip._get_l10n_be_arrear_reference_salary(), 40000.0)
            pp_arrear_line = arrear_slip.line_ids.filtered(lambda line: line.code == 'P.P.ARREAR')
            self.assertAlmostEqual(pp_arrear_line.rate, -29.93, 2)

    def test_arrear_salary_no_withholding_on_reference_payslips(self):
        """
        Annex III n° 61: nothing is withheld on the arrears when the payslips of the reference year withheld no tax
        (full monthly computation, reductions and fiscal work bonus included).
        """
        structure = self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_salary')
        with freeze_time('2025-01-01'):
            employee = self.create_employee({
                'name': 'Arrear Low Wage Employee',
                'date_version': date(2024, 1, 1),
                'contract_date_start': date(2024, 1, 1),
                'contract_date_end': False,
                'wage': 1500.0,
            })
            reference_slips = self.env['hr.payslip'].create([{
                'name': f'Payslip {month:02d}/2024 - Arrear Low Wage',
                'employee_id': employee.id,
                'struct_id': structure.id,
                'version_id': employee.version_id.id,
                'date_from': date(2024, month, 1),
                'date_to': date(2024, month, 1) + relativedelta(months=1, days=-1),
            } for month in range(1, 13)])
            reference_slips.compute_sheet()
            reference_slips.action_payslip_done()
        withheld = reference_slips._get_line_values(['P.P', 'P.P.DED'], compute_sum=True)
        self.assertFalse(withheld['P.P']['sum']['total'] + withheld['P.P.DED']['sum']['total'])

        with freeze_time('2026-04-15'):
            arrear_slip = self.env['hr.payslip'].create({
                'name': 'Arrear Salary Jul 2025 (paid Apr 2026)',
                'employee_id': employee.id,
                'company_id': employee.company_id.id,
                'version_id': employee.version_id.id,
                'date_from': date(2025, 7, 1),
                'date_to': date(2025, 7, 31),
                'l10n_be_arrear_salary': True,
            })
            arrear_slip.compute_sheet()
            self.assertTrue(arrear_slip._get_l10n_be_arrear_reference_salary())
            pp_arrear_line = arrear_slip.line_ids.filtered(lambda line: line.code == 'P.P.ARREAR')
            self.assertFalse(pp_arrear_line.total)

    def test_arrear_salary_included_in_274_declaration(self):
        """
        An arrear payslip must be counted on the 274.XX sheet of the month in
        which it is paid (its done_date), regardless of its salary period.
        """
        with freeze_time('2026-04-20'):
            sheet = self.env['l10n_be.274_xx'].create({
                'year': 2026,
                'month': '4',
                'company_id': self.arrear_employee.company_id.id,
            })

            valid_payslips = sheet.with_context(
                wizard_274xx_force_employee_ids=self.arrear_employee.ids,
            )._get_valid_payslips()

            self.assertIn(
                self.arrear_slip, valid_payslips,
                "The arrear payslip paid in April 2026 must appear on the 274.XX sheet of April 2026",
            )

            arrear_values = self.arrear_slip._get_line_values(['GROSS', 'PPTOTAL'])
            arrear_gross = arrear_values['GROSS'][self.arrear_slip.id]['total']
            arrear_pp = arrear_values['PPTOTAL'][self.arrear_slip.id]['total']

            self.assertAlmostEqual(
                sheet.taxable_amount_10, arrear_gross, 2,
                msg="274.XX taxable amount must include the arrear GROSS paid this month",
            )
            self.assertAlmostEqual(
                sheet.pp_amount_10, arrear_pp, 2,
                msg="274.XX withholding tax amount must include the arrear PPTOTAL paid this month",
            )

    def test_arrear_salary_included_in_281_10_declaration(self):
        """
        On the 281.10 of the year in which the arrear payslip is paid, its
        GROSS must be reported under box 2064 (Arrears - f10_2064_afzbelachterstall)
        and must NOT be added to box 2060 (Ordinary remuneration -
        f10_2060_gewonebezoldiginge).

        Setup
        -----
        - 3 regular payslips validated in Jan-Mar 2025.
        - 1 arrear payslip (period Jul 2025) validated on 2026-04-15.
        - 281.10 generated for year 2026.

        Assertions
        ----------
        1. f10_2064_afzbelachterstall == arrear GROSS (in euro-cents).
        2. f10_2060_gewonebezoldiginge == 0 (no regular 2026 payslip exists).       """
        with freeze_time('2026-04-20'):
            declaration = self.env['l10n_be.281_xx'].create({
                'year': '2026',
                'company_id': self.arrear_employee.company_id.id,
            })
            report_281_10 = declaration.l10n_be_281_10_ids[:1]
            report_281_10.action_generate_declarations()
            self.assertIn(
                self.arrear_employee, report_281_10.line_ids.employee_id,
                "The employee with an arrear paid in 2026 must have a 281.10 line in 2026",
            )

            rendering_data = report_281_10.with_context(
                round_281=True,
            )._get_rendering_data(self.arrear_employee)
            employees_data = rendering_data['employees_data']
            self.assertEqual(len(employees_data), 1, "Exactly one employee sheet expected")
            sheet_values = employees_data[0]

            arrear_gross = self.arrear_slip._get_line_values(['GROSS'])['GROSS'][self.arrear_slip.id]['total']
            expected_arrear_eurocent = int(round(arrear_gross, 2) * 100)

            self.assertEqual(
                sheet_values['f10_2064_afzbelachterstall'], expected_arrear_eurocent,
                "Box 2064 must equal the arrear GROSS (in euro-cents)",
            )
            self.assertEqual(
                sheet_values['f10_2060_gewonebezoldiginge'], 0,
                "Box 2060 must NOT include the arrear GROSS (no regular 2026 payslip exists)",
            )

    def test_arrear_salary_without_reference_salary_warning(self):
        """ Without payslip in the year preceding the arrears, a warning tells no withholding tax is applied. """
        self.env = self.env(context=dict(self.env.context, hr_payroll_force_compute_issue=True))
        arrear_slip = self.arrear_slip.with_env(self.env)
        arrear_slip._compute_issues()
        self.assertTrue(any(
            'to define the arrears reference salary' in issue['message']
            for issue in (arrear_slip.issues or {}).values()
        ))
