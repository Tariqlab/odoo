# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo.addons.hr.tests.test_update import TestUpdateEmployeesCommon


class TestUpdatePayslip(TestUpdateEmployeesCommon):

    def test_employee_with_payslip_is_light_user(self):
        employee = self.env['hr.employee'].create({'name': 'Paid'})
        before = self._count()
        self.env['hr.payslip'].create({'employee_id': employee.id})
        self.assertEqual(self._count(), before + 1)
