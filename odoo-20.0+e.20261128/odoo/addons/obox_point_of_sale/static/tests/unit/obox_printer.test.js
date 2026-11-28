import { OboxPrinter } from "@obox_point_of_sale/app/utils/printer/obox_printer";
import { EpsonPrinter } from "@point_of_sale/app/utils/printer/epson_printer";
import { beforeEach, expect, test } from "@odoo/hoot";
import { allowTranslations } from "@web/../tests/web_test_helpers";

beforeEach(allowTranslations);

const REMOTE = "10.0.0.5/usb/v1/printer/usb_1";
const LOCAL = "127.0.0.1:4545/usb/v1/printer/usb_1";

const printer = ({ local = false, obox_name = "Register 1" } = {}) =>
    new OboxPrinter({
        printer: { name: "Kitchen", printer_ip: local ? LOCAL : REMOTE, obox_name },
    });
const failure = (errorCode, options) =>
    printer(options).getResultsError({ errorCode, status: 0 }).message;

test("a rare or new cause shows its code", () => {
    expect(failure("OBOX_USB_DRIVER").body).toBe("Error code OBOX_USB_DRIVER.");
});

test("codes that do not come from the Obox keep the Epson message", () => {
    const epson = (errorCode) =>
        new EpsonPrinter({ printer: { printer_ip: REMOTE } }).getResultsError({
            errorCode,
            status: 0,
        }).message.body;
    for (const code of ["PRINTING_ERROR", "OBOX_<b>call us</b>", "EPTR_COVER_OPEN"]) {
        expect(failure(code).body).toBe(epson(code));
        expect(failure(code).oboxFix).toBe(undefined);
    }
});

test("an Obox printing or communication error says what went wrong", () => {
    expect(failure("OBOX_PRINTING_ERROR").body).toBe("The printer could not print.");
    expect(failure("OBOX_COMMUNICATION_ERROR").body).toBe(
        "Communication with the printer failed. Turn it off and on again."
    );
});

test("on the device holding the printer the fix is a link", () => {
    expect(failure("OBOX_BLUETOOTH_OFF", { local: true }).oboxFix).toEqual({
        identifier: "usb_1",
        printer: "Kitchen",
        text: "Turn on Bluetooth",
        local: true,
    });
    expect(failure("OBOX_USB_ACCESS", { local: true }).oboxFix.text).toBe("Allow USB access");
    expect(failure("PRINTER_NOT_FOUND", { local: true }).oboxFix.text).toBe(
        "Open Connected devices settings"
    );
});

test("a printer used by another application only shows the cause", () => {
    const message = failure("OBOX_USB_BUSY", { local: true });
    expect(message.body).toBe("Another application is using the printer.");
    expect(message.oboxFix).toBe(undefined);
});

test("on another device the fix says where to go, without a link", () => {
    expect(failure("PRINTER_NOT_FOUND").body).toBe(
        "The printer is not added in Connected devices."
    );
    expect(failure("OBOX_BLUETOOTH_OFF").oboxFix).toEqual({
        identifier: "usb_1",
        printer: "Kitchen",
        text: "Fix this on Register 1.",
        local: false,
    });
});

test("without the name of its device a remote printer only shows the cause", () => {
    expect(failure("OBOX_BLUETOOTH_OFF", { obox_name: false }).oboxFix).toBe(undefined);
});

test("a connection failure does not ask to accept a certificate", () => {
    expect(printer().getActionError().message.body).not.toInclude("certificate");
});
