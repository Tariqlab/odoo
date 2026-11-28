import { status, t, useProps } from "@odoo/owl";
import { RetryPrintPopup } from "@point_of_sale/app/components/popups/retry_print_popup/retry_print_popup";

export class OboxRetryPrintPopup extends RetryPrintPopup {
    static template = "obox_point_of_sale.OboxRetryPrintPopup";
    oboxProps = useProps({
        fix: t.object({ text: t.string(), local: t.boolean() }),
        onFix: t.function().optional(),
    });

    get canFix() {
        return this.oboxProps.fix.local && Boolean(this.oboxProps.onFix);
    }

    async onClickFix() {
        if (this.fixing) {
            return;
        }
        this.fixing = true;
        let fixed;
        try {
            fixed = await this.oboxProps.onFix();
        } finally {
            this.fixing = false;
        }
        if (fixed && this.props.canRetry && status(this) !== "destroyed") {
            this.onClickRetry();
        }
    }
}
