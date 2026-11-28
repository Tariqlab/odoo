import { QrCodeCustomerDisplay } from "@point_of_sale/app/customer_display/customer_display_qr_code_popup";
import { patch } from "@web/core/utils/patch";
import mobile from "@web_mobile/js/services/core";

patch(QrCodeCustomerDisplay.prototype, {
    get qrOnly() {
        return Boolean(mobile.methods.getDisplays);
    },
});
