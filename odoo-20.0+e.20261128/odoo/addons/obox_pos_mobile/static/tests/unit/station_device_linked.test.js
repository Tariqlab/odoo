import { expect, test } from "@odoo/hoot";
import { animationFrame } from "@odoo/hoot-mock";
import { browser, location } from "@web/core/browser/browser";
import { patch } from "@web/core/utils/patch";
import { setupPosEnvForPrepDisplay } from "@pos_enterprise/../tests/unit/utils";
import { definePosModels } from "@point_of_sale/../tests/unit/data/generate_model_definitions";

definePosModels();

const setup = async (answer) => {
    const store = await setupPosEnvForPrepDisplay();
    browser.localStorage.setItem(store.ticketPrinter.printerStorageKey, "1");
    patch(location, { reload: () => expect.step("reload") });
    patch(store.dialog, {
        add(component, props) {
            expect.step(props.body);
            if (answer !== undefined) {
                props[answer ? "confirm" : "cancel"]();
            }
        },
    });
    return store;
};

const linked = async (origin) => {
    document.dispatchEvent(new CustomEvent("odoo_station_device_linked", { detail: { origin } }));
    await animationFrame();
};

test("a device linked over the station reloads it right away", async () => {
    const store = await setup();

    await linked("station");

    expect.verifySteps(["reload"]);
    expect(browser.localStorage.getItem(store.ticketPrinter.printerStorageKey)).toBe(null);
});

test("a device linked in the admin asks before reloading", async () => {
    const store = await setup(true);

    await linked("admin");

    expect.verifySteps(["Reload this Point of Sale to use the added device?", "reload"]);
    expect(browser.localStorage.getItem(store.ticketPrinter.printerStorageKey)).toBe(null);
});

test("a device linked from an unknown origin asks before reloading", async () => {
    await setup(true);

    await linked();

    expect.verifySteps(["Reload this Point of Sale to use the added device?", "reload"]);
});

test("a refused reload keeps the station as it is", async () => {
    await setup(false);

    await linked("admin");

    expect.verifySteps(["Reload this Point of Sale to use the added device?"]);
});

test("devices linked while the question is open ask only once", async () => {
    await setup();

    await linked("admin");
    await linked("admin");
    await linked("station");

    expect.verifySteps(["Reload this Point of Sale to use the added device?"]);
});
