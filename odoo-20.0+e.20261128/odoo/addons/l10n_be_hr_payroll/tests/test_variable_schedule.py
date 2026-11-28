# Part of Odoo. See LICENSE file for full copyright and licensing details.

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from dateutil.relativedelta import relativedelta

from odoo.tests import tagged

from .common import TestPayrollCommon
from odoo.addons.l10n_be_hr_payroll.models.utils import format_amount

BRUSSELS = ZoneInfo('Europe/Brussels')


@tagged('post_install_l10n', 'post_install', '-at_install')
class TestVariableSchedule(TestPayrollCommon):

    _minimal_payroll_setup = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.variable_calendar = cls.env['resource.calendar'].create({
            'name': 'Variable Calendar',
            'calendar_type': 'variable',
            'days_per_week': 5.0,
            'hours_per_week': 38.0,
            'full_time_required_hours': 38,
            'attendance_ids': [(0, 0, {
                'date': date(1, 1, 1) + timedelta(days=i),
                'hour_from': 8,
                'hour_to': 15.6,
                'recurrency': True,
                'recurrency_interval': 1,
                'recurrency_type': 'weeks',
            }) for i in range(5)],
        })

        cls.employee = cls.create_employee({
            'name': 'Variable Schedule Employee',
            'date_version': date(2024, 1, 1),
            'contract_date_start': date(2024, 1, 1),
            'resource_calendar_id': cls.variable_calendar.id,
        })

    def test_variable_matches_fixed(self):
        emp_fixed = self.create_employee({
            'name': 'Fixed Schedule Employee',
            'date_version': date(2024, 1, 1),
            'contract_date_start': date(2024, 1, 1),
        })

        payslip_fixed, payslip_variable = self.env['hr.payslip'].create([{
            'name': 'Payslip Jan 2024',
            'employee_id': emp_fixed.id,
            'version_id': emp_fixed.version_id.id,
            'date_from': date(2024, 1, 1),
            'date_to': date(2024, 1, 31),
        }, {
            'name': 'Payslip Jan 2024',
            'employee_id': self.employee.id,
            'version_id': self.employee.version_id.id,
            'date_from': date(2024, 1, 1),
            'date_to': date(2024, 1, 31),
        }])

        days_fixed = payslip_fixed.worked_days_line_ids.mapped('number_of_days')
        hours_fixed = payslip_fixed.worked_days_line_ids.mapped('number_of_hours')

        days_variable = payslip_variable.worked_days_line_ids.mapped('number_of_days')
        hours_variable = payslip_variable.worked_days_line_ids.mapped('number_of_hours')

        self.assertEqual(days_fixed, days_variable, "Variable and Fixed payslips should have the same value")
        self.assertEqual(hours_fixed, hours_variable, "Variable and Fixed payslips should have the same value")

        payslip_fixed.compute_sheet()
        payslip_variable.compute_sheet()

        fixed_totals = {l.code: l.total for l in payslip_fixed.line_ids}
        variable_totals = {l.code: l.total for l in payslip_variable.line_ids}
        self.assertDictEqual(fixed_totals, variable_totals)

    def test_biweekly_recurrence(self):
        calendar = self.variable_calendar.copy({
            'days_per_week': 2.5,
            'hours_per_week': 19.0,
            'attendance_ids': [(5, 0, 0)] + [
                (0, 0, {'date': date(2025, 1, 6) + timedelta(days=i), 'hour_from': 8, 'hour_to': 15.6,
                        'recurrency': True, 'recurrency_interval': 2, 'recurrency_type': 'weeks'})
                for i in range(5)
            ],
        })
        self.employee.version_id.resource_calendar_id = calendar
        version = self.employee.version_id
        payslip = self.env['hr.payslip'].create({
            'employee_id': self.employee.id,
            'version_id': version.id,
            'date_from': date(2025, 1, 1),
            'date_to': date(2025, 1, 31),
        })
        self.assertEqual(sum(payslip.worked_days_line_ids.mapped('number_of_days')), 10)
        self.assertAlmostEqual(sum(payslip.worked_days_line_ids.mapped('number_of_hours')), 76.0, places=2)

    def test_mixed_fixed_and_variable_calendar(self):
        self.employee.create_version({
            'date_version': date(2024, 4, 16),
            'resource_calendar_id': self.resource_calendar.id,
        })

        payslip = self.env['hr.payslip'].create({
            'employee_id': self.employee.id,
            'date_from': date(2024, 4, 1),
            'date_to': date(2024, 4, 30),
        })

        work_lines = payslip.worked_days_line_ids
        self.assertEqual(sum(work_lines.mapped('number_of_days')), 22)
        self.assertAlmostEqual(sum(work_lines.mapped('number_of_hours')), 167.2, places=2)

    def test_hours_per_week_helper_variable_calendar(self):
        """_l10n_be_get_hours_per_week must be safe for variable calendars, which
        store 0 in hours_per_week unless it was set explicitly."""
        version = self.employee.version_id

        # Stored weekly hours (38) are used as-is.
        self.assertAlmostEqual(version._l10n_be_get_hours_per_week(2024), 38.0, places=2)

        # Without stored weekly hours the value is reconstructed from attendances
        # (5 days/week * 7.6h ≈ 38h) instead of dividing by zero.
        calendar_no_hours = self.variable_calendar.copy({'hours_per_week': 0.0, 'days_per_week': 0.0})
        version.resource_calendar_id = calendar_no_hours
        self.assertAlmostEqual(
            version._l10n_be_get_hours_per_week(2024), 38.0, delta=1.5,
            msg="A variable calendar without stored hours should be averaged from its attendances",
        )

    def test_daily_wage_variable_calendar_without_days(self):
        """_compute_daily_wage must not divide by zero when the calendar stores 0
        days_per_week (variable calendars); it falls back to the reference calendar."""
        calendar_no_days = self.variable_calendar.copy({'hours_per_week': 0.0, 'days_per_week': 0.0})
        version = self.employee.version_id
        version.resource_calendar_id = calendar_no_days
        self.assertGreater(
            version.l10n_be_daily_wage, 0,
            "Daily wage should fall back to the reference calendar instead of raising ZeroDivisionError",
        )

    def test_recurrence_ends_mid_month(self):
        self.variable_calendar.attendance_ids.write({
            'recurrency_end_type': 'date',
            'recurrency_until': date(2024, 1, 17),
        })

        payslip = self.env['hr.payslip'].create({
            'employee_id': self.employee.id,
            'version_id': self.employee.version_id.id,
            'date_from': date(2024, 1, 1),
            'date_to': date(2024, 1, 31),
        })

        self.assertEqual(sum(payslip.worked_days_line_ids.mapped('number_of_days')), 13)
        self.assertAlmostEqual(sum(payslip.worked_days_line_ids.mapped('number_of_hours')), 98.8, places=2)

    def test_time_credit_cycle_same_wage_each_month(self):
        """A half-time credit on a two-week cycle (Monday and Friday, plus Thursday every other week; the other days
        are time credit) puts 12, 11 and 10 working days in July, August and September 2026: the monthly wage is half
        the full-time wage in each month, as on a fixed week."""
        work = self.env.ref('hr_work_entry.be_work_entry_type_attendance')
        credit = self.env.ref('hr_work_entry.l10n_be_work_entry_type_credit_time')
        cycle = {0: [work, credit, credit, credit, work], 1: [work, credit, credit, work, work]}
        calendar = self.env['resource.calendar'].create({
            'name': 'Half-time credit, two-week cycle',
            'calendar_type': 'variable',
            'days_per_week': 2.5,
            'hours_per_week': 19.0,
            'full_time_required_hours': 38,
            'attendance_ids': [(0, 0, {
                'date': date(2025, 1, 6) + timedelta(weeks=week, days=day),
                'hour_from': 8,
                'hour_to': 15.6,
                'work_entry_type_id': entry_type.id,
                'recurrency': True,
                'recurrency_interval': 2,
                'recurrency_type': 'weeks',
            }) for week, days in cycle.items() for day, entry_type in enumerate(days)],
        })
        employee = self.create_employee({
            'name': 'Cycle Time Credit Employee',
            'date_version': date(2026, 1, 1),
            'contract_date_start': date(2026, 1, 1),
            'resource_calendar_id': calendar.id,
            'wage': 3000,
        })
        self.assertTrue(employee.version_id.l10n_be_time_credit)
        for month, days in ((7, 12), (8, 11), (9, 10)):
            payslip = self.env['hr.payslip'].create({
                'name': f'Payslip {month}/2026',
                'employee_id': employee.id,
                'version_id': employee.version_id.id,
                'date_from': date(2026, month, 1),
                'date_to': date(2026, month + 1, 1) - timedelta(days=1),
            })
            payslip.compute_sheet()
            work_line = payslip.worked_days_line_ids.filtered(lambda wd: wd.work_entry_type_id == work)
            self.assertEqual(work_line.number_of_days, days)
            self.assertAlmostEqual(payslip._get_line_values(['BASIC'])['BASIC'][payslip.id]['total'], 1500, places=2)


