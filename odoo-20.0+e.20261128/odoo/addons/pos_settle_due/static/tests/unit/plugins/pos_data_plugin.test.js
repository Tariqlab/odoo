import { test, expect, describe } from "@odoo/hoot";
import { PosDataPlugin } from "@point_of_sale/app/plugins/pos_data_plugin";
import { setupPosEnv } from "@point_of_sale/../tests/unit/utils";
import { definePosModels } from "@point_of_sale/../tests/unit/data/generate_model_definitions";
import { patch } from "@web/core/utils/patch";

definePosModels();

describe("pos_data_plugin.js", () => {
    test("settle product is loaded before local orders are restored", async () => {
        // Local order lines whose product is not loaded are dropped when restored
        // from IndexedDB, so the settle product must exist at that point.
        patch(PosDataPlugin.prototype, {
            async getLocalDataFromIndexedDB() {
                const productIds = this.models["product.product"].map((p) => p.id);
                expect.step(
                    productIds.includes("dummy_product_for_settle_stuff_variant")
                        ? "settle product loaded"
                        : "settle product missing"
                );
                return super.getLocalDataFromIndexedDB(...arguments);
            },
        });

        const store = await setupPosEnv();
        expect.verifySteps(["settle product loaded"]);

        const template = store.models["product.template"].get("dummy_product_for_settle_stuff");
        expect(store.data.dummyProductForSettleStuff).toBe(template);
        expect(template.product_variant_ids.map((p) => p.id)).toEqual([
            "dummy_product_for_settle_stuff_variant",
        ]);
    });
});
