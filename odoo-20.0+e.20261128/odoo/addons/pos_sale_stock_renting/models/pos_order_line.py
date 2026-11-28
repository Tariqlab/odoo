# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import models


class PosOrderLine(models.Model):
    _inherit = 'pos.order.line'

    def _get_qty_to_move(self):
        # A rental only ships what was not picked up through the rental order yet
        sale_line = (self.sale_order_line_id or self.refunded_orderline_id.sale_order_line_id).sudo()
        if not sale_line.is_rental or sale_line.product_id.type != 'consu':
            return super()._get_qty_to_move()
        return sale_line._get_pos_rental_qties_to_move().get(self, self.qty)
