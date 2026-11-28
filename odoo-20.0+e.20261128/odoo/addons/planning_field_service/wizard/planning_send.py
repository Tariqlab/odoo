from odoo import models


class PlanningSend(models.TransientModel):
    _inherit = "planning.send"

    def action_send(self):
        draft_slots = self.slot_ids.filtered(
            lambda slot: slot.partner_id and slot.state == "1_draft",
        )
        notification = super().action_send()
        published_slots = draft_slots.filtered(lambda slot: slot.state == "2_published")
        published_slots._send_intervention_scheduled()
        return notification
