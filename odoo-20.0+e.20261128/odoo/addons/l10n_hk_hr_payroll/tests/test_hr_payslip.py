from datetime import date

from odoo.tests import Form, TransactionCase, tagged


@tagged('post_install_l10n', 'post_install', '-at_install')
class TestHrPayslip(TransactionCase):

    def setUp(self):
        super().setUp()

        self.company_hk = self.env['res.company'].create({
            'name': 'HK Co',
            'country_id': self.env.ref('base.hk').id,
        })

        self.employee_hk = self.env['hr.employee'].create({
            'name': 'HK Employee',
            'company_id': self.company_hk.id,
        })

    def test_remove_payslip_period(self):
        """Test payroll computations when the payslip period is removed."""
        slip_form = Form(self.env['hr.payslip'].with_company(self.company_hk))
        slip_form.date_from = False

        self.assertEqual(slip_form.l10n_hk_average_daily_wage, 0.0)

    def test_payslip_without_version_contract_date_start(self):
        """
        Test creating a payslip for an employee whose version
        has no contract start date.
        """
        self.env = self.env(context=dict(self.env.context, hr_payroll_force_compute_issue=True))
        self.assertFalse(self.employee_hk.version_id.contract_date_start)

        payslip = self.env['hr.payslip'].create({
            'employee_id': self.employee_hk.id,
        })

        self.assertIn('No running contract', [issue['message'] for issue in payslip.issues.values()])

    def test_cross_month_leave_with_contract_version_change(self):
        """
        Verify that a leave spanning across the previous and current month
        is not counted twice when a contract version update occurs during
        the current payslip month.
        """
        employee = self.employee_hk

        employee.create_version({
            'date_version': date(2026, 1, 1),
            'contract_date_start': date(2026, 1, 1),
        })
        employee.create_version({
            'date_version': date(2026, 9, 16),
            'contract_date_start': date(2026, 1, 1),
        })

        # Leave spanning from previous month into current month (Aug 27 to Sep 4)
        work_entry_type = self.env['hr.work.entry.type'].create({
            'name': 'Legal Leaves',
            'code': 'Legal Leaves',
            'count_as': 'absence',
            'requires_allocation': False,
            'unit_of_measure': 'day',
        })
        leave = self.env['hr.leave'].create({
            'name': 'Cross-month Leave',
            'employee_id': employee.id,
            'work_entry_type_id': work_entry_type.id,
            'request_date_from': date(2026, 8, 27),
            'request_date_to': date(2026, 9, 4),
        })
        leave.action_approve()

        # Generate and compute September payslip
        payslip = self.env['hr.payslip'].create({
            'name': 'September 2026 Payslip',
            'employee_id': employee.id,
            'date_from': date(2026, 9, 1),
            'date_to': date(2026, 9, 30),
        })
        payslip.compute_sheet()

        # Leave days in September: Sep 1 to Sep 4 = 4 leave days
        leave_worked_days = payslip.worked_days_line_ids.filtered(
            lambda line: line.code == work_entry_type.code
        )
        total_leave_days = sum(leave_worked_days.mapped('number_of_days'))

        # Worked days in September: Sep 1 to Sep 30 excluding weekends including leaves = 22 work days
        weekend_type = self.env['hr.work.entry.type'].search([
            ('name', '=', 'Weekend'),
            ('country_id', '=', self.env.ref('base.hk').id),
        ])
        work_days_excluding_weekends = payslip.worked_days_line_ids.filtered(
            lambda line: line.code != weekend_type.code
        )
        total_worked_days = sum(work_days_excluding_weekends.mapped('number_of_days'))

        self.assertEqual(
            total_leave_days, 4.0,
            "Expect 4 days of leave in September"
        )
        self.assertEqual(
            total_worked_days, 22.0,
            "Expect 22 of total work days in September"
        )
