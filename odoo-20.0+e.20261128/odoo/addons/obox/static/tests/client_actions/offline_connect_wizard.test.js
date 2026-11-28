import { describe, expect, mockFetch, test } from "@odoo/hoot";
import { makeTestApp, runTestScope } from "@web/../tests/web_test_helpers";
import { location } from "@web/core/browser/browser";
import { DialogPlugin } from "@web/core/dialog/dialog_plugin";
import { NotificationPlugin } from "@web/core/notifications/notification_plugin";
import { ORM } from "@web/core/orm_plugin";
import { registry } from "@web/core/registry";
import { patch } from "@web/core/utils/patch";
import { ActionPlugin } from "@web/webclient/actions/action_plugin";

describe.current.tags("headless");

const CONNECT_URL = "http://192.168.1.42/odoo/connect?db_url=https://odoo.example&token=T";

const reply = (status, error) =>
    new Response(JSON.stringify(error ? { error } : { status: "connecting" }), {
        status,
        headers: { "Content-Type": "application/json" },
    });

const setupMockEnv = async (typedCodes = []) => {
    patch(NotificationPlugin.prototype, { add: (message) => expect.step(message) });
    patch(ActionPlugin.prototype, {
        setup() {
            super.setup();
            this.doAction = ({ type }) => expect.step(type);
        },
    });
    patch(DialogPlugin.prototype, {
        add(Component, { error, onSubmit }, { onClose }) {
            expect.step(`asked for a code (${error})`);
            const code = typedCodes.shift();
            if (code) {
                onSubmit(code);
            } else {
                onClose();
            }
        },
    });
    patch(ORM.prototype, {
        unlink(model, ids) {
            expect.step(`removed ${model} ${ids}`);
        },
    });
    await makeTestApp();
};

const connectOffline = (isNew = true) =>
    runTestScope(() =>
        registry.category("actions").get("obox_offline_connected")(null, {
            params: { id: 1, url: CONNECT_URL, is_new: isNew },
        })
    );

test("an Obox that does not ask for a code is paired at once", async () => {
    await setupMockEnv();
    mockFetch(() => reply(200));

    await connectOffline();

    expect.verifySteps([]);
    expect(location.pathname).toBe("/odoo/device/1");
});

test("an Obox that answers with an empty body is paired at once", async () => {
    await setupMockEnv();
    mockFetch(() => new Response("", { status: 200 }));

    await connectOffline();

    expect.verifySteps([]);
    expect(location.pathname).toBe("/odoo/device/1");
});

test("an Obox that refuses the connection is kept and opened as before", async () => {
    await setupMockEnv();
    mockFetch(
        () =>
            new Response(
                JSON.stringify({ status: "error", message: "Odoo config already exists" }),
                {
                    status: 500,
                    headers: { "Content-Type": "application/json" },
                }
            )
    );

    await connectOffline();

    expect.verifySteps([]);
    expect(location.pathname).toBe("/odoo/device/1");
});

test("an Obox that asks for a code is paired with the code typed", async () => {
    await setupMockEnv(["123456"]);
    mockFetch((input) =>
        String(input).endsWith("&code=123456") ? reply(200) : reply(401, "code_required")
    );

    await connectOffline();

    expect.verifySteps(["ir.actions.act_window_close", "asked for a code (code_required)"]);
    expect(location.pathname).toBe("/odoo/device/1");
});

test("a wrong code asks for the code again", async () => {
    await setupMockEnv(["111111", "123456"]);
    mockFetch((input) => {
        const url = String(input);
        if (url.endsWith("&code=123456")) {
            return reply(200);
        }
        return reply(401, url.includes("&code=") ? "invalid_code" : "code_required");
    });

    await connectOffline();

    expect.verifySteps([
        "ir.actions.act_window_close",
        "asked for a code (code_required)",
        "ir.actions.act_window_close",
        "asked for a code (invalid_code)",
    ]);
    expect(location.pathname).toBe("/odoo/device/1");
});

test("too many wrong codes stop the pairing", async () => {
    await setupMockEnv(["111111"]);
    mockFetch((input) =>
        String(input).includes("&code=")
            ? reply(429, "too_many_attempts")
            : reply(401, "code_required")
    );

    await connectOffline();

    expect.verifySteps([
        "ir.actions.act_window_close",
        "asked for a code (code_required)",
        "removed obox.obox 1",
        "Too many wrong codes. Open the manual pairing on the Obox again, then retry.",
    ]);
});

test("discarding the code removes the Obox", async () => {
    await setupMockEnv();
    mockFetch(() => reply(401, "code_required"));

    await connectOffline();

    expect.verifySteps([
        "ir.actions.act_window_close",
        "asked for a code (code_required)",
        "removed obox.obox 1",
    ]);
});

test("an unreachable Obox is removed", async () => {
    await setupMockEnv();
    mockFetch(() => {
        throw new Error();
    });

    await connectOffline();

    expect.verifySteps(["removed obox.obox 1", "Could not find any Obox with this IP address"]);
});

test("a known Obox is kept when its pairing is discarded", async () => {
    await setupMockEnv();
    mockFetch(() => reply(401, "code_required"));

    await connectOffline(false);

    expect.verifySteps(["ir.actions.act_window_close", "asked for a code (code_required)"]);
});
