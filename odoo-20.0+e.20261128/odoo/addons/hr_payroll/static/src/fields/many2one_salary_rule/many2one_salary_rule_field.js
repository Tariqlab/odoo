import { Component, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { computeM2OProps, Many2One } from "@web/views/fields/many2one/many2one";
import {
    buildM2OFieldDescription,
    many2OneFieldProps,
} from "@web/views/fields/many2one/many2one_field";
import { userInstructionsText } from "@hr_payroll/utils/user_instructions";

/**
 * Salary rule picker: the dropdown shows the rule name in bold and its user instructions
 * in muted text under it.
 */
export class Many2OneSalaryRuleField extends Component {
    static template = "hr_payroll.Many2OneSalaryRuleField";
    static components = { Many2One };
    props = useProps(many2OneFieldProps);

    get m2oProps() {
        return {
            ...computeM2OProps(this.props),
            specification: { user_instructions: {} },
        };
    }

    explanation(record) {
        return userInstructionsText(record.user_instructions, { separator: " " }).replace(/\s+/g, " ");
    }
}

registry.category("fields").add("many2one_salary_rule", {
    ...buildM2OFieldDescription(Many2OneSalaryRuleField),
});
