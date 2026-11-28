# Part of Odoo. See LICENSE file for full copyright and licensing details.

from datetime import date

from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.l10n_in_hr_payroll.tests.common import TestPayrollCommon


@tagged('post_install_l10n', 'post_install', '-at_install')
class TestTDSChallan(TestPayrollCommon):

    def _create_challan(self, **kwargs):
        return self.env['l10n.in.tds.challan'].with_company(self.company_in).create({
            'company_id': self.company_in.id,
            'challan_date_from': date(2026, 4, 1),
            'challan_date_to': date(2026, 4, 30),
            'paid_date': date(2026, 4, 30),
            'challan_number': '12345',
            'bsr_code': '1234567',
            **kwargs,
        })

    def test_paid_date_before_challan_period(self):
        """The paid date cannot be earlier than the start of the challan period."""
        challan = self._create_challan()
        # Paid on the first day of the period is valid.
        challan.paid_date = date(2026, 4, 1)

        with self.assertRaises(UserError):
            challan.paid_date = date(2026, 3, 31)
        with self.assertRaises(UserError):
            self._create_challan(paid_date=date(2026, 3, 31))
