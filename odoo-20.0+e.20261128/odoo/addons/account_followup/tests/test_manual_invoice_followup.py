from io import BytesIO

from odoo import Command, fields
from odoo.tests import tagged
from odoo.tools import file_open, html2plaintext, format_amount
from odoo.tools.pdf import PdfReader
from odoo.addons.account.tests.test_account_move_send import TestAccountMoveSendCommon
from odoo.addons.account_followup.tests.common import TestAccountFollowupCommon
from odoo.addons.mail.tests.common import MailCommon


@tagged('post_install', '-at_install')
class TestManualInvoiceFollowup(TestAccountMoveSendCommon, TestAccountFollowupCommon, MailCommon):

    _test_user_groups = None  # FIXME list needed groups

    def _assert_partner_mail_message_attchments(self, partner, expected_attachments):
        # reminder log is added on the partner, so fetch the message from the partner
        message = self._get_mail_message(partner)
        self.assertRecordValues(message.attachment_ids.sorted('name'), expected_attachments)

    def _assert_partner_reminder_template_contains_value(self, partner, moves, value):
        # check if the preview has the correct value
        wizard = self.env['account_followup.manual_reminder'].create(
            {
                'move_ids': moves.ids,
                'template_id': self.env.ref('account_followup.mail_template_partner_payment_kind_reminder', raise_if_not_found=False).id,
            }
        )

        self.assertIn(value, html2plaintext(wizard.preview_body))

        # check if the actual sent email has the correct value
        with self.allow_pdf_render():
            wizard.send_reminder()
        message = self._get_mail_message(partner)
        self.assertIn(value, html2plaintext(message.body))

    def test_single_invoice_manual_followup(self):
        """
        Test single-invoice manual reminder behavior.

        The first send is treated as a regular invoice sending and only includes the
        invoice PDF attachment. The second send is treated as a reminder, so it
        includes both the open items report and the invoice PDF.
        """

        invoice = self.init_invoice("out_invoice", partner=self.partner_a.id, invoice_date='2026-01-01', amounts=[1000], post=True)
        # Send invoice
        wizard = self.create_send_and_print(invoice, sending_methods=['email'])
        wizard.action_send_and_print()
        invoice_pdf_values = {
            'mimetype': 'application/pdf',
            'name': 'INV_2026_00001.pdf',
            'placeholder': True,
        }
        self._assert_mail_attachments_widget(wizard, [invoice_pdf_values])

        # Resend invoice so it will be followup and attched open items report
        target_template = self.env.ref('account_followup.mail_template_invoice_payment_kind_reminder')
        wizard = self.create_send_and_print(invoice, sending_methods=['email'])
        wizard.template_id = target_template
        with self.allow_pdf_render():
            wizard.action_send_and_print()
        open_items_report_values = {
            'id': f'placeholder_{self._get_followup_file_name()}',
            'name': self._get_followup_file_name(),
            'mimetype': 'application/pdf',
            'placeholder': True,
            'dynamic_followup': True,
        }
        self._assert_mail_attachments_widget(wizard, [open_items_report_values, invoice_pdf_values])

        # Check that the attachments are correctly linked to the mail.message of the partner
        report_attachment = self.env['ir.attachment'].search([
            ('res_model', '=', 'res.partner'),
            ('res_id', '=', invoice.partner_id.id),
            ('name', 'like', self._get_followup_file_name()),
        ], limit=1)
        expected_attachment_values = [
            {
                'name': report_attachment.name,
                'raw': report_attachment.raw,
            },
            {
                'name': invoice.invoice_pdf_report_id.name,
                'raw': invoice.invoice_pdf_report_id.raw,
            },
        ]
        self._assert_partner_mail_message_attchments(self.partner_a, expected_attachment_values)

    def test_multiple_invoices_manual_followup(self):
        """
        Test multi-invoice manual reminder behavior in batch.

        In a first batch send, invoices are processed as regular invoice sending.
        When reminders are later sent for the same invoices, each partner receives
        the invoice PDF attachments plus one open items follow-up report.
        """

        def get_open_items_report_attachment(partner):
            return self.env['ir.attachment'].search([
                ('res_model', '=', 'res.partner'),
                ('res_id', '=', partner.id),
                ('name', 'like', self._get_followup_file_name()),
            ], limit=1)

        invoice1 = self.init_invoice("out_invoice", partner=self.partner_a.id, invoice_date='2026-01-01', amounts=[1000], post=True)
        invoice2 = self.init_invoice("out_invoice", partner=self.partner_a.id, invoice_date='2026-01-02', amounts=[1000], post=True)
        invoice3 = self.init_invoice("out_invoice", partner=self.partner_b.id, invoice_date='2026-01-03', amounts=[1000], post=True)
        moves = invoice1 + invoice2 + invoice3
        # Send invoice in batch
        wizard = self.create_send_and_print(moves)
        wizard.action_send_and_print()
        with self.enter_registry_test_mode():
            self.env.ref('account.ir_cron_account_move_send').method_direct_trigger()

        # Send reminder in batch
        wizard = self.env['account_followup.manual_reminder'].create(
            {
                'move_ids': moves.ids,
                'template_id': self.env.ref('account_followup.mail_template_partner_payment_kind_reminder', raise_if_not_found=False).id,
            }
        )
        with self.allow_pdf_render():
            wizard.send_reminder()

        # for parttner_a
        report_attachment = get_open_items_report_attachment(self.partner_a)
        expected_attachment_values = [
            {
                'name': report_attachment.name,
                'raw': report_attachment.raw,
            },
            {
                'name': invoice1.invoice_pdf_report_id.name,
                'raw': invoice1.invoice_pdf_report_id.raw,
            },
            {
                'name': invoice2.invoice_pdf_report_id.name,
                'raw': invoice2.invoice_pdf_report_id.raw,
            }
        ]
        self._assert_partner_mail_message_attchments(self.partner_a, expected_attachment_values)

        # for partner_b
        report_attachment = get_open_items_report_attachment(self.partner_b)
        expected_attachment_values = [
            {
                'name': report_attachment.name,
                'raw': report_attachment.raw,
            },
            {
                'name': invoice3.invoice_pdf_report_id.name,
                'raw': invoice3.invoice_pdf_report_id.raw,
            },
        ]
        self._assert_partner_mail_message_attchments(self.partner_b, expected_attachment_values)

    def test_manual_followup_invoice_attachments(self):
        invoice_1 = self.init_invoice("out_invoice", amounts=[1000], post=True)
        invoice_2 = self.init_invoice("out_invoice", amounts=[2000], post=True)
        invoice_3 = self.init_invoice("out_invoice", amounts=[3000], post=True)
        invoice_4 = self.init_invoice("out_invoice", amounts=[4000], post=True)
        invoice_5 = self.init_invoice("out_invoice", amounts=[5000], post=True)
        with file_open('base/tests/files/file.pdf', 'rb') as pdf_file:
            pdf_content = pdf_file.read()

        attachment_1 = self.env['ir.attachment'].create({
            'name': 'att_1.pdf',
            'res_id': invoice_1.id,
            'res_model': 'account.move',
            'raw': pdf_content,
            'type': 'binary',
        })
        invoice_1._message_set_main_attachment_id(attachment_1)

        attachment_2 = self.env['ir.attachment'].create([{
            'name': 'att_2.pdf',
            'res_id': invoice_2.id,
            'res_model': 'account.move',
            'res_field': 'invoice_pdf_report_file',  # simulates send & print
            'raw': pdf_content,
            'type': 'binary',
        }])

        # Attachement 3.1 should be ignored because Send & Print invoices take precedence
        attachment_3_1 = self.env['ir.attachment'].create({
            'name': 'att_3_1.pdf',
            'res_id': invoice_3.id,
            'res_model': 'account.move',
            'raw': pdf_content,
            'type': 'binary',
        })
        invoice_3._message_set_main_attachment_id(attachment_3_1)
        attachment_3_2 = self.env['ir.attachment'].create([{
            'name': 'att_3_2.pdf',
            'res_id': invoice_3.id,
            'res_model': 'account.move',
            'res_field': 'invoice_pdf_report_file',  # simulates send & print
            'raw': pdf_content,
            'type': 'binary',
        }])

        # No attachement for invoice_4

        # Attachement 5 should be ignored because it is not from Send & Print and not set as the main attachment
        self.env['ir.attachment'].create({
            'name': 'att_5.pdf',
            'res_id': invoice_5.id,
            'res_model': 'account.move',
            'raw': pdf_content,
            'type': 'binary',
        })

        wizard = self.env['account_followup.manual_reminder'].create({
            'move_ids': (invoice_1 + invoice_2 + invoice_3 + invoice_4 + invoice_5).ids,
            'template_id': self.env.ref('account_followup.mail_template_partner_payment_kind_reminder').id,
        })
        with self.allow_pdf_render():
            wizard.send_reminder()

        report_attachment = self.env['ir.attachment'].search([
            ('res_model', '=', 'res.partner'),
            ('res_id', '=', self.partner_a.id),
            ('name', '=', self._get_followup_file_name()),
        ], limit=1)
        self._assert_partner_mail_message_attchments(self.partner_a,
            [
                {'name': attachment.name}
                for attachment in report_attachment + attachment_1 + attachment_2 + attachment_3_2
            ],
        )

    def test_differing_currency_from_company(self):
        """
        Ensure that the currency of the selected invoice(s) is respected and the amount is correct
        despite the currently selected company having a different currency
        """
        euro_currency = self.env["res.currency"].search([["name", "=", "EUR"]])
        self.assertNotEqual(euro_currency.id, self.env.company.currency_id.id)

        invoice1 = self.init_invoice("out_invoice", partner=self.partner_a.id, invoice_date='2026-01-01', amounts=[100], currency=euro_currency.id, post=True)
        invoice2 = self.init_invoice("out_invoice", partner=self.partner_a.id, invoice_date='2026-01-02', amounts=[200], currency=euro_currency.id, post=True)
        moves = invoice1 + invoice2

        self._assert_partner_reminder_template_contains_value(self.partner_a, moves, format_amount(self.env, 300, euro_currency))

    def test_multiple_currency_invoices(self):
        """
        Ensure when sending out invoices with different currencies that the company
        currency is used and the proper amount is present
        """
        euro_currency = self.env["res.currency"].search([["name", "=", "EUR"]])
        comp_currency = self.env.company.currency_id
        self.assertNotEqual(euro_currency.id, comp_currency.id)

        invoice1 = self.init_invoice("out_invoice", partner=self.partner_a.id, invoice_date='2026-01-01', amounts=[100], currency=euro_currency.id, post=True)
        invoice2 = self.init_invoice("out_invoice", partner=self.partner_a.id, invoice_date='2026-01-02', amounts=[200], currency=comp_currency.id, post=True)
        moves = invoice1 + invoice2
        total_amount = sum(inv.amount_residual_signed for inv in moves)

        self._assert_partner_reminder_template_contains_value(self.partner_a, moves, format_amount(self.env, total_amount, comp_currency))

    def test_reminder_groups_by_commercial_partner(self):
        """Send one reminder to the billing contact for child-contact invoices.

        The email shows overdue amounts; the PDF includes all outstanding invoices.
        """

        commercial_partner = self.env['res.partner'].create({
            'name': 'Test Company',
            'email': 'company@example.com',
        })
        contacts = self.env['res.partner'].create([
            {'name': name, 'parent_id': commercial_partner.id, 'email': 'contact@example.com'}
            for name in ('Contact A', 'Contact B')
        ])

        billing_contact = self.env['res.partner'].create({
            'name': 'Billing Contact',
            'parent_id': commercial_partner.id,
            'type': 'invoice',
            'email': 'billing@example.com',
        })
        invoices = self.env['account.move']
        for contact in contacts:
            invoice = self.env['account.move'].create({
                'move_type': 'out_invoice',
                'partner_id': contact.id,
                'invoice_date': '2026-01-01',
                'invoice_date_due': '2026-01-01',
                'invoice_line_ids': [Command.create({
                    'name': 'Test Product',
                    'price_unit': 100,
                    'tax_ids': [],
                })],
            })
            invoice.action_post()
            invoices |= invoice
        # Invoice not selected in the wizard, but belonging to the same company.
        extra_invoice = self.env['account.move'].create({
            'move_type': 'out_invoice',
            'partner_id': commercial_partner.id,
            'invoice_date': '2026-01-01',
            'invoice_date_due': '2026-01-01',
            'invoice_line_ids': [Command.create({
                'name': 'Test Product',
                'price_unit': 150,
                'tax_ids': [],
            })],
        })
        extra_invoice.action_post()
        # A future-due invoice belongs in the PDF, but not the overdue email amount.
        future_invoice = extra_invoice.copy({
            'invoice_date': fields.Date.context_today(self.env.user),
            'invoice_date_due': fields.Date.add(fields.Date.context_today(self.env.user), days=30),
        })
        future_invoice.action_post()
        self.assertEqual(commercial_partner.total_due_followup, 500)
        self.assertEqual(commercial_partner.total_overdue_followup, 350)
        template = self.env['mail.template'].create({
            'name': 'Test Reminder',
            'model_id': self.env['ir.model']._get_id('res.partner'),
            'body_html': '<p>Overdue amount: <t t-out="ctx.get(\'amount_due\')"/></p>',
        })
        wizard = self.env['account_followup.manual_reminder'].create({
            'move_ids': [Command.set(invoices.ids)],
            'template_id': template.id,
        })
        self.assertIn('Overdue amount: 350', wizard.preview_body)
        with self.allow_pdf_render():
            wizard.send_reminder()
        messages = commercial_partner.message_ids
        self.assertTrue(
            messages,
            "A reminder should be posted on the commercial partner.",
        )
        # Log on the company while addressing its billing contact.
        reminder_messages = messages.filtered(
            lambda message: billing_contact in message.partner_ids
        )
        self.assertEqual(len(reminder_messages), 1)
        self.assertEqual(reminder_messages.partner_ids, billing_contact)
        # Check the rendered reminder amount.
        self.assertIn('Overdue amount: 350', reminder_messages.body)
        self.assertNotIn('500', reminder_messages.body)
        # Check that the follow-up report is attached.
        report_attachment = self.env['ir.attachment'].search([
            ('res_model', '=', 'res.partner'),
            ('res_id', '=', commercial_partner.id),
            ('name', '=', self._get_followup_file_name()),
        ], limit=1)
        self.assertTrue(
            report_attachment,
            "Follow-up report should be generated for the commercial partner.",
        )
        self.assertIn(report_attachment, reminder_messages.attachment_ids)
        text = ''.join(page.extract_text() for page in PdfReader(BytesIO(report_attachment.raw)).pages)
        for invoice in invoices | extra_invoice | future_invoice:
            self.assertIn(invoice.name, text)

    def test_child_contact_send_and_print_followup(self):
        """Send & Print includes the child-contact invoice in the company report."""

        # Create an invoice contact belonging to the commercial partner.
        contact = self.env['res.partner'].create({
            'name': 'Invoice Contact',
            'parent_id': self.partner_a.id,
            'email': 'invoice@example.com',
            'type': 'invoice',
        })
        # Post an overdue invoice for the child contact.
        invoice = self.init_invoice(
            'out_invoice', partner=contact.id, invoice_date='2026-01-01',
            amounts=[100], post=True,
        )
        # Send the invoice once so the next send is treated as a reminder.
        wizard = self.create_send_and_print(invoice, sending_methods=['email'])
        wizard.action_send_and_print()

        wizard = self.create_send_and_print(invoice, sending_methods=['email'])
        wizard.template_id = self.env.ref('account_followup.mail_template_invoice_payment_kind_reminder')
        self.assertTrue(invoice.is_overdue_invoice())
        filename = self._get_followup_file_name()
        placeholders = [att for att in wizard.mail_attachments_widget if att.get('dynamic_followup')]
        self.assertEqual([att['name'] for att in placeholders], [filename])
        # Send the reminder and generate the actual follow-up PDF.
        with self.allow_pdf_render():
            wizard.action_send_and_print()

        # The reminder and report must be linked to the commercial partner.
        message = self._get_mail_message(self.partner_a)
        report_attachment = message.attachment_ids.filtered(lambda att: att.name == filename)
        self.assertEqual(len(report_attachment), 1)
        self.assertEqual(report_attachment.res_model, 'res.partner')
        self.assertEqual(report_attachment.res_id, self.partner_a.id)

        # Check the attached PDF contains the child contact's outstanding invoice.
        text = ''.join(page.extract_text() for page in PdfReader(BytesIO(report_attachment.raw)).pages)
        self.assertIn(invoice.name, text)

        # Sending the reminder must update the invoice reminder date.
        self.assertEqual(invoice.last_reminder, fields.Date.context_today(invoice))
