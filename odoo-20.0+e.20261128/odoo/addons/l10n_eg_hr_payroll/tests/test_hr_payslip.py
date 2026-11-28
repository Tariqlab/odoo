# Part of Odoo. See LICENSE file for full copyright and licensing details.

from datetime import date

from odoo.fields import Command
from odoo.tests import tagged

from .common import TestPayrollCommon


@tagged('post_install_l10n', 'post_install', '-at_install')
class TestEgyptianHrPayslip(TestPayrollCommon):

    def test_errors_on_slip_required_field_not_found_eta_form2(self):
        self.env = self.env(context=dict(self.env.context, hr_payroll_force_compute_issue=True))
        self.employee_payslip = self.env['hr.payslip'].create({
            'employee_id': self.employee.id,
            'struct_id': self.employee.structure_id.id,
            'date_from': date(2025, 5, 1),
            'date_to': date(2025, 5, 31),
        })
        self.employee.write({
            'passport_id': 'passport',
            'l10n_eg_ssn': '3213131',
            'job_id': self.env['hr.job'].create({
                'name': 'Developer',
            }),
        })
        self.employee_payslip._compute_issues()
        self.assertIn(self.employee._fields['identification_id'].string, self.employee_payslip.issues['0']['message'])
        self.assertIn('danger', self.employee_payslip.issues['0']['level'])
        self.employee.identification_id = 'id1221212no'
        self.employee_payslip._compute_issues()
        self.assertFalse(self.employee_payslip.issues)

    def test_warnings_on_slip_required_field_not_found_eta_form2(self):
        self.env = self.env(context=dict(self.env.context, hr_payroll_force_compute_issue=True))
        self.employee_payslip = self.env['hr.payslip'].create({
            'employee_id': self.employee.id,
            'struct_id': self.employee.structure_id.id,
            'date_from': date(2025, 6, 1),
            'date_to': date(2025, 6, 30),
        })
        self.employee.identification_id = 'id1221212no'
        self.employee_payslip._compute_issues()
        for field in ['passport_id', 'l10n_eg_ssn', 'job_title']:
            self.assertIn(self.employee._fields[field].string, str(self.employee_payslip.issues))
        self.employee.write({
            'identification_id': 'eg112121',
            'passport_id': 'Passport',
            'l10n_eg_ssn': '3213131',
            'job_id': self.env['hr.job'].create({
                'name': 'Developer',
            }),
        })
        self.employee_payslip._compute_issues()
        self.assertFalse(self.employee_payslip.issues)

    def test_unpaid_leave_takes_over_weekend(self):
        """ With a calendar days schedule, the weekend is paid: a time off covering it takes it over. """
        weekend_type = self.env.ref('hr_work_entry.l10n_eg_work_entry_type_weekend')
        calendar = self.env['resource.calendar'].create({
            'name': 'Calendar Days 40h/week',
            'company_id': self.env.company.id,
            'attendance_ids': [
                Command.create({'dayofweek': day, 'duration_hours': 8, 'hour_from': 0, 'hour_to': 0})
                for day in '60123'
            ] + [
                Command.create({'dayofweek': day, 'duration_hours': 8, 'hour_from': 0, 'hour_to': 0, 'work_entry_type_id': weekend_type.id})
                for day in '45'
            ],
        })
        self.employee.version_id.resource_calendar_id = calendar
        self.env['hr.leave'].create({
            'employee_id': self.employee.id,
            'work_entry_type_id': self.env.ref('hr_work_entry.eg_work_entry_type_unpaid_leave').id,
            'request_date_from': date(2025, 6, 1),
            'request_date_to': date(2025, 6, 30),
        }).action_approve()

        payslip = self._generate_payslip(date(2025, 6, 1), date(2025, 6, 30))
        self.assertEqual(payslip.worked_days_line_ids.work_entry_type_id.mapped('code'), ['158.00'])
