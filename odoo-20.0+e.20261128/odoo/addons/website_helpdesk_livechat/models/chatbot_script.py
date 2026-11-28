# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import _, api, models, fields
from odoo.exceptions import ValidationError


class ChatbotScript(models.Model):
    _inherit = 'chatbot.script'

    ticket_count = fields.Integer(string='Generated Ticket Count', compute='_compute_ticket_count', export_string_translation=False)

    @api.constrains('script_step_ids')
    def _validate_script_steps(self):
        """ Ensure that every conversation leading to a 'create_ticket' step goes through a
        'question_email' step first, as the email is required to create the ticket's customer. """
        for script in self:
            if script._can_create_ticket_without_email():
                raise ValidationError(_('An "Email" step type must exist before the "Create Ticket" step for a ticket to be created.'))

    def _can_create_ticket_without_email(self):
        """ Return True if a visitor can reach a 'create_ticket' step without going through a
        'question_email' step, whatever answers they pick. """
        self.ensure_one()
        steps = self.script_step_ids
        # only email and ticket steps, and the questions whose answers lead to them, can change
        # whether the email is asked before the ticket
        branching_steps = steps.filtered(
            lambda step: step.step_type in ('question_email', 'create_ticket'),
        )
        while questions := branching_steps.triggering_answer_ids.script_step_id - branching_steps:
            branching_steps |= questions
        # (step, answers) couples already walked through without reaching a ticket
        checked = set()

        def walk(step, selected_answers):
            while step:
                if step.step_type == 'question_email':
                    return False
                if step.step_type == 'create_ticket':
                    return True
                if step.step_type == 'question_selection':
                    for answer in step.answer_ids:
                        answers = selected_answers | answer
                        next_step = step._fetch_next_step(answers)
                        # only keep the answers that can still change whether the email is asked
                        # before the ticket, so that conversations that only differ by other
                        # answers are walked through once
                        later_steps = branching_steps.filtered(
                            lambda later_step: later_step.sequence > next_step.sequence
                        )
                        answers &= later_steps.triggering_answer_ids
                        if (next_step, answers) in checked:
                            continue
                        checked.add((next_step, answers))
                        if walk(next_step, answers):
                            return True
                    return False
                step = step._fetch_next_step(selected_answers)
            return False

        return walk(steps.sorted()[:1], self.env['chatbot.script.answer'])

    def _compute_ticket_count(self):
        tickets_data = self.env['helpdesk.ticket'].with_context(active_test=False).sudo()._read_group(
            [('utm_reference', 'in', [f'{script._name},{script.id}' for script in self])],
            ['utm_reference'], ['__count']
        )
        mapped_tickets = dict(tickets_data)
        for script in self:
            script.ticket_count = mapped_tickets.get(f'{script._name},{script.id}', 0)

    def action_view_tickets(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('helpdesk.helpdesk_ticket_action_main_tree')
        action['domain'] = [('utm_reference', '=', f'{self._name},{self.id}')]
        action['context'] = {'create': False}
        return action
