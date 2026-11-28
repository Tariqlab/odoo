# -*- coding:utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import fields, models


class HrPayslipRun(models.Model):
    _inherit = 'hr.payslip.run'

    employee_type_ids = fields.Many2many(domain=lambda self: self.env['hr.version']._get_contract_type_domain())
    l10n_ch_pay_13th_month = fields.Boolean(
        string="Pay Thirteen Month")
