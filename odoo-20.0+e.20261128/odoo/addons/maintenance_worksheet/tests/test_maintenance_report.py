# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user


class TestMaintenanceReport(TransactionCase):

    def test_maintenance_worksheet_report_access(self):
        request = self.env['maintenance.request'].create({'name': 'Broken printer'})
        portal_user = new_test_user(self.env, login='portal_user', groups='base.group_portal')
        with self.assertRaises(AccessError):
            self.env['ir.actions.report'].with_user(portal_user)._render_qweb_html('maintenance_worksheet.maintenance_worksheet', request.ids)
