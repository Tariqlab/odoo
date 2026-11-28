import { describe, expect, test } from "@odoo/hoot";
import { animationFrame, press } from "@odoo/hoot-dom";
import { mockVibrate } from "@odoo/hoot-mock";

import { defineModels, mountView, onRpc } from "@web/../tests/web_test_helpers";

import { defineMailModels } from "@mail/../tests/mail_test_helpers";
import { ProductProduct } from "@planning_field_service_sale_timesheet/../tests/planning_field_service_sale_timesheet_mock_model";

describe.current.tags("desktop");
defineModels({ ProductProduct });
defineMailModels();

onRpc("/product/catalog/order_lines_info", () => ({
    1: { quantity: 0, productType: "consu" },
    2: { quantity: 1, productType: "consu" },
    3: { quantity: 3, productType: "consu" },
}));

function mountCatalog() {
    return mountView({
        resModel: "product.product",
        type: "kanban",
        context: { intervention_id: 1 },
    });
}

async function scan(barcode) {
    for (const char of barcode) {
        await press(char);
    }
    await press("Enter");
    await animationFrame();
}

test("scanning a product barcode updates its card", async () => {
    mockVibrate((pattern) => expect.step(`vibrate:${pattern}`));
    onRpc("planning.slot", "action_fsm_add_product_from_barcode", ({ args }) => {
        expect.step(args);
        return {
            type: "success",
            message: "[name2] quantity updated to 2",
            product_id: 2,
            quantity: 2,
        };
    });
    await mountCatalog();

    await scan("MATERIAL");

    expect.verifySteps([[[1], "MATERIAL"], "vibrate:100"]);
    expect(".o_kanban_record:contains(name2) .o_product_catalog_quantity input").toHaveValue(2);
    expect(".o_notification:has(.bg-success)").toHaveText("[name2] quantity updated to 2");
});

test("scanning a tracked product refreshes its card once the wizard is closed", async () => {
    onRpc("planning.slot", "action_fsm_add_product_from_barcode", () => ({
        action: { type: "ir.actions.act_window_close" },
        product_id: 1,
        quantity: 0,
    }));
    onRpc("planning.slot", "get_fsm_barcode_notification", ({ args }) => {
        expect.step(args);
        return {
            type: "success",
            message: "[name1] quantity updated to 1",
            product_id: 1,
            quantity: 1,
        };
    });
    await mountCatalog();

    await scan("TRACKED");

    expect.verifySteps([[[1], 1]]);
    expect(".o_kanban_record:contains(name1) .o_product_catalog_quantity input").toHaveValue(1);
    expect(".o_notification:has(.bg-success)").toHaveText("[name1] quantity updated to 1");
});

test("command barcodes are not looked up as products", async () => {
    onRpc("planning.slot", "action_fsm_add_product_from_barcode", ({ args }) => {
        expect.step(args[1]);
        return { type: "warning", message: "No product matches the barcode MATERIAL." };
    });
    await mountCatalog();

    await scan("OBTVALIDATE");
    await scan("OCDNEXT");
    await scan("MATERIAL");

    expect.verifySteps(["MATERIAL"]);
});
