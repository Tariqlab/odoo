from odoo.tests import tagged
from odoo.tests.common import JsonRpcException
from odoo.tools import mute_logger

from odoo.addons.point_of_sale.tests.test_frontend import TestPointOfSaleHttpCommon


@tagged("post_install", "-at_install")
class TestOboxKioskStations(TestPointOfSaleHttpCommon):
    def test_an_anonymous_obox_with_its_token_gets_the_kiosk(self):
        self.main_pos_config.self_ordering_mode = "kiosk"
        self.env["obox.obox"]._pair_serial_number("KIOSK-01", "secret")

        stations = self.make_jsonrpc_request("/mobile/stations", {"serial_number": "KIOSK-01", "token": "secret"})["stations"]

        kiosk = next(s for s in stations if s["name"] == self.main_pos_config.name)
        self.assertEqual(kiosk["url"], self.main_pos_config.get_kiosk_url())

    def test_an_anonymous_obox_with_a_wrong_token_gets_no_kiosk(self):
        self.main_pos_config.self_ordering_mode = "kiosk"
        self.env["obox.obox"]._pair_serial_number("KIOSK-01", "secret")

        with self.assertRaises(JsonRpcException), mute_logger("odoo.http"):
            self.make_jsonrpc_request("/mobile/stations", {"serial_number": "KIOSK-01", "token": "wrong"})
