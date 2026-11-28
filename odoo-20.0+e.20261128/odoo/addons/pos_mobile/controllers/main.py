from odoo import http
from odoo.exceptions import AccessDenied
from odoo.http import request


class MobileStationsController(http.Controller):
    @http.route("/mobile/stations", type="jsonrpc", auth="public", readonly=True)
    def mobile_stations(self, lang=None, **kwargs):
        configs = self._check_mobile_stations_access(**kwargs)
        if code := request.env["res.lang"]._get_code(lang):
            configs = configs.with_context(lang=code)
        stations = sorted(configs._get_mobile_stations(), key=lambda station: station.get("type") == "kiosk")
        user = request.env.user
        if user._is_public():
            return {"user": None, "stations": stations}
        return {
            "user": {"id": user.id, "name": user.name},
            "stations": stations,
            "obox": request.env["pos.config"]._get_mobile_obox_state(),
        }

    def _check_mobile_stations_access(self, **kwargs):
        if request.env.user._is_public():
            raise AccessDenied()
        return request.env["pos.config"]
