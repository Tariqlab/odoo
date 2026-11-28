from odoo import models


class AccountMergeWizard(models.TransientModel):
    _inherit = 'account.merge.wizard'

    def _action_merge(self, accounts):
        self.env['account.report.snapshot']._acquire_snapshot_lock()

        impacted_companies = accounts.sudo().company_ids

        res = super()._action_merge(accounts)

        if impacted_companies:
            snapshots_to_delete = self.env['account.report.snapshot'].sudo().search([
                ('company_id', 'in', impacted_companies.ids)
            ])

            if snapshots_to_delete:
                snapshots_to_delete.unlink()
                self.env.ref('account_reports.ir_cron_create_snapshots')._trigger()

        return res
