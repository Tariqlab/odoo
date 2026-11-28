from odoo import api, fields, models


class ResourceCalendarAttendance(models.Model):
    _inherit = "resource.calendar.attendance"

    l10n_be_is_time_credit = fields.Boolean(related="work_entry_type_id.l10n_be_is_time_credit", store=True)
    # color of the reorganisation measure computed per attendance (a calendar can mix several measures, each with its own color)
    l10n_be_reorganisation_measure_color = fields.Integer(compute='_compute_l10n_be_reorganisation_measure_color')

    @api.depends('work_entry_type_id.code', 'calendar_id.l10n_be_reorganisation_measure_ids.color')
    def _compute_l10n_be_reorganisation_measure_color(self):
        Measure = self.env['l10n.be.reorganisation.measure']
        career_break_measures = (
            (self.env.ref('l10n_be_hr_payroll.l10n_be_reorganisation_measure_009_3', raise_if_not_found=False) or Measure)
            | (self.env.ref('l10n_be_hr_payroll.l10n_be_reorganisation_measure_009_4', raise_if_not_found=False) or Measure)
        )
        adapted_work_measure = self.env.ref('l10n_be_hr_payroll.l10n_be_reorganisation_measure_005_5', raise_if_not_found=False) or Measure
        for attendance in self:
            code = attendance.work_entry_type_id.code
            linked_measures = attendance.calendar_id.l10n_be_reorganisation_measure_ids
            if code in ('147.00', '147.05', '147.07', '147.04', '147.08'):
                measure = linked_measures & career_break_measures
            elif code == '122.04':
                measure = linked_measures & adapted_work_measure
            else:
                measure = Measure
            attendance.l10n_be_reorganisation_measure_color = measure[:1].color

    @api.model_create_multi
    def create(self, vals_list):
        attendances = super().create(vals_list)
        self._l10n_be_recompute_calendar_payslips(attendances.calendar_id)
        return attendances

    def write(self, vals):
        calendars = self.calendar_id
        res = super().write(vals)
        self._l10n_be_recompute_calendar_payslips(calendars | self.calendar_id)
        return res

    @api.ondelete(at_uninstall=False)
    def _l10n_be_unlink_recompute_payslips(self):
        # The draft payslips are refreshed once the attendances are gone, before the commit.
        calendars = self.calendar_id.filtered(lambda calendar: calendar.calendar_type != 'fixed')
        if self.env.context.get('l10n_be_skip_payslip_refresh') or not calendars:
            return
        calendar_ids = self.env.cr.precommit.data.setdefault('l10n_be_hr_payroll.payslip_refresh_calendar_ids', set())
        if not calendar_ids:
            self.env.cr.precommit.add(self._l10n_be_precommit_recompute_payslips)
        calendar_ids.update(calendars.ids)

    def _l10n_be_precommit_recompute_payslips(self):
        calendar_ids = self.env.cr.precommit.data.pop('l10n_be_hr_payroll.payslip_refresh_calendar_ids', set())
        self.env['resource.calendar'].browse(calendar_ids).exists()._l10n_be_recompute_payslips()

    def exclude_multiple_occurences(self, dates):
        # One refresh for all the excluded occurrences.
        calendars = self.calendar_id
        res = super(ResourceCalendarAttendance, self.with_context(l10n_be_skip_payslip_refresh=True)).exclude_multiple_occurences(dates)
        self._l10n_be_recompute_calendar_payslips(calendars)
        return res

    def _l10n_be_recompute_calendar_payslips(self, calendars):
        if not self.env.context.get('l10n_be_skip_payslip_refresh'):
            calendars.filtered(lambda calendar: calendar.calendar_type != 'fixed')._l10n_be_recompute_payslips()
