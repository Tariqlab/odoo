# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import api, models
from odoo.tools import SQL


class Publisher_WarrantyContract(models.AbstractModel):
    _inherit = 'publisher_warranty.contract'

    @api.model
    def _get_activity_filters(self):
        activity_queries = super()._get_activity_filters()
        field = self.env['mrp.workorder']._fields['employee_assigned_ids']
        activity_queries.append(SQL(
            "EXISTS (SELECT 1 FROM %s WHERE %s = employee.id)",
            SQL.identifier(field.relation), SQL.identifier(field.column2),
        ))
        return activity_queries
