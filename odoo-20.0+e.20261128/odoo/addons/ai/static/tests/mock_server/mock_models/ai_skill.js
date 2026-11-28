import { fields, models } from "@web/../tests/web_test_helpers";

export class AISkill extends models.ServerModel {
    _name = "ai.skill";

    name = fields.Char();
    type = fields.Char();
    is_native_skill = fields.Boolean();
}
