from unittest.mock import patch

from odoo import Command

from odoo.addons.account_cleartax.lib.cleartax_client import ClearTaxClient
from odoo.addons.account_edi_ubl_cii.tests.common import TestUblCiiCommon


class TestClearTaxAeCommon(TestUblCiiCommon):

    @classmethod
    @TestUblCiiCommon.setup_country('ae')
    def setUpClass(cls):
        super().setUpClass()

        # ClearTax in test mode, connected: its calls are answered by _patch_cleartax.
        company = cls.company_data['company']
        company.write({
            'setting_account_cleartax': True,
            'cleartax_client_secret': 'client-secret',
            'cleartax_access_token': 'access-token',
            'cleartax_token_valid_till': '2099-01-01 00:00:00',
        })
        cls.env['ir.config_parameter'].set_str('account_cleartax.edi_mode', 'test')

        company.partner_id.write({
            'routing_endpoint': '9900000097',
            'routing_scheme': '0235',
            'street': 'Al Maktoum Road',
            'city': 'Dubai',
            'zip': '00000',
            'state_id': cls.env.ref('base.state_ae_du').id,
            'vat': '100099099000003',
            'l10n_ae_registration_identifier': '112345678900001',
            'l10n_ae_registration_identifier_type': 'TL',
            'l10n_ae_authority_name': 'Trade License issuing Authority',
        })

        cls.partner_ae = cls.env['res.partner'].create({
            **cls._create_partner_default_values(),
            'name': 'AE Partner',
            # A company: an individual gets a simplified invoice, which isn't e-invoiced.
            'is_company': True,
            'country_id': cls.env.ref('base.ae').id,
            'street': 'Sheikh Zayed Road',
            'city': 'Dubai',
            'zip': '11111',
            'state_id': cls.env.ref('base.state_ae_du').id,
            'email': 'partner@ae-example.com',
            'invoice_edi_format': 'pint_ae',
            'bank_ids': [Command.create({'account_number': 'AE070331234567890123456', 'allow_out_payment': True})],
            'vat': '100501099000003',
            'l10n_ae_registration_identifier': '112345678900003',
            'l10n_ae_registration_identifier_type': 'TL',
            'l10n_ae_authority_name': 'Trade License issuing Authority',
        })
        # On Peppol, whatever Peppol's mode: its demo mode verifies every partner, without demo data
        # the lookup finds none.
        cls.partner_ae.peppol_verification_state = 'valid'

        cls.product_a.l10n_ae_hs_code = '7214'

    @classmethod
    def _create_company(cls, **create_values):
        # EXTENDS 'account_edi_ubl_cii': keep the AED of the AE chart instead of its EUR default.
        create_values.setdefault('currency_id', cls.env.ref('base.AED').id)
        return super()._create_company(**create_values)

    def _patch_cleartax(self, answer):
        """ Answer the calls to ClearTax with `answer(endpoint, params)`: the HTTP status and JSON
        body, or (None, None) when ClearTax doesn't answer.
        """
        return patch.object(
            ClearTaxClient, '_request',
            lambda client, method, endpoint, **kwargs: answer(endpoint, kwargs.get('params') or {}),
        )
