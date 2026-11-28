# Part of Odoo. See LICENSE file for full copyright and licensing details.

from dateutil.relativedelta import relativedelta

from odoo import Command, fields
from odoo.tests import Form, tagged
from .common import TestInterCompanyRulesCommonStock


@tagged('post_install', '-at_install')
class TestInterCompanyPurchaseToSaleWithStock(TestInterCompanyRulesCommonStock):
    _test_user_groups = None  # FIXME list needed groups

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        cls.env['res.currency']._activate_group_multi_currency()

    def test_01_inter_company_purchase_order_with_stock_picking(self):
        partner = self.env['res.partner'].create({
            'name': 'Odoo',
            'child_ids': [
                (0, 0, {'name': 'Farm 1', 'type': 'delivery'}),
                (0, 0, {'name': 'Farm 2', 'type': 'delivery'}),
                (0, 0, {'name': 'Farm 3', 'type': 'delivery'}),
            ]
        })
        self.company_b.update({'partner_id': partner.id})
        (self.company_b | self.company_a).update({
            'intercompany_generate_sales_orders': True,
            'intercompany_generate_purchase_orders': True,
        })
        children = partner.child_ids
        warehouses = self.env['stock.warehouse'].sudo().create([
            {
                'name': 'Farm 1 warehouse',
                'code': 'FWH1',
                'company_id': self.company_b.id,
                'partner_id': children[0].id,
            },
            {
                'name': 'Farm 2 warehouse',
                'code': 'FWH2',
                'company_id': self.company_b.id,
                'partner_id': children[1].id,
            },
            {
                'name': 'Farm 3 warehouse',
                'code': 'FWH3',
                'company_id': self.company_b.id,
                'partner_id': children[2].id,
            },
        ])
        self.product_consultant.standard_price = 450.0

        def generate_purchase_and_validate_sale_order(first_company, second_company, warehouse):
            stock_picking_type = self.env['stock.picking.type'].search(['&', ('warehouse_id', '=', warehouse.id), ('name', '=', 'Receipts')])
            purchase_order = Form(self.env['purchase.order'])
            purchase_order.partner_id = second_company.partner_id
            purchase_order.company_id = first_company
            purchase_order = purchase_order.save()
            purchase_order.picking_type_id = stock_picking_type
            with Form(purchase_order) as po:
                with po.order_line.new() as line:
                    line.name = 'Service'
                    line.product_id = self.product_consultant
                    line.price_unit = 450.0
                    line.uom_id = self.product_consultant.uom_id
                    line.discount = 10.0
            purchase_order.with_company(first_company).button_confirm()
            self.validate_generated_sale_order(purchase_order, first_company, second_company, warehouse.partner_id)

        for warehouse in warehouses:
            generate_purchase_and_validate_sale_order(self.company_b, self.company_a, warehouse)

    def validate_generated_sale_order(self, purchase_order, so_company, po_company, so_partner):
        """ Validate sale order which has been generated from purchase order
        and test its state, total_amount, product_name and product_quantity.
        """

        # Find related sale order based on client order reference.
        sale_order = self.env['sale.order'].with_company(po_company).search([('client_order_ref', '=', purchase_order.name)], limit=1)

        self.assertEqual(sale_order.state, "draft", "sale order should be in draft state.")
        self.assertEqual(sale_order.partner_id, so_partner, "Vendor does not correspond to Company %s." % so_company)
        self.assertEqual(sale_order.company_id, po_company, "Applied company in created sale order is incorrect.")
        self.assertEqual(sale_order.amount_total, 465.75, "Total amount is incorrect.")
        self.assertEqual(sale_order.order_line[0].product_id, self.product_consultant, "Product in line is incorrect.")
        self.assertEqual(sale_order.order_line[0].label, 'Service', "Product name is incorrect.")
        self.assertEqual(sale_order.order_line[0].product_uom_qty, 1, "Product qty is incorrect.")
        self.assertEqual(sale_order.order_line[0].price_unit, 450, "Unit Price in line is incorrect.")
        self.assertEqual(sale_order.order_line[0].price_subtotal, 405, "Subtotal in line is incorrect.")
        self.assertTrue(sale_order.partner_shipping_id == purchase_order.picking_type_id.warehouse_id.partner_id, "Partner shipping is incorrect.")

    def test_02_inter_company_sale_purchase_auto_validation(self):
        self.env.user.group_ids += self.env.ref('base.group_multi_currency')
        today = fields.Datetime.today()
        (self.company_b | self.company_a).update({
            'intercompany_generate_sales_orders': True,
            'intercompany_generate_purchase_orders': True,
            'intercompany_document_state': 'posted',
        })
        supplier = self.env['res.partner'].create({
            'name': 'Blabli car',
            'company_id': False
        })

        mto_route = self.env['stock.route'].with_context(active_test=False).search([('name', '=', 'Replenish on Order (MTO)')])
        mto_route.active = True

        product_storable = self.env['product.product'].create({
            'name': 'Storable',
            'is_storable': True,
            'taxes_id': [(6, 0, (self.company_a.account_sale_tax_id + self.company_b.account_sale_tax_id).ids)],
            'supplier_taxes_id': [(6, 0, (self.company_a.account_purchase_tax_id + self.company_b.account_purchase_tax_id).ids)],
            'route_ids': [Command.set([mto_route.id])],
            'company_id': False,
            'seller_ids': [
                (0, 0, {
                    'partner_id': self.company_a.partner_id.id,
                    'min_qty': 1,
                    'price': 250,
                    'company_id': self.company_b.id,
                }),
                (0, 0, {
                    'partner_id': supplier.id,
                    'min_qty': 1,
                    'price': 200,
                    'company_id': self.company_a.id,
                })
            ]
        })

        purchase_order = Form(self.env['purchase.order'].with_company(self.company_b))
        purchase_order.partner_id = self.company_a.partner_id
        purchase_order.company_id = self.company_b
        purchase_order.currency_id = self.company_b.currency_id
        purchase_order = purchase_order.save()

        with Form(purchase_order.with_company(self.company_b)) as po:
            with po.order_line.new() as line:
                line.product_id = product_storable
                line.uom_id = product_storable.uom_id

        purchase_order.date_planned = today + relativedelta(days=7)
        # Confirm Purchase order
        purchase_order.with_company(self.company_b).button_confirm()
        # Check purchase order state should be purchase.
        self.assertEqual(purchase_order.state, 'purchase', 'Purchase order should be in purchase state.')

        sale_order = self.env['sale.order'].with_company(self.company_a).search([
            ('client_order_ref', '=', purchase_order.name),
            ('company_id', '=', self.company_a.id)
        ], limit=1)
        self.assertTrue(sale_order)
        self.assertEqual(len(sale_order.order_line), 1)
        self.assertEqual(sale_order.order_line.product_id, product_storable)
        self.assertEqual(sale_order.commitment_date, today + relativedelta(days=7))
        # Check the MTO purchase, the seller should be the correct one
        po = self.env['purchase.order'].with_company(self.company_a).search([
            ('company_id', '=', self.company_a.id)
        ], limit=1, order='id DESC')
        self.assertTrue(po)
        self.assertEqual(po.partner_id, supplier)
        self.assertEqual(po.order_line.product_id, product_storable)
        self.assertEqual(po.order_line.price_unit, 200)

    def test_03_inter_company_sale_to_purchase_with_stock_picking(self):
        product = self.env['product.product'].create({
            'name': 'Product TEST',
            'is_storable': True
        })

        partner = self.env['res.partner'].create({
            'name': 'Odoo',
            'child_ids': [
                (0, 0, {'name': 'Farm 1', 'type': 'delivery'}),
                (0, 0, {'name': 'Farm 2', 'type': 'delivery'}),
                (0, 0, {'name': 'Farm 3', 'type': 'delivery'}),
            ]
        })
        self.company_b.update({'partner_id': partner.id})
        (self.company_b | self.company_a).update({
            'intercompany_generate_sales_orders': True,
            'intercompany_generate_purchase_orders': True,
            'intercompany_sync_delivery_receipt': True,
            'intercompany_document_state': 'posted',  # Needed to create the receipt
        })

        sale_order = self.env['sale.order'].create({
            'partner_id': self.company_b.partner_id.id,
            'user_id': self.res_users_company_a.id,
            'order_line': [
                Command.create({
                    'product_id': product.id,
                    'price_unit': 750.00,
                })
            ]
        })
        sale_order.with_user(self.res_users_company_a).action_confirm()
        picking = sale_order.picking_ids[0]
        picking.move_ids[0].quantity = 1.0
        picking.with_user(self.res_users_company_a).button_validate()

        purchase_order = self.env['purchase.order'].sudo().search([('name', '=', sale_order.client_order_ref), ('company_id', '=', self.company_b.id)])
        self.assertEqual(purchase_order.company_id, self.company_b)
        self.assertEqual(purchase_order.partner_id, self.company_a.partner_id)
        self.assertEqual(purchase_order.order_line.product_id, product)

        new_picking = purchase_order.picking_ids[0]
        self.assertEqual(new_picking.company_id, self.company_b)
        self.assertEqual(new_picking.partner_id, self.company_a.partner_id)
        self.assertEqual(new_picking.product_id, product)

    def test_04_inter_company_putaway_rules(self):
        """
        Check that putaway strategies are correctly applied on tracked products
        when the transaction is updated by an intercompany procedure.
        """
        # with company A:
        self.company_a.update({
            'intercompany_generate_purchase_orders': True,
            'intercompany_sync_delivery_receipt': True,
            'intercompany_document_state': 'posted',  # Needed to create the receipt
        })
        stock_location_a = self.env['stock.warehouse'].search([('company_id', '=', self.company_a.id)], limit=1).lot_stock_id
        shelf_location = self.env['stock.location'].with_company(self.company_a).create({
            'name': 'Shelf',
            'usage': 'internal',
            'location_id': stock_location_a.id,
        })
        self.env["stock.putaway.rule"].with_company(self.company_a).create({
            "location_in_id": stock_location_a.id,
            "location_out_id": shelf_location.id,
        })
        # with company B:
        my_product = self.env['product.product'].with_company(self.company_b).create({
            'name': 'my product',
            'is_storable': True,
            'tracking': 'serial',
            'sale_ok': True,
        })
        my_lot = self.env['stock.lot'].with_company(self.company_b).create({
            'name': 'SN0001',
            'product_id': my_product.id,
        })
        stock_location_b = self.env['stock.warehouse'].search([('company_id', '=', self.company_b.id)], limit=1).lot_stock_id
        self.env['stock.quant'].with_company(self.company_b)._update_available_quantity(my_product, stock_location_b, 1, lot_id=my_lot)
        so = self.env['sale.order'].with_company(self.company_b).create({
                'partner_id': self.company_a.partner_id.id,
                'order_line': [Command.create({
                        'product_id': my_product.id,
                        'price_unit': 100,
                    })
                ]
        })
        so.action_confirm()
        po = self.env['purchase.order'].search([('auto_sale_order_id', '=', so.id)], limit=1)
        # There should be no move lines yet as no reservation could be done, as delivery is not processed yet.
        self.assertFalse(po.picking_ids.move_line_ids)
        # Confirm the delivery created in company B to update the delivery in Company A
        delivery_b = so.picking_ids
        delivery_b.move_line_ids.lot_id = my_lot
        delivery_b.button_validate()
        receipt_a = po.picking_ids
        self.assertEqual(receipt_a.move_line_ids.location_dest_id, shelf_location)
        receipt_a.button_validate()
        self.assertEqual(receipt_a.move_line_ids.location_dest_id, shelf_location)
        self.assertEqual(receipt_a.move_line_ids.lot_id.name, my_lot.name)
        self.assertTrue(receipt_a.move_line_ids.picked)

    def test_05_inter_company_purchase_order_from_so_with_custom_attribute_values(self):
        """
        Check that the custom attribute values are transfered by procurements
        """
        self.company_b.update({
            'intercompany_generate_sales_orders': True,
        })
        self.env['stock.warehouse'].search([('company_id', '=', self.company_a.id)], limit=1).write({'delivery_steps': 'pick_pack_ship'})
        mto_route = self.env['stock.route'].with_context(active_test=False).search([('name', '=', 'Replenish on Order (MTO)')])
        mto_route.rule_ids.procure_method = "make_to_order"
        buy_route = self.env['stock.route'].search([('name', '=', 'Buy')])
        buy_route.product_selectable = True
        mto_route.active = True

        # setup product with customizable attribute value
        product_storable = self.env['product.product'].create({
            'name': 'Storable',
            'is_storable': True,
            'route_ids': [Command.set([buy_route.id, mto_route.id])],
            'company_id': False,
            'seller_ids': [
                Command.create({
                    'partner_id': self.company_b.partner_id.id,
                    'min_qty': 1,
                    'price': 250,
                    'company_id': self.company_a.id,
                }),
            ]
        })
        product_attribute = self.env['product.attribute'].create({
            'name': 'product attribute',
            'display_type': 'radio',
            'create_variant': 'always'
        })
        product_attribute_value = self.env['product.attribute.value'].create({
            'name': 'single product attribute value',
            'is_custom': True,
            'attribute_id': product_attribute.id
        })
        product_attribute_line = self.env['product.template.attribute.line'].create({
            'attribute_id': product_attribute.id,
            'product_tmpl_id': product_storable.product_tmpl_id.id,
            'value_ids': [Command.link(product_attribute_value.id)]
        })

        custom_value = "test"

        # create and confirm SO with comp a for a customer
        sale_order = self.env['sale.order'].with_company(self.company_a).create({
            'partner_id': self.partner_a.id,
            'order_line': [
                Command.create({
                    'name': 'COMP1 SO',
                    'product_id': product_storable.id,
                    'product_uom_qty': 1,
                    'product_custom_attribute_value_ids': [
                        Command.create({
                            'custom_product_template_attribute_value_id': product_attribute_line.product_template_value_ids.id,
                            'custom_value': custom_value,
                        })
                    ],
                })
            ],
        })
        sale_order.action_confirm()
        po = self.env['purchase.order'].search([('partner_id', '=', self.company_b.partner_id.id)])
        self.assertTrue(custom_value in po.order_line.display_name)
        po.with_company(self.company_a).button_confirm()
        auto_generated_so = self.env['sale.order'].search([('partner_id', '=', self.company_a.partner_id.id)])
        self.assertRecordValues(auto_generated_so, [{'auto_generated': True, 'auto_purchase_order_id': po.id}])
        self.assertTrue(custom_value in auto_generated_so.order_line.name)
        original_custom_attribute = sale_order.order_line.product_custom_attribute_value_ids
        copied_custom_attribute = auto_generated_so.order_line.product_custom_attribute_value_ids
        self.assertEqual(
            original_custom_attribute.custom_value,
            copied_custom_attribute.custom_value,
        )
        self.assertEqual(
            original_custom_attribute.custom_product_template_attribute_value_id,
            copied_custom_attribute.custom_product_template_attribute_value_id,
        )

    def test_07_inter_company_serial_across_companies(self):
        """ Checks that on a inter-company transfer, the right quants are created/updated in the right locations.
            Follows the trail of a serial-tracked product along the following flow:
            Vendor -> Company A -> Company B -> Customer
        """
        self.env.user.group_ids |= self.env.ref('stock.group_production_lot')
        (self.company_a | self.company_b).write({
            'intercompany_generate_sales_orders': True,
            'intercompany_generate_purchase_orders': True,
            'intercompany_sync_delivery_receipt': True,
            'intercompany_document_state': 'posted',
        })
        vendor, customer = self.env['res.partner'].create([{
            'name': name,
        } for name in ['Vendor', 'Customer']])
        # Use MTO route to avoid having to deal with manual replenishments
        mto_route = self.env.ref('stock.route_warehouse0_mto')
        mto_route.active = True
        mto_route.rule_ids.procure_method = 'make_to_order'

        product = self.env['product.product'].create({
            'is_storable': True,
            'tracking': 'serial',
            'name': 'Cross Serial',
            'company_id': False,
            'seller_ids': [
                Command.create({'partner_id': vendor.id, 'company_id': self.company_a.id}),
                Command.create({'partner_id': self.company_a.partner_id.id, 'company_id': self.company_b.id}),
            ],
            'route_ids': [Command.set([mto_route.id])]
        })

        # Create a sale order from Company B to the customer
        with Form(self.env['sale.order'].with_company(self.company_b)) as sale_form:
            sale_form.partner_id = customer
            with sale_form.order_line.new() as line:
                line.product_id = product
                line.product_uom_qty = 1
            sale_to_customer = sale_form.save()
        sale_to_customer.with_company(self.company_b).action_confirm()
        self.assertEqual(sale_to_customer.purchase_order_count, 1)
        purchase_from_a = sale_to_customer._get_purchase_orders()
        self.assertEqual(purchase_from_a.partner_id, self.company_a.partner_id)
        purchase_from_a.with_company(self.company_b).button_confirm()

        # Company A side.
        sale_to_b = self.env['sale.order'].with_company(self.company_a).search([('client_order_ref', '=', purchase_from_a.name)], limit=1)
        self.assertEqual(sale_to_b.state, 'sale')
        self.assertEqual(sale_to_b.purchase_order_count, 1)
        purchase_from_vendor = sale_to_b._get_purchase_orders()
        purchase_from_vendor.button_confirm()
        receipt_from_vendor = purchase_from_vendor.picking_ids

        # Receive lot from vendor
        lot = self.env['stock.lot'].create({'name': 'lot', 'product_id': product.id})
        with Form(receipt_from_vendor) as receipt_form:
            with receipt_form.move_ids.edit(0) as move_form:
                move_form.lot_ids = lot
                move_form.picked = True
            receipt_from_vendor = receipt_form.save()
        receipt_from_vendor.button_validate()

        # Transfer lot to Company B
        interco_location = self.env.ref('stock.stock_location_inter_company')
        self.assertEqual(sale_to_b.picking_ids.state, 'assigned')
        self.assertEqual(sale_to_b.picking_ids.move_ids.lot_ids, lot)
        self.assertEqual(sale_to_b.picking_ids.location_dest_id, interco_location)
        sale_to_b.picking_ids.button_validate()
        self.assertEqual(sale_to_b.order_line.qty_delivered, 1)

        # Receive lot from Company A
        self.assertEqual(purchase_from_a.picking_ids.move_ids.lot_ids, lot)
        self.assertEqual(purchase_from_a.picking_ids.location_id, interco_location)
        purchase_from_a.picking_ids.with_company(self.company_b).button_validate()

        # Send lot to Customer
        self.assertEqual(sale_to_customer.picking_ids.state, 'assigned')
        self.assertEqual(sale_to_customer.picking_ids.move_ids.lot_ids, lot)
        sale_to_customer.picking_ids.with_company(self.company_b).button_validate()

        customer_location = self.env.ref('stock.stock_location_customers')
        self.assertEqual(self.env['stock.quant']._get_available_quantity(product, interco_location, lot), 0)
        self.assertEqual(self.env['stock.quant']._get_available_quantity(product, customer_location, lot), 1)

    def test_08_dropship_inter_company_vendor_to_customer(self):
        try:
            dropship_route = self.env.ref('stock_dropshipping.route_drop_shipping')
        except ValueError:
            self.skipTest('This test requires the following module: stock_dropshipping')

        self.env.user.group_ids |= self.env.ref('stock.group_production_lot')
        (self.company_a | self.company_b).write({
            'intercompany_generate_sales_orders': True,
            'intercompany_generate_purchase_orders': True,
            'intercompany_sync_delivery_receipt': True,
        })
        vendor, customer = self.env['res.partner'].create([{
            'name': name,
        } for name in ['Vendor', 'Customer']])

        product = self.env['product.product'].create({
            'is_storable': True,
            'tracking': 'serial',
            'name': 'Cross Serial',
            'company_id': False,
            'seller_ids': [
                Command.create({'partner_id': vendor.id, 'company_id': self.company_a.id}),
                Command.create({'partner_id': self.company_a.partner_id.id, 'company_id': self.company_b.id}),
            ],
            'route_ids': [
                Command.link(dropship_route.id),
            ]
        })

        # Create a sale order from Company B to the customer
        with Form(self.env['sale.order'].with_company(self.company_b)) as sale_form:
            sale_form.partner_id = customer
            with sale_form.order_line.new() as line:
                line.product_id = product
                line.product_uom_qty = 1
            sale_to_customer = sale_form.save()
        sale_to_customer.with_company(self.company_b).action_confirm()
        self.assertEqual(sale_to_customer.purchase_order_count, 1)
        purchase_from_a = sale_to_customer._get_purchase_orders()
        self.assertEqual(purchase_from_a.partner_id, self.company_a.partner_id)
        purchase_from_a.with_company(self.company_b).button_confirm()
        self.assertEqual(sale_to_customer.dropship_picking_count, 1)
        self.assertEqual(purchase_from_a.dropship_picking_count, 1)

        # Company A side.
        sale_to_b = self.env['sale.order'].with_company(self.company_a).search([('client_order_ref', '=', purchase_from_a.name)], limit=1)
        sale_to_b.with_company(self.company_a).action_confirm()
        self.assertEqual(sale_to_b.purchase_order_count, 1)
        purchase_from_vendor = sale_to_b._get_purchase_orders()
        purchase_from_vendor.button_confirm()
        self.assertEqual(sale_to_b.dropship_picking_count, 1)
        self.assertEqual(purchase_from_vendor.dropship_picking_count, 1)
        dropship_from_vendor = purchase_from_vendor.picking_ids

        # Dropship lot from vendor
        lot = self.env['stock.lot'].create({'name': 'lot', 'product_id': product.id})
        with Form(dropship_from_vendor) as receipt_form:
            with receipt_form.move_ids.edit(0) as move_form:
                move_form.lot_ids = lot
                move_form.picked = True
            dropship_from_vendor = receipt_form.save()
        dropship_from_vendor.button_validate()

        interco_location = self.env.ref('stock.stock_location_inter_company')
        self.assertEqual(sale_to_b.picking_ids.state, 'done')
        self.assertEqual(sale_to_b.picking_ids.location_dest_id, interco_location)

        # Lot should be preset from Company A
        self.assertEqual(purchase_from_a.picking_ids.move_ids.lot_ids, lot)
        self.assertEqual(purchase_from_a.picking_ids.location_id, interco_location)

    def test_09_dropship_inter_company_other_company_to_customer(self):
        if self.env['ir.module.module']._get('stock_dropshipping').state != 'installed':
            self.skipTest('This test requires the following module: stock_dropshipping')

        dropship_type = self.env['stock.picking.type'].search([('code', '=', 'dropship'), ('company_id', '=', self.company_b.id)])
        (self.company_a | self.company_b).write({
            'intercompany_generate_sales_orders': True,
            'intercompany_generate_purchase_orders': True,
            'intercompany_sync_delivery_receipt': True,
        })
        vendor, customer = self.env['res.partner'].create([{
            'name': name,
        } for name in ['Vendor', 'Customer']])
        # Avoids issue if mrp_subcontracting is already installed, as there will be two dropships per company, customer & subcontractor
        dropship_type = dropship_type.filtered(lambda pt: pt.default_location_dest_id == customer.property_stock_customer)

        dropship_A2B = self.env['stock.route'].create({
            'name': 'Dropship A -> B',
            'company_id': self.company_b.id,
            'product_selectable': True,
            'rule_ids': [Command.create({
                'name': 'Vendor -> Customers',
                'action': 'buy',
                'picking_type_id': dropship_type.id,
                'location_dest_id': customer.property_stock_customer.id,
                'company_id': self.company_b.id,
            })],
        })
        product = self.env['product.product'].create({
            'is_storable': True,
            'tracking': 'serial',
            'name': 'Cross Serial',
            'company_id': False,
            'seller_ids': [
                Command.create({'partner_id': vendor.id, 'company_id': self.company_a.id}),
                Command.create({'partner_id': self.company_a.partner_id.id, 'company_id': self.company_b.id}),
            ],
            'route_ids': [
                Command.link(dropship_A2B.id),
            ]
        })
        lot = self.env['stock.lot'].create({'name': 'lot', 'product_id': product.id})
        warehouse_a = self.env['stock.warehouse'].search([('company_id', '=', self.company_a.id)], limit=1)
        self.env['stock.quant']._update_available_quantity(product, warehouse_a.lot_stock_id, 1, lot_id=lot)

        # Create a sale order from Company B to the customer
        with Form(self.env['sale.order'].with_company(self.company_b)) as sale_form:
            sale_form.partner_id = customer
            with sale_form.order_line.new() as line:
                line.product_id = product
                line.product_uom_qty = 1
            sale_to_customer = sale_form.save()
        sale_to_customer.with_company(self.company_b).action_confirm()
        self.assertEqual(sale_to_customer.purchase_order_count, 1)
        purchase_from_a = sale_to_customer._get_purchase_orders()
        self.assertEqual(purchase_from_a.partner_id, self.company_a.partner_id)
        purchase_from_a.with_company(self.company_b).button_confirm()

        # Company A side, deliver lot to Company B
        sale_to_b = self.env['sale.order'].with_company(self.company_a).search([('client_order_ref', '=', purchase_from_a.name)], limit=1)
        sale_to_b.with_company(self.company_a).action_confirm()
        interco_location = self.env.ref('stock.stock_location_inter_company')
        self.assertEqual(sale_to_b.picking_ids.state, 'assigned')
        self.assertEqual(sale_to_b.picking_ids.location_dest_id, interco_location)
        sale_to_b.with_company(self.company_a).picking_ids.button_validate()

        # Lot should be preset from Company A
        self.assertEqual(purchase_from_a.picking_ids.move_ids.lot_ids, lot)
        self.assertEqual(purchase_from_a.picking_ids.location_id, interco_location)

    def test_10_dropship_chain_middle_company_delivered_qty(self):
        """ Vendor -> C -> B -> A -> Customer, dropshipped at each step: B's transit to transit
        dropship delivers its sale order, returning it brings the delivered quantity back to 0 and
        returning that return delivers it again.
        """
        try:
            dropship_route = self.env.ref('stock_dropshipping.route_drop_shipping')
        except ValueError:
            self.skipTest('This test requires the following module: stock_dropshipping')

        company_c = self.setup_other_company(name='Test company 3')['company']
        (self.company_b | company_c).write({
            'intercompany_generate_sales_orders': True,
            'intercompany_sync_delivery_receipt': True,
        })
        self.company_a.intercompany_sync_delivery_receipt = False
        vendor, customer = self.env['res.partner'].create([{'name': name} for name in ['Vendor', 'Customer']])
        product = self.env['product.product'].create({
            'name': 'Chain Product',
            'is_storable': True,
            'route_ids': [Command.link(dropship_route.id)],
            'seller_ids': [
                Command.create({'partner_id': self.company_b.partner_id.id, 'company_id': self.company_a.id}),
                Command.create({'partner_id': company_c.partner_id.id, 'company_id': self.company_b.id}),
                Command.create({'partner_id': vendor.id, 'company_id': company_c.id}),
            ],
        })

        sale_to_customer = self.env['sale.order'].with_company(self.company_a).create({
            'partner_id': customer.id,
            'order_line': [Command.create({'product_id': product.id})],
        })
        sale_to_customer.action_confirm()
        purchase_from_b = self.env['purchase.order'].search([('order_line.product_id', '=', product.id), ('company_id', '=', self.company_a.id)])
        purchase_from_b.button_confirm()
        sale_to_a = self.env['sale.order'].with_company(self.company_b).search([('auto_purchase_order_id', '=', purchase_from_b.id)])
        sale_to_a.action_confirm()
        purchase_from_c = self.env['purchase.order'].search([('order_line.product_id', '=', product.id), ('company_id', '=', self.company_b.id)])
        purchase_from_c.button_confirm()
        sale_to_b = self.env['sale.order'].with_company(company_c).search([('auto_purchase_order_id', '=', purchase_from_c.id)])
        sale_to_b.action_confirm()
        purchase_from_vendor = self.env['purchase.order'].search([('order_line.product_id', '=', product.id), ('company_id', '=', company_c.id)])
        purchase_from_vendor.button_confirm()
        purchase_from_vendor.picking_ids.button_validate()

        dropship_b = purchase_from_c.picking_ids
        dropship_b.button_validate()
        self.assertEqual(sale_to_a.order_line.qty_delivered, 1)

        return_picking = self.env['stock.picking'].browse(dropship_b.action_return()['res_id'])
        return_picking.action_return_all()
        return_picking.button_validate()
        self.assertEqual(sale_to_a.order_line.qty_delivered, 0)

        return_of_return = self.env['stock.picking'].browse(return_picking.action_return()['res_id'])
        return_of_return.action_return_all()
        return_of_return.button_validate()
        self.assertEqual(sale_to_a.order_line.qty_delivered, 1)

    def test_11_intercompany_receipt_accumulates_split_delivery(self):
        """ A contact of company B buys the same product on two lines (24 and 6 units) from
        company A. Company A ships one dozen of the first line, then a backorder in units with
        the rest of the first line and the whole second line. Each receipt move of company B
        reaches the quantity of its own sale line, in units. """
        self.company_b.write({
            'intercompany_generate_purchase_orders': True,
            'intercompany_sync_delivery_receipt': True,
            'intercompany_document_state': 'posted',  # Needed to create the receipt
        })
        product = self.env['product.product'].create({
            'name': 'Accumulator',
            'is_storable': True,
        })
        buyer_b = self.env['res.partner'].create({
            'name': 'Buyer B',
            'parent_id': self.company_b.partner_id.id,
        })
        warehouse_a = self.env['stock.warehouse'].search([('company_id', '=', self.company_a.id)], limit=1)
        self.env['stock.quant']._update_available_quantity(product, warehouse_a.lot_stock_id, 30)

        sale_order = self.env['sale.order'].with_company(self.company_a).create({
            'partner_id': buyer_b.id,
            'order_line': [
                Command.create({'product_id': product.id, 'product_uom_qty': 24}),
                Command.create({'product_id': product.id, 'product_uom_qty': 6}),
            ],
        })
        sale_order.action_confirm()
        receipt = self.env['purchase.order'].sudo().search(
            [('name', '=', sale_order.client_order_ref), ('company_id', '=', self.company_b.id)]).picking_ids

        line_1, line_2 = sale_order.order_line
        line_1.move_ids.move_line_ids.uom_id = self.env.ref('uom.product_uom_dozen')
        line_1.move_ids.move_line_ids.quantity = 1
        line_2.move_ids.quantity = 0
        delivery = sale_order.picking_ids
        action = delivery.button_validate()
        Form(self.env['stock.backorder.confirmation'].with_context(action['context'])).save().process()

        backorder = delivery.backorder_ids
        (backorder.move_ids & line_1.move_ids).quantity = 12
        backorder.button_validate()

        self.assertRecordValues(receipt.move_ids, [{'quantity': 24.0}, {'quantity': 6.0}])

    def test_12_intercompany_receipt_resupply_from_other_warehouse(self):
        """ Company A sells 3 units from a warehouse holding only 1, resupplied from a
        second warehouse for the missing 2. Confirming the sale creates an internal
        resupply transfer alongside the delivery, and only the delivery into the
        inter-company transit feeds company B's receipt, which reaches the full 3. """
        self.company_b.write({
            'intercompany_generate_purchase_orders': True,
            'intercompany_sync_delivery_receipt': True,
            'intercompany_document_state': 'posted',  # Needed to create the receipt
        })
        warehouse_a = self.env['stock.warehouse'].search([('company_id', '=', self.company_a.id)], limit=1)
        wh2 = self.env['stock.warehouse'].sudo().create({
            'name': 'Second WH', 'code': 'WH2A', 'company_id': self.company_a.id,
        })
        warehouse_a.sudo().resupply_wh_ids = [Command.link(wh2.id)]
        resupply_route = warehouse_a.resupply_route_ids
        resupply_route.rule_ids.filtered(
            lambda r: r.location_dest_id == warehouse_a.lot_stock_id).sudo().procure_method = 'make_to_order'
        # Deliver from WH1's own stock first and resupply only the shortfall from WH2
        warehouse_a.delivery_route_id.rule_ids.sudo().procure_method = 'mts_else_mto'
        product = self.env['product.product'].create({
            'name': 'Resupplied',
            'is_storable': True,
            'route_ids': [Command.link(resupply_route.id)],
        })
        self.env['stock.quant']._update_available_quantity(product, warehouse_a.lot_stock_id, 1)
        self.env['stock.quant']._update_available_quantity(product, wh2.lot_stock_id, 2)

        sale_order = self.env['sale.order'].with_company(self.company_a).create({
            'partner_id': self.company_b.partner_id.id,
            'warehouse_id': warehouse_a.id,
            'order_line': [Command.create({'product_id': product.id, 'product_uom_qty': 3})],
        })
        sale_order.action_confirm()
        receipt = self.env['purchase.order'].sudo().search(
            [('name', '=', sale_order.client_order_ref), ('company_id', '=', self.company_b.id)]).picking_ids

        interco_transit = self.env.ref('stock.stock_location_inter_company')
        company_a_pickings = self.env['stock.move'].with_company(self.company_a).search(
            [('product_id', '=', product.id), ('company_id', '=', self.company_a.id)]).picking_id
        resupply_out = company_a_pickings.filtered(lambda p: p.location_id == wh2.lot_stock_id)
        resupply_in = company_a_pickings.filtered(lambda p: p.location_dest_id == warehouse_a.lot_stock_id)
        delivery = company_a_pickings.filtered(lambda p: p.location_dest_id == interco_transit)

        resupply_out.button_validate()
        resupply_in.button_validate()
        self.assertEqual(sum(receipt.move_ids.mapped('quantity')), 0.0)

        delivery.action_assign()
        delivery.button_validate()
        self.assertEqual(sum(receipt.move_ids.mapped('quantity')), 3.0)

    def test_13_intercompany_receipt_exchange_of_dropship_return(self):
        """ Company B sells to company C a product it dropships from company A. Company B
        validates the dropship, returns it, then exchanges that return. Company C's receipt
        follows each shipment: 1 unit, then 0, then 1 again. """
        if self.env['ir.module.module']._get('stock_dropshipping').state != 'installed':
            self.skipTest('This test requires the following module: stock_dropshipping')

        company_c = self.setup_other_company(name='Test company 3')['company']
        self.company_a.intercompany_generate_sales_orders = True
        self.company_b.intercompany_sync_delivery_receipt = True
        company_c.write({
            'intercompany_generate_purchase_orders': True,
            'intercompany_sync_delivery_receipt': True,
            'intercompany_document_state': 'posted',  # Needed to create the receipt
        })
        interco_location = self.env.ref('stock.stock_location_inter_company')
        dropship_type = self.env['stock.picking.type'].search([('code', '=', 'dropship'), ('company_id', '=', self.company_b.id)])
        # Avoids issue if mrp_subcontracting is already installed, as there will be two dropships per company, customer & subcontractor
        dropship_type = dropship_type.filtered(lambda pt: pt.default_location_dest_id == self.env.ref('stock.stock_location_customers'))
        dropship_A2C = self.env['stock.route'].create({
            'name': 'Dropship A -> C',
            'company_id': self.company_b.id,
            'rule_ids': [Command.create({
                'name': 'Company A -> Company C',
                'action': 'buy',
                'picking_type_id': dropship_type.id,
                'location_dest_id': interco_location.id,
                'company_id': self.company_b.id,
            })],
        })
        product = self.env['product.product'].create({
            'name': 'Dropshipped',
            'is_storable': True,
            'seller_ids': [Command.create({'partner_id': self.company_a.partner_id.id, 'company_id': self.company_b.id})],
            'route_ids': [Command.link(dropship_A2C.id)],
        })
        stock_location_a = self.env['stock.warehouse'].search([('company_id', '=', self.company_a.id)], limit=1).lot_stock_id
        self.env['stock.quant']._update_available_quantity(product, stock_location_a, 1)

        sale_to_c = self.env['sale.order'].with_company(self.company_b).create({
            'partner_id': company_c.partner_id.id,
            'order_line': [Command.create({'product_id': product.id, 'product_uom_qty': 1})],
        })
        sale_to_c.action_confirm()
        receipt = self.env['purchase.order'].sudo().search(
            [('name', '=', sale_to_c.client_order_ref), ('company_id', '=', company_c.id)]).picking_ids
        purchase_from_a = self.env['purchase.order'].search([('origin', '=', sale_to_c.name), ('company_id', '=', self.company_b.id)])
        purchase_from_a.button_confirm()
        sale_to_b = self.env['sale.order'].with_company(self.company_a).search([('client_order_ref', '=', purchase_from_a.name)], limit=1)
        sale_to_b.action_confirm()
        sale_to_b.picking_ids.button_validate()

        dropship = purchase_from_a.picking_ids
        self.assertEqual((dropship.location_id, dropship.location_dest_id), (interco_location, interco_location))
        dropship.button_validate()
        self.assertEqual(receipt.move_ids.quantity, 1.0)

        return_picking = self.env['stock.picking'].browse(dropship.with_company(self.company_b).action_return()['res_id'])
        return_picking.action_return_all()
        return_picking.button_validate()
        self.assertEqual(receipt.move_ids.quantity, 0.0)

        exchange = self.env['stock.picking'].browse(return_picking.with_company(self.company_b).action_exchange()['res_id'])
        self.assertEqual(exchange.move_ids.quantity, 1.0)
        exchange.button_validate()
        self.assertEqual(receipt.move_ids.quantity, 1.0)

    def test_14_intercompany_receipt_after_receipt_return(self):
        """ Company A ships 1 of 2 units to company B, which receives and returns it, and
        company A receives it back. Company B's receipt backorder expects the unit company A
        ships again. """
        self.company_b.write({
            'intercompany_generate_purchase_orders': True,
            'intercompany_sync_delivery_receipt': True,
            'intercompany_document_state': 'posted',  # Needed to create the receipt
        })
        product = self.env['product.product'].create({
            'name': 'Returned',
            'is_storable': True,
        })
        warehouse_a = self.env['stock.warehouse'].search([('company_id', '=', self.company_a.id)], limit=1)
        self.env['stock.quant']._update_available_quantity(product, warehouse_a.lot_stock_id, 2)
        sale_order = self.env['sale.order'].with_company(self.company_a).create({
            'partner_id': self.company_b.partner_id.id,
            'order_line': [Command.create({'product_id': product.id, 'product_uom_qty': 2})],
        })
        sale_order.action_confirm()
        receipt = self.env['purchase.order'].sudo().search(
            [('name', '=', sale_order.client_order_ref), ('company_id', '=', self.company_b.id)]).picking_ids

        delivery = sale_order.picking_ids
        delivery.move_ids.quantity = 1
        Form.from_action(self.env, delivery.button_validate()).save().process()
        Form.from_action(self.env, receipt.with_company(self.company_b).button_validate()).save().process()

        for picking, company in ((receipt, self.company_b), (delivery, self.company_a)):
            return_picking = self.env['stock.picking'].browse(picking.with_company(company).action_return()['res_id'])
            return_picking.action_return_all()
            return_picking.button_validate()

        delivery.backorder_ids.move_ids.quantity = 1
        delivery.backorder_ids.button_validate()
        self.assertRecordValues(receipt.backorder_ids.move_ids, [{'quantity': 1.0}])

    def test_15_intercompany_receipt_lots_split(self):
        """ Company A ships 2 units of LOT-1 and 3 units of LOT-2 to company B. Company B's
        receipt expects each lot with its own quantity. """
        self.company_b.write({
            'intercompany_generate_purchase_orders': True,
            'intercompany_sync_delivery_receipt': True,
            'intercompany_document_state': 'posted',  # Needed to create the receipt
        })
        product = self.env['product.product'].create({
            'name': 'Lot Tracked',
            'is_storable': True,
            'tracking': 'lot',
        })
        stock_location_a = self.env['stock.warehouse'].search([('company_id', '=', self.company_a.id)], limit=1).lot_stock_id
        lot_1, lot_2 = self.env['stock.lot'].with_company(self.company_a).create([
            {'name': 'LOT-1', 'product_id': product.id},
            {'name': 'LOT-2', 'product_id': product.id},
        ])
        self.env['stock.quant']._update_available_quantity(product, stock_location_a, 2, lot_id=lot_1)
        self.env['stock.quant']._update_available_quantity(product, stock_location_a, 3, lot_id=lot_2)
        sale_order = self.env['sale.order'].with_company(self.company_a).create({
            'partner_id': self.company_b.partner_id.id,
            'order_line': [Command.create({'product_id': product.id, 'product_uom_qty': 5})],
        })
        sale_order.action_confirm()
        receipt = self.env['purchase.order'].sudo().search(
            [('name', '=', sale_order.client_order_ref), ('company_id', '=', self.company_b.id)]).picking_ids

        sale_order.picking_ids.button_validate()
        self.assertRecordValues(receipt.move_line_ids, [
            {'lot_name': 'LOT-1', 'quantity': 2.0},
            {'lot_name': 'LOT-2', 'quantity': 3.0},
        ])
