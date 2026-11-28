import { registry } from "@web/core/registry";

function selectDepartureReason(reason) {
    return [
        {
            content: `Select the end reason ${reason}`,
            trigger: ".modal .o_field_widget[name=departure_reason_id] input",
            run: `edit ${reason}`,
        },
        {
            trigger: `.o-autocomplete--dropdown-item:contains(${reason})`,
            run: "click",
        },
    ];
}

registry.category("web_tour.tours").add("l10n_be_hr_payroll_departure_notice_period_tab_tour", {
    steps: () => [
        {
            content: "Open the actions menu of the employee",
            trigger: ".o_form_view .o_cp_action_menus button[aria-label='Actions menu']",
            run: "click",
        },
        {
            content: "Open the End of Collaboration wizard",
            trigger: ".o_popover .o_menu_item:contains(End of Collaboration)",
            run: "click",
        },
        {
            content: "The Notice Period tab is active for a dismissal",
            trigger: ".modal .o_notebook .nav-link.active:contains(Notice Period)",
        },
        ...selectDepartureReason("Mutual Agreement"),
        {
            content: "No notice period for a mutual agreement: the Holiday Attests tab is active",
            trigger: ".modal .o_notebook:not(:has(.nav-link:contains(Notice Period))) .nav-link.active:contains(Holiday Attests)",
        },
        ...selectDepartureReason("Fired"),
        {
            content: "Back to a dismissal: the Notice Period tab is active again",
            trigger: ".modal .o_notebook .nav-link.active:contains(Notice Period)",
        },
        {
            content: "Discard the wizard",
            trigger: ".modal .modal-footer button:contains(Discard)",
            run: "click",
        },
        {
            trigger: "body:not(:has(.modal))",
        },
    ],
});
