import { Component, t, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";
import { userInstructionsText } from "@hr_payroll/utils/user_instructions";

export class ExplanationTooltip extends Component {
    static template = "hr_payroll.ExplanationTooltip";

    props = useProps({ ...standardFieldProps, onCard: t.boolean().optional(false) });

    get textContent() {
        return userInstructionsText(this.props.record.data[this.props.name]);
    }
}

export const explanationTooltip = {
    component: ExplanationTooltip,
    extractProps: ({ options }) => ({ onCard: Boolean(options.on_card) }),
};

registry.category("fields").add("explanation_tooltip", explanationTooltip);
