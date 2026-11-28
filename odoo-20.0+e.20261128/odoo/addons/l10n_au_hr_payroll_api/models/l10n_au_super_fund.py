# Part of Odoo. See LICENSE file for full copyright and licensing details.

import logging

from odoo import api, models, fields
from ..exceptions import _l10n_au_raise_user_error

_logger = logging.getLogger(__name__)


class L10n_AuSuperFund(models.Model):
    _inherit = "l10n_au.super.fund"

    is_valid = fields.Boolean(string="Is Valid", tracking=True)
    # TODO: SCFI deprecated. To be dropped in master
    scfi = fields.Char(string="SCFI", readonly=True)

    @api.model
    def _update_active_funds(self):
        """Return all super funds that are valid."""
        Partner = self.env["res.partner"]
        if au_company := self.env["res.company"].search([("partner_id.country_code", "=", "AU")], limit=1):
            results = au_company._l10n_au_make_public_request("/superchoice/active_funds", timeout=60)
            if "error" in results:
                _l10n_au_raise_user_error(results["error"])
            existing_funds = self.search_fetch([("fund_type", "=", "APRA")], ["usi"])
            existing_funds.write({"is_valid": False})
            # USI is the only unique identifier for super funds
            grouped_usi_funds = existing_funds.grouped("usi")
            funds_to_create = []
            usi_to_create = set()
            for result in results["funds"]:
                usi = result["usi"]
                fund = grouped_usi_funds.get(usi)

                if fund and len(fund) > 1:
                    _logger.warning(
                        "Skipping super fund update for USI %s: shared by multiple funds (%s). "
                        "They stay invalid until the duplicates are merged manually.",
                        usi, ", ".join(f"{f.name} (id {f.id})" for f in fund),
                    )
                    continue
                if usi in usi_to_create:
                    _logger.warning("Skipping super fund %s: USI %s appears more than once in the SuperChoice response.", result["fundName"], usi)
                    continue

                if fund:
                    fund.write({
                        "name": result["fundName"],
                        "is_valid": True,
                        "abn": result["australianBusinessNumber"],
                        "usi": result["usi"],
                    })
                    fund.address_id.write({
                        "name": result["contactDetails"]["name"],
                        "phone": result["contactDetails"]["phoneNumber"]["value"],
                        "email": result["contactDetails"]["email"]["value"],
                    })
                else:
                    usi_to_create.add(usi)
                    funds_to_create.append({
                        "name": result["fundName"],
                        "abn": result["australianBusinessNumber"],
                        "usi": result["usi"],
                        "address_id": Partner.create({
                            "name": result["contactDetails"]["name"],
                            "phone": result["contactDetails"]["phoneNumber"]["value"],
                            "email": result["contactDetails"]["email"]["value"],
                            "active": False,
                        }).id,
                        "is_valid": True,
                    })
            self.create(funds_to_create)
