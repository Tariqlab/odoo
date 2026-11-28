import { usePlugin } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { DialogPlugin } from "@web/core/dialog/dialog_plugin";
import { NotificationPlugin } from "@web/core/notifications/notification_plugin";
import { ORM } from "@web/core/orm_plugin";
import { registry } from "@web/core/registry";
import { redirect } from "@web/core/utils/urls";
import { ActionPlugin } from "@web/webclient/actions/action_plugin";
import { PairingCodeDialog } from "./pairing_code_dialog";

const CODE_ERRORS = ["code_required", "invalid_code"];
const FAILURES = [...CODE_ERRORS, "too_many_attempts", "unreachable"];
const CONNECT_TIMEOUT_MS = 30000;

async function connect(url) {
    const response = await browser.fetch(url, {
        signal: AbortSignal.timeout(CONNECT_TIMEOUT_MS),
    });
    if (response.ok) {
        return null;
    }
    const body = await response.json().catch(() => null);
    return body?.error ?? null;
}

registry.category("actions").add("obox_offline_connected", async (env, action) => {
    const orm = usePlugin(ORM);
    const notification = usePlugin(NotificationPlugin);
    const dialog = usePlugin(DialogPlugin);
    const actionService = usePlugin(ActionPlugin);
    const { id, url, is_new: isNew } = action.params;

    const askCode = async (error) => {
        await actionService.doAction({ type: "ir.actions.act_window_close" });
        return new Promise((resolve) => {
            dialog.add(
                PairingCodeDialog,
                { error, onSubmit: resolve },
                { onClose: () => resolve("") }
            );
        });
    };

    let error;
    try {
        error = await connect(url);
        while (CODE_ERRORS.includes(error)) {
            const code = await askCode(error);
            if (!code) {
                break;
            }
            error = await connect(`${url}&code=${encodeURIComponent(code)}`);
        }
    } catch {
        error = "unreachable";
    }
    if (!FAILURES.includes(error)) {
        redirect(`/odoo/device/${id}`);
        return;
    }
    if (isNew) {
        await orm.unlink("obox.obox", [id]);
    }
    if (error === "too_many_attempts") {
        notification.add(
            _t("Too many wrong codes. Open the manual pairing on the Obox again, then retry."),
            { type: "warning" }
        );
    } else if (error === "unreachable") {
        notification.add(_t("Could not find any Obox with this IP address"), {
            type: "warning",
        });
    }
});
