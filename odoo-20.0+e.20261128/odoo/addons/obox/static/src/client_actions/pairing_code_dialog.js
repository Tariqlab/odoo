import { Component, proxy, t, useProps } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { _t } from "@web/core/l10n/translation";

const ERRORS = {
    invalid_code: _t("Invalid code."),
};

export class PairingCodeDialog extends Component {
    static template = "obox.PairingCodeDialog";
    static components = { Dialog };
    props = useProps({
        error: t.string(),
        onSubmit: t.function([t.string()]),
        close: t.function([]),
    });

    setup() {
        this.state = proxy({ code: "" });
    }

    get errorMessage() {
        return ERRORS[this.props.error];
    }

    onSubmit() {
        this.props.onSubmit(this.state.code.trim());
        this.props.close();
    }
}
