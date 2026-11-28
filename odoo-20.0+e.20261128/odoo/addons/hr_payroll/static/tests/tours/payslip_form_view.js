import { registry } from "@web/core/registry";
import { stepUtils } from "@web_tour/tour_utils";

registry.category("web_tour.tours").add("hr_payroll_form_view_date_input_tour", {
    steps: () => [
        stepUtils.showAppsMenuItem(),
        {
            content: "Open Payroll app",
            trigger: '.o_app[data-menu-xmlid="hr_payroll.menu_hr_payroll_root"]',
            run: "click",
        },
        {
            content: "Open Payslips Menu",
            trigger: '[data-menu-xmlid="hr_payroll.menu_hr_payroll_payslips"]',
            run: "click",
        },
        {
            content: "Click Payslips",
            trigger: '[data-menu-xmlid="hr_payroll.menu_hr_payroll_employee_payslips"]',
            run: "click",
        },
        {
            content: "Create a new Payslip",
            trigger: ".o_list_button_add",
            run: "click",
        },
        {
            content: "Open employee list",
            trigger: "#employee_id_0",
            run: "click",
        },
        {
            content: "Assign employee",
            trigger: "#employee_id_0_0_0",
            run: "click",
        },
        {
            content: "Open end date widget",
            trigger: "#date_to_0",
            run: "click",
        },
        {
            content: "Wait the popover is shown",
            trigger: "body:has(.o_popover .o_datetime_picker)",
        },
        {
            content: "Clear end date",
            trigger: "#date_to_0",
            run: "clear",
        },
        {
            content: "Click outside",
            trigger: ".o_form_sheet",
            run: "click",
        },
        ...stepUtils.discardForm(),
    ],
});

const computedPayslipSteps = () => [
    {
        content: "Payslip is saved and computed",
        trigger: ".o_form_renderer.o_form_saved .o_field_widget[name=line_ids] .o_data_row",
    },
];

const addDeductionInputSteps = (amount) => [
    {
        content: "Add an input",
        trigger: ".o_field_widget[name=input_line_ids] .o-kanban-button-new",
        run: "click",
    },
    {
        content: "Search the deduction rule",
        trigger: ".modal .o_field_widget[name=salary_rule_id] input",
        run: "edit Deduction",
    },
    {
        content: "Select the deduction rule",
        trigger: ".o-autocomplete--dropdown-item:contains(Deduction)",
        run: "click",
    },
    {
        content: "Set the input amount",
        trigger: ".modal .o_field_widget[name=amount] input",
        run: `edit ${amount}`,
    },
    {
        content: "Save the input",
        trigger: ".modal .o_form_button_save",
        run: "click",
    },
];

const editConveyanceAllowanceSteps = (amount) => [
    {
        content: "Select the conveyance allowance line",
        trigger: ".o_field_widget[name=line_ids] .o_data_row:contains(Conveyance Allowance) td[name=total]",
        run: "click",
    },
    {
        content: "Change the line amount",
        trigger: ".o_field_widget[name=line_ids] .o_selected_row td[name=total] input",
        run: `edit ${amount}`,
    },
    {
        content: "Click outside",
        trigger: ".o_form_sheet",
        run: "click",
    },
    {
        content: "Payslip is saved with the new line amount",
        trigger: `.o_form_renderer.o_form_saved .o_field_widget[name=line_ids] .o_data_row:contains(Conveyance Allowance):contains(${amount})`,
    },
];

const changePeriodStartSteps = () => [
    {
        content: "Click on the date_from picker",
        trigger: ".o_field_widget[name=date_from] button",
        run: "click",
    },
    {
        content: "Change the start of the period with the date picker",
        trigger: ".o_field_widget[name=date_from] input",
        run: "edit 01/01/2025",
    },
    {
        content: "Click outside",
        trigger: ".o_form_sheet",
        run: "click",
    },
];

