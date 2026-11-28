# Part of Odoo. See LICENSE file for full copyright and licensing details.

import uuid

from odoo import api, fields, models
from odoo.http import request

from odoo.addons.appointment_hr_recruitment.controllers.calendar_view import AppointmentHrRecruitmentCalendarView


class Applicant(models.Model):
    _inherit = "hr.applicant"

    interview_invite_code = fields.Char(readonly=True, copy=False, store=True, precompute=True, compute='_compute_interview_invite_code')

    def _compute_interview_invite_code(self):
        for app in self.filtered(lambda app: not app.interview_invite_code):
            app.interview_invite_code = uuid.uuid4().hex[:16]

    def action_create_meeting(self):
        res = super().action_create_meeting()
        if self.interview_invite_code:
            res['context']['applicant_code'] = self.interview_invite_code
        return res

    def _get_interview_invite_url(self):
        self.ensure_one()
        if not request:
            return ''

        # Skip during installation to avoid registry mismatch between request.env and the new registry
        if self.env.context.get('install_mode'):
            return ''

        # The link is the one of the anytime appointment of the recruiter, which the current user
        # (e.g. an interviewer moving the applicant) is not always allowed to read: the appointment
        # type and its invitation are searched or created as the recruiter, in superuser mode.
        recruiter = self.recruiter_id.user_id or self.env.user
        if not recruiter._is_internal():
            return ''
        env = self.env(user=recruiter, su=True)
        calendar_view = AppointmentHrRecruitmentCalendarView
        appointment_type = env['appointment.type'].search([
            ('category', '=', 'anytime'),
            ('staff_user_ids', 'in', recruiter.ids),
        ], limit=1)
        if not appointment_type:
            appointment_type = env['appointment.type'].create(
                calendar_view._prepare_appointment_type_anytime_values(recruiter))
        invitation = env['appointment.invite'].search(
            calendar_view._get_appointment_invite_domain(appointment_type, recruiter), limit=1)
        if not invitation:
            invitation = env['appointment.invite'].create({
                'appointment_type_ids': appointment_type.ids,
                'resources_choice': 'current_user',
                'short_code': env['appointment.invite']._get_unique_short_code(appointment_type=appointment_type),
            })
        return calendar_view._get_applicant_invite_url(invitation.book_url, self.interview_invite_code, self.sudo().job_id)

    def write(self, vals):
        res = super().write(vals)
        stage_id = vals.get('stage_id', False)
        stage = self.env['hr.recruitment.stage'].browse(stage_id) if stage_id else self.env['hr.recruitment.stage']
        if vals.get('active') is False or (stage and stage.hired_stage):
            meetings_to_archive = self.env['calendar.event'].search([
                ('applicant_id', 'in', self.ids),
                ('start', '>=', fields.Datetime.now()),
                ('active', '=', True)
            ])
            meetings_to_archive.action_archive()
        return res
