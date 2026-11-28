from dateutil.relativedelta import relativedelta

from odoo.addons.mail.tests.common import MailCase

from .common import TestPlanningFieldServiceCommon


class TestPlanningFieldServiceConfirmationEmail(TestPlanningFieldServiceCommon, MailCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner.email = 'customer@example.com'
        cls.default_template = cls.env.ref(
            'planning_field_service.mail_template_data_intervention_details',
        )

    def test_confirmation_email_sent_when_shift_is_published(self):
        self.assertTrue(self.env.company.field_service_confirmation_email)
        self.assertEqual(self.env.company.field_service_confirmation_mail_template_id, self.default_template)
        self.intervention.state = "1_draft"
        with self.mock_mail_gateway():
            self.intervention.action_send()
        self.assertTrue(self._find_mail_mail_wemail('customer@example.com', 'sent'))

    def test_confirmation_email_sent_when_employee_has_no_email(self):
        self.george_employee.work_email = False
        self.intervention.state = "1_draft"
        with self.mock_mail_gateway():
            action = self.intervention.action_send()
        self.assertEqual(action["params"]["type"], "warning")
        self.assertTrue(self._find_mail_mail_wemail("customer@example.com", "sent"))

    def test_confirmation_email_not_sent_when_shift_is_sent_again(self):
        self.assertEqual(self.intervention.state, "2_published")
        with self.mock_mail_gateway():
            action = self.intervention.action_send()
        self.assertEqual(action["params"]["type"], "success")
        self.assertTrue(self._new_mails)
        self.assertNotIn(self.partner, self._new_mails.recipient_ids)

    def test_confirmation_email_sent_by_wizard_for_published_shifts_only(self):
        self.george_employee.work_email = False
        self.marcel_employee.work_email = "marcel@example.com"
        partner_george, partner_marcel = self.env["res.partner"].create([
            {"name": "Customer of George", "email": "george.customer@example.com"},
            {"name": "Customer of Marcel", "email": "marcel.customer@example.com"},
        ])
        start = self.intervention.start_datetime + relativedelta(days=1)
        end = self.intervention.end_datetime + relativedelta(days=1)
        shift_george, shift_marcel = self.env["planning.slot"].create([
            {
                "partner_id": partner_george.id,
                "resource_ids": self.george_employee.resource_id.ids,
                "start_datetime": start,
                "end_datetime": end,
            },
            {
                "partner_id": partner_marcel.id,
                "resource_ids": self.marcel_employee.resource_id.ids,
                "start_datetime": start,
                "end_datetime": end,
            },
        ])
        wizard = self.env["planning.send"].create({
            "start_datetime": start,
            "end_datetime": end,
            "employee_ids": (self.george_employee + self.marcel_employee).ids,
        })
        with self.mock_mail_gateway():
            action = wizard.action_send()
        self.assertEqual(action["params"]["type"], "info")
        self.assertEqual(shift_george.state, "1_draft")
        self.assertEqual(shift_marcel.state, "2_published")
        self.assertEqual(self._new_mails.recipient_ids, partner_marcel)
        with self.mock_mail_gateway():
            action = wizard.action_send()
        self.assertEqual(action["params"]["type"], "info")
        self.assertTrue(self._new_mails)
        self.assertFalse(self._new_mails.recipient_ids)

    def test_confirmation_email_sent_by_publish_and_send_for_draft_shifts_only(self):
        draft_customer = self.env["res.partner"].create({
            "name": "Customer of the draft shift",
            "email": "draft.customer@example.com",
        })
        self.second_intervention.write({"partner_id": draft_customer.id, "state": "1_draft"})
        self.assertEqual(self.intervention.state, "2_published")
        slots = self.intervention | self.second_intervention
        with self.mock_mail_gateway():
            action = slots.action_planning_publish_and_send()
        self.assertEqual(action["params"]["type"], "success")
        self.assertEqual(self.second_intervention.state, "2_published")
        self.assertEqual(self._new_mails.recipient_ids, draft_customer)

    def test_confirmation_email_not_sent_when_disabled(self):
        self.env.company.field_service_confirmation_email = False
        with self.mock_mail_gateway():
            self.intervention._send_intervention_scheduled()
        self.assertFalse(self._new_mails)

    def test_confirmation_email_uses_company_template(self):
        custom_template = self.default_template.copy({
            'name': 'Custom Shift Scheduled',
            'subject': 'Custom Confirmation Subject',
        })
        self.env.company.field_service_confirmation_mail_template_id = custom_template
        with self.mock_mail_gateway():
            self.intervention._send_intervention_scheduled()
        self.assertEqual(
            self._find_mail_mail_wemail('customer@example.com', 'sent').subject,
            'Custom Confirmation Subject',
        )

    def test_archiving_template_disables_confirmation_email(self):
        custom_template = self.default_template.copy({'name': 'Template To Archive'})
        self.env.company.field_service_confirmation_mail_template_id = custom_template
        custom_template.action_archive()
        self.assertFalse(self.env.company.field_service_confirmation_email)
        self.assertFalse(self.env.company.field_service_confirmation_mail_template_id)

    def test_deleting_template_disables_confirmation_email(self):
        custom_template = self.default_template.copy({'name': 'Template To Delete'})
        self.env.company.field_service_confirmation_mail_template_id = custom_template
        custom_template.unlink()
        self.assertFalse(self.env.company.field_service_confirmation_email)
        self.assertFalse(self.env.company.field_service_confirmation_mail_template_id)

    def test_archiving_template_disables_confirmation_email_for_every_company(self):
        other_company = self.env['res.company'].create({'name': 'Other Company'})
        custom_template = self.default_template.copy({'name': 'Template To Archive'})
        (self.env.company | other_company).field_service_confirmation_mail_template_id = custom_template
        custom_template.with_context(allowed_company_ids=self.env.company.ids).action_archive()
        self.assertFalse(other_company.field_service_confirmation_email)
        self.assertFalse(other_company.field_service_confirmation_mail_template_id)

    def test_confirmation_email_sent_for_multiple_shifts_at_once(self):
        self.second_intervention.partner_id = self.partner
        with self.mock_mail_gateway():
            (self.intervention | self.second_intervention)._send_intervention_scheduled()
        self.assertEqual(len(self._new_mails), 2)
