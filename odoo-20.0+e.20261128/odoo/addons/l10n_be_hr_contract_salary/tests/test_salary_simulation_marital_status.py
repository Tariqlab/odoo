# Part of Odoo. See LICENSE file for full copyright and licensing details.

from datetime import date

from freezegun import freeze_time

from odoo.tests import tagged

from odoo.addons.hr_contract_salary.utils.hr_version import HR_VERSION_CTX_KEY
from odoo.addons.l10n_be_hr_payroll.tests.common import TestPayrollCommon


@tagged('post_install_l10n', '-at_install', 'post_install', 'salary')
class TestSalarySimulationMaritalStatus(TestPayrollCommon):

    _minimal_payroll_setup = True

    @freeze_time('2026-03-15')
    def test_salary_simulation_married_to_single(self):
        employee = self.create_employee({
            'name': 'Employee',
            'marital': 'married',
            'wage': 3500.0,
            'date_version': date(2025, 1, 1),
            'contract_date_start': date(2025, 1, 1),
        })
        # The salary configurator simulates the package on an archived version
        simulated_version = employee.version_id.with_context(**{
            HR_VERSION_CTX_KEY: True,
            'salary_simulation': True,
            'tracking_disable': True,
        }).copy({
            'active': False,
            'date_version': date(2026, 3, 1),
            'marital': 'single',
        })
        payslip = simulated_version._generate_salary_simulation_payslip()

        # The simulated version is part of the marital status history: being single applies
        # immediately, while the version of the employee is still married
        self.assertEqual(payslip.l10n_be_effective_marital, 'single')

    @freeze_time('2026-11-15')
    def test_salary_simulation_married_next_year(self):
        employee = self.create_employee({
            'name': 'Employee',
            'marital': 'single',
            'wage': 3500.0,
            'date_version': date(2025, 1, 1),
            'contract_date_start': date(2025, 1, 1),
        })
        # The offer starts on the 1st of January of the next year
        simulated_version = employee.version_id.with_context(**{
            HR_VERSION_CTX_KEY: True,
            'salary_simulation': True,
            'tracking_disable': True,
        }).copy({
            'active': False,
            'date_version': date(2027, 1, 1),
            'marital': 'married',
            'spouse_fiscal_status': 'without_income',
        })
        payslip = simulated_version._generate_salary_simulation_payslip()

        # The payslip simulates the first month of the offer, when being married already applies
        self.assertEqual(payslip.date_from, date(2027, 1, 1))
        self.assertEqual(payslip.l10n_be_effective_marital, 'married')
