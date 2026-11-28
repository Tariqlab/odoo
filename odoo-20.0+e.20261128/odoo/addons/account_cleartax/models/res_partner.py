from odoo import models
from odoo.tools import frozendict


class ResPartner(models.Model):
    _inherit = 'res.partner'

    def _cleartax_group_by_error_code(self):
        """ The partner's error as alert values, False if none. To extend per country. """
        if not self.vat:
            return frozendict({
                'message': self.env._("Please set the VAT number on the partner(s)."),
                'error_code': 'cleartax_partner_vat_missing',
                'level': 'danger',
            })
        return False

    def _cleartax_export_check(self):
        """ The send wizard's danger alerts for these partners, by error code. """
        alert_vals = {}
        for error_vals, invalid_partners in self.grouped(lambda p: p._cleartax_group_by_error_code()).items():
            if not error_vals:
                continue
            alert_vals[error_vals['error_code']] = {
                'message': error_vals['message'],
                'level': error_vals['level'],
                'action': invalid_partners._get_records_action(name=self.env._("Check VAT on Partner(s)")),
                'action_text': self.env._("View Partner(s)"),
            }
        return alert_vals