@tagged('post_install_l10n', 'post_install', '-at_install')
class TestPublicHolidayVariableSchedule(TestPayrollCommon):

    _minimal_payroll_setup = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.tz = 'Europe/Brussels'
        cls.belgian_company.tz = 'Europe/Brussels'
        cls.public_holiday_type = cls.env.ref('hr_work_entry.l10n_be_work_entry_type_bank_holiday')
        cls.worked_holiday_type = cls.env.ref('hr_work_entry.l10n_be_work_entry_type_public_holiday_working_with_recovery')
        cls.recoverable_overtime_type = cls.env.ref('hr_work_entry.l10n_be_work_entry_type_overtime_recoverable')
        cls.overtime_type = cls.env.ref('hr_work_entry.be_work_entry_type_overtime')
        cls.credit_time_type = cls.env.ref('hr_work_entry.l10n_be_work_entry_type_credit_time')
        cls.sick_type = cls.env.ref('hr_work_entry.be_work_entry_type_sick_leave')
        cls.legal_leave_type = cls.env.ref('hr_work_entry.be_work_entry_type_legal_leave')
        cls.european_leave_type = cls.env.ref('hr_work_entry.l10n_be_work_entry_type_european')
        cls.unjustified_type = cls.env.ref('hr_work_entry.l10n_be_work_entry_type_unjustified_reason')
        cls.unpaid_type = cls.env.ref('hr_work_entry.be_work_entry_type_unpaid_leave')
        (cls.legal_leave_type + cls.european_leave_type + cls.unjustified_type + cls.unpaid_type).requires_allocation = False

        cls.variable_calendar = cls._create_calendar('variable', date(2026, 4, 1), date(2026, 12, 31))
        cls.contract = {'date_version': date(2026, 1, 1), 'contract_date_start': date(2026, 1, 1), 'l10n_be_worker_code_id': cls.worker_code_id.id}
        cls.employee_monthly, cls.employee_hourly, cls.employee_fixed = cls.create_employee([
            {'name': 'Variable Monthly', 'resource_calendar_id': cls.variable_calendar.id, 'wage': 2500.0, **cls.contract},
            {'name': 'Variable Hourly', 'resource_calendar_id': cls.variable_calendar.id, 'wage_type': 'hourly', 'hourly_wage': 15.0, **cls.contract},
            {'name': 'Fixed Full Time', **cls.contract},
        ])
        # The holidays come after the employees so that no replacement allocation exists before the tests.
        cls.all_saints = cls._create_public_holiday(date(2026, 11, 1))
        cls._create_public_holiday(date(2026, 11, 11))
        cls.christmas = cls._create_public_holiday(date(2026, 12, 25))

    @classmethod
    def _create_calendar(cls, calendar_type, planned_from=None, planned_to=None):
        """ A 19 h schedule, Monday to Thursday 8:00-12:45 on the planned days of a variable one. """
        return cls.env['resource.calendar'].create({
            'name': f'{calendar_type} 19h',
            'company_id': cls.belgian_company.id,
            'calendar_type': calendar_type,
            'days_per_week': 4.0,
            'hours_per_week': 19.0,
            'full_time_required_hours': 38,
            'reference_calendar_id': cls.resource_calendar.id,
            'attendance_ids': [
                (0, 0, {'date': day, 'hour_from': 8, 'hour_to': 12.75})
                for day in (planned_from + timedelta(days=i) for i in range((planned_to - planned_from).days + 1))
                if day.weekday() < 4
            ] if planned_from else [],
        })

    @classmethod
    def _create_public_holiday(cls, day_from, day_to=None, time_from=time.min, time_to=time.max, **values):
        return cls.env['resource.calendar.leaves'].create({
            'name': str(day_from),
            'company_id': cls.belgian_company.id,
            'date_from': datetime.combine(day_from, time_from, BRUSSELS).astimezone(UTC).replace(tzinfo=None),
            'date_to': datetime.combine(day_to or day_from, time_to, BRUSSELS).astimezone(UTC).replace(tzinfo=None),
            'work_entry_type_id': cls.public_holiday_type.id,
            **values,
        })

    def _compute_payslip(self, employee, month, year=2026):
        date_from = date(year, month, 1)
        self.env['hr.payslip'].search([('employee_id', '=', employee.id), ('date_from', '=', date_from)]).unlink()
        payslip = self.env['hr.payslip'].create({
            'employee_id': employee.id,
            'version_id': employee._get_version(date_from).id,
            'date_from': date_from,
            'date_to': date_from + relativedelta(months=1, days=-1),
        })
        payslip.compute_sheet()
        return payslip

    def _worked_days(self, payslip, code):
        return payslip.worked_days_line_ids.filtered(lambda line: line.code == code)

    def _basic(self, payslip):
        return payslip.line_ids.filtered(lambda line: line.code == 'BASIC').total

    def _assert_holiday_pay(self, payslip, hours, amount):
        line = self._worked_days(payslip, '203.49')
        self.assertEqual(line.number_of_days, 1)
        self.assertAlmostEqual(line.number_of_hours, hours, places=4)
        self.assertAlmostEqual(line.amount, amount, places=2)

    def _create_hourly_employee(self, name, **values):
        return self.create_employee({
            'name': name, 'resource_calendar_id': self.variable_calendar.id, 'wage_type': 'hourly', 'hourly_wage': 15.0,
            **self.contract, **values,
        })

    def _attendance(self, day):
        return self.variable_calendar.attendance_ids.filtered(lambda attendance: attendance.date == day)

    def _create_validated_leave(self, employee, work_entry_type, date_from, date_to=None):
        self.env['hr.leave'].create({
            'name': work_entry_type.name,
            'employee_id': employee.id,
            'work_entry_type_id': work_entry_type.id,
            'request_date_from': date_from,
            'request_date_to': date_to or date_from,
        })._action_validate()

    def test_planned_and_sunday_holidays(self):
        payslip = self._compute_payslip(self.employee_hourly, 11)
        holiday = self._worked_days(payslip, '006.00')
        self.assertEqual((holiday.number_of_days, holiday.number_of_hours), (1, 4.75))
        self._assert_holiday_pay(payslip, 3.8, 57.0)

    def test_schedule_edit_refreshes_draft_payslip(self):
        payslip = self._compute_payslip(self.employee_hourly, 11)
        armistice = self._attendance(date(2026, 11, 11))
        armistice.hour_to = 10.75
        self.assertEqual(self._worked_days(payslip, '006.00').number_of_hours, 2.75)
        armistice.unlink()
        # the deletion refreshes the draft payslips before the commit
        self.env.cr.flush()
        self.assertFalse(self._worked_days(payslip, '006.00'))
        self.assertEqual(self._worked_days(payslip, '203.49').number_of_days, 2)
        self.env['resource.calendar.attendance'].create({
            'calendar_id': self.variable_calendar.id, 'date': date(2026, 11, 11), 'hour_from': 8, 'hour_to': 12.75,
        })
        self.assertEqual(self._worked_days(payslip, '006.00').number_of_hours, 4.75)
        self.variable_calendar.hours_per_week = 38.0
        self.assertFalse(self._worked_days(payslip, '203.49'))

    def test_worked_public_holiday_wins(self):
        self._attendance(date(2026, 11, 11)).work_entry_type_id = self.worked_holiday_type
        payslip = self._compute_payslip(self.employee_monthly, 11)
        self.assertEqual(self._worked_days(payslip, '006.49').number_of_hours, 4.75)
        self.assertFalse(self._worked_days(payslip, '006.00'))

        self._create_validated_leave(self.employee_monthly, self.sick_type, date(2026, 11, 9), date(2026, 11, 13))
        payslip = self._compute_payslip(self.employee_monthly, 11)
        self.assertFalse(self._worked_days(payslip, '006.49'))
        self.assertEqual(self._worked_days(payslip, '006.00').number_of_hours, 4.75)

    def test_window_hours(self):
        # The unpaid leave takes 19 h out of the 76 h of the 4 weeks: 15.00 x 57 / 20.
        self._create_validated_leave(self.employee_hourly, self.unpaid_type, date(2026, 12, 7), date(2026, 12, 10))
        self._assert_holiday_pay(self._compute_payslip(self.employee_hourly, 12), 2.85, 42.75)
        # Overtime is left out, recoverable (026.00, paid at 50 %) and not (040.00).
        self._attendance(date(2026, 12, 23)).work_entry_type_id = self.recoverable_overtime_type
        self._assert_holiday_pay(self._compute_payslip(self.employee_hourly, 12), 2.6125, 39.19)
        self._attendance(date(2026, 12, 22)).work_entry_type_id = self.overtime_type
        self._assert_holiday_pay(self._compute_payslip(self.employee_hourly, 12), 2.375, 35.63)
        # So is a paid rubric above 102, such as the European time off 142.20.
        self._create_validated_leave(self.employee_hourly, self.european_leave_type, date(2026, 12, 21))
        self._assert_holiday_pay(self._compute_payslip(self.employee_hourly, 12), 2.1375, 32.06)

    def test_unscheduled_day_monthly_wage(self):
        # A monthly wage already pays the public holidays: nothing comes on top of it.
        payslip = self._compute_payslip(self.employee_monthly, 12)
        self.assertFalse(self._worked_days(payslip, '203.49'))
        self.assertAlmostEqual(self._basic(payslip), 2500.0, places=2)

    def test_version_change_in_the_month(self):
        # The holiday is paid at the hourly rate of its day.
        self.employee_hourly.create_version({'date_version': date(2026, 12, 15), 'hourly_wage': 16.0})
        self._assert_holiday_pay(self._compute_payslip(self.employee_hourly, 12), 3.8, 60.8)

    def test_version_not_planned_yet(self):
        # The version of 14 December is planned from January only: the holiday is paid from the 38 hours of the
        # 4 weeks before it.
        january = self._create_calendar('variable', date(2027, 1, 4), date(2027, 1, 31))
        self.employee_hourly.create_version({'date_version': date(2026, 12, 14), 'resource_calendar_id': january.id})
        self._assert_holiday_pay(self._compute_payslip(self.employee_hourly, 12), 1.9, 28.5)

    def test_month_on_leave(self):
        # A month of legal leave: the holiday is still paid whole on top of it.
        self._create_validated_leave(self.employee_hourly, self.legal_leave_type, date(2026, 12, 1), date(2026, 12, 30))
        payslip = self._compute_payslip(self.employee_hourly, 12)
        self._assert_holiday_pay(payslip, 3.8, 57.0)
        basic = self._basic(payslip)
        self.christmas.unlink()
        self.assertAlmostEqual(basic - self._basic(self._compute_payslip(self.employee_hourly, 12)), 57.0, places=2)

    def test_nothing_planned(self):
        # A month with nothing planned pays nothing on its own; the holiday is still paid on top of it.
        self._create_public_holiday(date(2027, 1, 1))
        payslip = self._compute_payslip(self.employee_hourly, 1, 2027)
        self.assertEqual(payslip.worked_days_line_ids.mapped('code'), ['203.49'])
        self._assert_holiday_pay(payslip, 3.8, 57.0)

    def test_unjustified_absence_next_to_holiday(self):
        self._create_validated_leave(self.employee_hourly, self.unjustified_type, date(2026, 12, 24))
        self.assertFalse(self._worked_days(self._compute_payslip(self.employee_hourly, 12), '203.49'))
        other_employee = self._create_hourly_employee('Variable Hourly 2')
        self._create_validated_leave(other_employee, self.unjustified_type, date(2026, 12, 28))
        self.assertFalse(self._worked_days(self._compute_payslip(other_employee, 12), '203.49'))

        self._create_validated_leave(self.employee_hourly, self.unjustified_type, date(2026, 11, 10))
        november = self._compute_payslip(self.employee_hourly, 11)
        self.assertFalse(self._worked_days(november, '006.00'))
        self.assertEqual(self._worked_days(november, '155.00').number_of_hours, 9.5)

        # The holiday falls on the employee's day, whatever the company's time zone.
        self.belgian_company.tz = 'UTC'
        self.assertFalse(self._worked_days(self._compute_payslip(self.employee_hourly, 12), '203.49'))

    def test_two_unplanned_holidays_in_one_window(self):
        # The 1 May is a Friday, so is the bridge day set on 15 May: the hours of the first never count for the second.
        self._create_public_holiday(date(2026, 5, 1))
        self._create_public_holiday(date(2026, 5, 15))
        lines = self._worked_days(self._compute_payslip(self.employee_hourly, 5), '203.49')
        self.assertEqual((sum(lines.mapped('number_of_days')), sum(lines.mapped('number_of_hours'))), (2, 7.6))
        # The 4 weeks are generated without their own unplanned holidays, so a window never generates another.
        window = self.employee_hourly.version_id.with_context(l10n_be_public_holiday_window=True).generate_work_entries(date(2026, 5, 1), date(2026, 5, 31))
        self.assertFalse([vals for vals in window if vals['work_entry_type_id'].code == '203.49'])

    def test_holiday_records(self):
        # Two half-day records are one holiday, a record from Friday 25 to Sunday 27 is three.
        self.christmas.unlink()
        self._create_public_holiday(date(2026, 12, 25), time_to=time(11, 59, 59))
        self._create_public_holiday(date(2026, 12, 25), time_from=time(12))
        self._assert_holiday_pay(self._compute_payslip(self.employee_hourly, 12), 3.8, 57.0)

        self.env['resource.calendar.leaves'].search([('name', '=', '2026-12-25')]).unlink()
        self._create_public_holiday(date(2026, 12, 25), date(2026, 12, 27))
        lines = self._worked_days(self._compute_payslip(self.employee_hourly, 12), '203.49')
        self.assertEqual(sum(lines.mapped('number_of_days')), 3)
        self.assertAlmostEqual(sum(lines.mapped('number_of_hours')), 11.4, places=4)

    def test_replacement_day(self):
        # Only the hourly wage on a variable schedule is paid for the holiday instead of getting a day back.
        employees = self.employee_monthly + self.employee_hourly + self.employee_fixed
        granted = self.employee_monthly + self.employee_fixed
        action = self.all_saints.action_open_multi_allocations_wizard()
        wizard = self.env['hr.leave.allocation.generate.multi.wizard'].with_context(**action['context']).create({})
        self.assertEqual({vals['employee_id'] for vals in wizard._prepare_allocation_values(employees)}, set(granted.ids))
        employees._create_public_holiday_allocations()
        allocations = self.env['hr.leave.allocation'].search([('public_holiday_id', '=', self.all_saints.id)])
        self.assertEqual(allocations.employee_id, granted)

        # A day granted before this pay existed compensates the holiday; nothing is paid on top of it.
        allocations.filtered(lambda allocation: allocation.employee_id == self.employee_fixed).copy({'employee_id': self.employee_hourly.id}).action_approve()
        payslip = self._compute_payslip(self.employee_hourly, 11)
        self.assertFalse(self._worked_days(payslip, '203.49'))
        self.assertEqual(self._worked_days(payslip, '006.00').number_of_hours, 4.75)

    def test_replacement_day_follows_schedule(self):
        self.employee_fixed._create_public_holiday_allocations()
        all_saints_day = [
            ('employee_id', '=', self.employee_fixed.id),
            ('public_holiday_id', '=', self.all_saints.id),
            ('state', '!=', 'refuse'),
        ]
        self.assertTrue(self.env['hr.leave.allocation'].search(all_saints_day))

        version = self.employee_fixed.create_version({
            'date_version': date(2026, 10, 1),
            'resource_calendar_id': self.variable_calendar.id,
            'wage_type': 'hourly',
            'hourly_wage': 15.0,
        })
        self.assertFalse(self.env['hr.leave.allocation'].search(all_saints_day))
        # The replacement day is refused, not deleted
        refused = self.env['hr.leave.allocation'].search([
            ('employee_id', '=', self.employee_fixed.id),
            ('public_holiday_id', '=', self.all_saints.id),
            ('state', '=', 'refuse'),
        ])
        self.assertEqual(len(refused), 1)
        payslip = self._compute_payslip(self.employee_fixed, 11)
        self.assertEqual(self._worked_days(payslip, '203.49').number_of_days, 1)

        # A monthly wage already pays the holiday: the replacement day is due again
        version.wage_type = 'monthly'
        self.assertTrue(self.env['hr.leave.allocation'].search(all_saints_day))
        self.assertFalse(self._worked_days(payslip, '203.49'))
        version.wage_type = 'hourly'
        self.assertFalse(self.env['hr.leave.allocation'].search(all_saints_day))

        version.resource_calendar_id = self.resource_calendar
        self.assertTrue(self.env['hr.leave.allocation'].search(all_saints_day))
        self.assertFalse(self._worked_days(payslip, '203.49'))

        undefined_calendar = self._create_calendar('undefined')
        undefined_calendar.hours_per_week = 38.0
        version.resource_calendar_id = undefined_calendar
        self.assertTrue(self.env['hr.leave.allocation'].search(all_saints_day))
        undefined_calendar.hours_per_week = 19.0
        self.assertFalse(self.env['hr.leave.allocation'].search(all_saints_day))

    def test_unscheduled_day_undefined(self):
        undefined_calendar = self._create_calendar('undefined')
        employee = self._create_hourly_employee('Undefined Hourly', resource_calendar_id=undefined_calendar.id)
        payslip = self._compute_payslip(employee, 12)
        self.assertFalse(self._worked_days(payslip, '006.00'))
        self._assert_holiday_pay(payslip, 3.8, 57.0)

        # A holiday of the employee alone is not a company holiday: it stays a whole day of type 006.00.
        self._create_public_holiday(date(2026, 12, 11), calendar_id=undefined_calendar.id, resource_id=employee.resource_id.id)
        payslip = self._compute_payslip(employee, 12)
        self.assertEqual(self._worked_days(payslip, '006.00').number_of_hours, 4.75)
        self._assert_holiday_pay(payslip, 3.8, 57.0)

    def _assert_holidays_as_before(self):
        payslip = self._compute_payslip(self.employee_hourly, 11)
        self.assertFalse(self._worked_days(payslip, '203.49'))
        self.assertEqual(self._worked_days(payslip, '006.00').number_of_hours, 4.75)
        self.employee_hourly._create_public_holiday_allocations()
        allocation = self.env['hr.leave.allocation'].search([('employee_id', '=', self.employee_hourly.id), ('public_holiday_id', '=', self.all_saints.id)])
        self.assertEqual(allocation.number_of_days, 1)
        allocation.action_refuse()
        allocation.unlink()
        action = self.all_saints.action_open_multi_allocations_wizard()
        wizard = self.env['hr.leave.allocation.generate.multi.wizard'].with_context(**action['context']).create({})
        self.assertEqual([vals['employee_id'] for vals in wizard._prepare_allocation_values(self.employee_hourly)], self.employee_hourly.ids)

    def test_work_entry_type_not_installed_yet(self):
        # A database updated in place has the type without its payroll data until the payroll data update runs.
        # Until then, and on a database not updated at all, the holidays and the replacement days stay as they are.
        self.env.ref('hr_work_entry.l10n_be_work_entry_type_public_holiday_variable_schedule').dmfa_code = False
        self._assert_holidays_as_before()
        self.env['ir.model.data'].search([('name', '=', 'l10n_be_work_entry_type_public_holiday_variable_schedule')]).unlink()
        self._assert_holidays_as_before()

    def test_eco_vouchers_leave_the_holiday_out(self):
        version = self.employee_hourly.version_id
        version.l10n_be_joint_committee_id = self.env.ref('l10n_be_hr_payroll.l10n_be_joint_committee_200')
        payslip = self.env['hr.payslip'].create({
            'employee_id': self.employee_hourly.id,
            'version_id': version.id,
            'date_from': date(2027, 6, 1),
            'date_to': date(2027, 6, 30),
        })
        # The two unplanned holidays of the reference period are no working days, so the half-time amount stays whole.
        self.assertAlmostEqual(payslip._get_eco_vouchers_amount(), 150.0, places=2)

    def test_shift_exemptions_leave_the_holiday_out(self):
        payslip = self._compute_payslip(self.employee_hourly, 12)
        holiday_type = self._worked_days(payslip, '203.49').work_entry_type_id
        self.assertTrue(holiday_type)
        # Like the other public holidays, its hours stay out of the third-time rule of 274.74 and 274.75.
        self.assertFalse(payslip._l10n_be_is_shift_exemption_work_entry_type(holiday_type))

    def test_unscheduled_day_during_suspension(self):
        self._create_validated_leave(self.employee_hourly, self.sick_type, date(2026, 11, 20), date(2026, 12, 31))
        self.assertFalse(self._worked_days(self._compute_payslip(self.employee_hourly, 12), '203.49'))
        other_employee = self._create_hourly_employee('Variable Hourly 2')
        self._create_validated_leave(other_employee, self.unpaid_type, date(2026, 12, 7), date(2026, 12, 31))
        self.assertFalse(self._worked_days(self._compute_payslip(other_employee, 12), '203.49'))

    def test_no_line_without_unplanned_holiday(self):
        self.assertFalse(self._worked_days(self._compute_payslip(self.employee_hourly, 10), '203.49'))
        self.employee_hourly.version_id.tz = 'UTC'
        self.assertFalse(self._worked_days(self._compute_payslip(self.employee_hourly, 10), '203.49'))

    def test_out_of_scope(self):
        version, christmas = self.employee_hourly.version_id, date(2026, 12, 25)
        self.variable_calendar.hours_per_week = 38.0
        self.assertFalse(version._l10n_be_is_part_time_variable(christmas))
        self.variable_calendar.hours_per_week = 19.0
        self.assertTrue(version._l10n_be_is_part_time_variable(christmas))

        rotation = self.env['resource.calendar.attendance'].create({
            'calendar_id': self.variable_calendar.id,
            'date': date(2026, 10, 9),
            'hour_from': 8,
            'hour_to': 12,
            'recurrency': True,
            'recurrency_interval': 2,
            'recurrency_type': 'weeks',
        })
        self.assertFalse(version._l10n_be_is_part_time_variable(christmas))
        rotation.write({'recurrency_end_type': 'date', 'recurrency_until': date(2026, 10, 31)})
        self.assertTrue(version._l10n_be_is_part_time_variable(christmas))

        self.variable_calendar.attendance_ids[:1].work_entry_type_id = self.credit_time_type
        self.assertFalse(version._l10n_be_is_part_time_variable(christmas))

    def test_dmfa_declares_the_holiday_day(self):
        self._create_public_holiday(date(2026, 8, 15))
        self.create_and_validate_payslips(self.employee_hourly, 2026, [7, 8, 9])
        rendering = self.env['l10n_be.dmfa'].create({
            'company_id': self.belgian_company.id,
            'year': '2026',
            'quarter': '3',
        })._get_rendering_data()
        person = next(p for p in rendering['natural_persons'] if p.employee == self.employee_hourly)
        services = [s for w in person.worker_records for o in w.occupations for s in o.services]
        # The 53 planned days of the quarter and the holiday, under the same code as a holiday on a planned day.
        self.assertEqual(
            [(s.code, s.nbr_days, s.nbr_hours) for s in services],
            [('001', format_amount(54, width=5), format_amount(255.55, width=5))],
        )
