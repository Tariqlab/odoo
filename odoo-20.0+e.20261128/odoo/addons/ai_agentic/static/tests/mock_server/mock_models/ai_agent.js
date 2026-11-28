import { AIAgent as AIAgentBase } from "@ai/../tests/mock_server/mock_models/ai_agent";

import { fields } from "@web/../tests/web_test_helpers";

export class AIAgent extends AIAgentBase {
    custom_skill_ids = fields.Many2many({ relation: "ai.skill" });

    _views = {
        form: `<form>
            <field name="image_128" widget="image"/>
            <field name="name"/>
            <field name="subtitle"/>
            <field name="system_prompt"/>
            <field name="skill_ids" widget="many2many_checkboxes" domain="[('is_native_skill', '=', True)]"/>
            <field name="custom_skill_ids" widget="ai_agent_panel_skill_x2many" mode="list" domain="[('is_native_skill', '=', False)]">
                <list>
                    <field name="name"/>
                </list>
            </field>
            <field name="allowed_agent_ids" widget="ai_agent_panel_agent_x2many" mode="list" domain="[('id', '!=', id)]">
                <list>
                    <field name="id"/>
                    <field name="name"/>
                    <field name="subtitle"/>
                </list>
            </field>
        </form>`,
    };

    // Mirrors `ai_agentic/models/ai_agent.py` `open_agent_chat`.
    open_agent_chat(idOrIds) {
        const agent = this.browse(idOrIds)[0];
        const session = this.env["ai.session"]
            ._filter([
                ["agent_id", "=", agent.id],
                ["ai_composer_id", "=", false],
            ])
            .find((session) => {
                const channel = this.env["discuss.channel"].browse(session.channel_id)[0];
                return channel.channel_type === "ai_chat" && !channel.message_ids?.length;
            });
        let channelId = session?.channel_id;
        if (!channelId) {
            channelId = this.browse(agent.id)._create_ai_chat_channel();
            this.env["ai.session"].create({ agent_id: agent.id, channel_id: channelId });
        }
        return {
            type: "ir.actions.client",
            tag: "mail.action_discuss",
            context: {
                active_id: `discuss.channel_${channelId}`,
                scoped_ai_agent_id: agent.id,
            },
        };
    }
}
