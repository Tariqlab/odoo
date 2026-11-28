# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import api, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    @api.model
    def l10n_in_tally_import_action(self):
        wizard = self.env['l10n_in.tally.import.wizard'].create({})
        return wizard._get_records_action(name=self.env._("Tally Import"), target='new')
