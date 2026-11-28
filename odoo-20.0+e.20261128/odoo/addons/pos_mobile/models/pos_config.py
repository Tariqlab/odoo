from odoo import api, models


class PosConfig(models.Model):
    _inherit = "pos.config"

    @api.model
    def _get_mobile_stations(self):
        stations = []
        if self.has_access("read"):
            stations += [config._get_mobile_station() for config in self.search([], order="name")]
        displays = self.env["pos.prep.display"]
        if displays.has_access("read"):
            stations += displays.search([], order="name")._get_mobile_display_stations()
        return stations

    def _get_mobile_station(self):
        self.ensure_one()
        return {
            "name": self.name,
            "label": self.env._("Point of Sale"),
            "url": f"{self.get_base_url()}/pos/ui/{self.id}",
            "model": self._name,
            "id": self.id,
            "devices": [self._get_mobile_station_device()],
        }

    def _get_mobile_station_device(self):
        return {
            "type": "printer",
            "use_type": "receipt",
            "label": self.env._("Receipt Printer"),
            "options": self._get_mobile_station_device_options(),
        }

    def _get_mobile_station_device_options(self):
        paper_size = self.env["pos.printer"]._fields["paper_size"]
        return [{
            "name": "paper_size",
            "label": paper_size._description_string(self.env),
            "choices": [
                {"value": "80", "label": "80 mm"},
                {"value": "58", "label": "58 mm", "handheld": True},
            ],
        }]

    @api.model
    def _get_mobile_obox_state(self):
        state = {"state": "not_installed"}
        module = self.env.ref("base.module_obox", raise_if_not_found=False)
        if module and self.env.user.has_group("base.group_system"):
            state["install_url"] = f"{self.get_base_url()}/odoo/action-base.open_module_tree/{module.id}"
        return state
