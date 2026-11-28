import { patch } from "@web/core/utils/patch";
import { PosTicketPrinterPlugin } from "@point_of_sale/app/plugins/pos_ticket_printer_plugin";
import "@obox_point_of_sale/app/plugins/pos_ticket_printer_plugin";
import { resolveDeviceAddress } from "@obox_pos_mobile/app/utils/device_address";
import { mobileNative } from "@pos_mobile_android/app/utils/native";

patch(PosTicketPrinterPlugin.prototype, {
    reachesOboxLocally() {
        return true;
    },
    async createPrinterInstance(printer) {
        if (printer.printer_type === "obox" && this.reachesOboxLocally()) {
            printer.printer_ip = await resolveDeviceAddress(
                printer.printer_ip,
                printer.obox_serial
            );
        }
        return await super.createPrinterInstance(...arguments);
    },
    canRunOboxFix() {
        return Boolean(mobileNative.runPrinterFix);
    },
    async runOboxFix(identifier) {
        return Boolean(await mobileNative.runPrinterFix({ identifier }).catch(() => false));
    },
});
