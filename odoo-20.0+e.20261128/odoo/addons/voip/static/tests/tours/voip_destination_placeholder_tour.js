import { registry } from "@web/core/registry";

const EMPTY_DESTINATION =
    "[name=no_answer_destination_ref] .o_voip_destination_placeholder:text(Hang up)";

registry.category("web_tour.tours").add("voip_destination_placeholder_tour", {
    steps: () => [
        {
            content: "An empty destination shows its default behavior",
            trigger: EMPTY_DESTINATION,
        },
        {
            content: "Choose a destination type",
            trigger: "[name=no_answer_destination_ref] select",
            run: "select voip.queue",
        },
        {
            content: "The default behavior is hidden once a destination is set",
            trigger:
                "[name=no_answer_destination_ref]:has([data-icon=headphones]):not(:has(.o_voip_destination_placeholder))",
        },
        {
            content: "Choose the blank destination type",
            trigger: "[name=no_answer_destination_ref] select",
            run: "select ",
        },
        {
            content: "The default behavior is shown again",
            trigger: EMPTY_DESTINATION,
        },
        {
            content: "Discard the change",
            trigger: ".o_form_button_cancel",
            run: "click",
        },
        {
            content: "The change is discarded",
            trigger: ".o_form_view:not(:has(.o_form_button_cancel:visible))",
        },
    ],
});
