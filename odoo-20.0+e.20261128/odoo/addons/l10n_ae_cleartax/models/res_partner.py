from odoo import models
from odoo.tools import frozendict


class ResPartner(models.Model):
    _inherit = 'res.partner'

    def _cleartax_group_by_error_code(self):
        """ IBT-048: the partner's TRN, else its TIN (routing endpoint) in the UAE, or any equivalent
        identifier set as its VAT outside the UAE.
        """
        # EXTENDS 'account_cleartax'
        if not self.vat and not self.routing_endpoint:
            return frozendict({
                'message': self.env._(
                    'Please set on the partner(s) either the TRN, or TIN in the "Routing Endpoint" if '
                    'located within the United Arab Emirates, else any equivalent identifier in the '
                    '"TRN" if located outside the United Arab Emirates (IBT-048).',
                ),
                'error_code': 'cleartax_partner_vat_missing',
                'level': 'danger',
            })
        return False
