# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import models


class MrpProductionBackorder(models.TransientModel):
    _inherit = 'mrp.production.backorder'

    def action_backorder(self):
        res = super().action_backorder()
        if self.env.context.get('barcode_view', False):
            if isinstance(res, dict) and res.get('tag') == 'do_multi_print':
                # Keep the reports to print but don't redirect to the backend.
                res['params']['anotherAction'] = {'type': 'ir.actions.act_window_close'}
                return res
            return True
        return res
