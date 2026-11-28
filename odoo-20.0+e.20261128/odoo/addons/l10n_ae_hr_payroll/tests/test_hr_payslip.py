# Part of Odoo. See LICENSE file for full copyright and licensing details.

from datetime import date

from odoo.fields import Command
from odoo.tests import tagged

from odoo.addons.hr_payroll.tests.common import TestPayrollBase


@tagged('post_install_l10n', 'post_install', '-at_install')
class TestUaeHrPayslip(TestPayrollBase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.write({
            'country_id': cls.env.ref('base.ae').id,
            'currency_id': cls.env.ref('base.AED').id,
        })
        cls._setup_common(
            country=cls.env.ref('base.ae'),
            structure=cls.env.ref('l10n_ae_hr_payroll.uae_employee_payroll_structure'),
            structure_type=cls.env.ref('l10n_ae_hr_payroll.uae_employee_payroll_structure_type'),
        )

    def test_unpaid_leave_takes_over_weekend(self):
        """ With a calendar days schedule, the weekend is paid: a time off covering it takes it over. """
        weekend_type = self.env.ref('hr_work_entry.l10n_ae_work_entry_type_weekend')
        calendar = self.env['resource.calendar'].create({
            'name': 'Calendar Days 40h/week',
            'company_id': self.env.company.id,
            'attendance_ids': [
                Command.create({'dayofweek': day, 'duration_hours': 8, 'hour_from': 0, 'hour_to': 0})
                for day in '01234'
            ] + [
                Command.create({'dayofweek': day, 'duration_hours': 8, 'hour_from': 0, 'hour_to': 0, 'work_entry_type_id': weekend_type.id})
                for day in '56'
            ],
        })
        self.employee.version_id.resource_calendar_id = calendar
        self.env['hr.leave'].create({
            'employee_id': self.employee.id,
            'work_entry_type_id': self.env.ref('hr_work_entry.uae_work_entry_type_unpaid_leave').id,
            'request_date_from': date(2025, 6, 1),
            'request_date_to': date(2025, 6, 30),
        }).action_approve()

        payslip = self._generate_payslip(date(2025, 6, 1), date(2025, 6, 30))
        self.assertEqual(payslip.worked_days_line_ids.work_entry_type_id.mapped('code'), ['158.00'])