registry.category("web_tour.tours").add("hr_payroll_payslip_auto_compute_tour", {
    steps: () => [
        // employee prefilled from the employee form
        {
            content: "Create a payslip from the employee",
            trigger: ".oe_stat_button:contains(Payslips):contains(New)",
            run: "click",
        },
        {
            content: "Employee is prefilled",
            trigger: ".o_field_widget[name=employee_id] input:value(Richard)",
        },
        {
            content: "Opening the new payslip neither saves nor computes it",
            trigger: ".o_form_renderer:not(.o_form_saved)",
        },
        {
            content: "The payslip is not computed",
            trigger: ".o_field_widget[name=line_ids]:not(:has(.o_data_row))",
        },
        {
            content: "Compute the new payslip from the header",
            trigger: ".o_form_statusbar button[name=compute_sheet]",
            run: "click",
        },
        ...computedPayslipSteps(),
        {
            content: "Once computed, the Compute button is no longer in the header",
            trigger: ".o_form_statusbar:not(:has(button[name=compute_sheet]))",
        },
        // autosave on payslip input creation, change or deletion
        {
            content: "Add an input",
            trigger: ".o_field_widget[name=input_line_ids] .o-kanban-button-new",
            run: "click",
        },
        {
            content: "Search the deduction rule",
            trigger: ".modal .o_field_widget[name=salary_rule_id] input",
            run: "edit Deduction",
        },
        {
            content: "Select the deduction rule",
            trigger: ".o-autocomplete--dropdown-item:contains(Deduction)",
            run: "click",
        },
        {
            content: "Set the input amount",
            trigger: ".modal .o_field_widget[name=amount] input",
            run: "edit 250",
        },
        {
            content: "Save the input",
            trigger: ".modal .o_form_button_save",
            run: "click",
        },
        ...computedPayslipSteps(),
        {
            content: "The new input is present",
            trigger: ".o_data_row:contains(Deduction):contains(250)",
        },
        {
            content: "Open editing wizard",
            trigger: ".o_kanban_record:contains(Deduction)",
            run: "click",
        },
        {
            content: "Set the input amount",
            trigger: ".modal .o_field_widget[name=amount] input",
            run: "edit 400",
        },
        {
            content: "Save the input",
            trigger: ".modal .o_form_button_save",
            run: "click",
        },
        ...computedPayslipSteps(),
        {
            content: "The changed value is present",
            trigger: ".o_data_row:contains(Deduction):contains(400)",
        },
        {
            content: "Open editing wizard",
            trigger: ".o_kanban_record:contains(Deduction)",
            run: "click",
        },
        {
            content: "Click Delete button",
            trigger: ".o_btn_remove",
            run: "click",
        },
        {
            content: "Payslip is saved and computed without the deduction",
            trigger: ".o_form_renderer.o_form_saved .o_field_widget[name=line_ids]:not(:has(.o_data_row:contains(Deduction)))",
        },
        // autosave on payslip line change
        {
            content: "Select the conveyance allowance line",
            trigger: ".o_field_widget[name=line_ids] .o_data_row:contains(Conveyance Allowance) td[name=total]",
            run: "click",
        },
        {
            content: "Change the line amount",
            trigger: ".o_field_widget[name=line_ids] .o_selected_row td[name=total] input",
            run: "edit 900",
        },
        {
            content: "Click outside",
            trigger: ".o_form_sheet",
            run: "click",
        },
        {
            content: "Payslip is saved with the new line amount",
            trigger: ".o_form_renderer.o_form_saved .o_field_widget[name=line_ids] .o_data_row:contains(Conveyance Allowance):contains(900)",
        },
        // compute from the cog wheel menu resets changed lines
        {
            content: "Open the cog wheel",
            trigger: ".o_cp_action_menus button[data-tooltip=Actions]",
            run: "click",
        },
        {
            content: "Click the compute button",
            trigger: ".o-dropdown-item:contains(Compute)",
            run: "click",
        },
        {
            content: "Line has been reset",
            trigger: ".o_form_renderer.o_form_saved .o_field_widget[name=line_ids] .o_data_row:contains(Conveyance Allowance):contains(800)",
        },
        // Reapply the changes (input value and line total) so at the end of the tour we can assert them at the end to ensure everything went fine.
        {
            content: "Add an input",
            trigger: ".o_field_widget[name=input_line_ids] .o-kanban-button-new",
            run: "click",
        },
        {
            content: "Search the deduction rule",
            trigger: ".modal .o_field_widget[name=salary_rule_id] input",
            run: "edit Deduction",
        },
        {
            content: "Select the deduction rule",
            trigger: ".o-autocomplete--dropdown-item:contains(Deduction)",
            run: "click",
        },
        {
            content: "Set the input amount",
            trigger: ".modal .o_field_widget[name=amount] input",
            run: "edit 400",
        },
        {
            content: "Save the input",
            trigger: ".modal .o_form_button_save",
            run: "click",
        },
        {
            content: "Payslip is saved and computed with the new input",
            trigger: ".o_form_renderer.o_form_saved .o_field_widget[name=line_ids] .o_data_row:contains(Deduction):contains(400)",
        },
        {
            content: "Select the conveyance allowance line",
            trigger: ".o_field_widget[name=line_ids] .o_data_row:contains(Conveyance Allowance) td[name=total]",
            run: "click",
        },
        {
            content: "Change the line amount",
            trigger: ".o_field_widget[name=line_ids] .o_selected_row td[name=total] input",
            run: "edit 900",
        },
        {
            content: "Click outside",
            trigger: ".o_form_sheet",
            run: "click",
        },
        ...computedPayslipSteps(),
        // employee set manually on a new payslip
        ...stepUtils.toggleHomeMenu(),
        {
            content: "Open Payroll app",
            trigger: '.o_app[data-menu-xmlid="hr_payroll.menu_hr_payroll_root"]',
            run: "click",
        },
        {
            content: "Open Payslips Menu",
            trigger: '[data-menu-xmlid="hr_payroll.menu_hr_payroll_payslips"]',
            run: "click",
        },
        {
            content: "Click Payslips",
            trigger: '[data-menu-xmlid="hr_payroll.menu_hr_payroll_employee_payslips"]',
            run: "click",
        },
        {
            content: "Create a new Payslip",
            trigger: ".o_list_button_add",
            run: "click",
        },
        {
            content: "Check that the payslip is not computed",
            trigger: ".o_field_widget[name=line_ids]:not(:has(.o_data_row))",
        },
        {
            content: "Search employee",
            trigger: ".o_field_widget[name=employee_id] input",
            run: "edit Richard",
        },
        {
            content: "Select employee",
            trigger: ".o-autocomplete--dropdown-item:contains(Richard)",
            run: "click",
        },
        ...computedPayslipSteps(),
        {
            content: "Check the Basic Salary is Richard's",
            trigger: ".o_data_row:contains(Basic Salary):contains(5,000.33)"
        },
        // Employee changed on an existing payslip
        {
            content: "Search employee",
            trigger: ".o_field_widget[name=employee_id] input",
            run: "edit Jules",
        },
        {
            content: "Select employee",
            trigger: ".o-autocomplete--dropdown-item:contains(Jules)",
            run: "click",
        },
        ...computedPayslipSteps(),
        // Jules' basic total is lower because of his lower wage
        {
            content: "Check the Basic Salary is Jules'",
            trigger: ".o_data_row:contains(Basic Salary):contains(4,000.00)"
        },
        // changing the inputs of an edited payslip asks for confirmation
        {
            content: "Select the conveyance allowance line",
            trigger: ".o_field_widget[name=line_ids] .o_data_row:contains(Conveyance Allowance) td[name=total]",
            run: "click",
        },
        {
            content: "Change the line amount",
            trigger: ".o_field_widget[name=line_ids] .o_selected_row td[name=total] input",
            run: "edit 900",
        },
        {
            content: "Click outside",
            trigger: ".o_form_sheet",
            run: "click",
        },
        {
            content: "Payslip is saved with the new line amount",
            trigger: ".o_form_renderer.o_form_saved .o_field_widget[name=line_ids] .o_data_row:contains(Conveyance Allowance):contains(900)",
        },
        ...addDeductionInputSteps(100),
        {
            content: "Discard the recompute",
            trigger: ".modal:contains(discard the manual changes) .modal-footer button:contains(Discard)",
            run: "click",
        },
        {
            content: "Input is reverted and the line keeps its manual amount",
            trigger: ".o_form_renderer.o_form_saved" +
                ":has(.o_field_widget[name=input_line_ids]:not(:has(.o_kanban_record:contains(Deduction))))" +
                " .o_field_widget[name=line_ids] .o_data_row:contains(Conveyance Allowance):contains(900)",
        },
        ...addDeductionInputSteps(100),
        {
            content: "Confirm the recompute",
            trigger: ".modal:contains(discard the manual changes) .modal-footer button:contains(Ok)",
            run: "click",
        },
        {
            content: "Input is saved and the line has been recomputed",
            trigger: ".o_form_renderer.o_form_saved:has(.o_field_widget[name=line_ids] .o_data_row:contains(Deduction):contains(100))" +
                " .o_field_widget[name=line_ids] .o_data_row:contains(Conveyance Allowance):contains(800)",
        },
        // changing the period of an edited payslip asks for confirmation, once
        ...editConveyanceAllowanceSteps(900),
        ...changePeriodStartSteps(),
        {
            content: "Discard the recompute",
            trigger: ".modal:contains(the period will recompute) .modal-footer button:contains(Discard)",
            run: "click",
        },
        {
            content: "The confirmation is asked once: the period is reverted and the line keeps its manual amount",
            trigger: "body:not(:has(.modal)) .o_form_renderer.o_form_saved" +
                ":not(:has(.o_field_widget[name=date_from] button:contains('Jan 1, 2025')))" +
                " .o_field_widget[name=line_ids] .o_data_row:contains(Conveyance Allowance):contains(900)",
        },
        ...changePeriodStartSteps(),
        {
            content: "Confirm the recompute",
            trigger: ".modal:contains(the period will recompute) .modal-footer button:contains(Ok)",
            run: "click",
        },
        {
            content: "The new period is saved and the line has been recomputed",
            trigger: "body:not(:has(.modal)) .o_form_renderer.o_form_saved" +
                ":has(.o_field_widget[name=date_from] button:contains('Jan 1, 2025'))" +
                " .o_field_widget[name=line_ids] .o_data_row:contains(Conveyance Allowance):contains(800)",
        },
    ],
});
