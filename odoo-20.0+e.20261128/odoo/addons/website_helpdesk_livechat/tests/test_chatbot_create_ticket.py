# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import Command
from odoo.exceptions import ValidationError
from odoo.addons.website_helpdesk_livechat.tests.helpdesk_livechat_chatbot_common import HelpdeskChatbotCase
from odoo.tests import new_test_user, tagged


@tagged("post_install", "-at_install")
class TestChatbotCreateTicket(HelpdeskChatbotCase):

    def test_chatbot_helpdesk_ticket_public_user(self):
        """ Create a ticket from a public user and check that information are correctly propagated. """
        created_ticket = self._chatbot_create_helpdesk_ticket()
        self.assertEqual(created_ticket.partner_email, 'helpme@example.com')
        self.assertEqual(created_ticket.partner_phone, '+32499112233')

        self.assertIn('There is a problem with my printer.', created_ticket.description)
        self.assertIn('helpme@example.com', created_ticket.description)
        self.assertIn('+32499112233', created_ticket.description)

        self.assertFalse(created_ticket.team_id)

        # UTMs
        self.assertEqual(created_ticket.utm_reference, self.chatbot_script)
        self.assertEqual(created_ticket.source_id, self.env.ref("im_livechat.utm_source_chatbot"))
        self.assertEqual(created_ticket.medium_id, self.env.ref("utm.utm_medium_website"))
        self.assertFalse(created_ticket.campaign_id)

    def test_chatbot_helpdesk_ticket_portal_user(self):
        """ Create a ticket from a portal user and check that information are correctly propagated. """
        self.authenticate(self.user_portal.login, self.user_portal.login)
        self.step_helpdesk_create_ticket.write({'helpdesk_team_id': self.helpdesk_team.id})
        created_ticket = self._chatbot_create_helpdesk_ticket()
        # should use email defined on base partner since it's not empty
        self.assertNotEqual(created_ticket.partner_email, "helpme@example.com")
        # phone however WAS empty -> check that it has been updated
        self.assertEqual(created_ticket.partner_phone, '+32499112233')

        self.assertEqual(created_ticket.team_id, self.helpdesk_team)

        # UTMs
        self.assertEqual(created_ticket.utm_reference, self.chatbot_script)
        self.assertEqual(created_ticket.source_id, self.env.ref("im_livechat.utm_source_chatbot"))
        self.assertEqual(created_ticket.medium_id, self.env.ref("utm.utm_medium_website"))
        self.assertFalse(created_ticket.campaign_id)

    def test_chatbot_script_steps_with_create_ticket_conditional_email(self):
        """ Check that the email is always asked before creating a ticket, whatever the answers. """
        def set_triggering_answers(email_answers, ticket_answers):
            self.chatbot_script.write({
                'script_step_ids': [
                    Command.update(
                        self.step_helpdesk_email.id,
                        {'triggering_answer_ids': [Command.set(email_answers.ids)]},
                    ),
                    Command.update(
                        self.step_helpdesk_create_ticket.id,
                        {'triggering_answer_ids': [Command.set(ticket_answers.ids)]},
                    ),
                ],
            })

        answer_buy, answer_pricing, answer_ticket = (
            self.step_dispatch_buy_software,
            self.step_dispatch_pricing,
            self.step_selection_ticket,
        )

        # ticket created for any answer, but email only asked when answering 'answer_ticket'
        with self.assertRaises(ValidationError):
            set_triggering_answers(answer_ticket, self.env['chatbot.script.answer'])
        # ticket also created when answering 'answer_pricing', which skips the email
        with self.assertRaises(ValidationError):
            set_triggering_answers(answer_ticket, answer_ticket | answer_pricing)
        set_triggering_answers(answer_ticket | answer_pricing, answer_ticket)
        # each branch has its own email step ('step_email' is asked when answering 'answer_buy')
        set_triggering_answers(answer_ticket, answer_ticket | answer_buy)

        # ticket depends on a question only asked for 'answer_ticket', which also triggers the email
        question = self.env['chatbot.script.step'].create(
            {
                'answer_ids': [Command.create({'name': "Printer"})],
                'chatbot_script_id': self.chatbot_script.id,
                'message': "Which product is it about?",
                'sequence': 34,
                'step_type': "question_selection",
                'triggering_answer_ids': [Command.link(answer_ticket.id)],
            },
        )
        self.step_helpdesk_create_ticket.sequence = 35
        set_triggering_answers(answer_ticket, question.answer_ids)

        # same question, but now asked when answering 'answer_pricing', which skips the email
        with self.assertRaises(ValidationError):
            self.chatbot_script.write({
                'script_step_ids': [
                    Command.update(
                        question.id,
                        {'triggering_answer_ids': [Command.set(answer_pricing.ids)]},
                    ),
                ],
            })

    def _chatbot_create_helpdesk_ticket(self):
        data = self.make_jsonrpc_request("/im_livechat/get_session", {
            'channel_id': self.livechat_channel.id,
            'chatbot_script_id': self.chatbot_script.id,
        })
        discuss_channel = self.env['discuss.channel'].sudo().browse(data["channel_id"])

        self._post_answer_and_trigger_next_step(
            discuss_channel, chatbot_script_answer=self.step_selection_ticket
        )

        self.assertEqual(discuss_channel.chatbot_current_step_id, self.step_helpdesk_issue)
        self._post_answer_and_trigger_next_step(discuss_channel, 'There is a problem with my printer.')

        self.assertEqual(discuss_channel.chatbot_current_step_id, self.step_helpdesk_email)
        self._post_answer_and_trigger_next_step(discuss_channel, email="helpme@example.com")

        self.assertEqual(discuss_channel.chatbot_current_step_id, self.step_helpdesk_phone)
        self._post_answer_and_trigger_next_step(discuss_channel, '+32499112233')

        self.assertEqual(discuss_channel.chatbot_current_step_id, self.step_helpdesk_create_ticket)
        return self.env["helpdesk.ticket"].search(
            [("origin_channel_id", "=", discuss_channel.id)], order="id desc", limit=1
        )

    def test_create_ticket_from_chatbot(self):
        helpdesk_team = self.env["helpdesk.team"].create({"name": "Helpdesk Team"})
        chatbot_script = self.env["chatbot.script"].create({"title": "Create ticket bot"})
        self.env["chatbot.script.step"].create(
            [
                {
                    "chatbot_script_id": chatbot_script.id,
                    "message": "Hello, how can I help you?",
                    "step_type": "free_input_single",
                },
                {
                    "step_type": "question_email",
                    "chatbot_script_id": chatbot_script.id,
                    "message": "Would you mind leaving your email address so that we can reach you back?",
                },
                {
                    "step_type": "create_ticket",
                    "helpdesk_team_id": helpdesk_team.id,
                    "chatbot_script_id": chatbot_script.id,
                    "message": "Thank you, you should hear back from us very soon!",
                },
            ]
        )
        livechat_channel = self.env["im_livechat.channel"].create(
            {
                "name": "Create ticket channel",
                "rule_ids": [
                    Command.create(
                        {
                            "regex_url": "/",
                            "chatbot_script_id": chatbot_script.id,
                        }
                    )
                ],
            }
        )
        self.start_tour(
            f"/im_livechat/support/{livechat_channel.id}", "website_helpdesk_livechat.create_ticket_from_chatbot"
        )
        ticket = self.env["helpdesk.ticket"].search([("origin_channel_id", "=", livechat_channel.channel_ids.id)])
        self.assertEqual(ticket.name, "I'd like to know more about the Helpdesk application.")
