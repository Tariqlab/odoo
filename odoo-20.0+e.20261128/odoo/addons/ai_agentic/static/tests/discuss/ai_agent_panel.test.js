import { defineAIAgenticModels } from "@ai_agentic/../tests/ai_agentic_test_helpers";
import { AIAgent } from "@ai_agentic/../tests/mock_server/mock_models/ai_agent";
import { click, contains, openDiscuss, start, startServer } from "@mail/../tests/mail_test_helpers";
import { test } from "@odoo/hoot";
import { patch } from "@web/core/utils/patch";
import { getService } from "@web/../tests/web_test_helpers";

defineAIAgenticModels();

test.tags("desktop");
test("Toggling agent web search skill removes web search composer action", async () => {
    const pyEnv = await startServer();
    const agentPartnerId = pyEnv["res.partner"].create({ name: "Scoped Agent" });
    const webSearchSkillId = pyEnv["ai.skill"].create({
        name: "Web Search",
        is_native_skill: true,
    });
    const agentId = pyEnv["ai.agent"].create({
        name: "Scoped Agent",
        partner_id: agentPartnerId,
        skill_ids: [webSearchSkillId],
    });
    patch(AIAgent.prototype, {
        _is_web_search_enabled() {
            return this[0].skill_ids.includes(webSearchSkillId);
        },
    });
    await start();
    await openDiscuss();
    getService("mail.store").discuss.setScopedAiAgent(agentId);
    await contains(".o-mail-MessagingMenuEmpty", { text: "No AI Chats yet." });
    await click("button:has([data-icon='add']):text('Chat')");
    await contains(".o_ai_agent_panel");
    await click("button[role='tab']:text('Skills')");
    await contains(".o_ai_agent_panel_list_row:has(span:text('Web Search')) input:checked");
    await click("button[title='More Actions']");

    const webSearchToggleSelector = "button[name='toggle-web-search']";
    await contains(webSearchToggleSelector);
    await click(".o_ai_agent_panel_list_row:has(span:text('Web Search')) input");
    await contains(".o_ai_agent_panel_list_row:has(span:text('Web Search')) input:not(:checked)");
    await click("button[title='More Actions']");
    await contains("button[name='toggle-think-longer']");
    await contains(webSearchToggleSelector, { count: 0 });
});
