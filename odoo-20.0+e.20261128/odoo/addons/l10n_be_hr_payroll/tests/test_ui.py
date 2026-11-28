# Part of Odoo. See LICENSE file for full copyright and licensing details.

from datetime import date

from odoo.tests import HttpCase, tagged, new_test_user


@tagged('-at_install', 'post_install', 'post_install_l10n', 'is_tour')
class TestEmployeeUi(HttpCase):

    def test_create_employee_with_hr_rights(self):
        belgian_company = self.env['res.company'].create({
            'name': 'My BE Company',
            'country_id': self.env.ref('base.be').id,
        })
        new_test_user(self.env, login='hr_user', groups='hr.group_hr_user', company_id=belgian_company.id)
        self.start_tour('/odoo', 'hr_officer_create_employee_tour', login='hr_user')

        emp = self.env['hr.employee'].search([('name', 'ilike', 'My Employee')])
        self.assertTrue(emp)

    def test_departure_notice_period_tab(self):
        belgian_company = self.env['res.company'].create({
            'name': 'My BE Company',
            'country_id': self.env.ref('base.be').id,
        })
        self.env.ref('base.user_admin').write({
            'company_ids': [(4, belgian_company.id)],
            'company_id': belgian_company.id,
        })
        employee = self.env['hr.employee'].create({
            'name': 'Leaving Employee',
            'company_id': belgian_company.id,
            'date_version': date(2020, 1, 1),
            'contract_date_start': date(2020, 1, 1),
            'wage': 3000,
        })
        self.start_tour(f'/odoo/employees/{employee.id}', 'l10n_be_hr_payroll_departure_notice_period_tab_tour', login='admin')
