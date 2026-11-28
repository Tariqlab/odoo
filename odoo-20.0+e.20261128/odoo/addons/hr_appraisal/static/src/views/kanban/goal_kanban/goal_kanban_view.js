import { registry } from "@web/core/registry";
import { user } from "@web/core/user";
import { onWillStart } from "@odoo/owl";
import { addFieldDependencies } from "@web/model/relational_model/utils";
import { KanbanController } from "@web/views/kanban/kanban_controller";
import { kanbanView } from "@web/views/kanban/kanban_view";

import { useGoalStaticAction } from "@hr_appraisal/views/helper/goal_helper_static_actions/goal_helper_static_actions";

export class GoalKanbanController extends KanbanController {
    setup() {
        super.setup();
        onWillStart(async () => {
            this.isAppraisalUser = await user.hasGroup("hr_appraisal.group_hr_appraisal_user");
        });
        // To check if a goal already have a template
        addFieldDependencies(
            this.model.config.activeFields,
            this.model.config.fields,
            [{name: 'template_goal_id', type:"many2one"}]
        );
    }

    getStaticActionMenuItems() {
        return Object.assign(super.getStaticActionMenuItems(...arguments), useGoalStaticAction(this.model, this.isAppraisalUser));
    }

    async onClickLibrary() {
        return this.actionService.doAction('hr_appraisal.action_hr_appraisal_goal_template_library', {
            additionalContext: { default_employee_id: this.props.context.default_employee_id }
        });
    }
};


export const goalKanbanView = {
    ...kanbanView,
    buttonTemplate: 'hr_appraisal.GoalKanban.buttons',
    Controller: GoalKanbanController,
};

registry.category("views").add("goal_kanban_view", goalKanbanView);
