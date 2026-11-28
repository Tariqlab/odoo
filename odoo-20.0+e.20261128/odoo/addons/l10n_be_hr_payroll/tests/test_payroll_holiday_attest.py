import math
from datetime import date, datetime
from unittest.mock import patch

from dateutil.relativedelta import relativedelta

from freezegun import freeze_time

from odoo.exceptions import ValidationError
from odoo.fields import Command
from odoo.tests import tagged

from .common import TestPayrollCommon


@tagged('post_install_l10n', 'post_install', '-at_install')
class TestHrPayrollHolidayAttest(TestPayrollCommon):

    _minimal_payroll_setup = True

    @classmethod
    def setUpClass(self):
        super().setUpClass()
        self.leaving_type_fired = self.env['hr.departure.reason'].create({
            'name': 'Fired',
            'l10n_be_reason_code': 342,
        })

        self.payslip_structure_type = self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_salary')
        self.struct_n_id = self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_departure_n_holidays')
        self.worker_code_015 = self.env.ref('l10n_be_hr_payroll.l10n_be_worker_code_00015')
        self.worker_employee_type = self.env.ref('l10n_be_hr_payroll.l10n_be_contract_type_be_worker')

    def _create_employee(self, name):
        employee = self.env['hr.employee'].create({
            'name': name,
            'resource_calendar_id': self.resource_calendar.id,
            'contract_date_start': date(2025, 1, 1),
            'wage': 3000,
        })
        self.env['hr.leave'].create({
            'name': 'Sick leave',
            'employee_id': employee.id,
            'work_entry_type_id': self.env.ref('hr_work_entry.be_work_entry_type_sick_leave').id,
            'request_date_from': datetime(2026, 1, 1),
            'request_date_to': datetime(2026, 4, 30),
        })._action_validate()
        return employee

    def _create_departure(self, employee):
        return self.env['hr.employee.departure'].create({
            'employee_id': employee.id,
            'dismissal_date': '2026-06-11',
            'departure_date': '2026-07-01',
            'departure_reason_id': self.leaving_type_fired.id,
            'departure_description': 'Test',
        })

    def _create_attest_employee(self, worker=False, date_start=date(2025, 1, 1)):
        values = {
            'name': 'Attestation Employee',
            'date_version': date_start,
            'contract_date_start': date_start,
            'l10n_be_dimona_category': 'oth',
            'l10n_be_worker_code_id': (self.worker_code_015 if worker else self.worker_code_id).id,
        }
        if worker:
            values['employee_type_id'] = self.worker_employee_type.id
        return self.create_employee(values)

    def _create_attestation(self, employee, **values):
        attest_values = {
            'employee_id': employee.id,
            'attest_type': 'worker',
            'date_from': date(2025, 1, 1),
            'date_to': date(2025, 12, 31),
            'prev_work_hours_per_week': 38,
            'prev_reference_work_hours_per_week': 38,
            'prev_work_days_per_week': 5,
        }
        attest_values.update(values)
        if attest_values['attest_type'] == 'worker':
            attest_values.setdefault('prev_days_earned', 10)
            attest_values.setdefault('prev_total_holiday_pay_paid', 2000)
        else:
            attest_values.setdefault('prev_days_earned', 20)
            attest_values.setdefault('prev_simple_holiday_pay_paid', 1000)
            attest_values.setdefault('prev_double_holiday_pay_paid', 1000)
        return self.env['l10n.be.holiday.attest'].create(attest_values)

    def _create_regular_payslip_with_leave(self, attestation):
        attestation.leave_allocation_id.action_approve()
        self.env['hr.leave'].create({
            'name': 'Holiday Attestation Leave',
            'employee_id': attestation.employee_id.id,
            'work_entry_type_id': attestation.leave_allocation_id.work_entry_type_id.id,
            'request_date_from': date(2026, 1, 5),
            'request_date_to': date(2026, 1, 9),
        })._action_validate()
        payslip = self.env['hr.payslip'].create({
            'name': 'January 2026',
            'employee_id': attestation.employee_id.id,
            'date_from': date(2026, 1, 1),
            'date_to': date(2026, 1, 31),
            'struct_id': self.payslip_structure_type.id,
        })
        payslip.compute_sheet()
        return payslip._get_line_values(['HolPayRec'])['HolPayRec'][payslip.id]['total']

    def _get_double_holiday_recovery(self, employee, year):
        payslip = self.env['hr.payslip'].create({
            'name': f'Double Holiday Pay {year}',
            'employee_id': employee.id,
            'date_from': date(year, 6, 1),
            'date_to': date(year, 6, 30),
            'struct_id': self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_double_holiday').id,
        })
        payslip.compute_sheet()
        return payslip._get_line_values(['DOUBLERECOVERY'])['DOUBLERECOVERY'][payslip.id]['total']

    def _create_payslip(self, employee, date_from, date_to):
        payslip = self.env['hr.payslip'].create({
            'employee_id': employee.id,
            'company_id': self.env.company.id,
            'struct_id': self.payslip_structure_type.id,
            'date_from': date_from,
            'date_to': date_to
        })
        payslip.action_validate()
        return payslip

    def _get_termination_payslip_values(self, employee):
        employee_departure = self._create_departure(employee)
        employee_departure._generate_termination_holidays()
        employee_departure_holiday_attest = self.env['hr.payslip'].search([
            ('employee_id', '=', employee.id),
            ('struct_id', '=', self.struct_n_id.id)
        ], order='id desc', limit=1)
        payslip_values = employee_departure_holiday_attest._get_line_values(['PPTOTAL'])
        professional_tax = payslip_values['PPTOTAL'][employee_departure_holiday_attest.id]['total']
        return professional_tax

    def test_holiday_attest_witholding_tax_with_longterm_sick_leave(self):
        employee_with_sick_leave = self._create_employee('Employee Sick Leave')
        april_payslip = self._create_payslip(employee_with_sick_leave, datetime(2026, 4, 1), datetime(2026, 4, 30))

        april_payslip_basic = april_payslip._get_line_values(['BASIC'])['BASIC'][april_payslip.id]['total']
        self.assertEqual(april_payslip_basic, 0, "The basic salary should be zero for long sick leave after 30 days.")

        professional_tax = self._get_termination_payslip_values(employee_with_sick_leave)
        self.assertAlmostEqual(professional_tax, 148.87, places=2, msg="The professional tax should not be 0 even with long-term sick leave.")

    def test_holiday_attest_witholding_tax_with_longterm_sick_leave_and_bik(self):
        employee_with_sick_leave = self._create_employee('Employee 2 Sick Leave')
        employee_with_sick_leave.write({
            'internet': 50.0,
            'mobile': 50.0,
            'laptop': 50.0,
            'tablet': 50.0,
            'mobile_amount': 50.0,
        })

        april_payslip = self._create_payslip(employee_with_sick_leave, datetime(2026, 4, 1), datetime(2026, 4, 30))
        april_payslip_basic = april_payslip._get_line_values(['BASIC'])['BASIC'][april_payslip.id]['total']
        self.assertEqual(april_payslip_basic, 0, "The basic salary should be zero for long sick leave after 30 days.")

        professional_tax = self._get_termination_payslip_values(employee_with_sick_leave)
        self.assertEqual(professional_tax, 149.90, "The professional tax should not be 0 even with long-term sick leave.")

    def _create_double_holiday_attest_calendar(self, days):
        return self.env['resource.calendar'].create({
            'name': f'Calendar {days}/5',
            'company_id': self.belgian_company.id,
            'full_time_required_hours': 38,
            'attendance_ids': [
                Command.create({'dayofweek': str(weekday), 'hour_from': hour_from, 'hour_to': hour_to})
                for weekday in range(days)
                for hour_from, hour_to in [(8, 12), (13, 16.6)]
            ],
        })

    def _compute_double_holiday_with_attest(self, days, attest_hours, contract_date_start, attest_date_to):
        """ Double holiday pay of June 2026 for a 4,000 full-time wage worked {days}/5, the previous employer's
        certificate covering 2025 until attest_date_to at attest_hours/38, that employer having paid the double
        holiday pay of its own fraction. """
        employee = self.create_employee({
            'name': 'Double Holiday Attest Employee',
            'resource_calendar_id': self._create_double_holiday_attest_calendar(days).id,
            'wage': 4000 * days / 5,
            'internet': False,
            'mobile': False,
            'date_version': contract_date_start,
            'contract_date_start': contract_date_start,
            'l10n_be_dimona_category': 'oth',
            'l10n_be_worker_code_id': self.worker_code_id.id,
        })
        attest_months = attest_date_to.month / 12
        attest = self._create_attestation(
            employee,
            attest_type='employee',
            date_to=attest_date_to,
            prev_work_hours_per_week=attest_hours,
            prev_double_holiday_pay_paid=round(4000 * 0.92 * attest_hours / 38 * attest_months, 2),
        )
        payslip = self.env['hr.payslip'].create({
            'name': 'Double Holiday Pay 2026',
            'employee_id': employee.id,
            'date_from': date(2026, 6, 1),
            'date_to': date(2026, 6, 30),
            'struct_id': self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_double_holiday').id,
        })
        payslip.compute_sheet()
        codes = ['DOUBLE', 'DOUBLE_COMPLEMENTARY', 'DOUBLERECOVERY']
        line_values = payslip._get_line_values(codes)
        totals = {code: line_values[code][payslip.id]['total'] for code in codes}
        return attest, totals['DOUBLE'] + totals['DOUBLE_COMPLEMENTARY'], totals['DOUBLERECOVERY']

    def test_double_holiday_pay_attest_work_time_rates(self):
        """ The certificate months are weighed by the certificate fraction over the current one, capped at 1: the
        current pay already carries the current fraction. Hired 01/01/2026, certificate for the whole of 2025. """
        # (current days per week, certificate hours per week, double holiday pay = recovery cap)
        cases = [
            (5, 38, 3680.0),    # full time on both sides
            (4, 30.4, 2944.0),  # equal fractions: no prorata
            (4, 15.2, 1472.0),  # the fraction increases: certificate fraction / current fraction
            (2, 30.4, 1472.0),  # the fraction decreases: the current pay, no extra factor
            (5, 15.2, 1472.0),  # increase to full time
            (2, 38, 1472.0),    # decrease from full time
        ]
        for days, attest_hours, expected in cases:
            with self.subTest(days=days, attest_hours=attest_hours):
                attest, double_holiday_pay, recovery = self._compute_double_holiday_with_attest(
                    days, attest_hours, date(2026, 1, 1), date(2025, 12, 31))
                self.assertAlmostEqual(double_holiday_pay, expected, delta=0.01)
                self.assertAlmostEqual(attest.double_holiday_pay_cap, expected, delta=0.01)
                # the certificate covers the whole double holiday pay: the recovery leaves the worker ONSS on the part
                # of it that the certificate does not cover (85 / 92 against 6.8 / 7.67)
                worker_onss = round(expected * (85 / 92 - 6.8 / 7.67) * 0.1307, 2)
                self.assertAlmostEqual(recovery, -(expected - worker_onss), delta=0.01)

    def test_double_holiday_pay_attest_hours_over_current_full_time(self):
        """ The certificate fraction differs from the current one: its hours are weighed against the full-time
        hours of the current employer (35 h at an employer of 38 h, full time at 40 h now: 35 / 40, not 35 / 38);
        the same fraction counts the months whole (full time at 38 h, then at 40 h). Hired 01/01/2026 full time
        at 40 h, 4000, certificate for the whole of 2025. """
        calendar = self.env['resource.calendar'].create({
            'name': 'Calendar 40h',
            'company_id': self.belgian_company.id,
            'full_time_required_hours': 40,
            'attendance_ids': [
                Command.create({'dayofweek': str(weekday), 'hour_from': hour_from, 'hour_to': hour_to})
                for weekday in range(5)
                for hour_from, hour_to in [(8, 12), (13, 17)]
            ],
        })
        calendar.reference_calendar_id = calendar
        # (certificate Q, certificate S, months): 12 x 35 / 40; the same fraction; 12 x 19 / 40
        for attest_hours, attest_reference_hours, months in [(35, 38, 10.5), (38, 38, 12), (19, 38, 5.7)]:
            with self.subTest(attest_hours=attest_hours, attest_reference_hours=attest_reference_hours):
                employee = self.create_employee({
                    'name': 'Double Holiday Attest Employee 40h',
                    'resource_calendar_id': calendar.id,
                    'wage': 4000,
                    'internet': False,
                    'mobile': False,
                    'date_version': date(2026, 1, 1),
                    'contract_date_start': date(2026, 1, 1),
                    'l10n_be_dimona_category': 'oth',
                    'l10n_be_worker_code_id': self.worker_code_id.id,
                })
                self._create_attestation(
                    employee,
                    attest_type='employee',
                    prev_work_hours_per_week=attest_hours,
                    prev_reference_work_hours_per_week=attest_reference_hours,
                    prev_double_holiday_pay_paid=round(3800 * 0.92 * attest_hours / attest_reference_hours, 2),
                )
                payslip = self.env['hr.payslip'].create({
                    'name': 'Double Holiday Pay 2026',
                    'employee_id': employee.id,
                    'date_from': date(2026, 6, 1),
                    'date_to': date(2026, 6, 30),
                    'struct_id': self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_double_holiday').id,
                })
                payslip.compute_sheet()
                line_values = payslip._get_line_values(['DOUBLE', 'DOUBLE_COMPLEMENTARY'])
                self.assertAlmostEqual(
                    sum(line_values[code][payslip.id]['total'] for code in line_values),
                    round(4000 * 0.92 * months / 12, 2), delta=0.02)

    def test_double_holiday_pay_attest_and_own_months_part_time(self):
        """ Hired 01/07/2025, certificate from 01/01/2025 to 30/06/2025, both part-time: the recovery of the
        certificate never eats into the double holiday pay of the months worked here (6 / 12 of the pay). """
        # (current days per week, certificate hours per week, double holiday pay, recovery)
        cases = [
            # 3200 * 92% * (6 + 6 * 0.4 / 0.8) / 12; cap 3200 * 7.67 % * 6 months * 0.4 / 0.8 = 736.32, paid 736
            (4, 15.2, 2208.0, -736.0),
            # 1600 * 92% * (6 + 6) / 12; cap 1600 * 7.67 % * 6 months = 736.32, paid 1472 * 0.4 / 0.8 = 736
            (2, 30.4, 1472.0, -736.0),
        ]
        for days, attest_hours, expected, expected_recovery in cases:
            with self.subTest(days=days, attest_hours=attest_hours):
                _attest, double_holiday_pay, recovery = self._compute_double_holiday_with_attest(
                    days, attest_hours, date(2025, 7, 1), date(2025, 6, 30))
                self.assertAlmostEqual(double_holiday_pay, expected, delta=0.01)
                self.assertAlmostEqual(recovery, expected_recovery, delta=0.01)
                own_double_holiday_pay = 4000 * days / 5 * 0.92 * 6 / 12
                self.assertGreaterEqual(double_holiday_pay + recovery, own_double_holiday_pay)

    def test_double_holiday_pay_attest_overlapping_own_months(self):
        """ Hired 01/07/2025, certificate for the whole of 2025 (a worker's holiday fund certificate covers the
        calendar year): the double holiday pay counts the 12 months of 2025 once, 4000 * 92%, not 18 months, and
        recovers the certificate's 6 months only: the 6 months worked here keep their double holiday pay. """
        _attest, double_holiday_pay, recovery = self._compute_double_holiday_with_attest(
            5, 38, date(2025, 7, 1), date(2025, 12, 31))
        self.assertAlmostEqual(double_holiday_pay, 3680.0, delta=0.01)
        self.assertAlmostEqual(recovery, -1840.0, delta=0.01)

    def test_double_holiday_pay_attest_overlapping_hiring_month(self):
        """ Hired 15/07/2025, certificate from 01/01/2025 to 31/07/2025: the certificate (7 months) only overlaps the
        month of the hiring, counted here for its days (5.52 months). The double holiday pay counts 12 months and the
        certificate is recovered whole (4,000 * 92 % * 7 / 12 = 2,146.67, below its cap 4,000 * 7.67 % * 7), as
        Partena does: the bound of the certificate months paid here (6.48) only applies beyond the month of the
        hiring. """
        _attest, double_holiday_pay, recovery = self._compute_double_holiday_with_attest(
            5, 38, date(2025, 7, 15), date(2025, 7, 31))
        self.assertAlmostEqual(double_holiday_pay, 3680.0, delta=0.01)
        self.assertAlmostEqual(recovery, -2146.67, delta=0.01)

    def test_double_holiday_pay_worker_attest_months_from_days(self):
        """ A worker's holiday fund certificate covers the calendar year: the double holiday pay counts the months of
        its days worked and assimilated, through the ONVA table converted to the six-day regime (2 days a month),
        not the 12 months of its period. Hired 01/01/2026 full time, 4000. """
        # (days of the certificate, months): 109 days -> 9 days -> 10 (six-day regime) -> 5 months;
        # 220 -> 18 -> 21 -> 10.5; 231 -> 20 -> 24 -> 12
        for days, months in [(109, 5), (220, 10.5), (231, 12)]:
            with self.subTest(days=days):
                employee = self.create_employee({
                    'name': 'Former Worker',
                    'resource_calendar_id': self._create_double_holiday_attest_calendar(5).id,
                    'wage': 4000,
                    'internet': False,
                    'mobile': False,
                    'date_version': date(2026, 1, 1),
                    'contract_date_start': date(2026, 1, 1),
                    'l10n_be_dimona_category': 'oth',
                    'l10n_be_worker_code_id': self.worker_code_id.id,
                })
                attest = self._create_attestation(employee, prev_assimilated_days=days)
                self.assertEqual(attest._get_double_holiday_pay_months(), months)
                payslip = self.env['hr.payslip'].create({
                    'name': 'Double Holiday Pay 2026',
                    'employee_id': employee.id,
                    'date_from': date(2026, 6, 1),
                    'date_to': date(2026, 6, 30),
                    'struct_id': self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_double_holiday').id,
                })
                payslip.compute_sheet()
                line_values = payslip._get_line_values(['DOUBLE', 'DOUBLE_COMPLEMENTARY'])
                self.assertAlmostEqual(
                    sum(line_values[code][payslip.id]['total'] for code in line_values),
                    round(4000 * 0.92 * months / 12, 2), delta=0.02)

    def test_double_holiday_pay_interim_attest_months_from_days(self):
        """ The certificate of an interim employee counts the days actually worked and assimilated, half days
        included: the double holiday pay counts their share of the 50 weeks of a full year, 12 x days / (50 x days a
        week), not the months of its period (the calendar year), and recovers the double holiday pay of these months
        as for an employee. Hired 01/01/2026 full time, 4000. """
        # (days of the certificate, days a week, months): 142.5 / 300 x 12; 125 / 250 x 12; 250 / 250 x 12
        for days, days_per_week, months in [(142.5, 6, 5.7), (125, 5, 6), (250, 5, 12)]:
            with self.subTest(days=days, days_per_week=days_per_week):
                employee = self.create_employee({
                    'name': 'Former Interim Employee',
                    'resource_calendar_id': self._create_double_holiday_attest_calendar(5).id,
                    'wage': 4000,
                    'internet': False,
                    'mobile': False,
                    'date_version': date(2026, 1, 1),
                    'contract_date_start': date(2026, 1, 1),
                    'l10n_be_dimona_category': 'oth',
                    'l10n_be_worker_code_id': self.worker_code_id.id,
                })
                double_holiday_pay = round(4000 * 0.92 * months / 12, 2)
                attest = self._create_attestation(
                    employee,
                    attest_type='interim',
                    prev_work_days_per_week=days_per_week,
                    prev_assimilated_days=days,
                    prev_double_holiday_pay_paid=double_holiday_pay,
                )
                attest.env.flush_all()
                attest.invalidate_recordset()
                self.assertEqual(attest.prev_assimilated_days, days)
                self.assertAlmostEqual(attest._get_double_holiday_pay_months(), months, places=6)
                self.assertAlmostEqual(attest.double_holiday_pay_cap, double_holiday_pay, delta=0.01)
                payslip = self.env['hr.payslip'].create({
                    'name': 'Double Holiday Pay 2026',
                    'employee_id': employee.id,
                    'date_from': date(2026, 6, 1),
                    'date_to': date(2026, 6, 30),
                    'struct_id': self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_double_holiday').id,
                })
                payslip.compute_sheet()
                codes = ['DOUBLE', 'DOUBLE_COMPLEMENTARY', 'DOUBLERECOVERY']
                line_values = payslip._get_line_values(codes)
                totals = {code: line_values[code][payslip.id]['total'] for code in codes}
                self.assertAlmostEqual(
                    totals['DOUBLE'] + totals['DOUBLE_COMPLEMENTARY'], double_holiday_pay, delta=0.02)
                # the certificate covers the whole double holiday pay: the recovery leaves the worker ONSS on the part
                # of it that the certificate does not cover (85 / 92 against 6.8 / 7.67)
                worker_onss = round(double_holiday_pay * (85 / 92 - 6.8 / 7.67) * 0.1307, 2)
                self.assertAlmostEqual(totals['DOUBLERECOVERY'], -(double_holiday_pay - worker_onss), delta=0.02)

    def test_attest_days_over_a_full_year_warning(self):
        """ A worker or interim certificate gives at most the days of 50 weeks of its regime: more raises a warning,
        which does not block the record. An employee certificate is not concerned. """
        # (type, days a week, days, warning)
        cases = [
            ('worker', 5, 250, False),
            ('worker', 5, 260, True),
            ('interim', 6, 300, False),
            ('interim', 6, 300.5, True),
            ('employee', 5, 260, False),
        ]
        for attest_type, days_per_week, days, warning in cases:
            with self.subTest(attest_type=attest_type, days=days):
                attest = self._create_attestation(
                    self._create_attest_employee(), attest_type=attest_type, prev_work_days_per_week=days_per_week,
                    prev_assimilated_days=days)
                self.assertTrue(attest.exists())
                messages = [issue['message'] for issue in (attest.issues or {}).values() if issue['level'] == 'warning']
                self.assertEqual(bool(messages), warning)
                # the holiday entitlement stays within the 4 weeks of a full year
                hours_per_week = attest.version_id._l10n_be_get_hours_per_week(2026)
                self.assertLessEqual(attest.limit_hours, 4 * hours_per_week + 0.001)

    def test_double_holiday_pay_variable_average_hiring_month_by_days(self):
        """ The variable of the double holiday pay is averaged over the months of presence before the payment, the
        month of the hiring for its days: hired on 15/03/2025, paid in June 2025: 17 / 31 + 2 months. The other
        averages (13th month, simple holiday pay) keep the whole month of the hiring. """
        employee = self._create_attest_employee(date_start=date(2025, 3, 15))
        payslip = self.env['hr.payslip'].create({
            'name': 'Double Holiday Pay 2025',
            'employee_id': employee.id,
            'date_from': date(2025, 6, 1),
            'date_to': date(2025, 6, 30),
            'struct_id': self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_double_holiday').id,
        })
        with patch.object(self.env.registry['hr.employee'], '_get_last_year_variable_revenues', return_value=1000.0):
            self.assertAlmostEqual(
                payslip._get_last_year_average_variable_revenues(hiring_month_by_days=True),
                1000 / (2 + 17 / 31), places=6)
            self.assertAlmostEqual(payslip._get_last_year_average_variable_revenues(), 1000 / 3, places=6)

    def test_double_holiday_pay_recovery_onss_split(self):
        """ Hired 01/01/2026 at 4,500, the previous employer paid 3,800 of double exit holiday pay for the whole of
        2025. That amount is 7.67% of the remuneration, of which 6.8% was subject to the worker's ONSS (13.07%):
            ONSS base = 4,140 * 85 / 92 - 3,800 * 6.8 / 7.67 = 3,825 - 3,368.97 = 456.03
            ONSS      = 456.03 * 13.07% = 59.60 """
        employee = self.create_employee({
            'name': 'Double Holiday Recovery Employee',
            'wage': 4500,
            'internet': False,
            'mobile': False,
            'date_version': date(2026, 1, 1),
            'contract_date_start': date(2026, 1, 1),
            'l10n_be_dimona_category': 'oth',
            'l10n_be_worker_code_id': self.worker_code_id.id,
        })
        self._create_attestation(
            employee,
            attest_type='employee',
            date_to=date(2025, 12, 31),
            prev_double_holiday_pay_paid=3800,
        )
        payslip = self.env['hr.payslip'].create({
            'name': 'Double Holiday Pay 2026',
            'employee_id': employee.id,
            'date_from': date(2026, 6, 1),
            'date_to': date(2026, 6, 30),
            'struct_id': self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_double_holiday').id,
        })
        payslip.compute_sheet()
        codes = ['DH_BASIC', 'DOUBLERECOVERY', 'DOUBLERECOVERYONSS', 'DOUBLERECOVERYNOONSS', 'ONSS_DOUBLE_HOLIDAY']
        line_values = payslip._get_line_values(codes)
        totals = {code: line_values[code][payslip.id]['total'] for code in codes}
        self.assertAlmostEqual(totals['DH_BASIC'], 4140.0, delta=0.01)
        self.assertAlmostEqual(totals['DOUBLERECOVERY'], -3800.0, delta=0.01)
        self.assertAlmostEqual(totals['DOUBLERECOVERYONSS'], -3368.97, delta=0.01)
        self.assertAlmostEqual(totals['DOUBLERECOVERYNOONSS'], -431.03, delta=0.01)
        self.assertAlmostEqual(totals['ONSS_DOUBLE_HOLIDAY'], -59.60, delta=0.01)

    def _compute_double_holiday_partena_case(
            self, wage, hours, reference_hours, contract_date_start, attests, payslip_date, get_payslip=False):
        """ Double holiday pay of the month of payslip_date, with the holiday certificates of the previous employers
        (date_from, date_to, hours, reference hours, double holiday pay paid). Return the double holiday pay (85 % + 7 %),
        the recovery cap of the certificates, the recovered amount and the worker ONSS of the payslip (and the payslip
        with get_payslip). """
        def create_calendar(weekly_hours, reference_calendar=False):
            return self.env['resource.calendar'].create({
                'name': f'Calendar {weekly_hours}/{reference_hours}',
                'company_id': self.belgian_company.id,
                'reference_calendar_id': reference_calendar and reference_calendar.id,
                'attendance_ids': [
                    Command.create({'dayofweek': str(weekday), 'hour_from': hour_from, 'hour_to': hour_to})
                    for weekday in range(5)
                    for hour_from, hour_to in [(8, 12), (13, 9 + weekly_hours / 5)]
                ],
            })
        # the full time of the company is 38 hours: the full time of the case is the reference calendar
        calendar = create_calendar(hours, create_calendar(reference_hours))
        employee = self.create_employee({
            'name': 'Double Holiday Partena Employee',
            'resource_calendar_id': calendar.id,
            'wage': wage,
            'internet': False,
            'mobile': False,
            'date_version': contract_date_start,
            'contract_date_start': contract_date_start,
            'l10n_be_dimona_category': 'oth',
            'l10n_be_worker_code_id': self.worker_code_id.id,
        })
        certificates = self.env['l10n.be.holiday.attest']
        for date_from, date_to, attest_hours, attest_reference_hours, double_paid in attests:
            certificates += self._create_attestation(
                employee,
                attest_type='employee',
                date_from=date_from,
                date_to=date_to,
                prev_work_hours_per_week=attest_hours,
                prev_reference_work_hours_per_week=attest_reference_hours,
                prev_simple_holiday_pay_paid=double_paid,
                prev_double_holiday_pay_paid=double_paid,
            )
        payslip = self.env['hr.payslip'].create({
            'name': 'Double Holiday Pay',
            'employee_id': employee.id,
            'date_from': payslip_date + relativedelta(day=1),
            'date_to': payslip_date + relativedelta(day=31),
            'struct_id': self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_double_holiday').id,
        })
        payslip.compute_sheet()
        codes = ['DOUBLE', 'DOUBLE_COMPLEMENTARY', 'DOUBLERECOVERY', 'ONSS_DOUBLE_HOLIDAY']
        line_values = payslip._get_line_values(codes)
        totals = {code: line_values[code][payslip.id]['total'] for code in codes}
        cap = sum(certificate._get_double_holiday_pay_cap(payslip.date_from) for certificate in certificates)
        values = (
            totals['DOUBLE'] + totals['DOUBLE_COMPLEMENTARY'],
            cap,
            -totals['DOUBLERECOVERY'],
            -totals['ONSS_DOUBLE_HOLIDAY'],
        )
        return (values, payslip) if get_payslip else values

    def test_double_holiday_pay_attest_partena_cases(self):
        """ Recovery of the double holiday pay of the previous employers' certificates, cases of Partena (task 6609879).
        The worker ONSS of the double holiday pay is 13.07 % of its ONSS part (85 / 92) minus the ONSS part of the
        recovered certificates: 6.8 / 7.67 of their double holiday pay, as the 7.67 % of a certificate includes the
        0.87 % that is not subject to ONSS. The recovery leaves this worker ONSS to pay: it is capped at the double
        holiday pay minus that ONSS (Partena 620.00), the ONSS part of the whole certificates being left out of the
        ONSS base. """
        # (case, wage, hours, reference hours, contract start, certificates, payslip month,
        #  expected double holiday pay, recovery cap, recovered amount, worker ONSS)
        # The cap of a certificate is 7.67 % of the current monthly pay for each month of the certificate, to the
        # day (Partena: 15.34 % for the simple and the double holiday pay), not the share of a year of its assimilated
        # days: the caps are the ones of Partena. The values of Partena are given in the comments when they differ.
        cases = [
            # 249548: certificate of 2023 at 37/37, now 38.5/38.5 (equal fractions), 6,625.70 / 2
            ('249548', 4546.73, 38.5, 38.5, date(2024, 1, 1),
             [(date(2023, 1, 1), date(2023, 12, 31), 37, 37, 3312.85)], date(2024, 5, 1),
             4182.99, 3312.85, 3312.85, 121.24),
            # Partena documentation: certificate of 10 months below the cap (4,550 / 2)
            ('doc_not_capped', 3500, 40, 40, date(2026, 1, 1),
             [(date(2025, 1, 1), date(2025, 10, 31), 40, 40, 2275)], date(2026, 6, 1),
             2683.34, 2275.0, 2275.0, 60.41),
            # TC01: equal fractions (40/40 then 38/38), certificate of 11 months: 3,500 * 7.67 % * 11
            ('TC01', 3500, 38, 38, date(2025, 12, 1),
             [(date(2025, 1, 1), date(2025, 11, 30), 40, 40, 3200)], date(2026, 6, 1),
             3220.0, 2952.95, 2952.95, 46.66),
            # TC06: the fraction decreases (32/38 then 30/40), the certificate is limited to 30/40 / 32/38
            ('TC06', 2500, 30, 40, date(2026, 1, 1),
             [(date(2025, 1, 1), date(2025, 12, 31), 32, 38, 2208.96)], date(2026, 6, 1),
             2300.0, 1967.36, 1967.36, 49.77),
            # Partena documentation: certificate of 10 months above the cap (5,527.62 / 2): the recovery leaves the
            # worker ONSS to pay (Partena: double holiday pay 2,683.33, 620 = 2,670.37, balance 621 = 14.14, recovered
            # on the next monthly payslip: test_double_holiday_pay_recovery_balance_on_monthly_payslip)
            ('doc_capped', 3500, 40, 40, date(2026, 1, 1),
             [(date(2025, 1, 1), date(2025, 10, 31), 40, 40, 2763.81)], date(2026, 6, 1),
             2683.34, 2684.5, 2670.38, 12.96),
            # TC04: the fraction increases (25/38 then 32/40), the cap reaches the double holiday pay. The months of
            # the certificate count for its hours against the current full time, over the current fraction:
            # 25 / 40 / 0.8 = 78.125 %, in the double holiday pay (answer of Partena of 24/11/2026 for a current full
            # time) and in the cap. The xlsx of Partena takes the fractions, (25 / 38) / (32 / 40) = 82.24 %: double
            # holiday pay 1,891.45, cap 1,892.27, 620 = 1,882.31, ONSS 9.14 (question asked to Partena)
            ('TC04', 2500, 32, 40, date(2026, 1, 1),
             [(date(2025, 1, 1), date(2025, 12, 31), 25, 38, 2024.88)], date(2026, 6, 1),
             1796.88, 1797.66, 1788.2, 8.68),
            # Partena case 2 (80914 / 261): 36.4166/38 in 2025, full time since 03/02/2026, computed in September
            # (Partena: balance 621 = 11.01, recovered on the next monthly payslip)
            ('80914_261', 2372.87, 38, 38, date(2026, 2, 3),
             [(date(2025, 1, 1), date(2025, 12, 31), 36.4166, 38, 2449.91)], date(2026, 9, 1),
             2092.08, 2092.99, 2081.97, 10.11),  # Partena cap 2,092.98
            # 450618: two certificates of 2023, the second one at 36.66/38. Odoo limits the double holiday pay of the
            # second certificate to 36.66/38 (rule 2), then the recovery to the double holiday pay minus the worker
            # ONSS (Partena: double holiday pay of the whole year 3,450, cap 3,423.69 recovered, ONSS 19.89)
            ('450618', 3750, 38, 38, date(2024, 3, 25),
             [(date(2023, 1, 1), date(2023, 10, 8), 38, 38, 2813.67),
              (date(2023, 10, 9), date(2023, 12, 31), 36.66, 38, 1037.8)], date(2024, 6, 1),
             3422.21, 3423.69, 3405.68, 16.53),
        ]
        for case, wage, hours, reference_hours, contract_date_start, attests, payslip_date, double, cap, recovered, onss in cases:
            with self.subTest(case=case):
                values = self._compute_double_holiday_partena_case(
                    wage, hours, reference_hours, contract_date_start, attests, payslip_date)
                self.assertEqual(
                    tuple(round(value, 2) for value in values), (double, cap, recovered, onss),
                    "(double holiday pay, recovery cap, recovered, worker ONSS)")

    def test_double_holiday_pay_recovery_balance_on_monthly_payslip(self):
        """ The certificate of 10 months is capped at 3,500 * 7.67 % * 10 = 2,684.50, the double holiday payslip
        recovers 2,670.38 of it to leave the worker ONSS to pay: the balance of 14.12 (Partena 621.00) is recovered on
        the taxable salary of the next monthly payslip, outside ONSS, once the double holiday payslip is validated,
        and only once. """
        (_double, cap, recovered, _onss), double_payslip = self._compute_double_holiday_partena_case(
            3500, 40, 40, date(2026, 1, 1), [(date(2025, 1, 1), date(2025, 10, 31), 40, 40, 2763.81)],
            date(2026, 6, 1), get_payslip=True)
        self.assertAlmostEqual(cap - recovered, 14.12, delta=0.01)
        employee = double_payslip.employee_id

        def compute_monthly_payslip(month):
            payslip = self.env['hr.payslip'].create({
                'name': 'Monthly Pay',
                'employee_id': employee.id,
                'date_from': date(2026, month, 1),
                'date_to': date(2026, month, 1) + relativedelta(day=31),
                'struct_id': self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_salary').id,
            })
            payslip.compute_sheet()
            return payslip, payslip._get_line_values(['DOUBLERECOVERYBAL', 'ONSS', 'GROSS'])

        # the double holiday payslip is not validated: nothing to recover yet
        june, values = compute_monthly_payslip(6)
        self.assertFalse(values['DOUBLERECOVERYBAL'][june.id]['total'])
        onss, gross = values['ONSS'][june.id]['total'], values['GROSS'][june.id]['total']

        june.unlink()
        double_payslip.action_payslip_done()
        june, values = compute_monthly_payslip(6)
        self.assertAlmostEqual(values['DOUBLERECOVERYBAL'][june.id]['total'], -14.12, delta=0.01)
        self.assertAlmostEqual(values['ONSS'][june.id]['total'], onss, delta=0.001)
        self.assertAlmostEqual(values['GROSS'][june.id]['total'], gross - 14.12, delta=0.01)

        june.action_payslip_done()
        july, values = compute_monthly_payslip(7)
        self.assertFalse(values['DOUBLERECOVERYBAL'][july.id]['total'])
        certificate = employee.l10n_be_holiday_attest_ids
        certificate.invalidate_recordset(['double_holiday_pay_amount_recovered'])
        self.assertAlmostEqual(certificate.double_holiday_pay_amount_recovered, cap, delta=0.01)

    def test_double_holiday_pay_recovery_balance_not_carried_to_next_year(self):
        """ The balance of the double holiday pay recovery (621.00 at the provider) left after the last payslip of the year is not
        carried over to the next year (the recovery counters of both years would mix): the December payslip warns that
        it must be recovered by hand on an earlier payslip of the year. """
        (_double, _cap, _recovered, _onss), double_payslip = self._compute_double_holiday_partena_case(
            3500, 40, 40, date(2026, 1, 1), [(date(2025, 1, 1), date(2025, 10, 31), 40, 40, 2763.81)],
            date(2026, 6, 1), get_payslip=True)
        double_payslip.action_payslip_done()
        december = self.env['hr.payslip'].create({
            'name': 'Monthly Pay',
            'employee_id': double_payslip.employee_id.id,
            'date_from': date(2026, 12, 1),
            'date_to': date(2026, 12, 31),
            'struct_id': self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_salary').id,
        })
        december.compute_sheet()
        warning = self.env.ref('l10n_be_hr_payroll.hr_payroll_warning_double_holiday_recovery_left')

        def evaluate():
            records, details, _context, _localdict = warning._get_warning_python_records({'active_ids': december.ids})
            return records, details

        # the December payslip recovers the whole balance: nothing left, no warning
        records, _details = evaluate()
        self.assertFalse(records)
        # a balance higher than what the payslip recovers: the rest is left, the payslip warns
        recovered = -december._get_line_values(['DOUBLERECOVERYBAL'])['DOUBLERECOVERYBAL'][december.id]['total']
        self.assertAlmostEqual(recovered, 14.12, delta=0.01)
        with patch.object(self.env.registry['hr.payslip'], '_l10n_be_get_double_holiday_recovery_balance', return_value=recovered + 50.0):
            records, details = evaluate()
            # and the payslip shows it
            december_issues = december.with_context(hr_payroll_force_compute_issue=True)
            december_issues.invalidate_recordset(['issues'])
            issues = [issue['message'] for issue in (december_issues.issues or {}).values()]
        self.assertEqual(records, december)
        self.assertIn(details[december][0]['message'], issues)
        self.assertIn('50.00', details[december][0]['message'])

    def test_get_number_of_months(self):
        """Fractional month count within a single calendar year (dates are
        constrained to one year by _check_dates)."""
        Attest = self.env['l10n.be.holiday.attest']

        # Full single month -> 1.0
        att = Attest.new({'date_from': date(2024, 3, 1), 'date_to': date(2024, 3, 31)})
        self.assertAlmostEqual(att._get_number_of_months(), 1.0, places=6)

        # Partial single month, leap February (15 of 29 days)
        att = Attest.new({'date_from': date(2024, 2, 1), 'date_to': date(2024, 2, 15)})
        self.assertAlmostEqual(att._get_number_of_months(), 15 / 29, places=6)

        # Multi-month span: 15 Jan -> 20 Mar = 1 whole month + start/end fractions
        att = Attest.new({'date_from': date(2024, 1, 15), 'date_to': date(2024, 3, 20)})
        expected = 1 + (31 - 15 + 1) / 31 + 20 / 31
        self.assertAlmostEqual(att._get_number_of_months(), expected, places=6)

    def test_holiday_pay_caps_track_wage_and_daily_wage(self):
        """Double holiday pay and simple holiday pay are now priced off the contract wage."""
        variable_calendar = self.env["resource.calendar"].create({
            "name": "Variable Calendar",
            "calendar_type": "variable",
            "days_per_week": 0.0,
            "hours_per_week": 38.0,
            "full_time_required_hours": 38,
            "company_id": self.belgian_company.id,
        })
        employee = self.create_employee({
            "name": "Hourly Variable",
            "date_version": date(2020, 1, 1),
            "contract_date_start": date(2020, 1, 1),
            "resource_calendar_id": variable_calendar.id,
            "wage_type": "hourly",
            "wage": 0,
            "hourly_wage": 25.0,
        })
        version = employee.version_id

        attestation = self.env["l10n.be.holiday.attest"].create({
            "employee_id": employee.id,
            "date_from": date(2024, 1, 1),
            "date_to": date(2024, 3, 31),
            "prev_work_hours_per_week": 38,
            "prev_reference_work_hours_per_week": 38,
            "prev_work_days_per_week": 5,
            "prev_assimilated_days": 60,
            "prev_simple_holiday_pay_paid": 500,
            "prev_double_holiday_pay_paid": 1000,
        })

        # An hourly wage on a variable calendar: there is a wage, but no hours to price a day with.
        self.assertTrue(
            attestation.has_contract_wage,
            "The attestation should have a contract wage, as the employee's hourly wage is set",
        )
        # 7.67 % * (25.0 * 38 * 13 / 3) * 3 months (January - March 2024) = 947.25
        self.assertAlmostEqual(
            attestation.double_holiday_pay_cap,
            947.25,
            places=2,
            msg="The attestation should have a double holiday pay cap, as it is priced off the contract wage",
        )
        self.assertEqual(
            attestation.l10n_be_daily_wage,
            0,
            "The attestation should have no daily wage, as a variable calendar gives no hours per day to price one with",
        )
        self.assertEqual(
            attestation.simple_holiday_pay_cap,
            500.0,
            "The attestation should have a simple holiday pay cap, as it is priced off the contract wage",
        )

        version.resource_calendar_id = self.resource_calendar.id

        self.assertTrue(
            attestation.has_contract_wage,
            "The attestation should still have a contract wage, as the hourly wage is unchanged",
        )
        self.assertAlmostEqual(
            attestation.double_holiday_pay_cap,
            947.25,
            places=2,
            msg="The attestation should still have a double holiday pay cap, as the contract wage is unchanged",
        )
        self.assertEqual(
            attestation.l10n_be_daily_wage,
            190.0,
            "The attestation should have a daily wage, as the calendar now gives 7.6 hours per day at 25.0 per hour",
        )
        self.assertEqual(
            attestation.simple_holiday_pay_cap,
            500.0,
            "The attestation should have a simple holiday pay cap, capped at the amount the previous employer paid",
        )

        version.hourly_wage = 0

        self.assertFalse(
            attestation.has_contract_wage,
            "The attestation should have no contract wage, as the employee's hourly wage is cleared",
        )
        self.assertEqual(
            attestation.double_holiday_pay_cap,
            0,
            "The attestation should have no double holiday pay cap, as it is priced off the contract wage",
        )
        self.assertEqual(
            attestation.l10n_be_daily_wage,
            0,
            "The attestation should have no daily wage, as it is the hourly wage times the hours per day",
        )
        self.assertEqual(
            attestation.simple_holiday_pay_cap,
            0,
            "The attestation should have no simple holiday pay cap, as it is priced off the contract wage",
        )

    def test_holiday_pay_caps_match_for_equivalent_hourly_and_monthly_wages(self):
        """Paying a wage by the hour rather than by the month must not change what is recovered."""
        hourly_wage = 25.0
        # 38 hours a week, priced over the 13 / 3 weeks that make up a month.
        equivalent_monthly_wage = hourly_wage * 38 * 13 / 3
        hourly_employee = self.create_employee({
            "name": "Paid Hourly",
            "date_version": date(2020, 1, 1),
            "contract_date_start": date(2020, 1, 1),
            "wage_type": "hourly",
            "wage": 0,
            "hourly_wage": hourly_wage,
        })
        monthly_employee = self.create_employee({
            "name": "Paid Monthly",
            "date_version": date(2020, 1, 1),
            "contract_date_start": date(2020, 1, 1),
            "wage": equivalent_monthly_wage,
        })

        # The amounts paid by the previous employer are set high enough that both caps land on the
        # theoretical ceiling, which is what the wage feeds, rather than on the certificate amount.
        attestation_values = {
            "date_from": date(2024, 1, 1),
            "date_to": date(2024, 3, 31),
            "prev_work_hours_per_week": 38,
            "prev_reference_work_hours_per_week": 38,
            "prev_work_days_per_week": 5,
            "prev_assimilated_days": 60,
            "prev_simple_holiday_pay_paid": 50000,
            "prev_double_holiday_pay_paid": 50000,
        }
        Attestation = self.env["l10n.be.holiday.attest"]
        hourly_attestation = Attestation.create({**attestation_values, "employee_id": hourly_employee.id})
        monthly_attestation = Attestation.create({**attestation_values, "employee_id": monthly_employee.id})

        # 7.67 % of the monthly wage for each of the 3 months of the certificate
        self.assertAlmostEqual(
            monthly_attestation.double_holiday_pay_cap,
            947.25,
            places=2,
            msg="The monthly employee should have a double holiday pay cap of 7.67 % of their monthly wage a month",
        )
        self.assertAlmostEqual(
            hourly_attestation.l10n_be_daily_wage,
            monthly_attestation.l10n_be_daily_wage,
            places=2,
            msg="Both employees should have the same daily wage, as they are paid the same amount",
        )
        self.assertAlmostEqual(
            hourly_attestation.simple_holiday_pay_cap,
            monthly_attestation.simple_holiday_pay_cap,
            places=2,
            msg="Both employees should recover the same simple holiday pay, as it is priced off the contract wage",
        )
        # the simple holiday pay is recovered day by day: its cap follows the assimilated days of the certificate,
        # 92 % * monthly wage * 60 / (52 * 5) = 874.0; the double one its months
        self.assertAlmostEqual(
            monthly_attestation.simple_holiday_pay_cap,
            874.0,
            places=2,
            msg="The simple holiday pay cap should follow the assimilated days of the certificate",
        )
        self.assertAlmostEqual(
            hourly_attestation.double_holiday_pay_cap,
            monthly_attestation.double_holiday_pay_cap,
            places=2,
            msg="Both employees should recover the same double holiday pay, as it is priced off the monthly wage",
        )

    @freeze_time('2026-01-01')
    def test_attestation_days_rounded_up(self):
        """The days of a certificate converted to the current schedule are rounded up to the unit, the hours stay."""
        employee = self._create_attest_employee()
        attestation = self._create_attestation(
            employee, attest_type='employee', prev_days_earned=7,
            prev_work_hours_per_week=35, prev_reference_work_hours_per_week=35)
        hours_per_day = employee.version_id.resource_calendar_id.hours_per_day
        days = attestation.hours_to_allocate / hours_per_day
        self.assertNotEqual(days, round(days * 2) / 2)
        self.assertEqual(attestation.days_to_allocate, math.ceil(days))

    def test_worker_attestation_recovery_and_allocation(self):
        """A worker certificate grants employee leave and recovers holiday pay after solidarity."""
        # hired after the certificate: the double holiday pay of 2026 pays its months, then recovers them
        former_worker = self._create_attest_employee(date_start=date(2025, 11, 19))
        # 01/01-18/11/2025 = 322 calendar days -> 230 assimilated days (5d/week).
        # round(230 x 5/5 x 38/38) = 230 -> ONVA table 221-230 -> 19 days (employee formula would give 18).
        worker_attest = self._create_attestation(
            former_worker,
            date_from=date(2025, 1, 1),
            date_to=date(2025, 11, 18),
        )

        employee = self._create_attest_employee(date_start=date(2026, 1, 1))
        self._create_attestation(employee, attest_type='employee')

        self.assertEqual(worker_attest.prev_total_holiday_pay_paid, 2000)
        self.assertFalse(worker_attest.is_worker)
        self.assertEqual(worker_attest.prev_simple_holiday_pay_paid, 1000)
        self.assertEqual(worker_attest.prev_double_holiday_pay_paid, 1000)
        self.assertAlmostEqual(worker_attest.limit_hours, 144.4)
        self.assertEqual(worker_attest.hours_to_allocate, 76)
        # 1% holiday-fund solidarity: 1000 x 0.99 = 990.
        self.assertEqual(worker_attest.simple_holiday_pay_cap, 990)
        self.assertEqual(worker_attest.leave_allocation_id.number_of_days, 10)
        self.assertEqual(worker_attest.leave_allocation_id.number_of_hours, 76)
        self.assertEqual(
            worker_attest.leave_allocation_id.work_entry_type_id,
            self.env.ref('hr_work_entry.be_work_entry_type_legal_leave'),
        )
        # 90% of 2500 x 3/13 recovered when the leave is taken.
        self.assertAlmostEqual(self._create_regular_payslip_with_leave(worker_attest), -519.23, places=2)
        self.assertEqual(self._get_double_holiday_recovery(former_worker, 2026), -990)
        # Employee certificates have no solidarity deduction.
        self.assertEqual(self._get_double_holiday_recovery(employee, 2026), -1000)

        january_payslip = self.env['hr.payslip'].search([
            ('employee_id', '=', former_worker.id),
            ('date_from', '=', date(2026, 1, 1)),
        ], limit=1)
        january_payslip.action_payslip_done()
        december_payslip = self.env['hr.payslip'].create({
            'name': 'December 2026',
            'employee_id': former_worker.id,
            'date_from': date(2026, 12, 1),
            'date_to': date(2026, 12, 31),
            'struct_id': self.payslip_structure_type.id,
        })
        december_payslip.compute_sheet()
        holiday_pay_regularization = december_payslip._get_line_values(['HolPayReg'])['HolPayReg'][
            december_payslip.id
        ]['total']
        # The cap prorated to the hours taken: 990 x 38 / 76 = 495, the 519.23 recovered are 24.23 too much.
        self.assertAlmostEqual(holiday_pay_regularization, 24.23, places=2)

    @freeze_time('2026-01-01')
    def test_attestation_amount_recovered(self):
        """The amounts recovered on the validated payslips, negative lines, are the recovered amounts of the attest."""
        # hired after the certificate: the double holiday pay of 2026 pays its months, then recovers them
        former_worker = self._create_attest_employee(date_start=date(2025, 11, 19))
        attest = self._create_attestation(former_worker, date_from=date(2025, 1, 1), date_to=date(2025, 11, 18))
        self.assertEqual(attest.simple_holiday_pay_cap, 990)
        self.assertEqual(attest.double_holiday_pay_cap, 990)

        self.assertAlmostEqual(self._create_regular_payslip_with_leave(attest), -519.23, places=2)
        self.assertEqual(self._get_double_holiday_recovery(former_worker, 2026), -990)
        self.env['hr.payslip'].search([('employee_id', '=', former_worker.id)]).action_payslip_done()
        december_payslip = self.env['hr.payslip'].create({
            'name': 'December 2026',
            'employee_id': former_worker.id,
            'date_from': date(2026, 12, 1),
            'date_to': date(2026, 12, 31),
            'struct_id': self.payslip_structure_type.id,
        })
        december_payslip.compute_sheet()
        # The regularization refunds what exceeds the cap prorated to the hours taken: 990 x 38 / 76 = 495
        self.assertAlmostEqual(attest.hours_to_allocate, 76, places=2)
        self.assertAlmostEqual(
            december_payslip._get_line_values(['HolPayReg'])['HolPayReg'][december_payslip.id]['total'], 24.23, places=2)
        december_payslip.action_payslip_done()

        attest.invalidate_recordset(['simple_holiday_pay_amount_recovered', 'double_holiday_pay_amount_recovered'])
        self.assertAlmostEqual(attest.simple_holiday_pay_amount_recovered, 495, places=2)
        self.assertEqual(attest.double_holiday_pay_amount_recovered, 990)

    @freeze_time('2026-01-01')
    def test_worker_attestation_for_current_worker(self):
        """A current worker receives worker leave without employer holiday-pay recovery."""
        worker = self._create_attest_employee(worker=True)
        attest = self._create_attestation(worker, prev_days_earned=25)

        self.assertTrue(attest.is_worker)
        self.assertEqual(attest.leave_allocation_id.number_of_days, 20)
        self.assertEqual(attest.leave_allocation_id.number_of_hours, 152)
        self.assertEqual(
            attest.leave_allocation_id.work_entry_type_id,
            self.env.ref('hr_work_entry.l10n_be_work_entry_type_worker_time_off'),
        )
        self.assertEqual(self._create_regular_payslip_with_leave(attest), 0)
        self.assertEqual(self._get_double_holiday_recovery(worker, 2026), 0)

    def test_departure_double_holiday_pay_n1_without_previous_employer(self):
        """
        The exit double holiday pay of the previous year is 7.67% of the gross earned at this employer: the months
        of the previous employer's certificate were paid by the previous employer.
        """
        for departure_date, double_paid_in_june in ((date(2026, 3, 31), False), (date(2026, 8, 31), True)):
            employee = self.create_employee({
                'name': 'Hired with a certificate',
                'date_version': date(2025, 7, 1),
                'contract_date_start': date(2025, 7, 1),
                'wage': 3000,
            })
            self._create_attestation(
                employee,
                attest_type='employee',
                date_from=date(2025, 1, 1),
                date_to=date(2025, 6, 30),
                prev_days_earned=10,
                prev_simple_holiday_pay_paid=1380,
                prev_double_holiday_pay_paid=1380,
            )
            self.create_and_validate_payslips(employee, 2025, list(range(7, 13)))
            double_paid = 0
            if double_paid_in_june:
                # the double holiday pay of June covers the certificate's months and recovers what the previous
                # employer paid
                double_payslip = self.create_and_validate_payslips(employee, 2026, 6, {
                    'struct_id': self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_double_holiday').id,
                })
                codes = ['DH_BASIC', 'DOUBLERECOVERYONSS', 'DOUBLERECOVERYNOONSS']
                values = double_payslip._get_line_values(codes, compute_sum=True)
                self.assertTrue(values['DOUBLERECOVERYONSS']['sum']['total'])
                double_paid = sum(values[code]['sum']['total'] for code in codes)
            departure = self.env['hr.employee.departure'].create({
                'employee_id': employee.id,
                'dismissal_date': departure_date,
                'departure_date': departure_date,
                'departure_reason_id': self.leaving_type_fired.id,
                'departure_description': 'Test',
            })
            departure._generate_termination_holidays()
            payslip_n1 = self.env['hr.payslip'].search([
                ('employee_id', '=', employee.id),
                ('struct_id', '=', self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_departure_n1_holidays').id),
            ])
            self.assertEqual(len(payslip_n1), 1)
            self.assertAlmostEqual(payslip_n1._get_input_line_amount('GROSS_REF'), 18000, places=2)
            values = payslip_n1._get_line_values(['PAY_DOUBLE', 'PAY_DOUBLE_COMPLEMENTARY'], compute_sum=True)
            double_holiday_pay = values['PAY_DOUBLE']['sum']['total'] + values['PAY_DOUBLE_COMPLEMENTARY']['sum']['total']
            self.assertAlmostEqual(double_holiday_pay, max(0, 18000 * 0.0767 - double_paid), places=1,
                                   msg=f"Departure on {departure_date}")

    def test_departure_simple_holiday_pay_n1_without_recovered_days(self):
        """
        The leave days covered by the previous employer's certificate are paid by that employer: the wage paid for
        them is recovered (HolPayRec). They are not simple holiday pay already paid by this employer when the
        departing employer settles the simple holiday pay of the previous year.
        """
        employee = self.create_employee({
            'name': 'Hired with a certificate',
            'date_version': date(2025, 7, 1),
            'contract_date_start': date(2025, 7, 1),
            'wage': 3000,
        })
        attestation = self._create_attestation(
            employee,
            attest_type='employee',
            date_from=date(2025, 1, 1),
            date_to=date(2025, 6, 30),
            prev_days_earned=10,
            prev_simple_holiday_pay_paid=1380,
            prev_double_holiday_pay_paid=1380,
        )
        self.create_and_validate_payslips(employee, 2025, list(range(7, 13)))
        recovered = self._create_regular_payslip_with_leave(attestation)
        self.assertTrue(recovered)
        january_payslip = self.env['hr.payslip'].search([
            ('employee_id', '=', employee.id),
            ('date_from', '=', date(2026, 1, 1)),
        ])
        january_payslip.action_payslip_done()
        holiday_pay = january_payslip._get_worked_days_line_values(['016.00'], ['amount'], True)['016.00']['sum']['amount']
        self.assertTrue(holiday_pay)

        departure = self.env['hr.employee.departure'].create({
            'employee_id': employee.id,
            'dismissal_date': '2026-03-31',
            'departure_date': '2026-03-31',
            'departure_reason_id': self.leaving_type_fired.id,
            'departure_description': 'Test',
        })
        departure._generate_termination_holidays()
        payslip_n1 = self.env['hr.payslip'].search([
            ('employee_id', '=', employee.id),
            ('struct_id', '=', self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_departure_n1_holidays').id),
        ])
        simple_holiday_pay = payslip_n1._get_line_values(['PAY_SIMPLE'], compute_sum=True)['PAY_SIMPLE']['sum']['total']
        # 7.67% of the gross of 2025 at this employer: the 5 days taken are the 10 days of the certificate, paid by
        # the previous employer, so none of the days of this employer is deducted (the wage paid for the certificate
        # days above the recovered amount is not holiday pay of this employer)
        self.assertAlmostEqual(simple_holiday_pay, 18000 * 0.0767, places=2)

    def test_holiday_pay_regularization_on_last_monthly_payslip(self):
        """
        The final settlement of the simple holiday pay recovery happens in December or at the end of the contract,
        also without a termination fees payslip.
        """
        employee = self._create_attest_employee()
        attestation = self._create_attestation(employee, attest_type='employee')
        recovered = self._create_regular_payslip_with_leave(attestation)
        self.assertTrue(recovered)
        january_payslip = self.env['hr.payslip'].search([
            ('employee_id', '=', employee.id),
            ('date_from', '=', date(2026, 1, 1)),
        ])
        january_payslip.action_payslip_done()
        holiday_pay = january_payslip._get_worked_days_line_values(['016.00'], ['amount'], True)['016.00']['sum']['amount']

        self.env['hr.employee.departure'].create({
            'employee_id': employee.id,
            'dismissal_date': '2026-05-31',
            'departure_date': '2026-05-31',
            'departure_reason_id': self.leaving_type_fired.id,
            'departure_description': 'Test',
        })
        self.assertEqual(employee.departure_date, date(2026, 5, 31))
        may_payslip = self._create_payslip(employee, date(2026, 5, 1), date(2026, 5, 31))
        regularization = may_payslip._get_line_values(['HolPayReg'])['HolPayReg'][may_payslip.id]['total']
        # the leave taken, within the certificate's cap prorated to the 38 hours taken
        prorated_cap = attestation.simple_holiday_pay_cap * 38 / attestation.hours_to_allocate
        self.assertAlmostEqual(regularization, -(min(holiday_pay, prorated_cap) + recovered), places=2)
        self.assertTrue(regularization)

        # a termination fees payslip does not recover it a second time
        termination_payslip = self.env['hr.payslip'].create({
            'employee_id': employee.id,
            'date_from': date(2026, 5, 1),
            'date_to': date(2026, 5, 31),
            'struct_id': self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_termination_fees').id,
        })
        termination_payslip.compute_sheet()
        self.assertAlmostEqual(termination_payslip._get_line_values(['HolPayReg'])['HolPayReg'][termination_payslip.id]['total'], 0, places=2)

    def test_departure_gross_reference_current_contract_only(self):
        """
        The exit holiday pay of an earlier contract of the same year was paid at its own end: the gross reference
        of a later departure only counts the payslips of the current contract.
        """
        employee = self.create_employee({
            'name': 'Rehired',
            'date_version': date(2026, 1, 1),
            'contract_date_start': date(2026, 1, 1),
            'contract_date_end': date(2026, 3, 31),
            'wage': 3000,
        })
        first_version = employee.version_id
        first_payslips = self.create_and_validate_payslips(employee, 2026, [1, 2, 3], {'version_id': first_version.id})
        second_version = employee.create_version({
            'date_version': date(2026, 9, 1),
            'contract_date_start': date(2026, 9, 1),
            'contract_date_end': False,
        })
        self.assertNotEqual(first_version, second_version)
        second_payslips = self.create_and_validate_payslips(employee, 2026, [9, 10, 11], {'version_id': second_version.id})
        departure = self.env['hr.employee.departure'].create({
            'employee_id': employee.id,
            'dismissal_date': '2026-11-30',
            'departure_date': '2026-11-30',
            'departure_reason_id': self.leaving_type_fired.id,
            'departure_description': 'Test',
        })
        self.assertEqual(departure.l10n_be_first_contract_date, date(2026, 9, 1))
        self.assertEqual(departure.l10n_be_payslip_n_ids, second_payslips)
        self.assertFalse(departure.l10n_be_payslip_n_ids & first_payslips)

    def test_holiday_pay_regularization_hours_of_the_certificate(self):
        """
        The settlement of the holiday pay recovery covers the hours the certificate allocates (4 weeks of the
        previous schedule, 152 h), not its days times the hours a day of the new schedule (20 x 9.5 = 190 h): the
        days of the employer's own allocation are not recovered.
        """
        calendar = self.env['resource.calendar'].create({
            'name': '4 days of 9.5 hours',
            'company_id': self.belgian_company.id,
            'attendance_ids': [(0, 0, {
                'dayofweek': str(day), 'hour_from': 8, 'hour_to': 17.5,
            }) for day in range(4)],
        })
        employee = self.create_employee({
            'name': 'Four days',
            'date_version': date(2025, 1, 1),
            'contract_date_start': date(2025, 1, 1),
            'resource_calendar_id': calendar.id,
            'wage': 3000,
        })
        attestation = self._create_attestation(
            employee,
            attest_type='employee',
            prev_days_earned=20,
            prev_simple_holiday_pay_paid=5000,
            prev_double_holiday_pay_paid=5000,
        )
        self.assertEqual(attestation.hours_to_allocate, 152)
        attestation.leave_allocation_id.action_approve()
        own_allocation = self.env['hr.leave.allocation'].create({
            'name': 'Own paid time off',
            'employee_id': employee.id,
            'work_entry_type_id': attestation.leave_allocation_id.work_entry_type_id.id,
            'number_of_days': 10,
            'date_from': date(2026, 1, 1),
            'date_to': date(2026, 12, 31),
        })
        own_allocation.action_approve()
        # 20 days of 9.5 hours (190 h): 16 days of the certificate and 4 own days
        for date_from, date_to in ((date(2026, 1, 5), date(2026, 1, 29)), (date(2026, 2, 2), date(2026, 2, 5))):
            self.env['hr.leave'].create({
                'name': 'Holidays',
                'employee_id': employee.id,
                'work_entry_type_id': attestation.leave_allocation_id.work_entry_type_id.id,
                'request_date_from': date_from,
                'request_date_to': date_to,
            })._action_validate()
        payslips = self._create_payslip(employee, date(2026, 1, 1), date(2026, 1, 31))
        payslips |= self._create_payslip(employee, date(2026, 2, 1), date(2026, 2, 28))
        holiday_hours = sum(payslips.worked_days_line_ids.filtered(lambda wd: wd.code == '016.00').mapped('number_of_hours'))
        self.assertAlmostEqual(holiday_hours, 190, places=2)
        december_payslip = self.env['hr.payslip'].create({
            'name': 'December 2026',
            'employee_id': employee.id,
            'date_from': date(2026, 12, 1),
            'date_to': date(2026, 12, 31),
            'struct_id': self.payslip_structure_type.id,
        })
        december_payslip.compute_sheet()
        recovered = (payslips + december_payslip)._get_line_values(['HolPayRec', 'HolPayReg'], compute_sum=True)
        total_recovered = recovered['HolPayRec']['sum']['total'] + recovered['HolPayReg']['sum']['total']
        hourly_wage = 3000 * 3 / 13 / 38
        # A full year certificate caps the recovery at 92% of the monthly wage (2,760.00), a bit less than the 152 h
        # (2,769.23): the recovery is capped, and never reaches the 190 h taken.
        self.assertAlmostEqual(attestation.simple_holiday_pay_cap, 0.92 * 3000, places=2)
        self.assertLess(attestation.simple_holiday_pay_cap, 152 * hourly_wage)
        self.assertAlmostEqual(total_recovered, -attestation.simple_holiday_pay_cap, places=1)

    def test_issues_without_dates(self):
        # The form computes the issues while a date is still empty
        attestation = self.env['l10n.be.holiday.attest'].new({'date_from': date(2025, 1, 1), 'date_to': False})
        self.assertFalse(attestation.issues)
        attestation = self.env['l10n.be.holiday.attest'].new({'date_from': date(2025, 2, 1), 'date_to': date(2025, 1, 1)})
        self.assertTrue(attestation.issues)

    @freeze_time('2026-04-01')
    def test_manual_departure_attest_n_pays_current_year_remuneration(self):
        """
        A holiday attest N created manually, outside of the departure, for an employee hired this year
        should pay the holiday pay earned on this year's remuneration, as the one generated by the departure.
        """
        employee_vals = {
            'date_version': date(2026, 1, 1),
            'contract_date_start': date(2026, 1, 1),
            'wage': 3000,
        }
        employee = self.create_employee({'name': 'Manual Attest', **employee_vals})
        reference_employee = self.create_employee({'name': 'Departure Attest', **employee_vals})
        for current_employee in employee | reference_employee:
            for month in (1, 2, 3):
                self._create_payslip(current_employee, date(2026, month, 1), date(2026, month, 1) + relativedelta(day=31))

        departure = self.env['hr.employee.departure'].create({
            'employee_id': reference_employee.id,
            'departure_reason_id': self.leaving_type_fired.id,
            'dismissal_date': date(2026, 3, 31),
            'l10n_be_notice_respect': 'without',
        })
        reference_payslip_n = departure._generate_termination_holidays()

        payslip_n = self.env['hr.payslip'].create({
            'employee_id': employee.id,
            'struct_id': self.struct_n_id.id,
            'date_from': date(2026, 3, 1),
        })
        payslip_n.compute_sheet()

        self.assertAlmostEqual(
            payslip_n._get_input_line_amount('GROSS_REF'),
            departure.l10n_be_gross_reference_remuneration_n,
            places=2,
            msg="The gross reference remuneration should be this year's remuneration at the company",
        )
        codes = ['PAY_SIMPLE', 'PAY_DOUBLE', 'PAY_DOUBLE_COMPLEMENTARY', 'NET']
        line_values = (payslip_n | reference_payslip_n)._get_line_values(codes)
        self.assertTrue(line_values['PAY_SIMPLE'][payslip_n.id]['total'], "The holiday attest N should pay the simple holiday pay")
        for code in codes:
            self.assertAlmostEqual(
                line_values[code][payslip_n.id]['total'],
                line_values[code][reference_payslip_n.id]['total'],
                places=2,
                msg=f"{code} of the manual holiday attest N should match the one generated by the departure",
            )

    @freeze_time('2026-09-01')
    def test_manual_departure_attest_n_current_contract_chain(self):
        """
        The holiday pay of an earlier contract of the year was paid at its end: a holiday attest N created
        manually only counts the remuneration of the current chain of contracts, as the departure does.
        """
        employee = self.create_employee({
            'name': 'Rehired Attest',
            'date_version': date(2026, 1, 1),
            'contract_date_start': date(2026, 1, 1),
            'contract_date_end': date(2026, 1, 31),
            'wage': 3000,
        })
        self._create_payslip(employee, date(2026, 1, 1), date(2026, 1, 31))
        employee.create_version({
            'date_version': date(2026, 6, 1),
            'contract_date_start': date(2026, 6, 1),
            'contract_date_end': False,
            'wage': 3000,
        })
        current_payslips = self.env['hr.payslip']
        for month in (6, 7):
            current_payslips |= self._create_payslip(employee, date(2026, month, 1), date(2026, month, 1) + relativedelta(day=31))

        payslip_n = self.env['hr.payslip'].create({
            'employee_id': employee.id,
            'struct_id': self.struct_n_id.id,
            'date_from': date(2026, 8, 1),
        })
        salary_codes = payslip_n._get_salary_wage_line_codes()
        line_values = current_payslips._get_line_values(salary_codes, compute_sum=True)
        self.assertAlmostEqual(
            payslip_n._get_input_line_amount('GROSS_REF'),
            sum(line_values[code]['sum']['total'] for code in salary_codes),
            places=2,
            msg="The payslip of the earlier contract should not be counted",
        )

    @freeze_time('2026-04-01')
    def test_manual_departure_attest_n_with_departure(self):
        """A holiday attest N created manually for a departure of the year uses the departure's gross reference."""
        employee = self.create_employee({
            'name': 'Departed Attest',
            'date_version': date(2026, 1, 1),
            'contract_date_start': date(2026, 1, 1),
            'wage': 3000,
        })
        for month in (1, 2, 3):
            self._create_payslip(employee, date(2026, month, 1), date(2026, month, 1) + relativedelta(day=31))
        departure = self.env['hr.employee.departure'].create({
            'employee_id': employee.id,
            'departure_reason_id': self.leaving_type_fired.id,
            'dismissal_date': date(2026, 3, 31),
            'l10n_be_notice_respect': 'without',
        })
        payslip_n = self.env['hr.payslip'].create({
            'employee_id': employee.id,
            'struct_id': self.struct_n_id.id,
            'date_from': date(2026, 3, 1),
        })
        self.assertTrue(departure.l10n_be_gross_reference_remuneration_n)
        self.assertAlmostEqual(
            payslip_n._get_input_line_amount('GROSS_REF'),
            departure.l10n_be_gross_reference_remuneration_n,
            places=2,
        )

    @freeze_time('2026-04-01')
    def test_manual_departure_attest_n_refreshed_on_validation(self):
        """
        A holiday attest N created manually before any payslip of the year is validated has no gross reference:
        a warning explains it, and the reference is filled in once a monthly payslip of the year is validated.
        """
        self.env = self.env(context=dict(self.env.context, hr_payroll_force_compute_issue=True))
        warning_message = "No gross reference remuneration: only the validated or paid monthly and 13th month payslips of the year are counted."
        employee = self.create_employee({
            'name': 'Early Attest',
            'date_version': date(2026, 1, 1),
            'contract_date_start': date(2026, 1, 1),
            'wage': 3000,
        }).with_env(self.env)
        payslip_n = self.env['hr.payslip'].create({
            'employee_id': employee.id,
            'struct_id': self.struct_n_id.id,
            'date_from': date(2026, 3, 1),
        })
        self.assertFalse(payslip_n._get_input_line_amount('GROSS_REF'))
        self.assertIn(warning_message, [issue['message'] for issue in payslip_n.issues.values()])

        monthly_payslip = self._create_payslip(employee, date(2026, 1, 1), date(2026, 1, 31))
        salary_codes = payslip_n._get_salary_wage_line_codes()
        line_values = monthly_payslip._get_line_values(salary_codes, compute_sum=True)
        self.assertAlmostEqual(
            payslip_n._get_input_line_amount('GROSS_REF'),
            sum(line_values[code]['sum']['total'] for code in salary_codes),
            places=2,
        )
        self.assertTrue(payslip_n.line_ids.filtered(lambda line: line.code == 'PAY_SIMPLE').total)
        self.assertNotIn(warning_message, [issue['message'] for issue in (payslip_n.issues or {}).values()])


@tagged('post_install_l10n', 'post_install', '-at_install')
class TestHolidayAttestValidationWarning(TestPayrollCommon):

    MSG_DEPARTURE_MISSING = "regular monthly payslip for the departure month is missing"
    MSG_DEPARTURE_DRAFT = "regular monthly payslip for the departure month is still in draft"
    MSG_DEPARTURE_OTHER_DRAFTS = "other draft payslips in the reference period"
    MSG_GROSS_REF_DIFFERS = "differs from the one computed from the employee's payslips"
    MSG_GROSS_REF_ESTIMATE = "It is an estimate until they are validated"
    MSG_BETERM_DRAFT = "Draft payslips excluded."

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.monthly_structure = cls.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_salary')
        cls.n_structure = cls.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_departure_n_holidays')
        cls.n1_structure = cls.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_departure_n1_holidays')

    # ------------------------------------------------------------------
    # Generic Warning Helpers
    # ------------------------------------------------------------------

    def _get_issues(self, record):
        """ Force compute and return issues dictionary values for any record (payslip, employee, etc.). """
        record = record.with_context(hr_payroll_force_compute_issue=True)
        record._compute_issues()
        return list((record.issues or {}).values())

    def _has_warning_message(self, record, text):
        """ Check if a specific text excerpt is present in any issue message for the record. """
        return any(text in issue['message'] for issue in self._get_issues(record))

    def _assert_validation_blocked(self, payslip, message):
        """ Assert that the validation of the payslip is blocked by an issue with this message. """
        with self.assertRaisesRegex(ValidationError, message):
            payslip.with_context(hr_payroll_force_compute_issue=True).action_validate()

    # ------------------------------------------------------------------
    # Departure Payslips Validation Warnings
    # ------------------------------------------------------------------

    def _create_employee_with_departure(self, departure_date=date(2026, 10, 15), notice='with'):
        """ Create an employee and register a departure record. """
        employee = self.create_employee({
            'name': 'Warning Test Employee',
            'wage': 3000.0,
            'contract_date_start': date(2025, 1, 1),
        })
        departure = self.env['hr.employee.departure'].create({
            'employee_id': employee.id,
            'dismissal_date': departure_date,
            'departure_date': departure_date,
            'departure_reason_id': self.env.ref('hr.departure_fired').id,
            'l10n_be_notice_respect': notice,
            'departure_description': 'Termination test',
        })
        departure.action_register()
        # Mark termination documents as generated to prevent automated cascading generation
        departure.l10n_be_termination_documents_generated = True
        return employee, departure

    def _create_monthly_payslip(self, employee, month, year=2026, validate=True):
        """ Helper to create, compute, and optionally validate a regular monthly payslip. """
        date_from = date(year, month, 1)
        payslip = self.env['hr.payslip'].create({
            'employee_id': employee.id,
            'company_id': self.belgian_company.id,
            'struct_id': self.monthly_structure.id,
            'date_from': date_from,
            'date_to': date_from + relativedelta(day=31),
        })
        payslip.compute_sheet()
        if validate:
            payslip.action_validate()
        return payslip

    def _create_holiday_attest(self, departure, structure=None):
        """ Helper to generate or create a draft holiday attest payslip. """
        structure = structure or self.n_structure
        Payslip = departure.env['hr.payslip']
        if structure == self.n_structure:
            departure._generate_termination_holidays()
            return Payslip.search([
                ('employee_id', '=', departure.employee_id.id),
                ('struct_id', '=', structure.id),
            ], limit=1)
        attest = Payslip.create({
            'employee_id': departure.employee_id.id,
            'company_id': self.belgian_company.id,
            'struct_id': structure.id,
            'date_from': departure.departure_date + relativedelta(day=1),
        })
        attest.compute_sheet()
        return attest

    def _get_gross_ref(self, payslip):
        """ Return the sum of GROSS_REF input amounts on the payslip. """
        return sum(payslip.input_line_ids.filtered(lambda line: line.code == 'GROSS_REF').mapped('amount'))

    def test_departure_warning_missing_monthly_payslip(self):
        """ Check that validation is blocked when the departure month's regular payslip is absent. """
        employee, departure = self._create_employee_with_departure()
        self._create_monthly_payslip(employee, 8)
        self._create_monthly_payslip(employee, 9)
        attest = self._create_holiday_attest(departure)

        # Missing October regular payslip should trigger a blocking warning
        self.assertTrue(self._has_warning_message(attest, self.MSG_DEPARTURE_MISSING))
        self._assert_validation_blocked(attest, self.MSG_DEPARTURE_MISSING)

    def test_departure_warning_draft_monthly_payslip(self):
        """ Check that validation is blocked when the departure month's regular payslip is in draft,
        and that the GROSS_REF of the attest counts this payslip as an estimate that follows its recomputations. """
        employee, departure = self._create_employee_with_departure()
        self._create_monthly_payslip(employee, 9)
        last_monthly = self._create_monthly_payslip(employee, 10, validate=False)
        attest = self._create_holiday_attest(departure)

        # The draft payslip of the departure month is already counted, as an estimate
        gross_with_october = departure._l10n_be_get_holiday_attest_gross_reference_n()
        self.assertGreater(gross_with_october, departure.l10n_be_gross_reference_remuneration_n)
        self.assertEqual(self._get_gross_ref(attest), gross_with_october)
        self.assertTrue(self._has_warning_message(attest, self.MSG_GROSS_REF_ESTIMATE))

        # Monthly draft payslip of the departure month must be reported by its specific message
        self.assertTrue(self._has_warning_message(attest, self.MSG_DEPARTURE_DRAFT))
        self.assertFalse(self._has_warning_message(attest, self.MSG_DEPARTURE_OTHER_DRAFTS))
        self._assert_validation_blocked(attest, self.MSG_DEPARTURE_DRAFT)

        # A raise recomputes the draft payslip, and the attest follows it
        employee.version_id.wage = 3500.0
        gross_after_raise = departure._l10n_be_get_holiday_attest_gross_reference_n()
        self.assertGreater(gross_after_raise, gross_with_october)
        self.assertEqual(self._get_gross_ref(attest), gross_after_raise)

        # Validating the monthly payslip clears the warnings and doesn't change the gross reference
        last_monthly.action_validate()
        for text in (self.MSG_DEPARTURE_DRAFT, self.MSG_DEPARTURE_MISSING, self.MSG_GROSS_REF_ESTIMATE, self.MSG_GROSS_REF_DIFFERS):
            self.assertFalse(self._has_warning_message(attest, text))
        self.assertAlmostEqual(departure.l10n_be_gross_reference_remuneration_n, gross_after_raise, places=2)
        self.assertAlmostEqual(attest.line_ids.filtered(lambda line: line.code == 'GROSS_REF').total, gross_after_raise, places=2)

    def test_departure_warning_deleted_draft_monthly_payslip(self):
        """ Check that deleting the draft payslip of the departure month refreshes the attest. """
        employee, departure = self._create_employee_with_departure()
        self._create_monthly_payslip(employee, 9)
        last_monthly = self._create_monthly_payslip(employee, 10, validate=False)
        attest = self._create_holiday_attest(departure)
        self.assertGreater(self._get_gross_ref(attest), departure.l10n_be_gross_reference_remuneration_n)

        last_monthly.unlink()
        self.assertAlmostEqual(self._get_gross_ref(attest), departure.l10n_be_gross_reference_remuneration_n, places=2)
        self.assertTrue(self._has_warning_message(attest, self.MSG_DEPARTURE_MISSING))
        self.assertFalse(self._has_warning_message(attest, self.MSG_GROSS_REF_ESTIMATE))

    def test_departure_warning_second_draft_monthly_payslip(self):
        """ Check that a draft payslip of the departure month blocks the attest, even if another one is validated. """
        employee, departure = self._create_employee_with_departure()
        self._create_monthly_payslip(employee, 10)
        self._create_monthly_payslip(employee, 10, validate=False)
        attest = self._create_holiday_attest(departure)

        self._assert_validation_blocked(attest, self.MSG_DEPARTURE_DRAFT)

    def test_departure_warning_departure_date_changed(self):
        """ Check that the validation of an attest checks the departure date it has at that time. """
        employee, departure = self._create_employee_with_departure()
        self._create_monthly_payslip(employee, 10)
        attest = self._create_holiday_attest(departure)
        self.assertFalse(self._has_warning_message(attest, self.MSG_DEPARTURE_MISSING))

        departure.departure_date = date(2026, 11, 20)
        self._assert_validation_blocked(attest, self.MSG_DEPARTURE_MISSING)

    def test_departure_warning_other_draft_payslips_in_reference_period(self):
        """ Check that other draft payslips in the reference period block attest validation. """
        employee, departure = self._create_employee_with_departure()
        draft_september = self._create_monthly_payslip(employee, 9, validate=False)
        self._create_monthly_payslip(employee, 10)
        attest = self._create_holiday_attest(departure)

        # Other draft payslips in the year block validation and specify the period
        self.assertTrue(self._has_warning_message(attest, self.MSG_DEPARTURE_OTHER_DRAFTS))
        self.assertTrue(
            any('09/2026' in issue['message'] for issue in self._get_issues(attest)),
            "The warning message should list the periods of the pending draft payslips.",
        )
        self._assert_validation_blocked(attest, self.MSG_DEPARTURE_OTHER_DRAFTS)

        # Validating the draft payslip clears the warning
        draft_september.action_validate()
        self.assertFalse(self._has_warning_message(attest, self.MSG_DEPARTURE_OTHER_DRAFTS))

    def test_departure_warning_cancelled_monthly_payslip_is_ignored(self):
        """ Check that cancelled monthly payslips are not treated as valid regular payslips. """
        employee, departure = self._create_employee_with_departure()
        self._create_monthly_payslip(employee, 9)
        cancelled = self._create_monthly_payslip(employee, 10, validate=False)
        cancelled.write({'state': 'cancel'})
        attest = self._create_holiday_attest(departure)

        # A cancelled payslip is treated as non-existent
        self.assertTrue(self._has_warning_message(attest, self.MSG_DEPARTURE_MISSING))

        # Adding a validated payslip clears the missing warning
        self._create_monthly_payslip(employee, 10)
        self.assertFalse(self._has_warning_message(attest, self.MSG_DEPARTURE_MISSING))
        self.assertFalse(self._has_warning_message(attest, self.MSG_DEPARTURE_DRAFT))

    def test_departure_warning_n1_attest_checks_previous_year_drafts(self):
        """ Check that BEHOLN1 attests are blocked by draft payslips from the previous calendar year. """
        employee, departure = self._create_employee_with_departure()
        self._create_monthly_payslip(employee, 12, year=2025, validate=False)
        self._create_monthly_payslip(employee, 10)
        n_attest = self._create_holiday_attest(departure)
        n1_attest = self._create_holiday_attest(departure, self.n1_structure)

        # The N attest only considers the departure year
        self.assertFalse(
            self._has_warning_message(n_attest, self.MSG_DEPARTURE_OTHER_DRAFTS),
            "The BEHOLN attest should only evaluate the departure year.",
        )
        # The N-1 attest depends on the previous year as well
        self.assertTrue(
            self._has_warning_message(n1_attest, self.MSG_DEPARTURE_OTHER_DRAFTS),
            "The BEHOLN1 attest must also evaluate the previous reference year.",
        )
        self.assertTrue(any('12/2025' in issue['message'] for issue in self._get_issues(n1_attest)))

    def test_departure_warning_termination_fees_advisory_on_other_drafts(self):
        """ Check that BETERM payslips receive an advisory warning when draft payslips exist,
        without blocking validation or requiring the final monthly payslip. """
        employee, departure = self._create_employee_with_departure(notice='without')
        termination = departure._generate_termination_payslip()
        self.assertEqual(termination.struct_id.code, 'BETERM')

        # Termination fees do not require the final regular monthly payslip
        self.assertFalse(self._has_warning_message(termination, self.MSG_DEPARTURE_MISSING))

        # A draft monthly payslip triggers an advisory warning on BETERM
        self._create_monthly_payslip(employee, 9, validate=False)
        self.assertTrue(self._has_warning_message(termination, self.MSG_BETERM_DRAFT))

        # Unlike holiday attests, BETERM validation is advisory and remains unblocked
        termination.action_validate()
        self.assertEqual(termination.state, 'validated')

    def test_departure_warning_active_employees_without_departure_are_not_concerned(self):
        """ Check that regular active employees without a departure trigger no departure warnings. """
        employee = self.create_employee({
            'name': 'Regular Active Employee',
            'wage': 3000.0,
            'contract_date_start': date(2025, 1, 1),
        })
        payslip = self._create_monthly_payslip(employee, 10, validate=False)
        for text in (self.MSG_DEPARTURE_MISSING, self.MSG_DEPARTURE_DRAFT, self.MSG_DEPARTURE_OTHER_DRAFTS, self.MSG_GROSS_REF_DIFFERS):
            self.assertFalse(self._has_warning_message(payslip, text))

    def test_departure_warning_gross_reference_entered_by_hand(self):
        """ Check that a GROSS_REF entered by hand is kept, and only reported by a warning that doesn't block. """
        employee, departure = self._create_employee_with_departure()
        # the 13th month upon departure is not part of this test
        departure._generate_termination_thirteen_month().action_payslip_cancel()
        self._create_monthly_payslip(employee, 9)
        last_monthly = self._create_monthly_payslip(employee, 10, validate=False)
        attest = self._create_holiday_attest(departure)
        attest._set_input_values({'GROSS_REF': 50000})

        # Neither a raise recomputing the last monthly payslip, nor its validation, nor a recompute overwrites it
        employee.version_id.wage = 3500.0
        last_monthly.action_validate()
        attest.compute_sheet()
        self.assertEqual(self._get_gross_ref(attest), 50000)

        # The difference is reported with an action that sets the computed amount back
        issue = next(issue for issue in self._get_issues(attest) if self.MSG_GROSS_REF_DIFFERS in issue['message'])
        self.assertEqual(issue['level'], 'warning')
        self.assertEqual(issue['action']['name'], 'action_l10n_be_sync_gross_reference')
        attest.action_l10n_be_sync_gross_reference()
        self.assertEqual(self._get_gross_ref(attest), departure.l10n_be_gross_reference_remuneration_n)
        self.assertFalse(self._has_warning_message(attest, self.MSG_GROSS_REF_DIFFERS))

        # An attest with a GROSS_REF entered by hand can be validated, and keeps it
        attest._set_input_values({'GROSS_REF': 50000})
        attest.with_context(hr_payroll_force_compute_issue=True).action_validate()
        self.assertEqual(attest.state, 'validated')
        self.assertEqual(self._get_gross_ref(attest), 50000)

    @freeze_time('2026-11-15')
    def test_departure_warning_gross_reference_entered_by_hand_after_rehire(self):
        """ Check that the attest of a departure keeps a GROSS_REF entered by hand once the employee is rehired. """
        employee, departure = self._create_employee_with_departure()
        self._create_monthly_payslip(employee, 10)
        attest = self._create_holiday_attest(departure)
        attest._set_input_values({'GROSS_REF': 50000})

        employee.action_unarchive()
        employee.create_version({
            'date_version': date(2026, 11, 1),
            'contract_date_start': date(2026, 11, 1),
            'contract_date_end': False,
        })
        self.assertFalse(employee.departure_id)

        # A salary attachment recomputes the input lines of the payslips of the employee
        self.env['hr.salary.attachment'].create({
            'employee_id': employee.id,
            'description': 'Attachment of the new contract',
            'salary_rule_id': self.env.ref('l10n_be_hr_payroll.l10n_be_hr_payroll_structure_cp200_employee_salary_attachment_of_salary_rule').id,
            'date_start': date(2026, 11, 1),
            'amount': 500,
            'is_recurring': False,
        })
        self.assertEqual(self._get_gross_ref(attest), 50000)

    def test_departure_warning_follows_regular_payslip_states(self):
        """ Check that the saved issues of an attest follow the state of the regular payslips of the employee. """
        ctx = {'hr_payroll_force_compute_issue': True}
        employee, departure = self._create_employee_with_departure()
        draft_september = self._create_monthly_payslip(employee, 9, validate=False).with_context(**ctx)
        last_monthly = self._create_monthly_payslip(employee, 10, validate=False).with_context(**ctx)
        attest = self._create_holiday_attest(departure).with_context(**ctx)
        attest._compute_issues()
        self.assertEqual(attest.error_count, 2)

        last_monthly.action_validate()
        self.assertEqual(attest.error_count, 1)

        # Cancelling the draft September payslip also removes it from the gross reference
        draft_september.action_payslip_cancel()
        self.assertEqual(attest.error_count, 0)
        self.assertAlmostEqual(self._get_gross_ref(attest), departure.l10n_be_gross_reference_remuneration_n, places=2)

    def test_departure_warning_draft_thirteen_month_blocks_holiday_attest(self):
        """ Check that a draft 13th-month payslip in the reference period blocks
        validation of holiday attests (BEHOLN). """
        employee, departure = self._create_employee_with_departure()
        self._create_monthly_payslip(employee, 9)
        self._create_monthly_payslip(employee, 10)

        # Create a draft 13th-month payslip for the departure month
        thirteen_month_struct = self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_thirteen_month')
        draft_thirteen = self.env['hr.payslip'].create({
            'name': '13th Month 2026',
            'employee_id': employee.id,
            'company_id': self.belgian_company.id,
            'struct_id': thirteen_month_struct.id,
            'date_from': date(2026, 10, 1),
            'date_to': date(2026, 10, 31),
        })
        draft_thirteen.compute_sheet()

        attest = self._create_holiday_attest(departure)

        # The draft 13th month must trigger a blocking warning on BEHOLN
        self.assertTrue(self._has_warning_message(attest, self.MSG_DEPARTURE_OTHER_DRAFTS))
        self._assert_validation_blocked(attest, self.MSG_DEPARTURE_OTHER_DRAFTS)

        # Once the 13th month is validated, validation passes
        draft_thirteen.action_validate()
        self.assertFalse(self._has_warning_message(attest, self.MSG_DEPARTURE_OTHER_DRAFTS))
        attest.with_context(hr_payroll_force_compute_issue=True).action_validate()
        self.assertEqual(attest.state, 'validated')
