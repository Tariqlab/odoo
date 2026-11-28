from odoo.tests import tagged
from odoo.tests.common import JsonRpcException
from odoo.tools import mute_logger

from odoo.addons.point_of_sale.tests.test_frontend import TestPointOfSaleHttpCommon


@tagged("post_install", "-at_install")
class TestSelfOrderMobileStations(TestPointOfSaleHttpCommon):
    def test_lists_a_kiosk_once_as_a_public_station_after_staff_ones(self):
        self.main_pos_config.self_ordering_mode = "kiosk"
        self.authenticate("pos_user", "pos_user")
        stations = self.make_jsonrpc_request("/mobile/stations", {})["stations"]
        listed = [s for s in stations if s["name"] == self.main_pos_config.name]
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["type"], "kiosk")
        self.assertEqual(listed[0]["url"], self.main_pos_config.get_kiosk_url())
        self.assertEqual((listed[0]["model"], listed[0]["id"]), ("pos.config", self.main_pos_config.id))
        self.assertEqual(stations[-1]["type"], "kiosk")

    def test_an_anonymous_visitor_gets_no_kiosk(self):
        self.main_pos_config.self_ordering_mode = "kiosk"

        with self.assertRaises(JsonRpcException), mute_logger("odoo.http"):
            self.make_jsonrpc_request("/mobile/stations", {})

    def test_lists_a_preparation_display_and_its_order_status_screen(self):
        if not hasattr(self.env["pos.prep.display"], "open_customer_display"):
            self.skipTest("pos_order_tracking_display is not installed")
        display = self.env["pos.prep.display"].create({"name": "Kitchen"})
        self.authenticate("pos_user", "pos_user")
        stations = [s for s in self.make_jsonrpc_request("/mobile/stations", {})["stations"] if s["name"] == "Kitchen"]
        self.assertEqual([s.get("type") for s in stations], [None, "kiosk"])
        self.assertTrue(stations[1]["url"].endswith(f"/pos-order-tracking?access_token={display.access_token}"))
