# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import Command
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install_l10n', 'post_install', '-at_install')
class TestHrEmployee(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_ch = cls.env['res.company'].create({
            'name': 'Swiss Company',
            'country_id': cls.env.ref('base.ch').id,
            'currency_id': cls.env.ref('base.CHF').id,
        })
        cls.hr_manager = new_test_user(
            cls.env,
            login='swiss_hr_manager',
            groups='base.group_user,hr.group_hr_manager,base.group_partner_manager',
            name='Swiss HR Manager',
        )
        cls.hr_manager.write({
            'company_id': cls.company_ch.id,
            'company_ids': [Command.link(cls.company_ch.id)],
        })

    def test_non_payroll_hr_manager_can_create_swiss_employee(self):
        self.assertFalse(self.hr_manager.has_group('hr_payroll.group_hr_payroll_user'))

        employee = self.env['hr.employee'].with_user(self.hr_manager).with_company(self.company_ch).create({
            'name': 'Swiss Employee',
            'company_id': self.company_ch.id,
        })

        self.assertEqual(employee.company_id, self.company_ch)

    def test_certificate_default_only_for_swiss_companies(self):
        """The Swiss certificate levels only exist for the Swiss companies: the default must not be given
        to the employees of the other companies."""
        company_be = self.env['res.company'].create({
            'name': 'Belgian Company',
            'country_id': self.env.ref('base.be').id,
        })
        swiss_employee, belgian_employee = (
            self.env['hr.employee'].with_company(company).create({'name': 'Employee', 'company_id': company.id})
            for company in (self.company_ch, company_be)
        )
        self.assertEqual(swiss_employee.certificate, 'mandatorySchoolOnly')
        self.assertFalse(belgian_employee.certificate)

    def test_payrun_employee_types_of_swiss_company(self):
        generic_type = self.env['hr.employee.type'].create({'name': 'Generic Type'})
        swiss_types = self.env['hr.version']._get_allowed_employee_type_ids()
        field = self.env['hr.payslip.run']._fields['employee_type_ids']

        swiss_env = self.env(context=dict(self.env.context, allowed_company_ids=self.company_ch.ids))
        proposed_types = self.env['hr.employee.type'].search(field._description_domain(swiss_env))
        self.assertEqual(set(proposed_types.ids), set(swiss_types))

        # the generic types remain proposed to the other companies and can still be searched
        other_env = self.env(context=dict(self.env.context, allowed_company_ids=self.env.ref('base.main_company').ids))
        self.assertIn(generic_type, self.env['hr.employee.type'].search(field._description_domain(other_env)))
        self.assertIn(generic_type, self.env['hr.employee.type'].with_company(self.company_ch).search([]))


@tagged('post_install_l10n', 'post_install', '-at_install')
class TestSwissPayrollDataUpdate(TransactionCase):

    def test_other_country_update_keeps_swiss_modified_flags(self):
        rule = self.env.ref('l10n_ch_hr_payroll.hr_payroll_structure_ch_elm').rule_ids[:1]
        parameter_value = self.env['hr.rule.parameter.value'].search([('country_id', '=', self.env.ref('base.ch').id)], limit=1)
        self.assertTrue(rule and parameter_value)
        rule.modified_by_user = True
        parameter_value.modified_by_user = True
        parameter_value.rule_parameter_id.modified_by_user = True

        # Resetting a parameter of another country only reloads that country's data.
        self.env['hr.payslip']._update_payroll_data(country_code='US')

        self.assertTrue(rule.modified_by_user)
        self.assertTrue(parameter_value.modified_by_user)
        self.assertTrue(parameter_value.rule_parameter_id.modified_by_user)
