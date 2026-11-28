import { registry } from "@web/core/registry";

const companyCarSelect = "select[name='select_company_car_total_depreciated_cost']";
const temporaryCarSelect = "select[name='select_temporary_car_total_depreciated_cost']";
const temporaryCarRow = ".row:has(> label[for='temporary_car_total_depreciated_cost'])";

registry.category("web_tour.tours").add("hr_contract_salary_keep_current_car_tour", {
    steps: () => [
        {
            content: "The temporary car is hidden while keeping the current car",
            trigger: `${companyCarSelect} ~ owl-root .o_select_menu_toggler`,
            run() {
                if (!document.querySelector(temporaryCarRow).classList.contains("d-none")) {
                    throw new Error("The temporary car should be hidden until a new car is ordered");
                }
            },
        },
        {
            content: "Open the company cars",
            trigger: `${companyCarSelect} ~ owl-root .o_select_menu_toggler`,
            run: "click",
        },
        {
            content: "Order a new car, its cost is displayed",
            trigger: ".o_select_menu_item:contains('€ • New Car')",
            run: "click",
        },
        {
            content: "The employee is asked to keep their current car",
            trigger: "div[name='temp_option_label']:contains('We ask you to keep your current car until your new car arrives.')",
            run() {
                if (document.querySelector(temporaryCarRow).classList.contains("d-none")) {
                    throw new Error("The temporary car should be displayed when ordering a new car");
                }
            },
        },
        {
            content: "The temporary car cannot be changed",
            trigger: "div[name='temp_option_label']",
            run() {
                if (!document.querySelector(`${temporaryCarSelect} ~ owl-root .o_select_menu_toggler`).disabled) {
                    throw new Error("The temporary car should be read only");
                }
                const options = [...document.querySelector(temporaryCarSelect).options].filter(
                    (option) => option.value
                );
                const currentCar = document.querySelector(`${companyCarSelect} option[value^='old-']`);
                if (options.length !== 1 || !options[0].selected || options[0].value !== currentCar.value) {
                    throw new Error("The current car should be the only temporary car, and selected");
                }
                const row = document.querySelector(temporaryCarRow);
                const fuelCard = document.querySelector("label[for='fuel_card']");
                if (!(row.compareDocumentPosition(fuelCard) & Node.DOCUMENT_POSITION_FOLLOWING)) {
                    throw new Error("The temporary car should be displayed in the company car section");
                }
            },
        },
        {
            content: "Keep the current car instead",
            trigger: `${companyCarSelect} ~ owl-root .o_select_menu_toggler`,
            run: "click",
        },
        {
            content: "Select an existing car",
            trigger: ".o_select_menu_item:not(:contains('New Car'))",
            run: "click",
        },
        {
            content: "The temporary car is hidden again",
            trigger: `${companyCarSelect} ~ owl-root .o_select_menu_toggler`,
            run() {
                if (!document.querySelector(temporaryCarRow).classList.contains("d-none")) {
                    throw new Error("The temporary car should be hidden when keeping the current car");
                }
            },
        },
    ],
});
