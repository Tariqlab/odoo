from freezegun import freeze_time

from odoo import Command, fields
from odoo.tests import tagged
from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged('post_install', '-at_install')
class TestPurchaseOrder(AccountTestInvoicingCommon):

    _test_user_groups = None  # FIXME list needed groups

    @freeze_time('2020-01-15')
    def test_read_group_accrual_purchase_order_line(self):
        """Test the aggregation of non-stored accrual fields for PO lines."""

        purchase_order = self.env['purchase.order'].create({
            'partner_id': self.partner.id,
            'date_order': '2020-01-01 12:00:00',
            'order_line': [
                Command.create({
                    'product_id': self.product_a.id,
                    'product_qty': 10.0,
                    'price_unit': 100.0,
                })
            ]
        })

        purchase_order.button_confirm()
        purchase_order.order_line.qty_received = 4.0
        domain = [('order_id', '=', purchase_order.id)]
        aggregates = [
            'qty_received_at_date:sum',
            'qty_invoiced_at_date:sum',
            'amount_to_invoice_at_date:sum'
        ]
        ctx = {'accrual_entry_date': '2020-01-15'}
        result1, result2 = [
            self.env['purchase.order.line']
            .with_context(ctx)
            ._read_group(domain=domain, groupby=[groupby], aggregates=aggregates)
            for groupby in ['partner_id', 'date_order:year']
        ]
        _partner_group, sum_received, sum_invoiced, sum_amount = result1[0]

        self.assertEqual(sum_received, 4.0)
        self.assertEqual(sum_invoiced, 0.0)
        self.assertEqual(sum_amount, 400.0)
        self.assertEqual(result1[0][1:], result2[0][1:])

    def test_active_accrual_entries_banner(self):
        """ Lines with an active accrual entry are kept out of the Bills To Receive menu, and the
        menu's banner opens that entry instead.
        """
        purchase_order = self.env['purchase.order'].create({
            'partner_id': self.partner.id,
            'order_line': [Command.create({'product_id': self.product_a.id, 'product_qty': 10.0, 'price_unit': 100.0})],
        })
        purchase_order.button_confirm()
        purchase_order.order_line.qty_received = 10.0
        order_lines = self.env['purchase.order.line'].with_context(accrual_type='bill_to_receive')
        self.assertFalse(order_lines.get_active_accrual_entries_action())

        self.env['account.accrued.orders.wizard'].with_context(
            active_model='purchase.order',
            active_ids=purchase_order.ids,
            default_accrual_type='bill_to_receive',
        ).create({
            'account_id': self.company_data['default_account_expense'].id,
            'date': fields.Date.today(),
        }).create_entries()
        accrual_entry = purchase_order.order_line.accrual_move_ids

        self.assertNotIn(purchase_order.order_line, order_lines._get_accrual_line_ids('bill_to_receive'))
        self.assertEqual(order_lines.get_active_accrual_entries_action()['res_id'], accrual_entry.id)
