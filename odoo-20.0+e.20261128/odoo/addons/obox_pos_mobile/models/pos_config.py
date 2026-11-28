from odoo import api, models


class PosConfig(models.Model):
    _inherit = "pos.config"

    def _get_mobile_station_device(self):
        device = super()._get_mobile_station_device()
        printers = self.preparation_printer_ids if device["use_type"] == "preparation" else self.receipt_printer_ids
        linked = printers.obox_device_id
        if box_id := self.env.context.get("mobile_obox_id"):
            linked = linked.filtered(lambda d: d.obox_id.id == box_id)
        return {
            **device,
            "obox_linked": linked.mapped("identifier"),
            "obox_link_url": f"/obox/pos/{self.id}/link_device",
        }

    @api.model
    def _get_mobile_obox_state(self):
        return {"state": "ready" if self.env["obox.obox"].has_access("create") else "not_allowed"}
