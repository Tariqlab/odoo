# Part of Odoo. See LICENSE file for full copyright and licensing details.
from collections import defaultdict
from datetime import datetime, time, timedelta, UTC
from zoneinfo import ZoneInfo

from odoo import _, api, fields, models
from odoo.tools import get_lang
from odoo.tools.date_utils import sum_intervals
from odoo.tools.float_utils import float_is_zero
from odoo.tools.intervals import Intervals
from odoo.addons.mail.tools.discuss import Store


class ResourceResource(models.Model):
    _inherit = 'resource.resource'

    avatar_128 = fields.Image(compute='_compute_avatar_128', export_string_translation=False)
    role_ids = fields.Many2many('planning.role', 'resource_resource_planning_role_rel',
                                'resource_resource_id', 'planning_role_id', 'Roles',
                                compute='_compute_role_ids', store=True, readonly=False)
    default_role_id = fields.Many2one('planning.role', string="Default Role",
        compute='_compute_default_role_id', store=True, readonly=False,
        help="Role that will be selected by default when creating a shift for this resource.\n"
             "This role will also have precedence over the other roles of the resource when planning shifts.")
    assigned_employee_id = fields.Many2one('hr.employee', string="Assigned To",
       help="When assigning this employee to a shift, the related material will automatically be assigned as well.")
    job_id = fields.Many2one('hr.job', string="Job Position", related='employee_id.job_id', store=True, readonly=True)

    @api.depends('role_ids')
    def _compute_default_role_id(self):
        self.env.remove_to_compute(self._fields['role_ids'], self)
        for resource in self:
            if resource.default_role_id not in resource.role_ids:
                resource.default_role_id = resource.role_ids[:1]

    @api.depends('default_role_id')
    def _compute_role_ids(self):
        self.env.remove_to_compute(self._fields['default_role_id'], self)
        resources_wo_default_role_ids = []
        for resource in self:
            if resource.default_role_id:
                resource.role_ids |= resource.default_role_id
            else:
                resources_wo_default_role_ids.append(resource.id)
        self.browse(resources_wo_default_role_ids)._compute_default_role_id()

    def get_formview_id(self, access_uid=None):
        if self.env.context.get('from_planning'):
            return self.env.ref('planning.resource_resource_with_employee_form_view_inherit', raise_if_not_found=False).id
        return super().get_formview_id(access_uid)

    @api.model_create_multi
    def create(self, vals_list):
        resources = super().create(vals_list)
        if self.env.context.get('from_planning'):
            create_vals = []
            for resource in resources.filtered(lambda r: r.resource_type == 'user'):
                create_vals.append({
                    'name': resource.name,
                    'resource_id': resource.id,
                })
            self.env['hr.employee'].sudo().with_context(from_planning=False).create(create_vals)
        return resources

    @api.depends('employee_id')
    @api.depends_context('show_job_title', 'formatted_display_name')
    def _compute_display_name(self):
        if not self.env.context.get('show_job_title'):
            return super()._compute_display_name()
        for resource in self:
            if resource.resource_type == 'material' and resource.default_role_id:
                if self.env.context.get('formatted_display_name'):
                    resource.display_name = _("%(resource_name)s \t --(%(role)s)--", resource_name=resource.name, role=resource.default_role_id.name)
                else:
                    resource.display_name = _("%(resource_name)s (%(role)s)", resource_name=resource.name, role=resource.default_role_id.name)
            else:
                resource.display_name = resource.sudo().employee_id.display_name or resource.name

    def action_archive(self):
        res = super().action_archive()
        departure_date = datetime.combine(fields.Date.context_today(self) + timedelta(days=1), time.min)
        planning_slots = self.env['planning.slot'].sudo().search([
            ('resource_ids', 'in', self.ids),
            ('end_datetime', '>=', departure_date),
        ])
        planning_slots._manage_archived_resources(self, departure_date)
        return res

    @api.onchange('company_id')
    def _onchange_company_id(self):
        if self.resource_type != 'material' or not self.env.context.get('from_planning'):
            super()._onchange_company_id()

    def _store_avatar_card_fields(self, res: Store.FieldList):
        super()._store_avatar_card_fields(res)
        res.many("role_ids", ["color", "name"])
        res.one("default_role_id", [])

    def get_materials_assigned_to_human_resources(self):
        return self.search([
            ('id', 'not in', self.ids),
            ('resource_type', '=', 'material'),
            ('assigned_employee_id.resource_id', 'in', self.ids),
        ])

    def _get_planning_work_intervals(self, start, end, calendars=None):
        """ Get the work intervals of the resources and the data needed to compute their work hours.

        Flexible resources and resources following a calendar are fetched separately and merged.
        The result is meant to be given to ``_get_planning_work_hours``.

        :param datetime start: timezone-aware start of the period
        :param datetime end: timezone-aware end of the period
        :param calendars: calendars whose work intervals (without resource) are also returned
        :return: a tuple of 4 elements:
            - work intervals per resource id
            - work intervals per calendar id (see ``_get_valid_work_intervals``)
            - hours per day per resource id: for flexible resources, and for the duration-based days
              of the other resources (see ``_get_planning_valid_work_intervals``)
            - hours per week per resource id (flexible resources)
        """
        flexible_resources = self.filtered(lambda r: r._is_flexible())
        regular_resources = self - flexible_resources
        work_intervals, calendar_work_intervals, duration_based_hours_per_day = regular_resources._get_planning_valid_work_intervals(start, end, calendars=calendars)
        flexible_work_intervals, hours_per_day, hours_per_week = flexible_resources._get_flexible_resource_valid_work_intervals(start, end)
        work_intervals.update(flexible_work_intervals)
        hours_per_day.update(duration_based_hours_per_day)
        return work_intervals, calendar_work_intervals, hours_per_day, hours_per_week

    def _get_planning_work_hours(self, intervals, hours_per_day, hours_per_week, work_hours_per_day=None):
        """ Compute the work hours of the resource within the given intervals.

        :param Intervals intervals: intervals of the resource, intersected with its work intervals
        :param dict hours_per_day: hours per day per resource id, as given by ``_get_planning_work_intervals``
        :param dict hours_per_week: hours per week per resource id, as given by ``_get_planning_work_intervals``
        :param defaultdict work_hours_per_day: if given, filled with the work hours per day (flexible resources only)
        :return: the number of work hours
        :rtype: float
        """
        self.ensure_one()
        if self._is_flexible():
            return self._get_flexible_resource_work_hours(
                intervals, hours_per_day.get(self.id, {}), hours_per_week.get(self.id, {}), work_hours_per_day,
            )
        max_hours_per_day = hours_per_day.get(self.id)
        if not max_hours_per_day:
            return sum_intervals(intervals)
        return sum(self._get_planning_hours_per_day(intervals, max_hours_per_day).values())

    def _get_planning_valid_work_intervals(self, start, end, calendars=None):
        """ Same as ``_get_valid_work_intervals``, except for the duration-based days.

        A duration-based day (an attendance without hour from and hour to) only defines how many hours
        are worked that day, not when they are worked. ``resource.calendar`` places those hours around
        noon, but the resource can actually work at any hour of that day. Therefore, the work intervals
        of the duration-based days cover the whole day (minus the leaves), and the number of hours the
        resource can work on each of those days is returned separately.

        :param datetime start: timezone-aware start of the period
        :param datetime end: timezone-aware end of the period
        :param calendars: calendars whose work intervals (without resource) are also returned
        :return: a tuple of 3 elements:
            - work intervals per resource id
            - work intervals per calendar id (see ``_get_valid_work_intervals``)
            - for the resources having duration-based days, the number of hours they can work on each
              duration-based day: ``{resource_id: {date: hours}}``
        """
        duration_based_resources = self._filter_planning_duration_based(start, end)
        work_intervals, calendar_work_intervals = (self - duration_based_resources)._get_valid_work_intervals(start, end, calendars=calendars)
        hours_per_day = {}
        if not duration_based_resources:
            return work_intervals, calendar_work_intervals, hours_per_day

        # The hours of a duration-based day must be computed on the whole day,
        # even if the period only covers a part of it.
        extended_start, extended_end = start - timedelta(days=1), end + timedelta(days=1)
        attendance_intervals, _dummy = duration_based_resources._get_valid_work_intervals(extended_start, extended_end, compute_leaves=False)
        leave_intervals = duration_based_resources._get_planning_leave_intervals(extended_start, extended_end)
        period = Intervals([(start, end, self.env['resource.calendar.attendance'])])
        for resource in duration_based_resources:
            resource_leaves = leave_intervals[resource.id]
            resource_attendances, hours_per_day[resource.id] = resource._expand_planning_duration_based_days(
                attendance_intervals[resource.id], resource_leaves,
            )
            work_intervals[resource.id] = (resource_attendances - resource_leaves) & period
        return work_intervals, calendar_work_intervals, hours_per_day

    def _filter_planning_duration_based(self, start, end):
        """ Return the resources whose calendar, between start and end, has at least one duration-based attendance (no hour from and hour to). """
        regular_resources = self.filtered(lambda r: not r._is_flexible())
        # Getting the calendars valid within the period costs a query on the contracts. It is only needed if
        # one of the calendars the resource can have (its calendar, the company calendar or the calendar of
        # one of its contracts) has a duration-based day, which is rare.
        regular_resources = regular_resources.filtered(lambda resource: any((
            resource.calendar_id | resource.company_id.resource_calendar_id | self.env.company.resource_calendar_id
            | resource.employee_id.sudo().version_ids.resource_calendar_id
        ).attendance_ids.mapped('duration_based')))
        if not regular_resources:
            return regular_resources
        calendar_validity_intervals = regular_resources.sudo()._get_calendars_validity_within_period(start, end)
        return regular_resources.filtered(lambda resource: any(
            calendar and any(calendar.attendance_ids.mapped('duration_based'))
            for calendar in calendar_validity_intervals[resource.id]
        ))

    def _get_planning_leave_intervals(self, start, end):
        """ Return the leave intervals of the resources, following their calendars validity. """
        calendar_validity_intervals = self.sudo()._get_calendars_validity_within_period(start, end)
        resources_per_calendar = defaultdict(lambda: self.env['resource.resource'])
        for resource in self:
            for calendar in calendar_validity_intervals[resource.id]:
                resources_per_calendar[calendar] |= resource
        # keep the leaves distinct like ``_leave_intervals_batch`` does: ``_format_leave`` handles them one by one
        leave_intervals = defaultdict(lambda: Intervals(keep_distinct=True))
        for calendar, resources in resources_per_calendar.items():
            if not calendar:
                continue
            calendar_leaves = calendar._leave_intervals_batch(start, end, resources_per_tz=resources._get_resources_per_tz())
            for resource in resources:
                leave_intervals[resource.id] |= calendar_leaves[resource.id] & calendar_validity_intervals[resource.id][calendar]
        return leave_intervals

    def _expand_planning_duration_based_days(self, attendance_intervals, leave_intervals):
        """ Replace the attendances of the duration-based days by the whole days.

        The number of hours the resource can work on a duration-based day is the number of hours
        of its attendances that day. The leaves are handled like for the flexible resources, by
        ``_format_leave``: by default, a leave removes the whole day, but e.g. a time off of half
        a day or of a few hours only removes that part of the day and its hours.

        :param Intervals attendance_intervals: attendances of the resource (without the leaves)
        :param Intervals leave_intervals: leaves of the resource
        :return: a tuple (attendance intervals, ``{date: hours}`` for the duration-based days)
        """
        self.ensure_one()
        tz = ZoneInfo(self.tz)
        duration_based_days = {
            start.astimezone(tz).date()
            for start, _stop, attendances in attendance_intervals
            if any(attendance.duration_based for attendance in attendances)
        }
        if not duration_based_days:
            return attendance_intervals, {}
        # Like the days of the flexible resources, the whole days end at 23:59:59.999999: consecutive
        # days are not merged into a single interval.
        whole_day_per_day = {
            day: Intervals([(
                datetime.combine(day, time.min, tzinfo=tz),
                datetime.combine(day, time.max, tzinfo=tz),
                self.env['resource.calendar.attendance'],
            )])
            for day in duration_based_days
        }
        whole_days = Intervals()
        for whole_day in whole_day_per_day.values():
            whole_days |= whole_day

        # Deduct the leaves from the hours of the days, and get the parts of the days they remove,
        # like for the flexible resources (``_format_leave`` expects the hours per resource id).
        attendance_hours_per_day = self._get_planning_hours_per_day(attendance_intervals)
        remaining_hours_per_day = defaultdict(lambda: defaultdict(float))
        remaining_hours_per_day[self.id].update({day: attendance_hours_per_day.get(day, 0.0) for day in duration_based_days})
        ranges_to_remove = []
        locale = get_lang(self.env).code
        for leave in leave_intervals:
            if Intervals([leave]) & whole_days:
                self._format_leave(
                    leave, remaining_hours_per_day, defaultdict(lambda: defaultdict(float)), ranges_to_remove,
                    min(duration_based_days), max(duration_based_days), locale,
                )
        # only the duration-based days are concerned, the leaves of the other days are handled by the calendar
        removed_parts = Intervals(ranges_to_remove) & whole_days

        hours_per_day = {}
        worked_parts = Intervals()
        for day, whole_day in whole_day_per_day.items():
            day_worked_part = whole_day - removed_parts
            # a day fully removed is not worked, whatever the hours deducted for the leave
            hours_per_day[day] = max(remaining_hours_per_day[self.id][day], 0.0) if day_worked_part else 0.0
            if not float_is_zero(hours_per_day[day], precision_digits=2):
                worked_parts |= day_worked_part
        return (attendance_intervals - whole_days) | worked_parts, hours_per_day

    def _get_planning_hours_per_day(self, intervals, max_hours_per_day=None):
        """ Return the number of hours of the intervals per day, in the timezone of the resource.

        The intervals are expected to be within a day, as the work intervals of the resource are.
        On a duration-based day, the work intervals cover the whole day but the resource can only
        work the number of hours of that day: the days in ``max_hours_per_day`` are limited to it.
        """
        self.ensure_one()
        tz = ZoneInfo(self.tz)
        hours_per_day = defaultdict(float)
        for start, stop, _dummy in intervals:
            start, stop = start.astimezone(tz), stop.astimezone(tz)
            if stop.time() == time.max:
                # whole days end at 23:59:59.999999 (see ``_get_flexible_resource_work_hours``): add the missing microsecond
                stop += timedelta(microseconds=1)
            # the hours are computed in UTC to get the real duration of the days changing of DST
            hours_per_day[start.date()] += (stop.astimezone(UTC) - start.astimezone(UTC)).total_seconds() / 3600
        if max_hours_per_day:
            return {day: min(hours, max_hours_per_day.get(day, hours)) for day, hours in hours_per_day.items()}
        return hours_per_day
