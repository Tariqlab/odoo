import { expect, test } from "@odoo/hoot";
import { animationFrame } from "@odoo/hoot-mock";
import { Component, xml } from "@odoo/owl";
import { getService, mountWithCleanup } from "@web/../tests/web_test_helpers";
import { registry } from "@web/core/registry";
import { WebClient } from "@web/webclient/webclient";

import { defineTimesheetModels } from "@timesheet_grid/../tests/hr_timesheet_models";
import { setupTimesheetEnvironment } from "@timesheet_grid/../tests/timesheet_timer_helpers";

import "@timesheet_grid_hr_attendance/components/timesheet_systray_menu/timesheet_systray";

const env = setupTimesheetEnvironment();

defineTimesheetModels();

test("timer keeps running after leaving a fullscreen action when attendance systray is enabled", async () => {
    class FullscreenAction extends Component {
        static template = xml`<div class="o_fullscreen_test_action"/>`;
    }
    registry.category("actions").add("fullscreen_test_action", FullscreenAction);

    env.sessionData.attendance_user_data = { has_attendance_check_in_ability: true };
    await mountWithCleanup(WebClient);
    const timerService = getService("static_timesheet_timer");
    timerService.setManualValue(0, 0, 3);

    await getService("action").doAction({
        type: "ir.actions.client",
        tag: "fullscreen_test_action",
        target: "fullscreen",
    });
    await animationFrame();
    await getService("action").doAction({
        type: "ir.actions.client",
        tag: "fullscreen_test_action",
    });
    await animationFrame();

    expect(timerService.timerState.startTime).not.toBe(null);
});
