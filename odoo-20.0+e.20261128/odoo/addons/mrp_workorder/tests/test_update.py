# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo.addons.hr.tests.test_update import TestUpdateEmployeesCommon


class TestUpdateWorkorder(TestUpdateEmployeesCommon):

    def test_employee_assigned_to_workorder_is_light_user(self):
        employee = self.env['hr.employee'].create({'name': 'Operator'})
        before = self._count()
        workcenter = self.env['mrp.workcenter'].create({'name': 'Workcenter'})
        product = self.env['product.product'].create({'name': 'Product'})
        bom = self.env['mrp.bom'].create({
            'product_tmpl_id': product.product_tmpl_id.id,
            'operation_ids': [(0, 0, {'name': 'Operation', 'workcenter_id': workcenter.id})],
        })
        production = self.env['mrp.production'].create({'product_id': product.id, 'bom_id': bom.id})
        production.action_confirm()
        production.workorder_ids.employee_assigned_ids = employee
        self.assertEqual(self._count(), before + 1)
