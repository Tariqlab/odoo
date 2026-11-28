# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo.addons.hr.tests.test_update import TestUpdateEmployeesCommon


class TestUpdatePlanning(TestUpdateEmployeesCommon):

    def test_employee_with_shift_is_light_user(self):
        employee = self.env['hr.employee'].create({'name': 'Planned'})
        before = self._count()
        self.env['planning.slot'].create({
            'resource_ids': [(6, 0, employee.resource_id.ids)],
            'start_datetime': '2026-11-03 08:00:00',
            'end_datetime': '2026-11-03 12:00:00',
        })
        self.assertEqual(self._count(), before + 1)
