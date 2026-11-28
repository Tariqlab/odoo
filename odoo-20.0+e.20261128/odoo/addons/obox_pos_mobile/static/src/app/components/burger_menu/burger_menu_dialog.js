import { signal } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { BurgerMenuDialog } from "@point_of_sale/app/components/navbar/burger_menu/burger_menu_dialog";
import { mobileNative } from "@pos_mobile_android/app/utils/native";

patch(BurgerMenuDialog.prototype, {
    setup() {
        super.setup(...arguments);
        this.stationUpdate = signal(null);
        mobileNative
            .getDeviceManagerStatus?.()
            .then((status) => this.stationUpdate.set(status?.pending_version || null))
            .catch(() => {});
    },

    get stationAdminAvailable() {
        return Boolean(mobileNative.openStationAdmin);
    },

    openStationAdmin() {
        return mobileNative.openStationAdmin();
    },

    goToBackend() {
        return mobileNative.openStationBackend
            ? mobileNative.openStationBackend()
            : this.pos.closePos();
    },
});
