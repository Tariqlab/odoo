from odoo import models


class PosPrepDisplay(models.Model):
    _inherit = "pos.prep.display"

    def _get_mobile_display_stations(self):
        stations = super()._get_mobile_display_stations()
        if not hasattr(self, "open_customer_display"):
            return stations
        return stations + [{
            "name": display.name,
            "label": self.env._("Order Status Screen"),
            "type": "kiosk",
            "url": display.get_base_url() + display.open_customer_display()["url"],
        } for display in self]
