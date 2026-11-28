import uuid

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import LazyTranslate

from odoo.addons.iap.tools import iap_tools

_lt = LazyTranslate(__name__)

SIGNUP_ERROR_MESSAGES = {
    'error_subscription': _lt("An error has occurred when trying to verify your subscription."),
    'dbuuid_not_exist': _lt("Your database UUID does not exist."),
    'not_enterprise': _lt("You do not have an Odoo Enterprise subscription."),
    'not_prod_env': _lt("Your database is not used for a production environment."),
    'not_active_db': _lt("Your database is not yet activated."),
    'too_many_requests': _lt("Too many attempts. Please try again in a moment."),
    'unreachable': _lt("ClearTax could not be reached. Please try again later."),
    'cleartax_refused': _lt("ClearTax refused the sign-up. Please contact the Odoo support."),
}


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    cleartax_client_secret = fields.Char(
        related='company_id.cleartax_client_secret',
        readonly=False,
        string="ClearTax Client Secret",
        help="The API client secret generated in the ClearTax portal.",
    )
    account_cleartax_edi_mode = fields.Selection(
        string="ClearTax Mode",
        selection=[('prod', "Production"), ('test', "Test"), ('demo', "Demo")],
        compute='_compute_account_cleartax_edi_mode',
    )
    cleartax_purchase_journal_id = fields.Many2one(related='company_id.cleartax_purchase_journal_id', readonly=False)
    setting_account_cleartax = fields.Boolean(
        related='company_id.setting_account_cleartax',
        readonly=False,
    )
    is_cleartax_eligible = fields.Boolean(compute='_compute_is_cleartax_eligible')

    @api.depends('country_code')
    def _compute_is_cleartax_eligible(self):
        """ ClearTax is shown to the companies whose fiscal country has a ClearTax module installed. """
        supported_country_codes = self.env['res.company']._cleartax_get_supported_country_codes()
        for config in self:
            config.is_cleartax_eligible = config.country_code in supported_country_codes

    def _compute_account_cleartax_edi_mode(self):
        self.account_cleartax_edi_mode = self.env['res.company']._get_cleartax_edi_mode()

    def cleartax_open_signup(self):
        """ Send the user to ClearTax's own sign-up, already identified as this company. Its URL is
        obtained through IAP, which holds Odoo's reseller secret. It carries a single-use token, so it
        is never stored.
        """
        self.ensure_one()
        company = self.company_id
        IrParams = self.env['ir.config_parameter']
        # The company's ClearTax UUID, generated on first use: its workspace there, opened by the
        # landing URL without a login, so it must be random and per company.
        if not company.cleartax_uuid:
            company.cleartax_uuid = str(uuid.uuid4())
        response = iap_tools.iap_jsonrpc((
            IrParams.get_str('account_cleartax.iap_endpoint') or 'https://iap-services.odoo.com'
        ).rstrip('/') + '/api/account_cleartax/1/partner_redirect', params={
            'dbuuid': IrParams.get_str('database.uuid'),
            'cleartax_company_uuid': company.cleartax_uuid,
            'country_code': company._cleartax_get_supported_country_code(),
        }, timeout=75)
        if error := response.get('error'):
            raise UserError(self.env._(
                "Odoo could not start the ClearTax sign-up:\n%(message)s",
                message=SIGNUP_ERROR_MESSAGES.get(error)
                or self.env._("Please contact the Odoo support, with this error: %(code)s", code=error),
            ))
        return {
            'type': 'ir.actions.act_url',
            'url': response['redirect_url'],
            'target': 'new',
        }

    def cleartax_test_connection(self):
        """ Check that the client secret gets an access token from ClearTax. """
        self.ensure_one()
        self.company_id._cleartax_get_access_token()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': self.env._("Success"),
                'message': (
                    self.env._("Connected to ClearTax's sandbox successfully.")
                    if self.env['res.company']._get_cleartax_edi_mode() != 'prod'
                    else self.env._("Connected to ClearTax's production successfully.")
                ),
                'type': 'success',
            },
        }
