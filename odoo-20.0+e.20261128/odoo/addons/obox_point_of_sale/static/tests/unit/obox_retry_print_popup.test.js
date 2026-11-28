import { OboxRetryPrintPopup } from "@obox_point_of_sale/app/components/obox_retry_print_popup/obox_retry_print_popup";
import { describe, expect, test } from "@odoo/hoot";
import { animationFrame } from "@odoo/hoot-dom";
import { contains, mountWithCleanup } from "@web/../tests/web_test_helpers";
import { setupPosEnv } from "@point_of_sale/../tests/unit/utils";
import { definePosModels } from "@point_of_sale/../tests/unit/data/generate_model_definitions";

describe.current.tags("desktop");
definePosModels();

const open = async (fix, onFix) => {
    await setupPosEnv();
    return mountWithCleanup(OboxRetryPrintPopup, {
        props: {
            message: "Kitchen: Bluetooth is off.",
            canRetry: true,
            retry: () => expect.step("retry"),
            close: () => expect.step("close"),
            fix,
            onFix,
        },
    });
};

test("the fix is a link under the cause that stays after a launch", async () => {
    await open({ text: "Turn on Bluetooth", local: true }, () => expect.step("fix"));

    expect(".modal-body").toHaveText(/Kitchen: Bluetooth is off.\s+Turn on Bluetooth/);
    await contains("a.o_obox_fix").click();

    expect.verifySteps(["fix"]);
    expect("a.o_obox_fix").toHaveCount(1);
    expect(".modal-footer button").toHaveCount(2);
});

test("a fix that makes the printer ready prints again", async () => {
    await open({ text: "Allow USB access", local: true }, async () => {
        expect.step("fix");
        return true;
    });

    await contains("a.o_obox_fix").click();

    expect.verifySteps(["fix", "retry", "close"]);
});

test("a tap on the fix while it runs does not run it twice", async () => {
    let finish;
    await open({ text: "Allow USB access", local: true }, () => {
        expect.step("fix");
        return new Promise((resolve) => (finish = resolve));
    });

    await contains("a.o_obox_fix").click();
    await contains("a.o_obox_fix").click();
    finish(false);
    await animationFrame();

    expect.verifySteps(["fix"]);
});

test("a fix without a way to run it stays plain text", async () => {
    await open({ text: "Turn on Bluetooth", local: true });

    expect("a.o_obox_fix").toHaveCount(0);
    expect("p.o_obox_fix").toHaveText("Turn on Bluetooth");
});

test("a fix to do on another device is plain text", async () => {
    await open({ text: "Fix this on Register 1.", local: false }, () => {});

    expect("a.o_obox_fix").toHaveCount(0);
    expect("p.o_obox_fix").toHaveText("Fix this on Register 1.");
});
