from odoo.tests import new_test_user

from odoo.addons.obox.tests.common import CommonOboxTest


class TestOboxPrinterName(CommonOboxTest):

    def _printer(self, name=None, device=None, use="receipt"):
        device = device or self.obox_printer
        return self.env["pos.printer"].create({
            "name": name or device._get_full_name(),
            "printer_type": "obox",
            "use_type": use,
            "obox_device_id": device.id,
        })

    def test_a_printer_follows_the_rename_of_its_device(self):
        printer = self._printer()

        self.obox_printer.name = "Epson"

        self.assertEqual(printer.name, "Test Obox - Epson")

    def test_the_receipt_and_preparation_printers_of_a_device_both_follow(self):
        printers = self._printer() | self._printer(use="preparation")

        self.obox.name = "Bar"

        self.assertEqual(printers.mapped("name"), ["Bar - Test Obox Printer"] * 2)

    def test_a_printer_named_by_hand_keeps_its_name(self):
        printer = self._printer("Kitchen")

        self.obox.name = "Bar"
        self.obox_printer.name = "Epson"

        self.assertEqual(printer.name, "Kitchen")

    def test_a_printer_of_another_box_with_the_same_names_keeps_its_name(self):
        twin_box = self.env["obox.obox"].create({
            "name": "Test Obox",
            "serial_number": "TWIN",
            "state": "02_paired",
            "token": "twin_token",
        })
        twin_device = self.env["obox.device"].create({
            "name": "Test Obox Printer",
            "identifier": "test_obox_printer",
            "type": "printer",
            "obox_id": twin_box.id,
        })
        printer = self._printer(device=twin_device)

        self.obox.name = "Bar"
        self.obox_printer.name = "Epson"

        self.assertEqual(printer.name, "Test Obox - Test Obox Printer")

    def test_a_printer_that_is_not_an_obox_one_keeps_its_name(self):
        printer = self.env["pos.printer"].create({
            "name": "Test Obox - Test Obox Printer",
            "printer_ip": "192.168.1.60",
            "obox_device_id": self.obox_printer.id,
        })

        self.obox.name = "Bar"

        self.assertEqual(printer.name, "Test Obox - Test Obox Printer")

    def test_an_obox_user_without_pos_rights_renames_the_box_its_devices_and_their_printers(self):
        printer = self._printer()
        user = new_test_user(self.env, login="obox_only", groups="base.group_user,obox.group_obox_user")

        self.obox.with_user(user).name = "Bar"
        self.assertEqual(printer.name, "Bar - Test Obox Printer")

        self.obox_printer.with_user(user).name = "Epson"
        self.assertEqual(printer.name, "Bar - Epson")

    def test_the_printers_found_keep_the_rights_of_the_user(self):
        self._printer()
        user = new_test_user(self.env, login="obox_only", groups="base.group_user,obox.group_obox_user")

        printers = self.env["pos.printer"].with_user(user)._get_obox_auto_named_printers(self.obox_printer)

        self.assertTrue(printers)
        self.assertFalse(printers.env.su)
