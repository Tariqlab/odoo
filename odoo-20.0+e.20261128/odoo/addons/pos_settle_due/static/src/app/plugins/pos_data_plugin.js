import { PosDataPlugin } from "@point_of_sale/app/plugins/pos_data_plugin";
import { patch } from "@web/core/utils/patch";

patch(PosDataPlugin.prototype, {
    async loadInitialData(...args) {
        const data = await super.loadInitialData(...args);

        // Needs to be loaded before any order setup.
        this.dummyProductForSettleStuff = this.models["product.template"].create({
            id: "dummy_product_for_settle_stuff",
            display_name: "Dummy Product for Settle Invoice",
            taxes_id: [],
        });
        this.models["product.product"].create({
            id: "dummy_product_for_settle_stuff_variant",
            product_tmpl_id: this.dummyProductForSettleStuff,
            display_name: "Dummy Product for Settle Invoice",
            name: "Dummy Product for Settle Invoice",
            taxes_id: [],
        });

        return data;
    },
});
