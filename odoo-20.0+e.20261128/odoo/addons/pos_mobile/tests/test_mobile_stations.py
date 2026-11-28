from odoo.tests import tagged
from odoo.tests.common import JsonRpcException
from odoo.tools import mute_logger

from odoo.addons.point_of_sale.tests.test_frontend import TestPointOfSaleHttpCommon
from odoo.addons.pos_mobile.models.pos_config import PosConfig


@tagged("post_install", "-at_install")
class TestMobileStations(TestPointOfSaleHttpCommon):
    def test_lists_point_of_sale_for_the_signed_in_user(self):
        self.authenticate("pos_user", "pos_user")
        result = self.make_jsonrpc_request("/mobile/stations", {})
        self.assertEqual(result["user"], {"id": self.pos_user.id, "name": self.pos_user.name})
        station = next(s for s in result["stations"] if s["name"] == self.main_pos_config.name)
        self.assertNotIn("type", station)
        self.assertTrue(station["url"].endswith(f"/pos/ui/{self.main_pos_config.id}"))
        self.assertEqual((station["model"], station["id"]), ("pos.config", self.main_pos_config.id))
        device = station["devices"][0]
        self.assertEqual((device["type"], device["use_type"]), ("printer", "receipt"))
        option = device["options"][0]
        self.assertEqual(option["name"], "paper_size")
        self.assertEqual([(c["value"], c.get("handheld", False)) for c in option["choices"]], [("80", False), ("58", True)])

    def test_an_administrator_is_sent_to_the_obox_module_to_use_printers(self):
        module = self.env.ref("base.module_obox", raise_if_not_found=False)
        if not module:
            self.skipTest("the Obox module is not available")

        obox = PosConfig._get_mobile_obox_state(self.env["pos.config"].with_user(self.env.ref("base.user_admin")))

        self.assertEqual(obox["state"], "not_installed")
        self.assertTrue(obox["install_url"].endswith(f"/odoo/action-base.open_module_tree/{module.id}"))
        self.assertEqual(PosConfig._get_mobile_obox_state(self.env["pos.config"].with_user(self.pos_user)), {"state": "not_installed"})

    def test_refuses_anonymous_visitors(self):
        with self.assertRaises(JsonRpcException), mute_logger("odoo.http"):
            self.make_jsonrpc_request("/mobile/stations", {})
