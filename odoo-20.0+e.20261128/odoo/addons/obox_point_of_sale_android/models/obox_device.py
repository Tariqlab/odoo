from odoo import models


class OboxDevice(models.Model):
    _inherit = "obox.device"

    def write(self, vals):
        res = super().write(vals)
        if "identifier" in vals:
            self.obox_id._update_pos_printer_addresses()
        return res
