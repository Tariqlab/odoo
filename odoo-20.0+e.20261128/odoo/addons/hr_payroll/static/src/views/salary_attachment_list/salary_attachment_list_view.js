import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { ListController } from "@web/views/list/list_controller";
import { listView } from "@web/views/list/list_view";

export class SalaryAttachmentListController extends ListController {
    setup() {
        super.setup();
        this.actionService = useService("action");
    }

    // create the adjustments of several employees at once instead of opening an empty form
    async createRecord() {
        await this.actionService.doAction(
            "hr_payroll.action_hr_salary_attachment_generate_multi_wizard"
        );
    }
}

export const salaryAttachmentListView = {
    ...listView,
    Controller: SalaryAttachmentListController,
};

registry.category("views").add("salary_attachment_list", salaryAttachmentListView);
