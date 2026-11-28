# Part of Odoo. See LICENSE file for full copyright and licensing details.

from datetime import timedelta

from odoo import fields
from odoo.fields import Command
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestPayslipCorrectionWizard(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.employee = cls.env['hr.employee'].create({'name': 'Test Employee'})
        cls.struct_type = cls.env['hr.payroll.structure.type'].create({
            'name': 'Test Type',
            'country_id': cls.env.company.country_id.id,
        })
        cls.struct_a, cls.struct_b = cls.env['hr.payroll.structure'].create([
            {'name': 'Struct A', 'type_id': cls.struct_type.id},
            {'name': 'Struct B', 'type_id': cls.struct_type.id}
        ])
        base_slip_vals = {
            'employee_id': cls.employee.id,
            'state': 'paid',
            'done_date': fields.Datetime.now() - timedelta(days=5),
        }
        slips = cls.env['hr.payslip'].create([
            {**base_slip_vals, 'name': 'S1', 'struct_id': cls.struct_a.id, 'date_from': '2026-01-01', 'date_to': '2026-01-31'},
            {**base_slip_vals, 'name': 'S2', 'struct_id': cls.struct_a.id, 'date_from': '2026-02-01', 'date_to': '2026-02-28'},
            {**base_slip_vals, 'name': 'S3', 'struct_id': cls.struct_b.id, 'date_from': '2026-01-01', 'date_to': '2026-01-31'},
        ])
        cls.slip_1 = slips[0]
        cls.employee.version_id.last_modified_date = fields.Datetime.now()

    def test_action_revert_single(self):
        wizard = self.env['hr.payslip.correction.wizard'].create({
            'employee_ids': [Command.set([self.employee.id])],
            'payslip_ids': [Command.set([self.slip_1.id])],
            'correction_choice': 'single',
        })
        wizard.action_revert_payslips()
        runs = self.env['hr.payslip.run'].search([
            ('name', 'ilike', 'Revert%'),
            ('slip_ids.employee_id', '=', self.employee.id)
        ])
        self.assertEqual(len(runs), 1)

    def test_action_correct_multi(self):
        wizard = self.env['hr.payslip.correction.wizard'].create({
            'employee_ids': [Command.set([self.employee.id])],
            'payslip_ids': [Command.set([self.slip_1.id])],
            'correction_choice': 'multi',
        })
        self.assertEqual(len(wizard.allowed_payslip_ids), 3)
        wizard.action_correct_payslips()
        runs = self.env['hr.payslip.run'].search([
            ('name', 'ilike', 'Correction%'),
            ('slip_ids.employee_id', '=', self.employee.id)
        ])
        self.assertEqual(len(runs), 2)
        run_a = runs.filtered(lambda r: r.structure_id == self.struct_a)
        self.assertIn('01/26 -> 02/26', run_a.name)

    def test_action_correct_other_company(self):
        """ Corrections must stay in the payslip's company, not in the active one. """
        company_b = self.env['res.company'].create({
            'name': 'Company B',
            'country_id': self.env.company.country_id.id,
        })
        self.env.user.company_ids = [Command.link(company_b.id)]
        employee_b = self.env['hr.employee'].with_company(company_b).create({'name': 'Employee B'})
        slip_b = self.env['hr.payslip'].with_company(company_b).create({
            'name': 'B1',
            'employee_id': employee_b.id,
            'struct_id': self.struct_a.id,
            'date_from': '2026-01-01',
            'date_to': '2026-01-31',
            'state': 'paid',
            'done_date': fields.Datetime.now() - timedelta(days=5),
        })
        self.assertEqual(slip_b.company_id, company_b)

        # the active company is not the company of the payslip being corrected
        wizard = self.env['hr.payslip.correction.wizard'].with_context(
            allowed_company_ids=[self.env.company.id, company_b.id],
        ).create({
            'employee_ids': [Command.set([employee_b.id])],
            'payslip_ids': [Command.set([slip_b.id])],
            'correction_choice': 'single',
        })
        self.assertNotEqual(wizard.env.company, company_b)
        wizard.action_correct_payslips()

        new_slips = self.env['hr.payslip'].search([('origin_payslip_id', '=', slip_b.id)])
        self.assertEqual(len(new_slips), 2)
        self.assertEqual(new_slips.company_id, company_b)
        self.assertEqual(new_slips.payslip_run_id.company_id, company_b)

    def test_correction_deltas(self):
        """ The deltas of a correction payslip sum the worked days and the lines of the same type or code, and
        keep the ones existing only on the origin payslip """
        work_type, unpaid_type = self.env['hr.work.entry.type'].create([
            {'name': 'Delta Work', 'code': 'DELTAWORK'},
            {'name': 'Delta Unpaid', 'code': 'DELTAUNPAID'},
        ])
        category = self.env['hr.salary.rule.category'].create({'name': 'Delta', 'code': 'DELTA'})
        basic_rule, deduction_rule, bonus_rule = self.env['hr.salary.rule'].create([{
            'name': name,
            'code': code,
            'sequence': sequence,
            'struct_ids': [Command.set(self.struct_a.ids)],
            'category_ids': [Command.set(category.ids)],
        } for name, code, sequence in (('Basic', 'DBASIC', 1), ('Deduction', 'DDED', 2), ('Bonus', 'DBONUS', 3))])
        version = self.employee.version_id
        correction = self.env['hr.payslip'].create({
            'name': 'S1 correction',
            'employee_id': self.employee.id,
            'struct_id': self.struct_a.id,
            'date_from': '2026-01-01',
            'date_to': '2026-01-31',
            'origin_payslip_id': self.slip_1.id,
        })
        self.assertTrue(correction.is_correction_payslip)
        # compute the worked days from the (missing) work entries before adding the ones of the test
        self.env.flush_all()

        def worked_days(payslip, values):
            return [{
                'payslip_id': payslip.id, 'version_id': version.id, 'name': work_entry_type.name,
                'work_entry_type_id': work_entry_type.id, 'number_of_days': days, 'number_of_hours': days * 8,
                'amount': amount,
            } for work_entry_type, days, amount in values]

        def lines(payslip, values):
            return [{
                'slip_id': payslip.id, 'version_id': version.id, 'employee_id': self.employee.id, 'name': rule.name,
                'salary_rule_id': rule.id, 'amount': amount, 'quantity': quantity, 'rate': 100,
                'total': amount * quantity,
            } for rule, amount, quantity in values]

        # A version change in the middle of the month: one worked days line and one basic line per version
        self.env['hr.payslip.worked_days'].create(
            worked_days(self.slip_1, [(work_type, 10, 1500), (work_type, 10, 5000), (unpaid_type, 1, 0)])
            + worked_days(correction, [(work_type, 10, 1550), (work_type, 11, 5000)]))
        self.env['hr.payslip.line'].create(
            lines(self.slip_1, [
                (basic_rule, 1500, 1), (basic_rule, 5000, 1), (deduction_rule, -100, 1), (bonus_rule, 50, 2),
            ])
            + lines(correction, [(basic_rule, 1550, 1), (basic_rule, 5000, 1), (bonus_rule, 50, 3)]))

        worked_days_deltas = {
            delta['worked_days'].work_entry_type_id: (delta['days'], delta['hours'], delta['amount'])
            for delta in correction._get_report_worked_days_rows()
        }
        self.assertEqual(worked_days_deltas, {work_type: (1, 8, 50), unpaid_type: (-1, -8, 0)})

        line_deltas = {delta['line'].code: delta for delta in correction._get_report_line_rows()}
        self.assertEqual(line_deltas['DBASIC']['total'], 50, "Only the change of the first version")
        self.assertFalse(line_deltas['DBASIC']['single_change'])
        self.assertEqual(line_deltas['DDED']['total'], 100, "The line existing only on the origin is cancelled")
        self.assertEqual(line_deltas['DBONUS']['total'], 50)
        self.assertTrue(line_deltas['DBONUS']['single_change'])
        self.assertEqual(line_deltas['DBONUS']['quantity'], 1, "The quantity delta next to the unchanged amount")
        self.assertEqual(line_deltas['DBONUS']['amount'], 50)

        # Both payslip reports show the line existing only on the origin, the full one also its worked days
        report = self.env['ir.actions.report']
        html = str(report._render_qweb_html('hr_payroll.action_report_payslip', correction.ids)[0])
        self.assertIn('Delta Unpaid', html)
        self.assertIn('Deduction', html)
        html = str(report._render_qweb_html('hr_payroll.action_report_light_payslip', correction.ids)[0])
        self.assertIn('Deduction', html)
