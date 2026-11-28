import json
from unittest.mock import patch

from odoo import Command
from odoo.tests import freeze_time, tagged

from odoo.addons.l10n_ae_cleartax.tests.common import TestClearTaxAeCommon


@freeze_time('2025-03-05')
@tagged('post_install_l10n', 'post_install', '-at_install')
class TestExportClearTaxAe(TestClearTaxAeCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        # ClearTax in demo mode: the document is attached, not sent.
        cls.env['ir.config_parameter'].set_str('account_cleartax.edi_mode', 'demo')

        cls.tax_zero_rated = cls.env['account.chart.template'].ref('uae_sale_tax_0')
        cls.tax_out_of_scope = cls.env['account.chart.template'].ref('uae_out_of_scope')

        cls.product_service = cls.env['product.product'].create({
            'name': 'product_service',
            'type': 'service',
            'lst_price': 100.0,
            'l10n_ae_service_accounting_code': '998596',
        })

        cls.self_billing_journal = cls.env['account.journal'].create({
            'name': 'Self Billing',
            'code': 'SB',
            'type': 'purchase',
            'is_self_billing': True,
        })

    def _assert_cleartax_json(self, invoice, test_name):
        self.assert_json(json.loads(invoice.cleartax_json_file.content), test_name, subfolder='export')

    def test_export_commercial_credit_note(self):
        invoice = self._create_invoice(
            move_type='out_invoice',
            partner_id=self.partner_ae,
            invoice_line_ids=[self._prepare_invoice_line(product_id=self.product_a, tax_ids=self.tax_out_of_scope)],
            name='INV/2025/00002',
            l10n_ae_invoice_type='commercial',
            post=True,
        )
        credit_note = self._reverse_invoice(invoice, post=True, l10n_ae_credit_note_reason='DL8.61.1.A')

        self._generate_invoice_ubl_file(credit_note)
        self._assert_cleartax_json(credit_note, 'commercial_credit_note')

    def test_export_commercial_invoice(self):
        invoice = self._create_invoice(
            move_type='out_invoice',
            partner_id=self.partner_ae,
            invoice_line_ids=[self._prepare_invoice_line(product_id=self.product_a, tax_ids=self.tax_out_of_scope)],
            name='INV/2025/00001',
            l10n_ae_invoice_type='commercial',
            post=True,
        )
        self._generate_invoice_ubl_file(invoice)
        self._assert_cleartax_json(invoice, 'commercial_invoice')

    def test_export_continuous_supply(self):
        invoice = self._create_invoice(
            move_type='out_invoice',
            partner_id=self.partner_ae,
            invoice_line_ids=[self._prepare_invoice_line(product_id=self.product_a, tax_ids=self.tax_zero_rated)],
            name='INV/2025/00001',
            l10n_ae_transaction_type_ids=[Command.set(self.env.ref('l10n_ae_ubl_pint.transaction_type_continuous_supply').ids)],
            post=True,
        )
        self._generate_invoice_ubl_file(invoice)
        self._assert_cleartax_json(invoice, 'continuous_supply')

    def test_export_credit_note_with_billing_reference(self):
        invoice = self._create_invoice(
            move_type='out_invoice',
            partner_id=self.partner_ae,
            invoice_line_ids=[self._prepare_invoice_line(product_id=self.product_a, tax_ids=self.tax_sale_a)],
            name='INV/2025/00002',
            post=True,
        )
        credit_note = self._reverse_invoice(invoice, post=True, l10n_ae_credit_note_reason='DL8.61.1.A')

        self._generate_invoice_ubl_file(credit_note)
        self._assert_cleartax_json(credit_note, 'credit_note_billing_reference')

    def test_export_credit_note_with_reason(self):
        invoice = self._create_invoice(
            move_type='out_refund',
            partner_id=self.partner_ae,
            invoice_line_ids=[self._prepare_invoice_line(product_id=self.product_a, tax_ids=self.tax_sale_a)],
            name='INV/2025/00001',
            l10n_ae_credit_note_reason='VD',
            post=True,
        )
        self._generate_invoice_ubl_file(invoice)
        self._assert_cleartax_json(invoice, 'credit_note')

    def test_export_disclosed_agent_billing_credit_note(self):
        invoice = self._create_invoice(
            move_type='out_invoice',
            partner_id=self.partner_ae,
            invoice_line_ids=[self._prepare_invoice_line(product_id=self.product_a, tax_ids=self.tax_sale_a)],
            name='INV/2025/00002',
            l10n_ae_transaction_type_ids=[Command.set(self.env.ref('l10n_ae_ubl_pint.transaction_type_disclosed_agent_billing').ids)],
            l10n_ae_principal_id='155667745601003',
            post=True,
        )
        credit_note = self._reverse_invoice(invoice, post=True, l10n_ae_credit_note_reason='DL8.61.1.E')

        self._generate_invoice_ubl_file(credit_note)
        self._assert_cleartax_json(credit_note, 'disclosed_agent_billing_credit_note')

    def test_export_disclosed_agent_billing(self):
        invoice = self._create_invoice(
            move_type='out_invoice',
            partner_id=self.partner_ae,
            invoice_line_ids=[self._prepare_invoice_line(product_id=self.product_a, tax_ids=self.tax_sale_a)],
            name='INV/2025/00001',
            l10n_ae_transaction_type_ids=[Command.set(self.env.ref('l10n_ae_ubl_pint.transaction_type_disclosed_agent_billing').ids)],
            l10n_ae_principal_id='155667745601003',
            post=True,
        )
        self._generate_invoice_ubl_file(invoice)
        self._assert_cleartax_json(invoice, 'disclosed_agent_billing')

    def test_export_supply_through_e_commerce(self):
        invoice = self._create_invoice(
            move_type='out_invoice',
            partner_id=self.partner_ae,
            invoice_line_ids=[self._prepare_invoice_line(product_id=self.product_a, tax_ids=self.tax_sale_a)],
            name='INV/2025/00001',
            l10n_ae_transaction_type_ids=[Command.set(self.env.ref('l10n_ae_ubl_pint.transaction_type_e_commerce').ids)],
            post=True,
        )
        self._generate_invoice_ubl_file(invoice)
        self._assert_cleartax_json(invoice, 'e_commerce')

    def test_export_exports(self):
        """ 1 USD = 3.6725 AED. The buyer isn't on Peppol, on an export: the predefined endpoint 0235:9900000099.

        The rate is created here, not in setUpClass: any foreign rate in the company changes the
        tax rounding of the AED-only tests too.
        """
        self.env['res.currency.rate'].create({
            'name': '2025-01-01',
            'rate': 1 / 3.6725,
            'currency_id': self.env.ref('base.USD').id,
            'company_id': self.company_data['company'].id,
        })

        self.partner_ae.peppol_verification_state = 'not_valid'
        # The Peppol check makes the buyer valid in demo mode.
        with patch.object(self.env.registry['res.partner'], 'button_account_peppol_check_partner_endpoint', return_value=False):
            invoice = self._create_invoice(
                move_type='out_invoice',
                partner_id=self.partner_ae,
                invoice_line_ids=[self._prepare_invoice_line(product_id=self.product_a, tax_ids=self.tax_zero_rated)],
                name='INV/2025/00001',
                l10n_ae_transaction_type_ids=[Command.set(self.env.ref('l10n_ae_ubl_pint.transaction_type_exports').ids)],
                currency_id=self.env.ref('base.USD').id,
                post=True,
            )
            self._generate_invoice_ubl_file(invoice)
            self._assert_cleartax_json(invoice, 'exports')

    def test_export_free_trade_zone(self):
        invoice = self._create_invoice(
            move_type='out_invoice',
            partner_id=self.partner_ae,
            invoice_line_ids=[self._prepare_invoice_line(product_id=self.product_a, tax_ids=self.tax_sale_a)],
            name='INV/2025/00001',
            l10n_ae_transaction_type_ids=[Command.set(self.env.ref('l10n_ae_ubl_pint.transaction_type_free_trade_zone').ids)],
            l10n_ae_beneficiary_id='189098765401003',
            post=True,
        )
        self._generate_invoice_ubl_file(invoice)
        self._assert_cleartax_json(invoice, 'free_trade_zone')

    def test_export_self_billing_credit_note(self):
        invoice = self._create_invoice(
            move_type='in_refund',
            partner_id=self.partner_ae,
            journal_id=self.self_billing_journal.id,
            invoice_line_ids=[self._prepare_invoice_line(product_id=self.product_a, tax_ids=self.tax_sale_a)],
            name='INV/2025/00001',
            l10n_ae_credit_note_reason='VD',
            post=True,
        )
        self._generate_invoice_ubl_file(invoice)
        self._assert_cleartax_json(invoice, 'self_billing_credit_note')

    def test_export_self_billing_invoice(self):
        invoice = self._create_invoice(
            move_type='in_invoice',
            partner_id=self.partner_ae,
            journal_id=self.self_billing_journal.id,
            invoice_line_ids=[self._prepare_invoice_line(product_id=self.product_a, tax_ids=self.tax_sale_a)],
            name='INV/2025/00001',
            post=True,
        )
        self._generate_invoice_ubl_file(invoice)
        self._assert_cleartax_json(invoice, 'self_billing_invoice')

    def test_export_service_line(self):
        invoice = self._create_invoice(
            move_type='out_invoice',
            partner_id=self.partner_ae,
            invoice_line_ids=[self._prepare_invoice_line(product_id=self.product_service, tax_ids=self.tax_sale_a)],
            name='INV/2025/00001',
            post=True,
        )
        self._generate_invoice_ubl_file(invoice)
        self._assert_cleartax_json(invoice, 'service_line')

    def test_export_standard_invoice_mandatory_fields(self):
        self.company_data['company'].partner_id.write({
            'l10n_ae_registration_identifier_type': 'PAS',
            'l10n_ae_passport_issuing_country_id': self.env.ref('base.es').id,
        })

        invoice = self._create_invoice(
            move_type='out_invoice',
            partner_id=self.partner_ae,
            invoice_line_ids=[self._prepare_invoice_line(product_id=self.product_a, tax_ids=self.tax_sale_a)],
            name='INV/2025/00001',
            post=True,
        )
        self._generate_invoice_ubl_file(invoice)
        self._assert_cleartax_json(invoice, 'standard_invoice_mandatory_fields')

    def test_export_invoice(self):
        invoice = self._create_invoice(
            move_type='out_invoice',
            partner_id=self.partner_ae,
            invoice_line_ids=[self._prepare_invoice_line(product_id=self.product_a, tax_ids=self.tax_sale_a)],
            name='INV/2025/00001',
            post=True,
        )
        self._generate_invoice_ubl_file(invoice)
        self._assert_cleartax_json(invoice, 'standard_tax_invoice')

    def test_export_summary_tax_invoice(self):
        payment_term = self.env['account.payment.term'].create({
            'name': 'Monthly billing',
            'l10n_ae_billing_frequency': 'MTH',
        })

        invoice = self._create_invoice(
            move_type='out_invoice',
            partner_id=self.partner_ae,
            invoice_line_ids=[self._prepare_invoice_line(product_id=self.product_a, tax_ids=self.tax_sale_a)],
            name='INV/2025/00001',
            l10n_ae_transaction_type_ids=[Command.set(self.env.ref('l10n_ae_ubl_pint.transaction_type_summary').ids)],
            invoice_payment_term_id=payment_term.id,
            post=True,
        )
        self._generate_invoice_ubl_file(invoice)
        self._assert_cleartax_json(invoice, 'summary_tax_invoice')

    def test_export_zero_rated_supplies(self):
        invoice = self._create_invoice(
            move_type='out_invoice',
            partner_id=self.partner_ae,
            invoice_line_ids=[self._prepare_invoice_line(product_id=self.product_a, tax_ids=self.tax_zero_rated)],
            name='INV/2025/00001',
            post=True,
        )
        self._generate_invoice_ubl_file(invoice)
        self._assert_cleartax_json(invoice, 'zero_rated_supplies')

    def test_export_global_discount(self):
        self.ensure_installed('sale')
        self.env.user.group_ids |= self.env.ref('sales_team.group_sale_salesman')
        sale_order = self._create_sale_order_one_line(partner_id=self.partner_ae.id, product_id=self.product_a)
        self._apply_sale_order_discount(sale_order, 'percent', 10)
        invoice = self._create_final_invoice(sale_order, post=True)
        self._generate_invoice_ubl_file(invoice)
        self._assert_cleartax_json(invoice, 'global_discount')
