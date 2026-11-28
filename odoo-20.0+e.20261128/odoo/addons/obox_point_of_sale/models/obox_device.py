from odoo import api, models


class OboxDevice(models.Model):
    _name = "obox.device"
    _inherit = ["obox.device", "pos.load.mixin"]

    @api.model
    def _load_pos_data_fields(self, _config):
        return ["obox_id", "identifier"]

    def write(self, vals):
        if "name" not in vals:
            return super().write(vals)
        printers = self.env["pos.printer"]._get_obox_auto_named_printers(self)
        res = super().write(vals)
        printers.sudo()._update_obox_auto_name()
        return res
