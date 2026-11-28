import { describe, expect, test } from "@odoo/hoot";
import { queryAllTexts } from "@odoo/hoot-dom";
import { getService, mountWithCleanup, onRpc } from "@web/../tests/web_test_helpers";
import { WebClient } from "@web/webclient/webclient";
import { FrequencyViewerLocalConfig } from "@timesheet_grid/components/aw_timesheet/frequency_viewer/frequency_viewer_local_config";

import { defineHelpdeskTimesheetModels } from "./helpdesk_timesheet_models";

describe.current.tags("desktop");
defineHelpdeskTimesheetModels();

test("the frequency viewer resolves the ticket of a learnt match", async () => {
    localStorage.clear();
    localStorage.setItem(
        "aw_timesheet_suggestion_project_matching",
        JSON.stringify([
            {
                suggestion: "Printer - Odoo",
                data: { project_id: 1, helpdesk_ticket_id: 2 },
                datetime: "2026-01-01T10:00:00.000Z",
            },
        ])
    );
    onRpc("account.analytic.line", "resolve_assistant_models_targets", () => ({
        "helpdesk.ticket": { 2: { project_id: 1 } },
    }));

    await mountWithCleanup(WebClient);
    await getService("action").doAction({ type: "ir.actions.client", tag: "frequency_viewer" });

    expect(".o_data_row").toHaveCount(1);
    expect(queryAllTexts(".o_data_row .o_data_cell")).toInclude("Ticket 2");
});

test("the project learned with a ticket is checked through the ticket", async () => {
    // ticket 2 was learned on project 2, then moved to project 1
    localStorage.clear();
    localStorage.setItem(
        "aw_timesheet_suggestion_project_matching",
        JSON.stringify(
            [
                ["Ticket", { project_id: 1, helpdesk_ticket_id: 1 }],
                ["Moved ticket", { project_id: 2, helpdesk_ticket_id: 2 }],
            ].map(([suggestion, data]) => ({
                suggestion,
                data,
                datetime: luxon.DateTime.now().toISO(),
            }))
        )
    );
    let idsPerModel;
    onRpc("account.analytic.line", "resolve_assistant_models_targets", ({ args }) => {
        idsPerModel = args[0];
        return {
            "helpdesk.ticket": {
                1: { project_id: 1 },
                2: { project_id: 1 },
            },
        };
    });
    await mountWithCleanup(WebClient);
    const config = new FrequencyViewerLocalConfig();
    await config.load(getService("orm"));

    expect(idsPerModel).toEqual({ "helpdesk.ticket": [1, 2] });
    expect(Object.keys(config.scores.ticket)).toEqual([
        JSON.stringify({ project_id: 1, helpdesk_ticket_id: 1 }),
    ]);
    expect(config.scores["moved ticket"]).toEqual({});
});
