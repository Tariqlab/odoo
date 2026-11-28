# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import api, fields, models
from odoo.exceptions import ValidationError


class L10n_AuSuperFund(models.Model):
    _name = 'l10n_au.super.fund'
    _description = "Super Fund"
    _inherit = ["mail.thread"]
    _rec_names_search = ("name", "abn", "usi")

    name = fields.Char(string="Name", required=True, tracking=True)
    abn = fields.Char(string="ABN", required=True, tracking=True)
    address_id = fields.Many2one("res.partner", string="Address", required=True, tracking=True)
    fund_type = fields.Selection([
        ("APRA", "APRA"),
        ("SMSF", "SMSF"),
    ], default="APRA", string="Type", required=True, help="""APRA: Super funds regulated by the Australian Prudential Regulation Authority.
SMSF: Self-Managed Superannuation Funds.""")
    usi = fields.Char(string="USI", help="Unique Superannuation Identifier", tracking=True)
    esa = fields.Char(string="ESA", help="Electronic Service Address", tracking=True)

    @api.constrains("usi", "fund_type")
    def _check_duplicate_usi(self):
        duplicates = self.env["l10n_au.super.fund"]._read_group(
            [("usi", "in", self.filtered("usi").mapped("usi")), ("fund_type", "=", "APRA")],
            ["usi"],
            having=[("__count", ">", 1)],
        )
        if duplicates:
            raise ValidationError(self.env._("The USI '%s' is already in use by another super fund. Duplicate funds with the same USI aren't allowed.", duplicates[0][0]))
