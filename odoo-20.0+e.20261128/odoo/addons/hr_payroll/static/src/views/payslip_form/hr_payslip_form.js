import { _t } from "@web/core/l10n/translation";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { registry } from "@web/core/registry";
import { RelationalModel } from "@web/model/relational_model/relational_model";
import { FormController } from "@web/views/form/form_controller";
import { formView } from "@web/views/form/form_view";

export class PayslipFormModel extends RelationalModel {
    _getNextConfig() {
        const config = super._getNextConfig(...arguments);
        // input changes are only logged in the chatter when they come from this form, which
        // recomputes the payslip when its worked days change
        config.context = { ...config.context, payslip_log_input_changes: true, payslip_form_auto_compute: true };
        return config;
    }
}

const FIELDS_TO_SAVE_AND_COMPUTE = ["employee_id", "version_id", "date_from", "date_to"];
const FIELDS_TO_SAVE = ["line_ids"];
// the inputs and the worked days are recomputed server side on write, see hr.payslip.write()
const FIELDS_TO_CONFIRM = ["input_line_ids", "worked_days_line_ids"];

export class PayslipFormController extends FormController {
    // a new payslip, even with a prefilled employee, is only saved and computed after a change
    // of the user or with the Compute button, so that opening and closing it leaves nothing behind

    onRecordChanged(record, changes) {
        super.onRecordChanged(...arguments);
        const root = this.model.root;
        // while the user is asked, the next changes (a second one from the date picker, the values
        // restored by the discard) must not ask again
        if (this._waitingConfirmation || record !== root || !this._canAutoCompute(root)) {
            return;
        }
        if (FIELDS_TO_SAVE_AND_COMPUTE.some((f) => f in changes)) {
            this._confirmManualChanges(
                _t(
                    "Changing the employee, the version or the period will recompute the payslip and discard the manual changes made to its lines.\nDo you want to proceed?"
                ),
                () => this._saveAndCompute()
            );
        } else if (FIELDS_TO_CONFIRM.some((f) => f in changes)) {
            this._confirmManualChanges(
                _t(
                    "Changing the inputs will recompute the payslip and discard the manual changes made to its lines.\nDo you want to proceed?"
                ),
                () => root.save()
            );
        } else if ("struct_id" in changes) {
            this._confirmManualChanges(
                _t(
                    "Changing the structure will recompute the payslip and discard the manual changes made to its lines.\nDo you want to proceed?"
                ),
                () => root.save()
            );
        } else if (FIELDS_TO_SAVE.some((f) => f in changes)) {
            // the payslip lines are recomputed server side on write
            root.save();
        }
    }

    /**
     * Ask the user before a change recomputes a payslip with manually modified lines, then apply
     * the change, or discard it when they refuse.
     *
     * @param {string} body
     * @param {Function} apply saves the change, awaited before the next changes can ask again
     */
    async _confirmManualChanges(body, apply) {
        const root = this.model.root;
        if (!root.data.line_ids.records.some((line) => line.data.manually_modified)) {
            return apply();
        }
        this._waitingConfirmation = true;
        try {
            const confirmed = await new Promise((resolve) => {
                this.dialogService.add(ConfirmationDialog, {
                    body,
                    confirm: () => resolve(true),
                    cancel: () => resolve(false),
                    dismiss: () => resolve(false),
                });
            });
            // the next changes are still ignored while applying: the lines are only reset once
            // the payslip is saved
            if (confirmed) {
                await apply();
            } else {
                await root.discard();
            }
        } finally {
            this._waitingConfirmation = false;
        }
    }

    getStaticActionMenuItems() {
        return {
            ...super.getStaticActionMenuItems(),
            compute: {
                isAvailable: () => this._canAutoCompute(this.model.root),
                sequence: 5,
                icon: "refresh",
                description: _t("Compute"),
                callback: () => this._saveAndCompute(),
            },
        };
    }

    _canAutoCompute(record) {
        return record.data.state === "draft" && !record.data.credit_note && record.data.employee_id;
    }

    // the save does not compute the payslip itself, see hr.payslip.write()
    async _saveAndCompute() {
        const root = this.model.root;
        this.ui.block();
        try {
            if (!(await root.save())) {
                return;
            }
            try {
                await this.orm.call("hr.payslip", "compute_sheet", [[root.resId]]);
            } finally {
                await root.load();
            }
        } finally {
            this.ui.unblock();
        }
    }
}

export const payslipFormView = {
    ...formView,
    Model: PayslipFormModel,
    Controller: PayslipFormController,
};

registry.category("views").add("hr_payslip_form", payslipFormView);
