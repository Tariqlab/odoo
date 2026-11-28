import { beforeEach, describe, expect, test } from "@odoo/hoot";
import { createBasicChart } from "@spreadsheet/../tests/helpers/commands";
import { defineSpreadsheetModels, getBasicServerData } from "@spreadsheet/../tests/helpers/data";
import { insertChartInSpreadsheet } from "@spreadsheet/../tests/helpers/chart";
import { insertListInSpreadsheet } from "@spreadsheet/../tests/helpers/list";
import {
    insertPivot,
    setupCollaborativeEnv,
    spExpect,
} from "@spreadsheet_edition/../tests/helpers/collaborative_helpers";

describe.current.tags("headless");
defineSpreadsheetModels();

/** @typedef {import("@spreadsheet/o_spreadsheet/o_spreadsheet").Model} Model */

let alice, bob, charlie, network;

beforeEach(async () => {
    ({ alice, bob, charlie, network } = await setupCollaborativeEnv(getBasicServerData()));
});

test("Chart link to odoo datasource on figure deletion", async () => {
    const chartId = "1";
    const sheetId = alice.getters.getActiveSheetId();
    createBasicChart(alice, chartId, {}, undefined, "figure1");
    await network.concurrent(() => {
        alice.dispatch("DELETE_FIGURE", { figureId: "figure1", sheetId });
        bob.dispatch("UPDATE_ODOO_LINK_TO_CHART", {
            chartId,
            odooDataSource: { dataSourceCoreId: "pivotId", type: "pivot" },
        });
    });
    spExpect([alice, bob, charlie]).toHaveSynchronizedValue(
        (user) => user.getters.getFigures(sheetId),
        []
    );
    spExpect([alice, bob, charlie]).toHaveSynchronizedValue(
        (user) => user.getters.getChartOdooLink(chartId),
        undefined
    );
});

test("Chart link to odoo datasource on pivot deletion", async () => {
    const chartId = "1";
    createBasicChart(alice, chartId);
    await insertPivot(alice);
    const pivotId = "PIVOT#1";
    let result;
    await network.concurrent(() => {
        alice.dispatch("REMOVE_PIVOT", { pivotId });
        result = bob.dispatch("UPDATE_ODOO_LINK_TO_CHART", {
            chartId,
            odooLink: { type: "dataSource", dataSourceType: "pivot", dataSourceCoreId: pivotId },
        });
    });
    expect(result.isSuccessful).toBe(true);
    spExpect([alice, bob, charlie]).toHaveSynchronizedValue(
        (user) => user.getters.getChartOdooLink(chartId),
        undefined
    );
});

test("Chart link to odoo datasource on list deletion", async () => {
    const chartId = "1";
    createBasicChart(alice, chartId);
    const listId = alice.getters.getNextListId();
    insertListInSpreadsheet(alice, { model: "partner", columns: [{ name: "foo", string: "Foo" }] });
    let result;
    await network.concurrent(() => {
        alice.dispatch("REMOVE_ODOO_LIST", { listId });
        result = bob.dispatch("UPDATE_ODOO_LINK_TO_CHART", {
            chartId,
            odooLink: { type: "dataSource", dataSourceType: "list", dataSourceCoreId: listId },
        });
    });
    expect(result.isSuccessful).toBe(true);
    spExpect([alice, bob, charlie]).toHaveSynchronizedValue(
        (user) => user.getters.getChartOdooLink(chartId),
        undefined
    );
});

test("Chart link to odoo datasource on odoo chart deletion", async () => {
    const chartId = "1";
    const sheetId = alice.getters.getActiveSheetId();
    createBasicChart(alice, chartId);
    const odooChartId = insertChartInSpreadsheet(alice, "line");
    const figureId = alice.getters.getFigureIdFromChartId(odooChartId);
    let result;
    await network.concurrent(() => {
        alice.dispatch("DELETE_FIGURE", { figureId, sheetId });
        result = bob.dispatch("UPDATE_ODOO_LINK_TO_CHART", {
            chartId,
            odooLink: { type: "dataSource", dataSourceType: "chart", dataSourceCoreId: odooChartId },
        });
    });
    expect(result.isSuccessful).toBe(true);
    spExpect([alice, bob, charlie]).toHaveSynchronizedValue(
        (user) => user.getters.getFigures(sheetId).length,
        1
    );
    spExpect([alice, bob, charlie]).toHaveSynchronizedValue(
        (user) => user.getters.getChartOdooLink(chartId),
        undefined
    );
});

test("Chart link to odoo datasource on odoo chart deletion with DELETE_FIGURE", async () => {
    const chartId = "1";
    const sheetId = alice.getters.getActiveSheetId();
    createBasicChart(alice, chartId);
    const odooChartId = insertChartInSpreadsheet(alice, "line");
    const figureId = alice.getters.getFigureIdFromChartId(odooChartId);
    let result;
    await network.concurrent(() => {
        alice.dispatch("DELETE_FIGURE", { figureId, sheetId });
        result = bob.dispatch("UPDATE_ODOO_LINK_TO_CHART", {
            chartId,
            odooLink: { type: "dataSource", dataSourceType: "chart", dataSourceCoreId: odooChartId },
        });
    });
    expect(result.isSuccessful).toBe(true);
    spExpect([alice, bob, charlie]).toHaveSynchronizedValue(
        (user) => user.getters.getChartOdooLink(chartId),
        undefined
    );
});

test("Chart link to an odoo menu is kept on concurrent pivot deletion", async () => {
    const chartId = "1";
    createBasicChart(alice, chartId);
    await insertPivot(alice);
    const odooLink = { type: "odooMenu", odooMenuId: "menu_with_xml_id" };
    await network.concurrent(() => {
        alice.dispatch("REMOVE_PIVOT", { pivotId: "PIVOT#1" });
        bob.dispatch("UPDATE_ODOO_LINK_TO_CHART", { chartId, odooLink });
    });
    spExpect([alice, bob, charlie]).toHaveSynchronizedValue(
        (user) => user.exportData().odooLinkReferences?.[chartId],
        odooLink
    );
});
