from odoo import api, fields, models
from odoo.fields import Domain


class L10nBeSalaryScale(models.Model):
    _name = 'l10n_be.salary.scale'
    _description = 'Salary Scale'

    name = fields.Char(required=True, translate=True)
    l10n_be_joint_committee = fields.Many2one('l10n.be.joint.committee', string="Related Joint Committee")
    code = fields.Char(string="Code", required=True)
    description = fields.Char()
    dmfa_code = fields.Char(string="DMFA Code")
    egov3_code = fields.Char(string="eGov3 Code")
    employer_category_id = fields.Many2one(
        'l10n.be.employer.category', string="Employer Category",
        domain="[('allowed_joint_committee_ids', 'any', [('id', '=', l10n_be_joint_committee)])] if l10n_be_joint_committee else []")

    @api.depends('name', 'code', 'description', 'dmfa_code')
    @api.depends_context('formatted_display_name')
    def _compute_display_name(self):
        for salary_scale in self:
            if salary_scale.dmfa_code and salary_scale.description \
                    and salary_scale.name in (salary_scale.code, salary_scale.dmfa_code):
                # a job category declared in the DmfA (e.g. the CP 302 categories of the workers paid by tips, the
                # fishermen, the occasional workers) is named by its code, its description is the function: "[15]
                # Restaurant - Station Head Waiter", not "[15] 15", the same in the dropdown and once selected
                salary_scale.display_name = f'[{salary_scale.dmfa_code}] {salary_scale.description}'
            elif self.env.context.get('formatted_display_name') and salary_scale.description:
                salary_scale.display_name = f"{salary_scale.name}\t--{salary_scale.description}--"
            elif salary_scale.dmfa_code:
                salary_scale.display_name = f'[{salary_scale.dmfa_code}] {salary_scale.name}'
            else:
                salary_scale.display_name = salary_scale.name

    @api.model
    def _search_display_name(self, operator, value):
        # a job category declared in the DmfA is found by its function too ("waiter" for "[15] Restaurant - Station Head
        # Waiter"), but not the other scales: "C" must find the CP 200 C, not the A whose description contains a "c"
        domain = super()._search_display_name(operator, value)
        if not operator.endswith('like') or not value:
            return domain
        if operator in Domain.NEGATIVE_OPERATORS:
            return domain & (Domain('dmfa_code', '=', False) | Domain('description', operator, value))
        return domain | (Domain('dmfa_code', '!=', False) & Domain('description', operator, value))
