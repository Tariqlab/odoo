# Part of Odoo. See LICENSE file for full copyright and licensing details.

from datetime import timedelta

from odoo import api, models


class HrPayslip(models.Model):
    _inherit = 'hr.payslip'

    @api.depends_context('salary_simulation')
    def _compute_effective_marital(self):
        super()._compute_effective_marital()
        if not self.env.context.get('salary_simulation'):
            return
        # The salary configurator simulates the package on an archived version, ignored by the
        # marital status history of the employee: take it into account as the version in effect
        # from its date, after the versions in contract before it.
        non_isolated = ('married', 'cohabitant')
        for slip in self.filtered(lambda s: not s.version_id.active):
            version = slip.version_id
            if version.marital not in non_isolated:
                # An isolated status applies immediately
                slip.l10n_be_effective_marital = version.marital
                continue
            # A married/cohabitant status only applies from the 1st of January: an isolated status
            # in contract earlier in the year of the simulated version (the start of the offer)
            # still applies
            start_date = version.date_version
            start_of_year = start_date.replace(month=1, day=1)
            previous_versions = slip.employee_id._get_versions_with_contract_overlap_with_period(
                start_of_year, start_date - timedelta(days=1),
            ) if start_date > start_of_year else self.env['hr.version']
            isolated_versions = previous_versions.filtered(lambda v: v.marital not in non_isolated)
            slip.l10n_be_effective_marital = isolated_versions[-1:].marital or version.marital
