from werkzeug.exceptions import NotFound

from odoo import http
from odoo.http import request

from odoo.addons.obox.controllers.main import _check_obox_access
from odoo.addons.pos_mobile.controllers.main import MobileStationsController


def _check_active_obox(serial_number, token):
    box = _check_obox_access(serial_number, token)
    if not box.active:
        raise NotFound()
    return box


class OboxMobileStationsController(MobileStationsController):
    @http.route("/obox/pos/<int:config_id>/link_device", type="jsonrpc", auth="public")
    def obox_pos_link_device(self, config_id, serial_number, token, identifier, device_type, use_type, paper_size=None, **kwargs):
        box = _check_active_obox(serial_number, token)
        device = box.device_ids.filtered(lambda d: d.type == device_type and d.identifier == identifier)
        config = box._search_obox_pos_configs([("id", "=", config_id)])
        if not (device and config):
            return False
        existed = bool(box._get_obox_pos_printer(device, use_type))
        return box._link_obox_device(config, device, use_type, paper_size) and {"already_exists": existed}

    def _check_mobile_stations_access(self, serial_number=None, token=None, **kwargs):
        if not serial_number:
            return super()._check_mobile_stations_access(**kwargs)
        box = _check_active_obox(serial_number, token)
        return request.env["pos.config"].with_context(mobile_obox_id=box.id).sudo()
