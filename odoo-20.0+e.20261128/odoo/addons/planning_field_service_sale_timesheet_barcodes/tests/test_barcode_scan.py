from odoo.addons.planning_field_service_sale_timesheet.tests.common import TestPlanningFieldServiceSaleTimesheetCommon


class TestBarcodeScan(TestPlanningFieldServiceSaleTimesheetCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.intervention.state = '3_in_progress'
        dozen = cls.env.ref('uom.product_uom_dozen')
        cls.material, cls.not_material = cls.env['product.product'].create([{
            'name': 'Material',
            'barcode': 'MATERIAL',
        }, {
            'name': 'Not a material',
            'sale_ok': False,
            'barcode': 'NOT_MATERIAL',
        }])
        cls.env['product.uom'].create([{
            'barcode': 'MATERIAL_DOZEN',
            'product_id': cls.material.id,
            'uom_id': dozen.id,
        }, {
            'barcode': 'NOT_MATERIAL_DOZEN',
            'product_id': cls.not_material.id,
            'uom_id': dozen.id,
        }])

    def _scan(self, barcode, section_id=False):
        return self.intervention.with_user(self.george_user).with_context(
            intervention_id=self.intervention.id,
            section_id=section_id,
        ).action_fsm_add_product_from_barcode(barcode)

    def _material_lines(self):
        return self.intervention.sale_order_id.order_line.filtered(lambda sol: sol.product_id == self.material)

    def test_scan_product_and_packaging_barcodes(self):
        res = self._scan('MATERIAL')
        self.assertEqual(res['type'], 'success')
        self.assertEqual(res['product_id'], self.material.id)
        self.assertEqual(res['quantity'], 1)
        self.assertEqual(res['subtotal_delta'], 0, "Technicians without sales rights don't see prices")
        self.assertEqual(self._material_lines().product_uom_qty, 1)

        res = self._scan('MATERIAL')
        self.assertEqual(res['quantity'], 2)
        self.assertEqual(len(self._material_lines()), 1, "Scanning again should increment the existing line")
        self.assertEqual(self._material_lines().product_uom_qty, 2)

        res = self._scan('MATERIAL_DOZEN')
        self.assertEqual(res['type'], 'success')
        self.assertEqual(res['product_id'], self.material.id)
        self.assertEqual(res['quantity'], 14, "A dozen packaging should add 12 units")
        self.assertEqual(len(self._material_lines()), 1, "The packaging should add to the existing line")
        self.assertEqual(self._material_lines().product_uom_qty, 14)

    def test_scan_unmatched_barcode(self):
        for barcode in ('UNKNOWN', 'NOT_MATERIAL', 'NOT_MATERIAL_DOZEN'):
            with self.subTest(barcode=barcode):
                res = self._scan(barcode)
                self.assertEqual(res['type'], 'warning')
                self.assertIn('No product matches', res['message'])
        self.assertFalse(self.intervention.sale_order_id, "No sale order should be created")

    def test_scan_on_locked_sale_order(self):
        self.intervention._ensure_sale_order_set().action_lock()

        res = self._scan('MATERIAL')
        self.assertEqual(res['type'], 'warning')
        self.assertIn("can't edit this product", res['message'])
        self.assertFalse(self._material_lines())

    def test_scan_only_updates_selected_section(self):
        sale_order = self.intervention._ensure_sale_order_set()
        section_a, line_a, _section_b, line_b = self.env['sale.order.line'].create([
            {'order_id': sale_order.id, 'display_type': 'line_section', 'name': 'Section A', 'sequence': 10},
            {'order_id': sale_order.id, 'product_id': self.material.id, 'product_uom_qty': 2, 'sequence': 11, 'planning_slot_id': self.intervention.id},
            {'order_id': sale_order.id, 'display_type': 'line_section', 'name': 'Section B', 'sequence': 20},
            {'order_id': sale_order.id, 'product_id': self.material.id, 'product_uom_qty': 2, 'sequence': 21, 'planning_slot_id': self.intervention.id},
        ])

        res = self._scan('MATERIAL', section_id=section_a.id)
        self.assertEqual(res['quantity'], 3)
        self.assertEqual(line_a.product_uom_qty, 3)
        self.assertEqual(line_b.product_uom_qty, 2, "Lines of another section should be left untouched")

        res = self._scan('MATERIAL')
        self.assertEqual(res['quantity'], 1, "Lines inside sections should not count outside of them")
        new_line = self._material_lines() - line_a - line_b
        self.assertEqual(new_line.product_uom_qty, 1)
        self.assertFalse(new_line.parent_id, "The new line should not belong to any section")
        self.assertEqual((line_a.product_uom_qty, line_b.product_uom_qty), (3, 2))
