from odoo import models


class PosPrepDisplay(models.Model):
    _inherit = "pos.prep.display"

    def _get_mobile_display_stations(self):
        return [{
            "name": display.name,
            "label": self.env._("Preparation Screen"),
            "url": display.get_base_url() + display.open_ui()["url"],
        } for display in self]
