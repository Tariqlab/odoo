# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import models


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    def _prepare_qty_delivered(self):
        """This contains a duplicate of the sale_stock_renting and pos_sale logic.
           This is required because the value written in pos_sale would be overwritten
           by the sale_stock_renting logic. Doing this here make sure that the PoS value
           is no erased because it's the last one written.
        """
        delivered_qties = super()._prepare_qty_delivered()

        if not self.with_context(skip_pos_rental_pickings_check=True)._are_rental_pickings_enabled():
            return delivered_qties

        for line in self:
            if line.is_rental and line.product_id.type == 'consu':
                delivered_qties[line] = line._get_rental_picked_up_qty()
                pos_lines = line.pos_order_line_ids | line.pos_order_line_ids.refund_orderline_ids
                if all(picking.state == 'done' for picking in pos_lines.order_id.picking_ids) and line.product_id.type != 'service':
                    delivered_qties[line] += sum((self._convert_qty(line, qty, 'p2s') for qty in line._get_pos_rental_qties_to_move().values()), 0)
        return delivered_qties

    def _get_rental_picked_up_qty(self):
        self.ensure_one()
        outgoing_moves, _ = self.with_context(skip_pos_rental_pickings_check=True)._get_outgoing_incoming_moves()
        return sum(
            move.uom_id._compute_quantity(move.quantity, self.product_uom_id, rounding_method='HALF-UP')
            for move in outgoing_moves if move.state == 'done'
        )

    def _get_pos_rental_qties_to_move(self):
        """Quantity each PoS line of this rental takes out of the stock, in PoS line order: what was
        picked up through the rental order is not delivered again, and a refund only gives back what its
        refunded line delivered."""
        self.ensure_one()
        pos_lines = self.pos_order_line_ids | self.pos_order_line_ids.refund_orderline_ids
        qty_left = self._convert_qty(self, self.product_uom_qty - self._get_rental_picked_up_qty(), 's2p')
        qties = {}
        for pos_line in pos_lines.sorted('id'):
            if pos_line.qty < 0:
                qties[pos_line] = max(pos_line.qty, -qties.get(pos_line.refunded_orderline_id, 0))
            else:
                qties[pos_line] = min(pos_line.qty, max(qty_left, 0))
            if pos_line.order_id.state not in ['cancel', 'draft']:
                qty_left -= qties[pos_line]
        return qties

    def _are_rental_pickings_enabled(self):
        if super()._are_rental_pickings_enabled():
            return True
        if not self.env.context.get('skip_pos_rental_pickings_check'):
            return False
        return any(line.sudo().pos_order_line_ids for line in self)
