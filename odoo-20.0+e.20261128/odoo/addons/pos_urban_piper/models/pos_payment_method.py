# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import api, models, fields, _
from odoo.exceptions import UserError


class PosPaymentMethod(models.Model):
    _inherit = 'pos.payment.method'

    delivery_provider_id = fields.Many2one(
        'pos.delivery.provider',
        string='Delivery Provider',
        readonly=True,
        help='Responsible delivery provider for online order, e.g., UberEats, Zomato.'
    )

    @api.ondelete(at_uninstall=False)
    def _unlink_pos_urban_piper_payment_method(self):
        if self.env["urbanpiper.store.aggregator"].search([
            ("payment_method_id", "in", self.ids),
            ("delivery_provider_id", "in", self.delivery_provider_id.ids)
        ], limit=1):
            raise UserError(
                _(
                    "You cannot delete this payment method because it is linked to a delivery provider that is configured in a Urbanpiper Store."
                )
            )

    def write(self, vals):
        if (
            vals.get('active') is False
            and self.env["urbanpiper.store.aggregator"].search([
                ("payment_method_id", "in", self.ids),
                ("delivery_provider_id", "in", self.delivery_provider_id.ids)
            ], limit=1)
        ):
            raise UserError(_("You cannot archive this payment method because it is linked to a delivery provider that is configured in a Urbanpiper Store."))
        return super().write(vals)
