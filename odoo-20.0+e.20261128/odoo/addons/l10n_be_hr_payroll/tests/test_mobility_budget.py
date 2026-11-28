# Part of Odoo. See LICENSE file for full copyright and licensing details.

from freezegun import freeze_time
from datetime import date
from dateutil.relativedelta import relativedelta
from odoo.tests import tagged
from odoo.addons.l10n_be_hr_payroll.tests.common import TestPayrollCommon


@tagged('post_install', '-at_install', 'post_install_l10n')
class TestMobilityBudget(TestPayrollCommon):

    def _create_employee(self, contract_start, contract_end=False, with_mobility_budget=True):
        return self.env['hr.employee'].create({
            'name': 'Mobility Employee',
            'company_id': self.env.company.id,
            'date_version': contract_start,
            'contract_date_start': contract_start,
            'contract_date_end': contract_end,
            'wage': 3000.0,
            'l10n_be_mobility_budget': with_mobility_budget,
            'l10n_be_mobility_budget_amount': 6000.0 if with_mobility_budget else 0.0,
        })

    def _add_contract(self, employee, contract_start, contract_end=False, with_mobility_budget=True):
        return employee.create_version({
            'date_version': contract_start,
            'contract_date_start': contract_start,
            'contract_date_end': contract_end,
            'l10n_be_mobility_budget': with_mobility_budget,
            'l10n_be_mobility_budget_amount': 6000.0 if with_mobility_budget else 0.0,
        })

    def _create_payslip(self, employee, year, month):
        date_from = date(year, month, 1)
        date_to = date_from + relativedelta(months=1, days=-1)
        payslip = self.env['hr.payslip'].create({
            'name': f'Payslip {employee.name} {year} {month}',
            'employee_id': employee.id,
            'company_id': employee.company_id.id,
            'date_from': date_from,
            'date_to': date_to,
        })
        payslip.compute_sheet()
        return payslip

    @freeze_time('2026-08-31')
    def test_refund_payslip_with_mobility_budget(self):
        self.employee_a.version_id.write({
            'l10n_be_mobility_budget': True,
            'l10n_be_mobility_budget_amount': 6000,
        })
        payslip = self.create_and_validate_payslips(self.employee_a, 2026, 8)
        remaining_budget = payslip._get_line_values(['MOBILITY_REMAINING'])['MOBILITY_REMAINING'][payslip.id]['total']
        self.assertGreater(remaining_budget, 0)

        # Refunding reverses the balance and must not block validation.
        refund = payslip._action_refund_payslips()
        self.assertTrue(refund.is_refund_payslip)

    def test_next_contract_with_mobility_budget_back_to_back(self):
        """Contract ending on 30/09 followed by a contract with mobility budget from 01/10:
        no balance in September."""
        employee = self._create_employee(date(2026, 7, 1), date(2026, 9, 30))
        self._add_contract(employee, date(2026, 10, 1))
        payslip = self._create_payslip(employee, 2026, 9)

        self.assertFalse(payslip._is_last_monthly_payslip_for_mobility_budget())
        self.assertFalse(payslip.line_ids.filtered(lambda line: line.code == 'MOBILITY_PAYMENT'))

    def test_next_contract_after_weekend(self):
        """Contract ending on Friday, next one with mobility budget starting on Monday:
        only non-working days in between, not the last payslip."""
        employee = self._create_employee(date(2026, 7, 1), date(2026, 9, 25))
        self._add_contract(employee, date(2026, 9, 28))
        payslip = self._create_payslip(employee, 2026, 9)

        self.assertFalse(payslip._is_last_monthly_payslip_for_mobility_budget())
        self.assertFalse(payslip.line_ids.filtered(lambda line: line.code == 'MOBILITY_PAYMENT'))

    def test_next_contract_after_working_days_gap(self):
        """Contract ending on Friday, next one starting on Wednesday: Monday and Tuesday
        are working days out of contract, it is the last payslip."""
        employee = self._create_employee(date(2026, 7, 1), date(2026, 9, 25))
        self._add_contract(employee, date(2026, 10, 1))
        payslip = self._create_payslip(employee, 2026, 9)

        self.assertTrue(payslip._is_last_monthly_payslip_for_mobility_budget())
        self.assertTrue(payslip.line_ids.filtered(lambda line: line.code == 'MOBILITY_PAYMENT'))

    def test_next_contract_without_mobility_budget(self):
        """The next contract has no mobility budget, then a contract with one:
        the balance is paid at the end of the first contract."""
        employee = self._create_employee(date(2026, 1, 1), date(2026, 7, 31))
        self._add_contract(employee, date(2026, 8, 1), date(2026, 8, 31), with_mobility_budget=False)
        self._add_contract(employee, date(2026, 9, 1))
        payslip = self._create_payslip(employee, 2026, 7)

        self.assertTrue(payslip._is_last_monthly_payslip_for_mobility_budget())
        self.assertTrue(payslip.line_ids.filtered(lambda line: line.code == 'MOBILITY_PAYMENT'))

    def test_new_contract_with_mb_during_last_month(self):
        """New contract with mobility budget from the middle of the month: not the last payslip."""
        employee = self._create_employee(date(2026, 7, 1), date(2026, 9, 15))
        self._add_contract(employee, date(2026, 9, 16))
        payslip = self._create_payslip(employee, 2026, 9)

        self.assertFalse(payslip._is_last_monthly_payslip_for_mobility_budget())
        self.assertFalse(payslip.line_ids.filtered(lambda line: line.code == 'MOBILITY_PAYMENT'))

    def test_new_contract_without_mb_during_last_month(self):
        """New contract without mobility budget from the middle of the month: the last payslip."""
        employee = self._create_employee(date(2026, 7, 1), date(2026, 9, 15))
        self._add_contract(employee, date(2026, 9, 16), with_mobility_budget=False)
        payslip = self._create_payslip(employee, 2026, 9)

        self.assertTrue(payslip._is_last_monthly_payslip_for_mobility_budget())
        self.assertTrue(payslip.line_ids.filtered(lambda line: line.code == 'MOBILITY_PAYMENT'))

    def test_new_version_in_last_month_followed_by_contract(self):
        """New version on 15/09 in a contract ending on 30/09, next contract
        with mobility budget from 01/10: not the last payslip. The gap must be computed
        from the end of the contract, not from the end of the first version (14/09)."""
        employee = self._create_employee(date(2026, 7, 1), date(2026, 9, 30))
        employee.create_version({'date_version': date(2026, 9, 15), 'wage': 3200.0})
        self._add_contract(employee, date(2026, 10, 1))
        payslip = self._create_payslip(employee, 2026, 9)

        self.assertFalse(payslip._is_last_monthly_payslip_for_mobility_budget())
        self.assertFalse(payslip.line_ids.filtered(lambda line: line.code == 'MOBILITY_PAYMENT'))

    def test_new_version_in_last_month_without_next_contract(self):
        """New version on 15/09 in a contract ending on 30/09, no next contract:
        it is the last payslip."""
        employee = self._create_employee(date(2026, 7, 1), date(2026, 9, 30))
        employee.create_version({'date_version': date(2026, 9, 15), 'wage': 3200.0})
        payslip = self._create_payslip(employee, 2026, 9)

        self.assertTrue(payslip._is_last_monthly_payslip_for_mobility_budget())
        self.assertTrue(payslip.line_ids.filtered(lambda line: line.code == 'MOBILITY_PAYMENT'))

    def test_december_balance_changed_by_hand(self):
        """December balance changed by hand: the amount stays after recomputing the payslip,
        and the remaining balance is the part that is not paid."""
        employee = self._create_employee(date(2026, 1, 1))
        payslip = self._create_payslip(employee, 2026, 12)
        mobility_input = payslip.input_line_ids.filtered(lambda line: line.code == 'MOBILITY_PAYMENT')
        self.assertTrue(mobility_input)
        computed_amount = mobility_input.amount
        self.assertGreater(computed_amount, 200)

        mobility_input.amount = computed_amount - 200
        payslip.compute_sheet()
        self.assertEqual(
            payslip.input_line_ids.filtered(lambda line: line.code == 'MOBILITY_PAYMENT').amount, computed_amount - 200)
        self.assertAlmostEqual(payslip.line_ids.filtered(lambda line: line.code == 'MOBILITY_REMAINING').total, 200)

    def test_balance_added_by_hand(self):
        """A balance added by hand on a payslip without automatic balance stays after recomputing."""
        employee = self._create_employee(date(2026, 1, 1))
        payslip = self._create_payslip(employee, 2026, 9)
        self.assertFalse(payslip.input_line_ids.filtered(lambda line: line.code == 'MOBILITY_PAYMENT'))

        payslip.input_line_ids = [(0, 0, {
            'salary_rule_id': self.env.ref('l10n_be_hr_payroll.cp200_employees_salary_mobility_budget_payment').id,
            'amount': 300.0,
        })]
        payslip.compute_sheet()
        self.assertEqual(payslip.input_line_ids.filtered(lambda line: line.code == 'MOBILITY_PAYMENT').amount, 300.0)
        self.assertEqual(payslip.line_ids.filtered(lambda line: line.code == 'MOBILITY_PAYMENT').total, 300.0)

    @freeze_time('2026-05-31')
    def test_correction_payslip_report_mobility_budget(self):
        self.employee_a.version_id.write({
            'l10n_be_mobility_budget': True,
            'l10n_be_mobility_budget_amount': 6000,
        })
        for date_from, date_to, to_pay in (('2026-04-01', '2026-04-30', 50), ('2026-05-01', '2026-05-31', 30)):
            payslip = self.env['hr.payslip'].create({
                'employee_id': self.employee_a.id,
                'version_id': self.employee_a.version_id.id,
                'date_from': date_from,
                'date_to': date_to,
            })
            payslip._set_input_value('MOBILITY_TO_PAY', to_pay)
            payslip.compute_sheet()
            payslip.action_payslip_done()
        payslip._action_refund_payslips()
        correction = payslip._action_correct_payslips()
        correction._set_input_value('MOBILITY_TO_PAY', 100)
        correction.compute_sheet()

        # The balances print as computed, the amount paid on the payslip as a difference.
        totals = {row['line'].code: row['total'] for row in correction._get_report_line_rows()}
        self.assertEqual(totals['MOBILITY_PAID_YEAR'], 50)
        self.assertEqual(totals['MOBILITY_REMAINING'], 5850)
        self.assertEqual(totals['MOBILITY_TO_PAY'], 70)
        for report in ('l10n_be_hr_payroll.action_report_payslip_be', 'l10n_be_hr_payroll.action_report_light_payslip_be'):
            html = str(self.env['ir.actions.report']._render_qweb_html(report, correction.ids)[0])
            self.assertIn('5,850.00', html, report)
