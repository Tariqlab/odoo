from odoo.tests import JsonRpcException, tagged
from odoo.tools import mute_logger

from odoo.addons.point_of_sale.tests.test_frontend import TestPointOfSaleHttpCommon


@tagged("post_install", "-at_install")
class TestOboxMobileStations(TestPointOfSaleHttpCommon):
    def test_lists_stations_for_a_paired_obox(self):
        self.env["obox.obox"]._pair_serial_number("STATION-01", "secret")
        result = self.make_jsonrpc_request("/mobile/stations", {"serial_number": "STATION-01", "token": "secret"})
        self.assertIsNone(result["user"])
        self.assertIn(self.main_pos_config.name, [station["name"] for station in result["stations"]])

    def test_refuses_a_wrong_token(self):
        self.env["obox.obox"]._pair_serial_number("STATION-01", "secret")
        with self.assertRaises(JsonRpcException), mute_logger("odoo.http"):
            self.make_jsonrpc_request("/mobile/stations", {"serial_number": "STATION-01", "token": "wrong"})

    def test_refuses_an_unknown_obox_or_a_missing_token(self):
        self.env["obox.obox"]._pair_serial_number("STATION-01", "secret")
        for params in ({"serial_number": "UNKNOWN", "token": "secret"}, {"serial_number": "STATION-01"}):
            with self.subTest(params=params), self.assertRaises(JsonRpcException), mute_logger("odoo.http"):
                self.make_jsonrpc_request("/mobile/stations", params)

    def test_a_signed_in_user_sending_obox_credentials_keeps_its_own_obox_rights(self):
        self.env["obox.obox"]._pair_serial_number("STATION-01", "secret")
        self.authenticate("pos_user", "pos_user")

        result = self.make_jsonrpc_request("/mobile/stations", {"serial_number": "STATION-01", "token": "secret"})

        self.assertEqual(result["obox"], {"state": "not_allowed"})

    def test_a_station_tells_only_the_box_printers_of_its_printer_use(self):
        box = self.env["obox.obox"]._pair_serial_number("STATION-01", "secret")
        device = self.env["obox.device"].create({"name": "Kitchen", "identifier": "kitchen_printer", "type": "printer", "obox_id": box.id})
        self.main_pos_config.preparation_printer_ids = self.env["pos.printer"].create({
            "name": "Kitchen",
            "printer_type": "obox",
            "use_type": "preparation",
            "obox_device_id": device.id,
        })

        station = self._station()

        self.assertEqual([(d["type"], d["use_type"], d["obox_linked"]) for d in station["devices"]], [("printer", "receipt", [])])
        self.assertTrue(station["devices"][0]["label"])

    def test_an_obox_user_is_ready_to_add_devices(self):
        self.pos_admin.group_ids |= self.env.ref("obox.group_obox_user")
        self.authenticate("pos_admin", "pos_admin")

        obox = self.make_jsonrpc_request("/mobile/stations", {})["obox"]

        self.assertEqual(obox, {"state": "ready"})

    def test_a_pos_user_without_obox_rights_is_not_allowed_to_add_devices(self):
        self.authenticate("pos_user", "pos_user")

        obox = self.make_jsonrpc_request("/mobile/stations", {})["obox"]

        self.assertEqual(obox, {"state": "not_allowed"})

    def _station(self):
        stations = self.make_jsonrpc_request("/mobile/stations", {"serial_number": "STATION-01", "token": "secret"})["stations"]
        return next(s for s in stations if (s["model"], s["id"]) == ("pos.config", self.main_pos_config.id))

    def _link(self, token="secret", identifier="counter_printer", config_id=None, **extra):
        return self.make_jsonrpc_request(f"/obox/pos/{config_id or self.main_pos_config.id}/link_device", {
            "serial_number": "STATION-01",
            "token": token,
            "identifier": identifier,
            "device_type": "printer",
            "use_type": "receipt",
            "paper_size": "58",
            **extra,
        })

    def _pair_with_printer(self):
        box = self.env["obox.obox"]._pair_serial_number("STATION-01", "secret")
        self.env["obox.device"].create({"name": "Counter", "identifier": "counter_printer", "type": "printer", "obox_id": box.id})
        return box

    def test_the_box_links_its_printer_to_a_station_with_its_token(self):
        self._pair_with_printer()

        self.assertEqual(self._link(), {"already_exists": False})

        printer = self.main_pos_config.receipt_printer_ids.filtered("obox_device_id")
        self.assertEqual(printer.obox_device_id.identifier, "counter_printer")
        self.assertEqual(printer.paper_size, "58")
        device = self._station()["devices"][0]
        self.assertEqual(device["obox_linked"], ["counter_printer"])
        self.assertEqual(device["obox_link_url"], f"/obox/pos/{self.main_pos_config.id}/link_device")

    def test_a_printer_already_in_odoo_is_linked_with_its_settings(self):
        self._pair_with_printer()
        self._link()
        printer = self.main_pos_config.receipt_printer_ids.filtered("obox_device_id")
        printer.paper_size = "80"
        other = self.env["pos.config"].create({"name": "Second counter"})

        self.assertEqual(self._link(config_id=other.id), {"already_exists": True})

        self.assertIn(printer, other.receipt_printer_ids)
        self.assertEqual(printer.paper_size, "80")

    def test_a_wrong_token_links_nothing(self):
        self._pair_with_printer()

        with self.assertRaises(JsonRpcException), mute_logger("odoo.http"):
            self._link(token="wrong")
        self.assertFalse(self.main_pos_config.receipt_printer_ids.filtered("obox_device_id"))

    def test_only_a_device_of_the_box_is_linked(self):
        self._pair_with_printer()
        other_box = self.env["obox.obox"]._pair_serial_number("STATION-02", "other")
        self.env["obox.device"].create({"name": "Other", "identifier": "other_printer", "type": "printer", "obox_id": other_box.id})

        self.assertFalse(self._link(identifier="other_printer"))
        self.assertFalse(self._link(identifier="unknown_printer"))
        self.assertFalse(self._link(device_type="scale"))
        self.assertFalse(self._link(use_type="label"))

    def test_an_archived_station_links_nothing(self):
        self._pair_with_printer()
        config = self.env["pos.config"].create({"name": "Closed shop"})
        config.active = False

        self.assertFalse(self._link(config_id=config.id))
        self.assertFalse(self._link(config_id=999999))

    def test_an_archived_obox_gets_no_station_and_links_nothing(self):
        box = self._pair_with_printer()
        box.active = False

        with self.assertRaises(JsonRpcException), mute_logger("odoo.http"):
            self._station()
        with self.assertRaises(JsonRpcException), mute_logger("odoo.http"):
            self._link()
        self.assertFalse(self.main_pos_config.receipt_printer_ids.filtered("obox_device_id"))

    def test_a_station_tells_only_the_printers_of_the_calling_box(self):
        self._pair_with_printer()
        self._link()
        other_box = self.env["obox.obox"]._pair_serial_number("STATION-02", "other")
        self.env["obox.device"].create({"name": "Counter", "identifier": "counter_printer", "type": "printer", "obox_id": other_box.id})

        stations = self.make_jsonrpc_request("/mobile/stations", {"serial_number": "STATION-02", "token": "other"})["stations"]
        station = next(s for s in stations if (s["model"], s["id"]) == ("pos.config", self.main_pos_config.id))

        self.assertEqual(station["devices"][0]["obox_linked"], [])
        self.assertEqual(self._station()["devices"][0]["obox_linked"], ["counter_printer"])
