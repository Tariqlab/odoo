import { test, expect } from "@odoo/hoot";
import { ConnectionLostError } from "@web/core/network/rpc";
import { definePosModels } from "@point_of_sale/../tests/unit/data/generate_model_definitions";
import { getFilledOrder } from "@point_of_sale/../tests/unit/utils";
import { setupPosEnvForPrepDisplay } from "@pos_enterprise/../tests/unit/utils";

definePosModels();

test("sendOrderInPreparation", async () => {
    const store = await setupPosEnvForPrepDisplay();
    const order = await getFilledOrder(store);

    expect(store.getPendingOrder().orderToCreate).toHaveLength(1);
    expect(order.lines[0].uiState.savedQuantity).toBe(0);
    expect(order.lines[1].uiState.savedQuantity).toBe(0);

    await store.sendOrderInPreparation(order);
    expect(store.getPendingOrder().orderToCreate).toHaveLength(0);
    expect(order.lines).toHaveLength(2);
    expect(order.lines[0].id).toBeOfType("number");
    expect(order.lines[1].id).toBeOfType("number");
    expect(order.lines[0].uiState.savedQuantity).toBe(3);
    expect(order.lines[1].uiState.savedQuantity).toBe(2);
});

test("preparation display is notified when a lost preparation sync is sent again", async () => {
    const store = await setupPosEnvForPrepDisplay();
    const order = await getFilledOrder(store);
    const contexts = [];
    const originalCall = store.data.call.bind(store.data);
    store.data.call = async (model, method, args, kwargs) => {
        if (model === "pos.order" && method === "sync_from_ui") {
            contexts.push(kwargs.context);
            if (contexts.length === 1) {
                throw new ConnectionLostError("/web/dataset/call_kw");
            }
        }
        return originalCall(model, method, args, kwargs);
    };

    await store.sendOrderInPreparation(order, { byPassPrint: true });
    expect(contexts[0].preparation).toBe(true);
    expect(contexts[0].silent).toBe(true);
    expect(order.isSynced).toBe(false);

    await store.syncAllOrders();
    expect(contexts[1].preparation).toBe(true);
    expect(contexts[1].silent).toBe(true);
    expect(order.isSynced).toBe(true);

    await store.syncAllOrders({ orders: [order], force: true });
    expect(contexts[2].preparation).toBe(undefined);
    expect(contexts[2].silent).toBe(undefined);
});
