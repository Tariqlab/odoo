import { beforeEach, expect, test } from "@odoo/hoot";
import { clearRegistry, makeTestApp, patchWithCleanup } from "@web/../tests/web_test_helpers";
import { registry } from "@web/core/registry";
import { ShareTargetItem } from "@web/webclient/share_target/share_target_item";

import mobile from "@web_mobile/js/services/core";

const shareTargetRegistry = registry.category("share_target_items");

beforeEach(() => {
    clearRegistry(shareTargetRegistry);
    patchWithCleanup(mobile.methods, {
        updateShareTargetSupport: (payload) => expect.step(payload),
    });
});

test("share target support is reported when a share target item is registered", async () => {
    shareTargetRegistry.add("fake_share_target", ShareTargetItem);
    await makeTestApp();
    await expect.waitForSteps([{ supported: true }]);
});

test("share target support is reported as unsupported when no share target item is registered", async () => {
    await makeTestApp();
    await expect.waitForSteps([{ supported: false }]);
});
