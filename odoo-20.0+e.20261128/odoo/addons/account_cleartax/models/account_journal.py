from odoo import api, models
from odoo.exceptions import RedirectWarning


class AccountJournal(models.Model):
    _inherit = 'account.journal'

    @api.depends('company_id.setting_account_cleartax', 'type')
    def _compute_show_refresh_out_einvoices_status_button(self):
        # EXTENDS 'account'
        super()._compute_show_refresh_out_einvoices_status_button()
        self.filtered(
            lambda j: j.type == 'sale' and j.company_id.setting_account_cleartax
        ).show_refresh_out_einvoices_status_button = True

    def button_refresh_out_einvoices_status(self):
        # EXTENDS 'account'
        self._cleartax_check_client_secret()
        super().button_refresh_out_einvoices_status()
        AccountMove = self.env['account.move']
        AccountMove.search([
            ('journal_id', 'in', self.filtered('company_id.setting_account_cleartax').ids),
            *AccountMove._cleartax_get_in_flight_domain(),
        ])._cleartax_refresh_documents_status()

    @api.depends('company_id.setting_account_cleartax', 'company_id.cleartax_purchase_journal_id')
    def _compute_show_fetch_in_einvoices_button(self):
        # EXTENDS 'account'
        super()._compute_show_fetch_in_einvoices_button()
        self.filtered(
            lambda j: j.company_id.setting_account_cleartax and j == j.company_id.cleartax_purchase_journal_id
        ).show_fetch_in_einvoices_button = True

    def button_fetch_in_einvoices(self):
        # EXTENDS 'account'
        self._cleartax_check_client_secret()
        super().button_fetch_in_einvoices()
        cleartax_companies = self.company_id.filtered('setting_account_cleartax')
        for company in cleartax_companies:
            self.env['account.move'].with_company(company)._cleartax_get_documents()
        if cleartax_companies and self.env['res.company']._get_cleartax_edi_mode() == 'demo':
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'message': self.env._("Nothing is received from ClearTax in demo mode."),
                },
            }

    def _cleartax_check_client_secret(self):
        """ Send the user to the settings when ClearTax is not connected. Demo mode needs no secret. """
        # The secret is only readable by the administrators.
        if self.company_id.sudo().filtered(
            lambda c: c.setting_account_cleartax and not c.cleartax_client_secret and c._get_cleartax_edi_mode() != 'demo'
        ):
            raise RedirectWarning(
                self.env._("Please configure your ClearTax client secret"),
                self.env.ref('account.action_account_config').id,
                self.env._("Go to the Accounting Settings"),
            )
