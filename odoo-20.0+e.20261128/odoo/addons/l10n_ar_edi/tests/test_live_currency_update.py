from unittest.mock import patch

from odoo.tests import tagged
from odoo.addons.l10n_ar_edi.tests.common import TestArEdiCommon


@tagged('-at_install', 'post_install', '-standard', 'external', 'external_l10n')
class CurrencyLiveUpdate(TestArEdiCommon):

    _test_user_groups = None  # FIXME list needed groups

    @classmethod
    @TestArEdiCommon.setup_afip_ws('wsfe')
    def setUpClass(cls):
        super().setUpClass()
        cls.currency_usd = cls.env.ref('base.USD')
        cls.currency_usd.active = True

    def test_live_currency_update_arca(self):
        self.company_ri.currency_provider = 'arca'
        rates_count = len(self.currency_usd.rate_ids)
        res = self.company_ri.update_currency_rates()
        self.assertTrue(res)
        self.assertEqual(len(self.currency_usd.rate_ids), rates_count + 1)


@tagged('post_install', 'post_install_l10n', '-at_install')
class TestArcaCurrencyRateDate(TestArEdiCommon):

    def test_arca_rate_date(self):
        """ The rate ARCA returns for its last business day is stored with that date,
        so it is the one used on the next day. """
        usd = self.env.ref('base.USD')
        usd.active = True
        ars = self.company_ri.currency_id
        self.env['res.currency'].search([('id', 'not in', (usd | ars).ids)]).with_context(force_deactivate=True).action_archive()
        self.company_ri.write({
            'currency_provider': 'arca',
            'l10n_ar_afip_ws_crt_id': self.ar_certificate_1.id,
        })
        self.env['res.currency.rate'].create({
            'name': '2025-11-16',
            'currency_id': usd.id,
            'company_id': self.company_ri.id,
            'rate': 1 / 900.0,
        })
        with patch.object(
            self.env.registry['res.currency'], '_l10n_ar_get_last_business_day_rate',
            return_value={'USD': ('20251117', 1000.0)},
        ):
            self.assertTrue(self.company_ri.update_currency_rates())
        self.assertEqual(usd._convert(1.0, ars, self.company_ri, '2025-11-17'), 900.0)
        self.assertEqual(usd._convert(1.0, ars, self.company_ri, '2025-11-18'), 1000.0)
