import { patch } from "@web/core/utils/patch";
import { OboxRetryPrintPopup } from "@obox_point_of_sale/app/components/obox_retry_print_popup/obox_retry_print_popup";
import { PosTicketPrinterPlugin } from "@point_of_sale/app/plugins/pos_ticket_printer_plugin";

patch(PosTicketPrinterPlugin.prototype, {
    canRunOboxFix() {
        return false;
    },
    async runOboxFix() {},
    showPrinterErrorDialog(message, retryFunction, canRetry = true, fallbackFunction = undefined) {
        const fix = message?.oboxFix;
        if (!fix) {
            return super.showPrinterErrorDialog(...arguments);
        }
        return this.dialog.add(OboxRetryPrintPopup, {
            title: message.title,
            message: `${fix.printer}: ${message.body}`,
            canRetry: Boolean(canRetry),
            retry: retryFunction,
            download: fallbackFunction,
            fix: { text: fix.text, local: fix.local },
            onFix: this.canRunOboxFix() ? () => this.runOboxFix(fix.identifier) : undefined,
        });
    },
});
