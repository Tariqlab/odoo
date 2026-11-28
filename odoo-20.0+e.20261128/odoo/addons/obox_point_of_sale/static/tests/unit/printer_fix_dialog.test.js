import { OboxRetryPrintPopup } from "@obox_point_of_sale/app/components/obox_retry_print_popup/obox_retry_print_popup";
import { expect, test } from "@odoo/hoot";
import { patch } from "@web/core/utils/patch";
import { setupPosEnv } from "@point_of_sale/../tests/unit/utils";
import { definePosModels } from "@point_of_sale/../tests/unit/data/generate_model_definitions";

definePosModels();

const fakePrinter = (id, status) => ({
    id,
    name: `Printer ${id}`,
    _instance: { print: async () => status },
});
const oboxPrinter = fakePrinter(1, {
    successful: false,
    message: {
        title: "Printing failed",
        body: "Bluetooth is off.",
        oboxFix: {
            identifier: "bt_1",
            printer: "Kitchen",
            text: "Turn on Bluetooth",
            local: true,
        },
    },
});
const epsonPrinter = fakePrinter(2, {
    successful: false,
    message: { title: "Printing failed", body: "Printer cover is open." },
});
const workingPrinter = fakePrinter(3, { successful: true });

const setup = async () => {
    const { ticketPrinter } = await setupPosEnv();
    patch(ticketPrinter.dialog, {
        add(component, props) {
            expect.step(`${component === OboxRetryPrintPopup ? "fix" : "plain"}: ${props.message}`);
        },
    });
    return ticketPrinter;
};

test("a failing Obox printer offers its fix", async () => {
    const ticketPrinter = await setup();

    await ticketPrinter.printWithFallback({ image: "x", printer: oboxPrinter, fallbacks: [] });

    expect.verifySteps(["fix: Kitchen: Bluetooth is off."]);
});

test("the fix of an Obox printer is not offered for another printer", async () => {
    const ticketPrinter = await setup();

    await ticketPrinter.printWithFallback({
        image: "x",
        printer: oboxPrinter,
        fallbacks: [workingPrinter],
    });
    await ticketPrinter.printWithFallback({ image: "x", printer: epsonPrinter, fallbacks: [] });
    await ticketPrinter.printWithFallback({
        image: "x",
        printer: oboxPrinter,
        fallbacks: [epsonPrinter],
    });

    expect.verifySteps(["plain: Printer cover is open.", "plain: Printer cover is open."]);
});
