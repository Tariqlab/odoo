from datetime import datetime, timedelta, timezone

from odoo import api, fields, models
from odoo.exceptions import UserError

from odoo.addons.account_cleartax.lib.cleartax_client import ClearTaxClient


class ResCompany(models.Model):
    _inherit = 'res.company'

    cleartax_client_secret = fields.Char(string="ClearTax Client Secret", groups='base.group_system')
    cleartax_access_token = fields.Char(string="ClearTax Access Token", groups='base.group_system')
    cleartax_token_valid_till = fields.Datetime(string="ClearTax Token Valid Till", groups='base.group_system')
    setting_account_cleartax = fields.Boolean(string="Use ClearTax")
    cleartax_uuid = fields.Char(
        string="ClearTax UUID",
        copy=False,
        readonly=True,
        groups='base.group_system',
    )
    cleartax_last_fetched_date = fields.Date(
        string="ClearTax Last Fetched Date",
        help="The received documents are imported from this date on.",
    )
    cleartax_purchase_journal_id = fields.Many2one(
        comodel_name='account.journal',
        string="ClearTax Purchase Journal",
        domain=[('type', '=', 'purchase')],
        compute='_compute_cleartax_purchase_journal_id',
        store=True,
        readonly=False,
        help="The journal the documents received through ClearTax are imported in.",
    )

    @api.depends('setting_account_cleartax')
    def _compute_cleartax_purchase_journal_id(self):
        """ The company's first purchase journal once ClearTax is used, as Peppol's. """
        AccountJournal = self.env['account.journal']
        companies = self.filtered(lambda company: company.setting_account_cleartax and not company.cleartax_purchase_journal_id)
        journals_by_company = AccountJournal.search([
            *AccountJournal._check_company_domain(companies),
            ('type', '=', 'purchase'),
        ]).grouped('company_id')
        for company in companies:
            company.cleartax_purchase_journal_id = journals_by_company.get(company, AccountJournal)[:1]

    def write(self, vals):
        # EXTENDS 'base'
        # A cached token belongs to the client secret it was generated with: it is dropped when the
        # secret changes, unless the same write sets a token too.
        if 'cleartax_client_secret' in vals and 'cleartax_access_token' not in vals:
            self.filtered(lambda company: company.sudo().cleartax_client_secret != vals['cleartax_client_secret'])._cleartax_invalidate_token()
        return super().write(vals)

    @api.model
    def _cleartax_get_supported_country_codes(self):
        """ The countries ClearTax is available for. To extend per country. """
        return set()

    def _cleartax_get_supported_country_code(self):
        """ The company's fiscal country code if ClearTax is available for it, else False. """
        self.ensure_one()
        country_code = self.account_fiscal_country_id.code
        return country_code if country_code in self._cleartax_get_supported_country_codes() else False

    @api.model
    def _get_cleartax_edi_mode(self):
        """ The database's ClearTax mode, as Peppol's: 'prod', 'test' (ClearTax's sandbox) or 'demo'
        (nothing is sent), set by the demo data and the neutralization.
        """
        return self.env['ir.config_parameter'].sudo().get_str('account_cleartax.edi_mode') or 'prod'

    def _cleartax_get_node_headers(self):
        """ The headers identifying the company towards ClearTax (Node ID), empty without them.
        To extend per country.
        """
        return {}

    def _cleartax_group_by_error_code(self):
        """ The company's errors as (code, message), shown as alerts of the send wizard. """
        self.ensure_one()
        errors = []
        if self._get_cleartax_edi_mode() != 'demo' and not self.sudo().cleartax_client_secret:
            errors.append((
                'cleartax_client_secret_missing',
                self.env._("Please configure your ClearTax client secret."),
            ))
        return errors

    def _cleartax_export_check(self):
        """ The send wizard's danger alerts for these companies, by error code. """
        alert_vals = {}
        errors_by_company = {company: company._cleartax_group_by_error_code() for company in self}
        for error_code in dict.fromkeys(code for errors in errors_by_company.values() for code, _message in errors):
            companies = self.filtered(lambda company: error_code in dict(errors_by_company[company]))
            alert_vals[error_code] = {
                'message': dict(errors_by_company[companies[:1]])[error_code],
                'level': 'danger',
                'action': companies._get_records_action(name=self.env._("Check Companies")),
                'action_text': self.env._("View Companies"),
            }
        return alert_vals

    def _cleartax_invalidate_token(self):
        """ Drop the cached access token, so that the next call generates a new one. """
        self.sudo().write({'cleartax_access_token': False, 'cleartax_token_valid_till': False})

    def _cleartax_get_access_token(self):
        """ The company's cached access token, a new one once it expired. """
        self.ensure_one()
        company = self.sudo()
        if (
            company.cleartax_access_token
            and company.cleartax_token_valid_till
            and company.cleartax_token_valid_till > fields.Datetime.now()
        ):
            return company.cleartax_access_token

        if not company.cleartax_client_secret:
            raise UserError(self.env._("Please configure your ClearTax client secret."))

        with ClearTaxClient(company) as client:
            status_code, response = client.get_token(company.cleartax_client_secret)
            if not (response or {}).get('access_token'):
                # Retried once: generating a token sometimes fails transiently.
                status_code, response = client.get_token(company.cleartax_client_secret)
        response = response or {}
        if not response.get('access_token'):
            raise UserError(self.env._(
                "Could not authenticate with ClearTax:\n%s",
                '\n'.join(error['error_message'] for error in response.get('errors') or []) or self.env._(
                    "ClearTax did not return an access token (HTTP status %s).", status_code),
            ))

        # No `valid_till`: the token never expires, it is cached for an hour.
        if response.get('valid_till'):
            # In UTC, converted if it comes with another offset. Python 3.10 doesn't read a trailing Z.
            valid_till = datetime.fromisoformat(response['valid_till'].replace('Z', '+00:00'))
            if valid_till.tzinfo:
                valid_till = valid_till.astimezone(timezone.utc).replace(tzinfo=None)
            valid_till = fields.Datetime.to_string(valid_till)
        else:
            valid_till = fields.Datetime.to_string(fields.Datetime.now() + timedelta(hours=1))

        company.write({
            'cleartax_access_token': response['access_token'],
            'cleartax_token_valid_till': valid_till,
        })
        return company.cleartax_access_token
