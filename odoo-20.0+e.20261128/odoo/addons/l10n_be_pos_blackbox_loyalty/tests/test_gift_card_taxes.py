from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged('post_install_l10n', 'post_install', '-at_install')
class TestGiftCardTaxes(AccountTestInvoicingCommon):

    @classmethod
    @AccountTestInvoicingCommon.setup_country('be')
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.company_data['company']
        company_data_b = cls.setup_other_company(name="BE Company B")
        cls.company_b = company_data_b['company']
        cls.tax_a = cls.company_data['default_tax_sale']
        cls.tax_b = company_data_b['default_tax_sale']

        blackbox = cls.env['pos.blackbox.be'].sudo().create({
            'fdm_id': 'VCB01002601',
            'local_ip': '0.0.0.0',
        })
        cls.config_a = cls.env['pos.config'].with_company(cls.company_a).create({
            'name': "Shop A",
            'l10n_be_blackbox_be_id': blackbox.id,
        })
        cls.gift_card_product = cls.env['product.product'].create({
            'name': "Gift Card",
            'type': 'service',
            'company_id': False,
            'taxes_id': [Command.clear()],
        })

    @classmethod
    def get_default_groups(cls):
        return super().get_default_groups() | cls.quick_ref('point_of_sale.group_pos_manager')

    def _create_gift_card_program(self):
        return self.env['loyalty.program'].create({
            'name': "Gift Cards A",
            'program_type': 'gift_card',
            'company_id': self.company_a.id,
            'pos_ok': True,
            'pos_config_ids': [Command.set(self.config_a.ids)],
            'applies_on': 'future',
            'trigger': 'auto',
            'rule_ids': [Command.create({
                'reward_point_amount': 1,
                'reward_point_mode': 'money',
                'reward_point_split': True,
                'product_ids': [Command.set(self.gift_card_product.ids)],
            })],
            'reward_ids': [Command.create({
                'reward_type': 'discount',
                'discount_mode': 'per_point',
                'discount': 1,
                'discount_applicability': 'order',
                'required_points': 1,
            })],
        })

    def _set_gift_card_taxes(self, taxes):
        self.gift_card_product.with_context(
            allowed_company_ids=(self.company_a | self.company_b).ids,
        ).taxes_id = taxes

    def test_gift_card_tax_of_other_company(self):
        """ A Belgian tax of another company does not apply on this POS """
        if self.env['ir.module.module']._get('pos_blackbox_be').state == 'installed':
            self.skipTest("pos_blackbox_be should not be installed")
        self._set_gift_card_taxes(self.tax_b)
        self._create_gift_card_program()

        self.config_a.sudo()._check_loyalty()
        self._set_gift_card_taxes(self.tax_b)

    def test_gift_card_tax_of_same_company(self):
        if self.env['ir.module.module']._get('pos_blackbox_be').state == 'installed':
            self.skipTest("pos_blackbox_be should not be installed")
        self._set_gift_card_taxes(self.tax_a)
        self._create_gift_card_program()

        with self.assertRaises(UserError):
            self.config_a.sudo()._check_loyalty()
        with self.assertRaises(UserError):
            self._set_gift_card_taxes(self.tax_a)
