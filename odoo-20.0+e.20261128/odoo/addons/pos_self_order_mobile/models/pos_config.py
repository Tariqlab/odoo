from odoo import models


class PosConfig(models.Model):
    _inherit = "pos.config"

    def action_open_wizard(self):
        result = super().action_open_wizard()
        if result.get("type") != "ir.actions.act_url" or not self.env.context.get("open_in_mobile_kiosk"):
            return result
        return {
            "type": "ir.actions.client",
            "tag": "pos_self_order_mobile.open_kiosk",
            "params": {
                "kiosk_url": result["url"],
                "timezone": self.company_id.tz,
            },
        }

    def _get_mobile_station(self):
        if self.self_ordering_mode != "kiosk":
            return super()._get_mobile_station()
        return {
            **super()._get_mobile_station(),
            "label": self.env._("Self-Order Kiosk"),
            "type": "kiosk",
            "url": self.get_kiosk_url(),
        }
