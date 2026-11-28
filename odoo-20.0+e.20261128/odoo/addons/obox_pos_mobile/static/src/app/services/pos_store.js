import { browser, location } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { PosStore } from "@point_of_sale/app/services/pos_store";
import { ask } from "@point_of_sale/app/utils/make_awaitable_dialog";
import { mobileNative } from "@pos_mobile_android/app/utils/native";

patch(PosStore.prototype, {
    async setup() {
        await super.setup(...arguments);
        // "station": the user already accepted the device in the app's prompt, no need to ask again
        document.addEventListener("odoo_station_device_linked", (ev) =>
            this.onStationDeviceLinked(ev.detail?.origin !== "station")
        );
    },

    async onStationDeviceLinked(askReload) {
        browser.localStorage.removeItem(this.ticketPrinter.printerStorageKey);
        if (this.stationReloadAsked) {
            return;
        }
        this.stationReloadAsked = askReload;
        const confirmed =
            !askReload ||
            (await ask(this.dialog, {
                title: "",
                body: _t("Reload this Point of Sale to use the added device?"),
                confirmLabel: _t("Reload"),
            }));
        this.stationReloadAsked = false;
        if (confirmed) {
            await this.data.synchronizeLocalDataInIndexedDB();
            location.reload();
        }
    },

    async afterProcessServerData() {
        const result = await super.afterProcessServerData(...arguments);
        this.watchReceiptPrinter();
        return result;
    },

    redirectToBackend() {
        if (!mobileNative.openStationBackend) {
            return super.redirectToBackend();
        }
        return mobileNative.openStationBackend();
    },

    // Deprecated: use mobile stations instead
    watchReceiptPrinter() {
        if (!mobileNative.watchReceiptPrinter) {
            return;
        }
        document.addEventListener("receiptprinteradded", () => {
            browser.localStorage.removeItem(this.ticketPrinter.printerStorageKey);
            browser.location.reload();
        });
        mobileNative
            .watchReceiptPrinter({
                url: browser.location.origin,
                config_id: String(this.config.id),
                config_name: this.config.name,
                manager: this.user._role === "manager",
                linked_printers: this.ticketPrinter.printers
                    .filter((printer) => printer.printer_type === "obox")
                    .map((printer) => (printer.printer_ip || "").split("/").pop())
                    .join(","),
            })
            .catch(console.warn);
    },
});
