from odoo import api, fields, models


class Account_FollowupManual_Reminder(models.TransientModel):
    _name = 'account_followup.manual_reminder'
    _inherit = ['mail.composer.mixin']
    _description = "Wizard for sending manual reminders to clients"

    move_ids = fields.Many2many(comodel_name='account.move')
    preview_subject = fields.Char('Subject Preview', compute='_compute_preview_fields')
    preview_body = fields.Html('Body Preview', compute='_compute_preview_fields')
    alerts = fields.Json(compute='_compute_alerts')

    @api.depends('template_id', 'move_ids')
    def _compute_preview_fields(self):
        """Render template preview with selected customer as sample.
        If several customers are selected, the first one is used as preview
        record and the overdue amount for that customer is injected in context,
        similarly to the actual send flow.
        """
        for wizard in self:
            if not wizard.template_id or not wizard.move_ids:
                wizard.preview_subject = False
                wizard.preview_body = False
                continue

            partner = wizard.move_ids[:1].commercial_partner_id
            currencies = partner.unreconciled_aml_ids.filtered(lambda line: not line.no_followup).currency_id
            overdue_currency = currencies if len(currencies) == 1 else partner.currency_id
            amount_due = partner.total_overdue_currency_followup if len(currencies) == 1 else partner.total_overdue_followup
            values = wizard.template_id.with_context(amount_due=amount_due, overdue_currency=overdue_currency)._generate_template(
                [partner.id],
                ['subject', 'body_html'],
            )[partner.id]
            wizard.preview_subject = values.get('subject')
            wizard.preview_body = values.get('body_html')

    @api.depends('move_ids')
    def _compute_alerts(self):
        for wizard in self:
            alerts = {}
            partners_without_mail = wizard.move_ids.commercial_partner_id.filtered(
                lambda p: not any((p._get_all_followup_contacts() or p).mapped('email'))
            )

            if partners_without_mail:
                alerts['account_missing_email'] = {
                    'level': 'warning',
                    'message': self.env._("Partner(s) should have an email address."),
                    'action_text': self.env._("View Partner(s)"),
                    'action': (
                        partners_without_mail._get_records_action(name=self.env._("Check Partner(s) Email(s)"))
                    ),
                }
            wizard.alerts = alerts

    def send_reminder(self):
        self.ensure_one()

        partner_data = self.env['account.move']._read_group(
            domain=[('id', 'in', self.move_ids.ids)],
            aggregates=['id:recordset'],
            groupby=['commercial_partner_id'],
        )

        for partner, moves in partner_data:
            currencies = partner.unreconciled_aml_ids.filtered(lambda line: not line.no_followup).currency_id
            overdue_currency = currencies if len(currencies) == 1 else partner.currency_id
            amount_due = partner.total_overdue_currency_followup if len(currencies) == 1 else partner.total_overdue_followup
            template_ctx = self.template_id.with_context(
                amount_due=amount_due,
                overdue_currency=overdue_currency,
            )
            body = template_ctx._render_field('body_html', [partner.id])[partner.id]

            attachment_ids = moves._get_followup_attachment().ids
            followup_report = partner._get_followup_report(options=None)
            attachment_ids = attachment_ids + [followup_report]
            partner.message_post(
                body=body,
                partner_ids=(partner._get_all_followup_contacts() or partner).ids,
                attachment_ids=attachment_ids,
            )

        self.move_ids.last_reminder = fields.Date.context_today(self)
