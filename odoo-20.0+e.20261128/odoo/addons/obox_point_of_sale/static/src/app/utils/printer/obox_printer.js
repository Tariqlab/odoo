import { BasePrinter } from "@point_of_sale/app/utils/printer/base_printer";
import { EpsonPrinter } from "@point_of_sale/app/utils/printer/epson_printer";
import { _t } from "@web/core/l10n/translation";

const USB_BUSY = "OBOX_USB_BUSY";
const OBOX_CODE = /^OBOX_[A-Z0-9_]{1,32}$/;
const LOOPBACK = /^(\w+:\/\/)?127\.0\.0\.1[:/]/;

const CAUSES = {
    PRINTER_NOT_FOUND: () => _t("The printer is not added in Connected devices."),
    OBOX_USB_ACCESS: () => _t("USB access is needed."),
    OBOX_BLUETOOTH_ACCESS: () => _t("Bluetooth access is needed."),
    OBOX_BLUETOOTH_OFF: () => _t("Bluetooth is off."),
    OBOX_USB_BUSY: () => _t("Another application is using the printer."),
    OBOX_NOT_PAIRED: () => _t("The Bluetooth connection with the printer was lost."),
    OBOX_PRINTING_ERROR: () => _t("The printer could not print."),
    OBOX_COMMUNICATION_ERROR: () =>
        _t("Communication with the printer failed. Turn it off and on again."),
};

const LOCAL_FIXES = {
    OBOX_USB_ACCESS: () => _t("Allow USB access"),
    OBOX_BLUETOOTH_ACCESS: () => _t("Allow Bluetooth access"),
    OBOX_BLUETOOTH_OFF: () => _t("Turn on Bluetooth"),
};

export class OboxPrinter extends EpsonPrinter {
    setup({ printer }) {
        super.setup(...arguments);
        this.oboxName = printer.obox_name;
        this.printerName = printer.name;
        this.identifier = printer.printer_ip?.split("/").pop();
        this.local = LOOPBACK.test(printer.printer_ip || "");
    }

    getActionError() {
        return BasePrinter.prototype.getActionError.call(this);
    }

    getResultsError(printResult) {
        const error = super.getResultsError(printResult);
        const code = printResult.errorCode;
        if (!Object.hasOwn(CAUSES, code) && !OBOX_CODE.test(code)) {
            return error;
        }
        error.message.body = CAUSES[code]?.() || _t("Error code %(code)s.", { code });
        const text = this.fixText(code);
        if (text) {
            error.message.oboxFix = {
                identifier: this.identifier,
                printer: this.printerName,
                text,
                local: this.local,
            };
        }
        return error;
    }

    fixText(code) {
        if (!this.local) {
            return this.oboxName && _t("Fix this on %(device)s.", { device: this.oboxName });
        }
        return (
            code !== USB_BUSY && (LOCAL_FIXES[code]?.() || _t("Open Connected devices settings"))
        );
    }
}
