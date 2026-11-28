import { patch } from "@web/core/utils/patch";
import { FrequencyViewerLocalConfig } from "@timesheet_grid/components/aw_timesheet/frequency_viewer/frequency_viewer_local_config";

patch(FrequencyViewerLocalConfig.prototype, {
    getMatchTarget(data) {
        // a timesheet is linked to a task or to a ticket, never to both
        if (data.helpdesk_ticket_id) {
            return ["helpdesk.ticket", data.helpdesk_ticket_id];
        }
        return super.getMatchTarget(data);
    },
});
