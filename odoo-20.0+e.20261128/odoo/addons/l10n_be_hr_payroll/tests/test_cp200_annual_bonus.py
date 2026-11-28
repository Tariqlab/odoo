# Part of Odoo. See LICENSE file for full copyright and licensing details.

from datetime import date, datetime

from freezegun import freeze_time

from odoo import Command
from odoo.tests import tagged
from .common import TestPayrollCommon


@tagged('post_install_l10n', 'post_install', '-at_install', 'cp200_annual_bonus')
class TestCP200AnnualBonus(TestPayrollCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cp200 = cls.env.ref('l10n_be_hr_payroll.l10n_be_joint_committee_200')
        cls.salary_struct = cls.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_salary')
        cls.unpaid_work_entry_type = cls.env.ref('hr_work_entry.be_work_entry_type_unpaid_leave')

        # Reference calendar: Mon-Sat, 6h20min/day
        cls.ref_calendar_6d = cls.env['resource.calendar'].create({
            'name': 'CP200 Ref: Mon-Sat 6h20',
            'company_id': cls.belgian_company.id,
            'attendance_ids': [
                (0, 0, {'dayofweek': str(day), 'duration_hours': 6 + 20 / 60, 'hour_from': 0, 'hour_to': 0})
                for day in range(6)
            ],
            'full_time_required_hours': 38,
        })

        cls.work_calendar_4d = cls.env['resource.calendar'].create({
            'name': '4 days/week 7h36',
            'company_id': cls.belgian_company.id,
            'attendance_ids': [
                (0, 0, {'dayofweek': str(day), 'hour_from': 8, 'hour_to': 15.6})
                for day in range(4)
            ],
            'full_time_required_hours': 38,
        })

        # Work calendar: Mon-Fri, 38h/week (4 days/week)
        cls.work_calendar_5d = cls.env['resource.calendar'].create({
            'name': '5 days/week 8h on mon and 7h30 for the rest',
            'company_id': cls.belgian_company.id,
            'attendance_ids': [
                (0, 0, {'dayofweek': '0', 'duration_hours': 8, 'hour_from': 0, 'hour_to': 0}),
                (0, 0, {'dayofweek': '1', 'duration_hours': 7.5, 'hour_from': 0, 'hour_to': 0}),
                (0, 0, {'dayofweek': '2', 'duration_hours': 7.5, 'hour_from': 0, 'hour_to': 0}),
                (0, 0, {'dayofweek': '3', 'duration_hours': 7.5, 'hour_from': 0, 'hour_to': 0}),
                (0, 0, {'dayofweek': '4', 'duration_hours': 7.5, 'hour_from': 0, 'hour_to': 0})
            ],
            'full_time_required_hours': 38,
        })

    def test_full_year_single_version_with_unpaid(self):
        """
        Worker with:
        - Reference calendar: Mon-Sat, 6h20min/day
        - Work calendar: Mon-Thu, 7h36/day
        - Full ref period coverage: 1/6/2024 to 31/5/2025 (B/C = 1)
        - Working regime J = 30.4/38 = 0.8
        - 834.10h assimilated out of the 1580.80h of the schedule, rest (~746h) unpaid
        - 323.69 * 0.8 * 365/365 * 834.10/1580.80 → BASIC = 136.63
        """
        with freeze_time('2025-06-01'):
            employee = self.create_employee({
                'name': 'Test Annual Bonus Worker',
                'resource_calendar_id': self.work_calendar_4d.id,
                'reference_calendar_id': self.ref_calendar_6d.id,
                'l10n_be_joint_committee_id': self.cp200.id,
                'date_version': date(2024, 1, 1),
                'contract_date_start': date(2024, 1, 1),
                'contract_date_end': False,
            })
            # Pin the resource timezone so the partial-day leave overlap is deterministic
            # regardless of the server/user timezone (runbot defaults to UTC, local may be CET).
            employee.resource_id.tz = 'Europe/Brussels'

            # Create unpaid leaves covering June 3, 2024 to Nov 19, 2024 (98 full working days)
            # + partial day on Nov 20, 2024 (1h54min = 1.9h local time)
            # Nov 20 is CET (UTC+1): 08:54 UTC = 09:54 local, work starts 08:00 local → 1.9h
            # Total unpaid: 98 * 7.6 + 1.9 = 746.7h → Assimilated: 1580.8 - 746.7 = 834.1h
            self.env['resource.calendar.leaves'].create({
                'name': 'Unpaid Leave',
                'date_from': datetime(2024, 6, 3, 0, 0, 0),
                'date_to': datetime(2024, 11, 20, 8, 54, 0),
                'resource_id': employee.resource_id.id,
                'calendar_id': self.work_calendar_4d.id,
                'work_entry_type_id': self.unpaid_work_entry_type.id,
                'count_as': 'absence',
            })

            payslip = self.env['hr.payslip'].create({
                'name': 'Annual Sectorial Bonus',
                'employee_id': employee.id,
                'version_id': employee.version_id.id,
                'struct_id': self.salary_struct.id,
                'date_from': date(2025, 6, 1),
                'date_to': date(2025, 6, 30),
                'company_id': self.belgian_company.id,
            })
            payslip.compute_sheet()

            bonus_line = payslip.line_ids.filtered(lambda l: l.code == 'SECTORIAL.BONUS')
            self.assertTrue(bonus_line, "SECTORIAL.BONUS line should be present")
            self.assertAlmostEqual(bonus_line.total, 136.63, places=2)

    def test_partial_year_single_version_with_unpaid(self):
        """
        Worker with:
        - Reference calendar: Mon-Sat, 6h20min/day
        - Work calendar: Mon-Fri, 7h30/day except monday (8h)
        - Partial ref period coverage: 9/9/2024 to 31/5/2025 (B/C = 265/365)
        - 1405.50h assimilated, rest (~38h30min) unpaid
        - prorata = (1405.50/1444.00) * 265/365 → BASIC = 228.74
        """
        with freeze_time('2025-06-01'):
            employee = self.create_employee({
                'name': 'Test Annual Bonus Worker 2',
                'resource_calendar_id': self.work_calendar_5d.id,
                'reference_calendar_id': self.ref_calendar_6d.id,
                'l10n_be_joint_committee_id': self.cp200.id,
                'date_version': date(2024, 9, 9),
                'contract_date_start': date(2024, 9, 9),
                'contract_date_end': False,
            })
            # Pin the resource timezone so the partial-day leave overlap is deterministic
            # regardless of the server/user timezone (runbot defaults to UTC, local may be CEST).
            employee.resource_id.tz = 'Europe/Brussels'

            # Create unpaid leaves covering Oct 7, 2024 to Oct 14, 2024 (5 full working days)
            # + partial day on Oct 14, 2024 (30min = 0.5h local time)
            # Oct 14 is still CEST (UTC+2, DST ends Oct 27): 06:30 UTC = 08:30 local, work starts 08:00 → 0.5h
            # Total unpaid: 38h (1 week) + 0.5 = 38.5h → Assimilated: 1444.0 - 38.5 = 1405.5h
            self.env['resource.calendar.leaves'].create({
                'name': 'Unpaid Leave',
                'date_from': datetime(2024, 10, 7, 0, 0, 0),
                'date_to': datetime(2024, 10, 14, 6, 30, 0),
                'resource_id': employee.resource_id.id,
                'calendar_id': self.work_calendar_5d.id,
                'work_entry_type_id': self.unpaid_work_entry_type.id,
                'count_as': 'absence',
            })

            payslip = self.env['hr.payslip'].create({
                'name': 'Annual Sectorial Bonus',
                'employee_id': employee.id,
                'version_id': employee.version_id.id,
                'struct_id': self.salary_struct.id,
                'date_from': date(2025, 6, 1),
                'date_to': date(2025, 6, 30),
                'company_id': self.belgian_company.id,
            })
            payslip.compute_sheet()

            bonus_line = payslip.line_ids.filtered(lambda l: l.code == 'SECTORIAL.BONUS')
            self.assertTrue(bonus_line, "SECTORIAL.BONUS line should be present")
            self.assertAlmostEqual(bonus_line.total, 228.74, places=2)

    def test_mid_year_version_change_with_unpaid(self):
        """
        Employee changes version mid-year:
        - Version 1 (June 1 - Nov 30, 2024): 4-day calendar (Mon-Thu, 7.6h/day)
          with 20 working days unpaid leave (June 3 - July 4, 2024)
          J_v1=0.8, B_v1=183, H_v1=638.4 out of A_v1=790.4
        - Version 2 (Dec 1, 2024 - May 31, 2025): 5-day calendar (8h Mon + 7.5h Tue-Fri)
          no unpaid leave
          J_v2=1, B_v2=182, H_v2=A_v2=988.0
        - Both versions use ref calendar Mon-Sat 6h20min/day
        - BASIC = 323.69*0.8*(183/365)*(638.4/790.4) + 323.69*(182/365)*(988/988) = 266.26
        """
        with freeze_time('2025-06-01'):
            employee = self.create_employee({
                'name': 'Test Mid-Year Change Worker',
                'resource_calendar_id': self.work_calendar_4d.id,
                'reference_calendar_id': self.ref_calendar_6d.id,
                'l10n_be_joint_committee_id': self.cp200.id,
                'date_version': date(2024, 1, 1),
                'contract_date_start': date(2024, 1, 1),
                'contract_date_end': date(2024, 11, 30),
            })

            # Version 2: switch to 5-day calendar from Dec 1, 2024
            version2 = employee.create_version({
                'date_version': date(2024, 12, 1),
                'contract_date_start': date(2024, 12, 1),
                'contract_date_end': False,
                'resource_calendar_id': self.work_calendar_5d.id,
                'reference_calendar_id': self.ref_calendar_6d.id,
                'l10n_be_joint_committee_id': self.cp200.id,
            })

            # Unpaid leave in V1: 20 Mon-Thu working days (June 3 - July 4, 2024)
            self.env['resource.calendar.leaves'].create({
                'name': 'Unpaid Leave V1',
                'date_from': datetime(2024, 6, 3, 0, 0, 0),
                'date_to': datetime(2024, 7, 4, 23, 59, 59),
                'resource_id': employee.resource_id.id,
                'calendar_id': self.work_calendar_4d.id,
                'work_entry_type_id': self.unpaid_work_entry_type.id,
                'count_as': 'absence',
            })

            payslip = self.env['hr.payslip'].create({
                'name': 'Annual Sectorial Bonus',
                'employee_id': employee.id,
                'version_id': version2.id,
                'struct_id': self.salary_struct.id,
                'date_from': date(2025, 6, 1),
                'date_to': date(2025, 6, 30),
                'company_id': self.belgian_company.id,
            })
            payslip.compute_sheet()

            bonus_line = payslip.line_ids.filtered(lambda l: l.code == 'SECTORIAL.BONUS')
            self.assertTrue(bonus_line, "SECTORIAL.BONUS line should be present")
            self.assertAlmostEqual(bonus_line.total, 266.26, places=2)

    def test_compensatory_amount_per_employee(self):
        """
        Full-time employee in 2026 (Z = 330.84), present for the whole ref period
        (June 1, 2025 - May 31, 2026), no unpaid leave.
        ref_cal = emp_cal (Mon-Sat 6h20min/day) → H/H_ref = 1, B/C = 1, prorata = 1.

        The compensatory amount is set per employee via the
        l10n_be_sectorial_bonus_compensatory_amount field (benefit).
        SECTORIAL.BONUS = max(Z*prorata - comp, 0).

        With compensatory_amount = 100: effective = 230.84
        With compensatory_amount = 0:   effective = 330.84
        With compensatory_amount = 500: effective = 0 (clamped)
        """
        with freeze_time('2026-06-01'):
            employee = self.create_employee({
                'name': 'Test Compensatory Worker',
                'resource_calendar_id': self.ref_calendar_6d.id,
                'reference_calendar_id': self.ref_calendar_6d.id,
                'l10n_be_joint_committee_id': self.cp200.id,
                'date_version': date(2025, 1, 1),
                'contract_date_start': date(2025, 1, 1),
                'contract_date_end': False,
            })

            # comp = 100 → 330.84 - 100 = 230.84
            employee.version_id.l10n_be_sectorial_bonus_compensatory_amount = 100.0

            payslip = self.env['hr.payslip'].create({
                'name': 'Annual Sectorial Bonus (with compensatory)',
                'employee_id': employee.id,
                'version_id': employee.version_id.id,
                'struct_id': self.salary_struct.id,
                'date_from': date(2026, 6, 1),
                'date_to': date(2026, 6, 30),
                'company_id': self.belgian_company.id,
            })
            payslip.compute_sheet()

            bonus_line = payslip.line_ids.filtered(lambda l: l.code == 'SECTORIAL.BONUS')
            self.assertTrue(bonus_line)
            self.assertAlmostEqual(bonus_line.total, 230.84, places=2)

            # comp = 0 → full bonus = 330.84
            employee.version_id.l10n_be_sectorial_bonus_compensatory_amount = 0.0

            payslip2 = self.env['hr.payslip'].create({
                'name': 'Annual Sectorial Bonus (no compensatory)',
                'employee_id': employee.id,
                'version_id': employee.version_id.id,
                'struct_id': self.salary_struct.id,
                'date_from': date(2026, 6, 1),
                'date_to': date(2026, 6, 30),
                'company_id': self.belgian_company.id,
            })
            payslip2.compute_sheet()

            bonus_line2 = payslip2.line_ids.filtered(lambda l: l.code == 'SECTORIAL.BONUS')
            self.assertTrue(bonus_line2)
            self.assertAlmostEqual(bonus_line2.total, 330.84, places=2)

            # comp = 500 > prime → clamped to 0
            employee.version_id.l10n_be_sectorial_bonus_compensatory_amount = 500.0

            payslip3 = self.env['hr.payslip'].create({
                'name': 'Annual Sectorial Bonus (compensatory > prime)',
                'employee_id': employee.id,
                'version_id': employee.version_id.id,
                'struct_id': self.salary_struct.id,
                'date_from': date(2026, 6, 1),
                'date_to': date(2026, 6, 30),
                'company_id': self.belgian_company.id,
            })
            payslip3.compute_sheet()

            bonus_line3 = payslip3.line_ids.filtered(lambda l: l.code == 'SECTORIAL.BONUS')
            self.assertTrue(bonus_line3)
            self.assertAlmostEqual(bonus_line3.total, 0.0, places=2)

    def test_sectorial_bonus_ineligible_cases(self):
        # 1. Terminated for serious misconduct (reason code 355)
        employee_misconduct = self.create_employee({
            'name': 'Fired For Misconduct',
            'l10n_be_joint_committee_id': self.cp200.id,
            'date_version': date(2024, 1, 1),
            'contract_date_start': date(2024, 1, 1),
            'contract_date_end': date(2024, 12, 31),
        })
        self.env['hr.employee.departure'].create({
            'employee_id': employee_misconduct.id,
            'departure_reason_id': self.env.ref('l10n_be_hr_payroll.departure_fired_serious_misconduct').id,
            'dismissal_date': date(2024, 12, 31),
        })
        payslip_misconduct = self.env['hr.payslip'].create({
            'name': 'Bonus - Misconduct',
            'employee_id': employee_misconduct.id,
            'version_id': employee_misconduct.version_id.id,
            'struct_id': self.salary_struct.id,
            'date_from': date(2025, 6, 1),
            'date_to': date(2025, 6, 30),
            'company_id': self.belgian_company.id,
        })
        self.assertFalse(payslip_misconduct._is_cp200_annual_sectorial_bonus_eligible())

        # 2. Payslip period before January 1, 2016
        employee_pre2016 = self.create_employee({
            'name': 'Pre-2016 Worker',
            'l10n_be_joint_committee_id': self.cp200.id,
            'date_version': date(2015, 1, 1),
            'contract_date_start': date(2015, 1, 1),
            'contract_date_end': False,
        })
        payslip_pre2016 = self.env['hr.payslip'].create({
            'name': 'Bonus - Pre-2016',
            'employee_id': employee_pre2016.id,
            'version_id': employee_pre2016.version_id.id,
            'struct_id': self.salary_struct.id,
            'date_from': date(2015, 6, 1),
            'date_to': date(2015, 12, 31),
            'company_id': self.belgian_company.id,
        })
        self.assertFalse(payslip_pre2016._is_cp200_annual_sectorial_bonus_eligible())

        # 3. Flexi-job contract: the Annual Sectorial Bonus is not computed
        self.a_contracts.write({
            'employee_type_id': self.env.ref('l10n_be_hr_payroll.l10n_be_contract_type_flexi_employee').id,
            'contract_date_start': date(2026, 8, 1),
            'contract_date_end': date(2026, 8, 31),
        })
        payslip_flexi = self.env['hr.payslip'].create({
            'name': 'Bonus - Flexi',
            'employee_id': self.employee_a.id,
            'version_id': self.a_contracts.id,
            'struct_id': self.salary_struct.id,
            'date_from': date(2026, 8, 1),
            'date_to': date(2026, 8, 31),
            'company_id': self.belgian_company.id,
        })
        self.assertFalse(payslip_flexi._is_cp200_annual_sectorial_bonus_eligible())

        # 4. Excluded employer category (dmfa_code 024 — construction sector)
        employee_construction = self.create_employee({
            'name': 'Construction Worker',
            'l10n_be_joint_committee_id': self.cp200.id,
            'date_version': date(2024, 1, 1),
            'contract_date_start': date(2024, 1, 1),
            'contract_date_end': False,
        })
        construction_company = self.belgian_company
        construction_company._get_payroll_config(date(2025, 6, 1)).l10n_be_employer_category_id = self.env.ref(
            'l10n_be_hr_payroll.l10n_be_employer_category_00024'
        )
        payslip_construction = self.env['hr.payslip'].create({
            'name': 'Bonus - Construction',
            'employee_id': employee_construction.id,
            'version_id': employee_construction.version_id.id,
            'struct_id': self.salary_struct.id,
            'date_from': date(2025, 6, 1),
            'date_to': date(2025, 6, 30),
            'company_id': construction_company.id,
        })
        self.assertFalse(payslip_construction._is_cp200_annual_sectorial_bonus_eligible())

    def test_sectorial_bonus_student(self):
        """ The last payslip of a student contract does not pay the Annual Sectorial Bonus """
        student = self.create_employee({
            'name': 'Student',
            'l10n_be_joint_committee_id': self.cp200.id,
            'date_version': date(2026, 7, 1),
            'contract_date_start': date(2026, 7, 1),
            'contract_date_end': date(2026, 8, 31),
            'fixed_term': True,
            'l10n_be_dimona_category': 'stu',
            'l10n_be_worker_code_id': self.env.ref('l10n_be_hr_payroll.l10n_be_worker_code_00841').id,
        })
        payslip = self.env['hr.payslip'].create({
            'name': 'Bonus - Student',
            'employee_id': student.id,
            'version_id': student.version_id.id,
            'struct_id': self.salary_struct.id,
            'date_from': date(2026, 8, 1),
            'date_to': date(2026, 8, 31),
            'company_id': self.belgian_company.id,
        })
        self.assertFalse(payslip._is_cp200_annual_sectorial_bonus_eligible())
        # the same contract outside the student scheme pays it on its last payslip
        student.version_id.l10n_be_dimona_category = 'oth'
        self.assertTrue(payslip._is_cp200_annual_sectorial_bonus_eligible())

    def test_sectorial_bonus_eligible_mid_year_departure(self):
        """
        Employee whose contract ends mid-July 2025 (not a June payslip).
        - Reference period: 1/6/2024 → 31/5/2025, fully covered → B/C = 1
        - Same calendar for work and reference → H/H_ref = 1
        - prorata = 1 → SECTORIAL.BONUS = Z(2025) = 323.69
        """
        with freeze_time('2025-07-01'):
            employee = self.create_employee({
                'name': 'Mid-Year Departure Worker',
                'resource_calendar_id': self.ref_calendar_6d.id,
                'reference_calendar_id': self.ref_calendar_6d.id,
                'l10n_be_joint_committee_id': self.cp200.id,
                'date_version': date(2024, 1, 1),
                'contract_date_start': date(2024, 1, 1),
                'contract_date_end': date(2025, 7, 15),
            })
            payslip = self.env['hr.payslip'].create({
                'name': 'Bonus - Mid-Year Departure',
                'employee_id': employee.id,
                'version_id': employee.version_id.id,
                'struct_id': self.salary_struct.id,
                'date_from': date(2025, 7, 1),
                'date_to': date(2025, 7, 31),
                'company_id': self.belgian_company.id,
            })
            self.assertTrue(payslip._is_cp200_annual_sectorial_bonus_eligible())
            payslip.compute_sheet()
            bonus_line = payslip.line_ids.filtered(lambda l: l.code == 'SECTORIAL.BONUS')
            self.assertTrue(bonus_line, "SECTORIAL.BONUS line should be present")
            self.assertAlmostEqual(bonus_line.total, 39.91, places=2)

    def test_sectorial_bonus_part_time_regime_change(self):
        """
        Part-time worker whose working regime changes within the reference period (June 1st 2025 - May 31st 2026).
        Test case 246392. The bonus is prorated on the working regime (J), then on the effective and assimilated
        hours (H) out of all the hours of the worker's own schedule (A), not out of the hours of a full-time schedule:
        - 01/06/2025 - 01/01/2026: 18/38 (Mon-Thu 4.5h), B=215, H=A=558h
          → 330.84 * 18/38 * 215/365 * 558/558 = 92.31
        - 02/01/2026 - 31/05/2026: 28/38 (Mon-Thu 7h), B=150, A=588h, 49h unpaid → H=539h
          → 330.84 * 28/38 * 150/365 * 539/588 = 91.83
        - SECTORIAL.BONUS = 184.14 (the full-time schedule would count the Fridays not worked: 183.88)
        """
        ref_calendar_5d = self.env['resource.calendar'].create({
            'name': 'CP200 Ref: Mon-Fri 7h36',
            'company_id': self.belgian_company.id,
            'attendance_ids': [(0, 0, {'dayofweek': str(day), 'hour_from': 8, 'hour_to': 15.6}) for day in range(5)],
            'full_time_required_hours': 38,
        })
        calendar_18h, calendar_28h = self.env['resource.calendar'].create([{
            'name': name,
            'company_id': self.belgian_company.id,
            'attendance_ids': [(0, 0, {'dayofweek': str(day), 'hour_from': 8, 'hour_to': hour_to}) for day in range(4)],
            'full_time_required_hours': 38,
        } for name, hour_to in [('18h: Mon-Thu 4h30', 12.5), ('28h: Mon-Thu 7h', 15)]])
        with freeze_time('2026-06-01'):
            employee = self.create_employee({
                'name': 'Part-Time Regime Change Worker',
                'resource_calendar_id': calendar_18h.id,
                'reference_calendar_id': ref_calendar_5d.id,
                'l10n_be_joint_committee_id': self.cp200.id,
                'date_version': date(2025, 6, 1),
                'contract_date_start': date(2025, 6, 1),
                'contract_date_end': False,
            })
            employee.resource_id.tz = 'Europe/Brussels'
            version_28h = employee.create_version({
                'date_version': date(2026, 1, 2),
                'resource_calendar_id': calendar_28h.id,
                'reference_calendar_id': ref_calendar_5d.id,
            })
            # 49h of unpaid leave: 7 days of 7h (March 2nd - 5th and 9th - 11th, 2026)
            self.env['resource.calendar.leaves'].create({
                'name': 'Unpaid Leave',
                'date_from': datetime(2026, 3, 2, 0, 0, 0),
                'date_to': datetime(2026, 3, 11, 21, 0, 0),
                'resource_id': employee.resource_id.id,
                'calendar_id': calendar_28h.id,
                'work_entry_type_id': self.unpaid_work_entry_type.id,
                'count_as': 'absence',
            })
            payslip = self.env['hr.payslip'].create({
                'name': 'Annual Sectorial Bonus',
                'employee_id': employee.id,
                'version_id': version_28h.id,
                'struct_id': self.salary_struct.id,
                'date_from': date(2026, 6, 1),
                'date_to': date(2026, 6, 30),
                'company_id': self.belgian_company.id,
            })
            payslip.compute_sheet()
            bonus_line = payslip.line_ids.filtered(lambda l: l.code == 'SECTORIAL.BONUS')
            self.assertAlmostEqual(bonus_line.total, 184.14, places=2)

    def test_sectorial_bonus_fixed_term_contract_ending_before_june(self):
        """
        Test case 246412. Fixed-term contract from September 15th 2025 to March 31st 2026, full-time, without
        absence.
        The departure falls in the reference period June 1st 2025 - May 31st 2026: its last payslip (March 2026)
        pays the bonus for the 198 days of the contract: 330.84 * 198/365 = 179.47.
        """
        with freeze_time('2026-03-01'):
            employee = self.create_employee({
                'name': 'Fixed-Term Before June Worker',
                'resource_calendar_id': self.ref_calendar_6d.id,
                'reference_calendar_id': self.ref_calendar_6d.id,
                'l10n_be_joint_committee_id': self.cp200.id,
                'date_version': date(2025, 9, 15),
                'contract_date_start': date(2025, 9, 15),
                'contract_date_end': date(2026, 3, 31),
            })
            payslip = self.env['hr.payslip'].create({
                'name': 'Bonus - Fixed-Term Before June',
                'employee_id': employee.id,
                'version_id': employee.version_id.id,
                'struct_id': self.salary_struct.id,
                'date_from': date(2026, 3, 1),
                'date_to': date(2026, 3, 31),
                'company_id': self.belgian_company.id,
            })
            self.assertEqual(payslip._get_cp200_annual_bonus_reference_period(), (date(2025, 6, 1), date(2026, 5, 31)))
            self.assertTrue(payslip._is_cp200_annual_sectorial_bonus_eligible())
            payslip.compute_sheet()
            bonus_line = payslip.line_ids.filtered(lambda l: l.code == 'SECTORIAL.BONUS')
            self.assertAlmostEqual(bonus_line.total, 179.47, places=2)

    def _create_regime_change_employee(self, name, first_calendar, change_date, second_calendar, ref_calendar):
        employee = self.create_employee({
            'name': name,
            'resource_calendar_id': first_calendar.id,
            'reference_calendar_id': ref_calendar.id,
            'l10n_be_joint_committee_id': self.cp200.id,
            'date_version': date(2025, 6, 1),
            'contract_date_start': date(2025, 6, 1),
            'contract_date_end': False,
        })
        employee.resource_id.tz = 'Europe/Brussels'
        version = employee.create_version({
            'date_version': change_date,
            'resource_calendar_id': second_calendar.id,
            'reference_calendar_id': ref_calendar.id,
        })
        payslip = self.env['hr.payslip'].create({
            'name': 'Annual Sectorial Bonus',
            'employee_id': employee.id,
            'version_id': version.id,
            'struct_id': self.salary_struct.id,
            'date_from': date(2026, 6, 1),
            'date_to': date(2026, 6, 30),
            'company_id': self.belgian_company.id,
        })
        payslip.compute_sheet()
        return payslip.line_ids.filtered(lambda l: l.code == 'SECTORIAL.BONUS').total

    def _create_mon_fri_calendars(self, *daily_hours):
        return self.env['resource.calendar'].create([{
            'name': f'Mon-Fri {hours}h',
            'company_id': self.belgian_company.id,
            'attendance_ids': [(0, 0, {'dayofweek': str(day), 'hour_from': 8, 'hour_to': 8 + hours}) for day in range(5)],
            'full_time_required_hours': 38,
        } for hours in daily_hours])

    def test_sectorial_bonus_full_time_then_part_time(self):
        """
        Test case 246383, each working regime taken into account separately, all days worked:
        - 01/06/2025 - 31/12/2025: 38/38, 214 days → 330.84 * 214/365 * 38/38 = 193.97
        - 01/01/2026 - 31/05/2026: 28/38, 151 days → 330.84 * 151/365 * 28/38 = 100.85
        - SECTORIAL.BONUS = 294.82
        """
        full_time, part_time = self._create_mon_fri_calendars(7.6, 5.6)
        with freeze_time('2026-06-01'):
            bonus = self._create_regime_change_employee('Full Then Part-Time Worker', full_time, date(2026, 1, 1), part_time, full_time)
        self.assertAlmostEqual(bonus, 294.82, places=2)

    def _june_2026_payslip(self, employee, ignore_worked_day_lines=False):
        """Create and compute a June 2026 CP200 payslip for ``employee``.

        With ``ignore_worked_day_lines=True`` the worked-day lines (and thus the
        monthly salary) are dropped, producing a sectorial-bonus-only payslip.
        """
        payslip = self.env['hr.payslip'].create({
            'name': 'June 2026',
            'employee_id': employee.id,
            'version_id': employee.version_id.id,
            'struct_id': self.salary_struct.id,
            'date_from': date(2026, 6, 1),
            'date_to': date(2026, 6, 30),
            'company_id': self.belgian_company.id,
        })
        if ignore_worked_day_lines:
            # recomputes the payslip
            payslip.ignore_worked_day_lines = True
        else:
            payslip.compute_sheet()
        return payslip

    def test_employment_bonus_invariant_across_sectorial_bonus_split(self):
        """
        The work bonus (EmpBonus.1) must total the same amount whether the annual
        sectorial bonus and the monthly salary are paid on a single payslip or
        split over two payslips of the same month, and regardless of their order.

        This guards the EmpBonus.1.STD / EmpBonus.1.FALLBACK split: those rules
        only redistribute the bonus between the standard and the bonus withholding
        base, they must not change the total work bonus.

        Same full-time worker as test_compensatory_amount_per_employee
        (2026, prorata = 1, Z = 330.84); a fresh employee per scenario so a
        previous monthly payslip doesn't leak from one scenario into another.
        """
        def line_total(payslips, code):
            return sum(payslips.line_ids.filtered(lambda l: l.code == code).mapped('total'))

        with freeze_time('2026-06-01'):
            employee_values = {
                'resource_calendar_id': self.ref_calendar_6d.id,
                'reference_calendar_id': self.ref_calendar_6d.id,
                'l10n_be_joint_committee_id': self.cp200.id,
                'date_version': date(2025, 1, 1),
                'contract_date_start': date(2025, 1, 1),
                'contract_date_end': False,
            }
            emp_bonus_first, emp_salary_first, emp_single = self.create_employee([
                {'name': 'Split bonus-first Worker', **employee_values},
                {'name': 'Split salary-first Worker', **employee_values},
                {'name': 'Single payslip Worker', **employee_values},
            ])

            # Scenario 1: sectorial-bonus-only payslip first, validated, then the
            # monthly one. The monthly payslip no longer carries the bonus because
            # a previous payslip of the month already did.
            bonus_slip = self._june_2026_payslip(emp_bonus_first, ignore_worked_day_lines=True)
            # A bonus-only payslip must carry the sectorial bonus but no worked
            # days (i.e. no monthly salary), otherwise it's just a monthly slip.
            self.assertFalse(bonus_slip.worked_days_line_ids)
            self.assertGreater(line_total(bonus_slip, 'SECTORIAL.BONUS'), 0.0)
            # Must be validated to count as a previous monthly payslip for the next.
            bonus_slip.write({'state': 'validated'})
            salary_slip = self._june_2026_payslip(emp_bonus_first)
            total_bonus_first = line_total(bonus_slip | salary_slip, 'EmpBonus.1')

            # Scenario 2: monthly payslip first (bonus suppressed), validated, then
            # the bonus-only one. A compensatory amount above the prime zeroes the
            # sectorial bonus on the first payslip; removing it lets the bonus-only
            # payslip carry the full bonus.
            emp_salary_first.version_id.l10n_be_sectorial_bonus_compensatory_amount = 1000.0
            salary_slip_2 = self._june_2026_payslip(emp_salary_first)
            self.assertFalse(line_total(salary_slip_2, 'SECTORIAL.BONUS'))
            salary_slip_2.write({'state': 'validated'})
            emp_salary_first.version_id.l10n_be_sectorial_bonus_compensatory_amount = 0.0
            bonus_slip_2 = self._june_2026_payslip(emp_salary_first, ignore_worked_day_lines=True)
            self.assertFalse(bonus_slip_2.worked_days_line_ids)
            self.assertGreater(line_total(bonus_slip_2, 'SECTORIAL.BONUS'), 0.0)
            total_salary_first = line_total(salary_slip_2 | bonus_slip_2, 'EmpBonus.1')

            # Scenario 3: monthly salary and sectorial bonus on a single payslip.
            single_slip = self._june_2026_payslip(emp_single)
            self.assertGreater(line_total(single_slip, 'SECTORIAL.BONUS'), 0.0)
            total_single = line_total(single_slip, 'EmpBonus.1')

            # The work bonus is actually triggered, and identical across the three.
            self.assertGreater(total_single, 0.0, "Work bonus (EmpBonus.1) should be triggered")
            self.assertAlmostEqual(total_bonus_first, total_single, places=2)
            self.assertAlmostEqual(total_salary_first, total_single, places=2)

    def test_employment_bonus_year_end_premium_beyond_the_reference_wage(self):
        """
        The reference wage (S) of the employment bonus is the gross wage of the calendar month, without the year-end
        premium up to S (ONSS administrative instructions): a 13th month paid apart in the month adds the part of it
        beyond S to S, nothing when it is under S.
        """
        def line_total(payslips, code):
            return sum(payslips.line_ids.filtered(lambda l: l.code == code).mapped('total'))

        bonus_rule = self.env['hr.salary.rule'].search([
            ('code', '=', 'BONUS_SALARY'), ('country_id.code', '=', 'BE')], limit=1)
        thirteen_month = self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_thirteen_month')
        with freeze_time('2026-06-01'):
            employee_values = {
                'resource_calendar_id': self.ref_calendar_6d.id,
                'reference_calendar_id': self.ref_calendar_6d.id,
                'l10n_be_joint_committee_id': self.cp200.id,
                'date_version': date(2025, 1, 1),
                'contract_date_start': date(2025, 1, 1),
                'contract_date_end': False,
                'wage': 2200.0,
            }
            reference, above, under = self.create_employee([
                {'name': 'No 13th Month Worker', **employee_values},
                {'name': '13th Month Above Worker', **employee_values},
                {'name': '13th Month Under Worker', **employee_values},
            ])
            reference_slip = self._june_2026_payslip(reference)
            wage = line_total(reference_slip, 'ONSS_BASE_TOTAL')
            bonus = line_total(reference_slip, 'EmpBonus.1')
            self.assertGreater(bonus, 0.0, "This scenario needs an employment bonus")
            for employee, premium, excess in ((above, wage + 500.0, 500.0), (under, wage - 100.0, 0.0)):
                year_end = self.env['hr.payslip'].create({
                    'name': '13th month',
                    'employee_id': employee.id,
                    'version_id': employee.version_id.id,
                    'struct_id': thirteen_month.id,
                    'date_from': date(2026, 6, 1),
                    'date_to': date(2026, 6, 30),
                    'company_id': self.belgian_company.id,
                    'line_ids': [(0, 0, {
                        'salary_rule_id': bonus_rule.id, 'name': 'BONUS_SALARY', 'sequence': bonus_rule.sequence,
                        'amount': premium, 'quantity': 1.0, 'rate': 100.0, 'total': premium,
                    })],
                })
                year_end.write({'state': 'validated'})
                payslip = self._june_2026_payslip(employee)
                # a full month: S = W, the 13th month is not in W
                self.assertAlmostEqual(line_total(payslip, 'ONSS_BASE_TOTAL'), wage, places=2)
                self.assertAlmostEqual(payslip._l10n_be_get_work_bonus_year_end_excess(wage, year_end), excess, places=2)
                if excess:
                    self.assertLess(line_total(payslip, 'EmpBonus.1'), bonus)
                else:
                    self.assertAlmostEqual(line_total(payslip, 'EmpBonus.1'), bonus, places=2)

    def test_thirteen_month_forced_by_input(self):
        """ The 13th month pay can be forced with the payslip input of its rule (THIRTEEN_BASIC): the amount
        entered replaces the automatic computation, and the rules depending on it are computed on it. """
        thirteen_month = self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_thirteen_month')
        thirteen_month_rule = self.env.ref('l10n_be_hr_payroll.l10n_be_hr_payroll_structure_cp200_thirteen_month_base_salary_rule')
        self.assertTrue(thirteen_month_rule.input_usage_payslip)
        with freeze_time('2026-12-15'):
            # less than 6 months of seniority: no 13th month computed by Odoo
            employee = self.create_employee({
                'name': 'Forced 13th Month Employee',
                'l10n_be_joint_committee_id': self.cp200.id,
                'date_version': date(2026, 9, 1),
                'contract_date_start': date(2026, 9, 1),
                'contract_date_end': False,
                'wage': 2800.0,
            })
            payslip = self.env['hr.payslip'].create({
                'name': '13th month',
                'employee_id': employee.id,
                'version_id': employee.version_id.id,
                'struct_id': thirteen_month.id,
                'date_from': date(2026, 12, 1),
                'date_to': date(2026, 12, 31),
                'company_id': self.belgian_company.id,
            })
            payslip.compute_sheet()
            self.assertEqual(payslip._get_line_values(['THIRTEEN_BASIC'])['THIRTEEN_BASIC'][payslip.id]['total'], 0)

            payslip.input_line_ids = [(0, 0, {'salary_rule_id': thirteen_month_rule.id, 'amount': 2800.0})]
            line_values = payslip._get_line_values(['THIRTEEN_BASIC', 'NET'])
            self.assertEqual(line_values['THIRTEEN_BASIC'][payslip.id]['total'], 2800.0)
            self.assertGreater(line_values['NET'][payslip.id]['total'], 0)
            self.assertLess(line_values['NET'][payslip.id]['total'], 2800.0)

            # without the input, back to the automatic computation
            payslip.input_line_ids = [(5, 0, 0)]
            self.assertEqual(payslip._get_line_values(['THIRTEEN_BASIC'])['THIRTEEN_BASIC'][payslip.id]['total'], 0)

    def test_withholding_reduction_work_bonus_split_payslips(self):
        """
        The fiscal work bonus (P.P.DED) of the month is the reduction of the month's work bonus, capped by the
        month's withholding tax: a second payslip of the month with a small withholding tax must not take back
        the reduction granted on the first one.
        """
        def line_total(payslips, code):
            return sum(payslips.line_ids.filtered(lambda l: l.code == code).mapped('total'))

        with freeze_time('2026-06-01'):
            employee = self.create_employee({
                'name': 'Split Worker',
                'resource_calendar_id': self.ref_calendar_6d.id,
                'reference_calendar_id': self.ref_calendar_6d.id,
                'l10n_be_joint_committee_id': self.cp200.id,
                'date_version': date(2025, 1, 1),
                'contract_date_start': date(2025, 1, 1),
                'contract_date_end': False,
            })
            employee.version_id.l10n_be_sectorial_bonus_compensatory_amount = 1000.0
            salary_slip = self._june_2026_payslip(employee)
            salary_slip.write({'state': 'validated'})
            employee.version_id.l10n_be_sectorial_bonus_compensatory_amount = 0.0
            bonus_slip = self._june_2026_payslip(employee, ignore_worked_day_lines=True)
            payslips = salary_slip | bonus_slip
            self.assertGreater(line_total(salary_slip, 'P.P.DED'), 0.0)
            month_withholding_tax = -(line_total(payslips, 'P.P') + line_total(payslips, 'P.P.DEDEH'))
            month_reduction = (
                line_total(payslips, 'EmpBonus.A') * bonus_slip._rule_parameter('work_bonus_volet_A_rate')
                + line_total(payslips, 'EmpBonus.B') * bonus_slip._rule_parameter('work_bonus_volet_B_rate'))
            # the work bonus of the month went down, the reduction too: 95.36 on the first payslip, 48.45 for the month
            self.assertAlmostEqual(line_total(payslips, 'P.P.DED'), min(month_withholding_tax, month_reduction), places=1)
            self.assertAlmostEqual(line_total(bonus_slip, 'P.P.DED'), -46.91, places=2)

    def _compute_employment_bonus_payslip(self, wage, date_from, date_to):
        employee = self.create_employee({
            'name': f'Employment bonus {wage}',
            'date_version': date(2026, 1, 1),
            'contract_date_start': date(2026, 1, 1),
            'resource_calendar_id': self.resource_calendar_40.id,
            'wage': wage,
        })
        payslip = self.env['hr.payslip'].create({
            'name': employee.name,
            'employee_id': employee.id,
            'company_id': employee.company_id.id,
            'version_id': employee.version_id.id,
            'date_from': date_from,
            'date_to': date_to,
        })
        payslip.compute_sheet()
        return {line.code: line.total for line in payslip.line_ids}

    def test_employment_bonus_volet_b_not_negative(self):
        """ Full time, complete month of August 2026, S = 2937.92 just below the middle bound (2937.93): the
        formula of the volet B gives 171.99 - 0.2699 * (2937.92 - 2300.62) = -0.017, the bonus is 0 """
        lines = self._compute_employment_bonus_payslip(2937.92, date(2026, 8, 1), date(2026, 8, 31))
        self.assertAlmostEqual(lines['EmpBonus.A'], 127.54, places=2)
        self.assertEqual(lines['EmpBonus.B'], 0)
        self.assertAlmostEqual(lines['EmpBonus.1'], 127.54, places=2)

    def test_employment_bonus_volet_a_not_negative(self):
        """ Full time, complete month of September 2026, S = 3403.62 on the high bound: the formula of the
        volet A gives 127.54 - 0.2739 * (3403.62 - 2937.93) = -0.0135, the bonus is 0 """
        lines = self._compute_employment_bonus_payslip(3403.62, date(2026, 9, 1), date(2026, 9, 30))
        self.assertEqual(lines['EmpBonus.A'], 0)
        self.assertEqual(lines['EmpBonus.B'], 0)
        self.assertEqual(lines['EmpBonus.1'], 0)

    def test_employment_bonus_full_time_then_part_time(self):
        """ Full time (40h) until 16/08/2026, voluntary half time (20h) from 17/08/2026: the month changes regime and
        is measured in hours, even if the payslip's version is the full-time one. S = (W / H, rounded) x U =
        (1971.40 / 124 = 15.90) x 168 = 2671.20, then the bonus is the share of the full-time month: P = (H / U) x R,
        with H / U = 0.74 """
        self.resource_calendar_40.reference_calendar_id = self.resource_calendar_40
        calendar_20 = self.env['resource.calendar'].create({
            'name': 'Half time 20h/week',
            'company_id': self.belgian_company.id,
            'full_time_required_hours': 40,
            'reference_calendar_id': self.resource_calendar_40.id,
            'attendance_ids': [Command.create({'dayofweek': str(day), 'hour_from': 8, 'hour_to': 12}) for day in range(5)],
        })
        employee = self.create_employee({
            'date_version': date(2026, 1, 1),
            'contract_date_start': date(2026, 1, 1),
            'resource_calendar_id': self.resource_calendar_40.id,
            'wage': 2642.08,
        })
        employee.version_id.copy({
            'date_version': date(2026, 8, 17),
            'resource_calendar_id': calendar_20.id,
            'wage': 1321.04,
            'l10n_be_part_time_status': 'voluntary',
        })
        payslip = self.env['hr.payslip'].create({
            'name': employee.name,
            'employee_id': employee.id,
            'company_id': employee.company_id.id,
            'date_from': date(2026, 8, 1),
            'date_to': date(2026, 8, 31),
        })
        payslip.compute_sheet()
        lines = {line.code: line.total for line in payslip.line_ids}
        self.assertEqual(payslip._l10n_be_get_employment_bonus_fractions(payslip), (False, 124.0, 168.0, 21.0, 21.0))
        self.assertAlmostEqual(lines['ONSS_BASE_TOTAL'], 1971.40, places=2)
        # R (A) = 127.54 (S under the middle bound), R (B) = 171.99 - 0.2699 x (2671.20 - 2300.62) = 71.97
        self.assertAlmostEqual(lines['EmpBonus.A'], 94.38, places=2)
        self.assertAlmostEqual(lines['EmpBonus.B'], 53.26, places=2)
        self.assertAlmostEqual(lines['EmpBonus.1'], 147.64, places=2)
