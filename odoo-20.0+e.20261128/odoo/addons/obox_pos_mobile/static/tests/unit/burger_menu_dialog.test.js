import { expect, test } from "@odoo/hoot";
import { animationFrame } from "@odoo/hoot-dom";
import { mountWithCleanup } from "@web/../tests/web_test_helpers";
import { patch } from "@web/core/utils/patch";
import mobile from "@web_mobile/js/services/core";
import { setupPosEnvForPrepDisplay } from "@pos_enterprise/../tests/unit/utils";
import { BurgerMenuDialog } from "@point_of_sale/app/components/navbar/burger_menu/burger_menu_dialog";
import { definePosModels } from "@point_of_sale/../tests/unit/data/generate_model_definitions";

definePosModels();

const openMenu = async (pendingVersion) => {
    patch(mobile.methods, {
        openStationAdmin: async () => ({ success: true, data: true }),
        getDeviceManagerStatus: async () => ({
            success: true,
            data: { paired: true, pending_version: pendingVersion },
        }),
    });
    const store = await setupPosEnvForPrepDisplay();
    await mountWithCleanup(BurgerMenuDialog, {
        env: store.env,
        props: { openCustomerDisplay: () => {}, openLnaPopup: () => {}, close: () => {} },
    });
    await animationFrame();
};

test("the admin menu shows an available update of the app", async () => {
    await openMenu("1.0.7");

    expect("button:contains('Admin menu') .badge").toHaveText("New version");
    expect("button:contains('Admin menu') .rounded-circle .visually-hidden").toHaveText(
        "New version"
    );
});

test("the admin menu has no badge when the app is up to date", async () => {
    await openMenu(null);

    expect("button:contains('Admin menu')").toHaveCount(1);
    expect(
        "button:contains('Admin menu') .badge, button:contains('Admin menu') .rounded-circle"
    ).toHaveCount(0);
});
