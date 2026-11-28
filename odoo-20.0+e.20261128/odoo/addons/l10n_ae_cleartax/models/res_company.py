from odoo import api, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    @api.model
    def _cleartax_get_supported_country_codes(self):
        # EXTENDS 'account_cleartax'
        return super()._cleartax_get_supported_country_codes() | {'AE'}

    def _cleartax_ae_get_tin(self):
        """ The company's TIN, its 0235 routing endpoint: for a company not registered for VAT. """
        self.ensure_one()
        return self.partner_id.routing_endpoint if self.partner_id.routing_scheme == '0235' else False

    def _cleartax_get_node_headers(self):
        """ The TRN (x-clear-trn) of a VAT registered company, else its TIN (x-clear-tin). """
        # EXTENDS 'account_cleartax'
        self.ensure_one()
        node_headers = super()._cleartax_get_node_headers()
        if self._cleartax_get_supported_country_code() != 'AE':
            return node_headers
        if self.vat:
            return {'x-clear-trn': self.vat}
        if tin := self._cleartax_ae_get_tin():
            return {'x-clear-tin': tin}
        return node_headers

    def _cleartax_group_by_error_code(self):
        """ ibr-177-ae: the TRN (IBT-031) of a VAT registered company, else its TIN (IBT-032). """
        # EXTENDS 'account_cleartax'
        errors = super()._cleartax_group_by_error_code()
        if self._cleartax_get_supported_country_code() != 'AE':
            return errors
        if not self.vat and not self._cleartax_ae_get_tin():
            errors.append((
                'cleartax_ae_company_tax_id_missing',
                self.env._(
                    'Please either set the TRN of your company if it is VAT Registered (IBT-031), '
                    'or the TIN in "Routing Endpoint" if not (IBT-032).',
                ),
            ))
        return errors
