import { aiModels } from "@ai/../tests/ai_test_helpers";
import { defineModels } from "@web/../tests/web_test_helpers";
import { AIAgent } from "./mock_server/mock_models/ai_agent";

export function defineAIAgenticModels() {
    return defineModels(aiAgenticModels);
}

export const aiAgenticModels = {
    ...aiModels,
    AIAgent,
};
