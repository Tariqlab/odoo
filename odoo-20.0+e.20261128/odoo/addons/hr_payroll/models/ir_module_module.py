# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import fields, models


class IrModuleModule(models.Model):
    _inherit = 'ir.module.module'

    def write(self, vals):
        modules_installing = (
            self.filtered(lambda module: module.state == 'to install')
            if vals.get('state') == 'installed'
            else self.browse()
        )

        result = super().write(vals)

        if modules_installing:
            module_names = modules_installing.mapped('name')
            if 'hr_payroll' in module_names:
                # Installing Payroll does not upgrade already-installed dependencies.
                # So we create any missing base time types and apply their payroll settings
                # before recording hr_work_entry/hr_holidays hashes as applied.
                self.env['hr.work.entry.type']._update_payroll_related_fields()
                module_names += ['hr_work_entry', 'hr_holidays']
            payslip = self.env['hr.payslip']
            if hashes := payslip._get_payroll_data_hashes(module_names=module_names):
                stored, last_full_reload = payslip._get_stored_payroll_data_state()
                # The data of a fresh installation has just been loaded: it counts as a full reload.
                payslip._set_stored_payroll_data_state(stored | hashes, last_full_reload or fields.Datetime.now())

        return result
