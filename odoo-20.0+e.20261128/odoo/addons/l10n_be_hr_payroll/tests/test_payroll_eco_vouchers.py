from datetime import date, datetime

from dateutil.relativedelta import relativedelta

from odoo.tests import tagged
from .common import TestPayrollCommon


@tagged('post_install_l10n', 'post_install', '-at_install', 'payroll_eco_vouchers')
class TestPayrollEcoVouchers(TestPayrollCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Ensure CP200 and CP302 configuration
        cls.cp200 = cls.env.ref('l10n_be_hr_payroll.l10n_be_joint_committee_200')
        cls.cp302 = cls.env.ref('l10n_be_hr_payroll.l10n_be_joint_committee_302')

        cls.test_contracts.write({'l10n_be_joint_committee_id': cls.cp200.id})
        cls.john_contracts.write({'l10n_be_joint_committee_id': cls.cp200.id})

    def test_eco_vouchers_cp200(self):
        # CP200 pays in June (Month 6). George has full contracts for the ref period.
        payslip = self.env['hr.payslip'].create({
            'employee_id': self.employee_test.id,
            'version_id': self.employee_test.version_id.id,
            'date_from': date(2025, 6, 1),
            'date_to': date(2025, 6, 30),
            'company_id': self.belgian_company.id,
        })
        payslip.compute_sheet()

        line = payslip.line_ids.filtered(lambda l: l.code == 'ECOVOUCHERS')
        self.assertTrue(line, "Eco Voucher line should be present in June for CP200")
        # George worked full year -> 250
        self.assertEqual(line.amount, 250.0)

    def test_eco_vouchers_company_director(self):
        # A company director (here a company executive under the joint committee 200) is not granted the
        # eco-vouchers of the joint committee
        director = self.create_employee({
            'name': 'CP200 Director',
            'l10n_be_joint_committee_id': self.cp200.id,
            'contract_date_start': date(2023, 1, 1),
            'employee_type_id': self.env.ref('hr.contract_type_company_executive').id,
        })
        payslip = self.env['hr.payslip'].create({
            'employee_id': director.id,
            'version_id': director.version_id.id,
            'date_from': date(2025, 6, 1),
            'date_to': date(2025, 6, 30),
            'company_id': self.belgian_company.id,
        })
        payslip.compute_sheet()
        line = payslip.line_ids.filtered(lambda l: l.code == 'ECOVOUCHERS')
        self.assertFalse(line.amount if line else 0.0)

    def test_eco_vouchers_cp200_part_time(self):
        # 50% work rate employee
        part_time_emp = self.create_employee({
            'name': 'Part Time CP200',
            'resource_calendar_id': self.resource_calendar_mid_time.id,  # 50%
            'l10n_be_joint_committee_id': self.cp200.id,
            'contract_date_start': date(2023, 1, 1),
        })

        payslip = self.env['hr.payslip'].create({
            'employee_id': part_time_emp.id,
            'version_id': part_time_emp.version_id.id,
            'date_from': date(2025, 6, 1),
            'date_to': date(2025, 6, 30),
            'company_id': self.belgian_company.id,
        })
        payslip.compute_sheet()

        line = payslip.line_ids.filtered(lambda l: l.code == 'ECOVOUCHERS')
        self.assertTrue(line)
        # 50% work rate -> tier >= 50% -> 150. Worked full year -> 150.0
        self.assertEqual(line.amount, 150.0)

    def test_eco_vouchers_proration(self):
        # Employee started mid-year (e.g., Jan 1st for a June payment)
        # Ref period: June 2024 - May 2025
        # Worked: Jan 2025 - May 2025 (5 months = ~151 days)
        new_emp = self.create_employee({
            'name': 'New Employee',
            'l10n_be_joint_committee_id': self.cp200.id,
            'contract_date_start': date(2025, 1, 1),
        })

        payslip = self.env['hr.payslip'].create({
            'employee_id': new_emp.id,
            'version_id': new_emp.version_id.id,
            'date_from': date(2025, 6, 1),
            'date_to': date(2025, 6, 30),
            'company_id': self.belgian_company.id,
        })
        payslip.compute_sheet()

        line = payslip.line_ids.filtered(lambda l: l.code == 'ECOVOUCHERS')
        self.assertTrue(line)
        # 1 Jan 2025 to 31 May 2025 = 108 working days, out of the 260 the
        # calendar theoretically schedules over the reference period
        # 108 / 260 * 250 = 103.85...
        self.assertAlmostEqual(line.amount, 108 / 260 * 250, delta=1.0)

    def test_eco_vouchers_cp302(self):
        # CP302 Month 12
        emp = self.create_employee({
            'name': 'CP302 Emp',
            'l10n_be_joint_committee_id': self.cp302.id,
            'contract_date_start': date(2024, 1, 1),
            'l10n_be_salary_scale_id': self.env.ref('l10n_be_hr_payroll.cp302_4').id,
            })

        payslip = self.env['hr.payslip'].create({
            'employee_id': emp.id,
            'version_id': emp.version_id.id,
            'date_from': date(2025, 12, 1),
            'date_to': date(2025, 12, 31),
            'company_id': self.belgian_company.id,
        })
        payslip.compute_sheet()

        line = payslip.line_ids.filtered(lambda l: l.code == 'ECOVOUCHERS')
        self.assertTrue(line)
        self.assertEqual(line.amount, 250.0)

    def test_eco_vouchers_already_paid(self):
        # Pay once in June
        payslip1 = self.env['hr.payslip'].create({
            'employee_id': self.employee_test.id,
            'version_id': self.employee_test.version_id.id,
            'date_from': date(2025, 6, 1),
            'date_to': date(2025, 6, 15),
            'company_id': self.belgian_company.id,
        })
        payslip1.compute_sheet()
        payslip1.action_payslip_done()
        line = payslip1.line_ids.filtered(lambda l: l.code == 'ECOVOUCHERS')
        self.assertTrue(line)

        # Pay again diff payslip same month
        payslip2 = self.env['hr.payslip'].create({
            'employee_id': self.employee_test.id,
            'version_id': self.employee_test.version_id.id,
            'date_from': date(2025, 6, 16),
            'date_to': date(2025, 6, 30),
            'company_id': self.belgian_company.id,
        })
        payslip2.compute_sheet()

        line = payslip2.line_ids.filtered(lambda l: l.code == 'ECOVOUCHERS')
        self.assertFalse(line, "Should not pay twice")

    def test_eco_vouchers_transition_1(self):
        """
        Employee transitions from CP302 to CP200 in Oct 2025
        Setup history
        Jan 2024 - Sep 2025: CP302
        Oct 2025 - ...: CP200
        """
        emp = self.create_employee({
            'name': 'Transition Emp',
            'l10n_be_joint_committee_id': self.cp302.id,
            'contract_date_start': date(2024, 1, 1),
            'contract_date_end': date(2025, 9, 30),
            'l10n_be_salary_scale_id': self.env.ref('l10n_be_hr_payroll.cp302_4').id,
        })

        version_cp200 = emp.create_version({
            'date_version': date(2025, 10, 1),
            'contract_date_start': date(2025, 10, 1),
            'l10n_be_joint_committee_id': self.cp200.id,
        })

        # 1. Pay in Dec 2025 (CP302 month)
        # Ref period: Dec 2024 - Nov 2025
        # CP302 portion: Dec - Sep (304 days)
        payslip_dec = self.env['hr.payslip'].create({
            'employee_id': emp.id,
            'version_id': version_cp200.id,
            'date_from': date(2025, 12, 1),
            'date_to': date(2025, 12, 31),
            'company_id': self.belgian_company.id,
        })
        payslip_dec.compute_sheet()
        line_dec = payslip_dec.line_ids.filtered(lambda l: l.code == 'ECOVOUCHERS')
        self.assertTrue(line_dec)
        # Expected amount: 304 / 365 * 250 = 208.22...
        self.assertAlmostEqual(line_dec.amount, 304 / 365 * 250, delta=1.0)
        payslip_dec.action_payslip_done()

        # 2. Pay in June 2026 (CP200 month)
        # Ref period: June 2025 - May 2026
        # CP200 portion: Oct 2025 - May 2026 (243 days)
        payslip_june = self.env['hr.payslip'].create({
            'employee_id': emp.id,
            'version_id': version_cp200.id,
            'date_from': date(2026, 6, 1),
            'date_to': date(2026, 6, 30),
            'company_id': self.belgian_company.id,
        })
        payslip_june.compute_sheet()
        line_june = payslip_june.line_ids.filtered(lambda l: l.code == 'ECOVOUCHERS')
        self.assertTrue(line_june)
        # 1 Oct 2025 to 31 May 2026 = 173 working days, out of the 260 the
        # calendar theoretically schedules over the reference period
        # Expected amount: 173 / 260 * 250 = 166.35...
        self.assertAlmostEqual(line_june.amount, 173 / 260 * 250, delta=1.0)

    def test_eco_vouchers_transition_2(self):
        """
        Employee transitions from CP200 to CP302 in Oct 2025
        Setup history
        Jan 2024 - Sep 2025: CP200
        Oct 2025 - ...: CP302
        """
        emp = self.create_employee({
            'name': 'Transition Inverse Emp',
            'l10n_be_joint_committee_id': self.cp200.id,
            'contract_date_start': date(2024, 1, 1),
            'contract_date_end': date(2025, 9, 30),
        })

        version_cp302 = emp.create_version({
            'date_version': date(2025, 10, 1),
            'contract_date_start': date(2025, 10, 1),
            'l10n_be_joint_committee_id': self.cp302.id,
            'l10n_be_salary_scale_id': self.env.ref('l10n_be_hr_payroll.cp302_4').id,
        })

        # 1. Pay in June 2025 (CP200 month)
        # Ref period: June 2024 - May 2025
        # Full CP200
        payslip_june_25 = self.env['hr.payslip'].create({
            'employee_id': emp.id,
            'version_id': emp.version_ids[0].id,
            'date_from': date(2025, 6, 1),
            'date_to': date(2025, 6, 30),
            'company_id': self.belgian_company.id,
        })
        payslip_june_25.compute_sheet()
        line_june_25 = payslip_june_25.line_ids.filtered(lambda l: l.code == 'ECOVOUCHERS')
        self.assertTrue(line_june_25)
        self.assertEqual(line_june_25.amount, 250.0)
        payslip_june_25.action_payslip_done()

        # 2. Pay in Dec 2025 (CP302 month)
        # Ref period: Dec 2024 - Nov 2025
        # CP302 portion: Oct - Nov (61 days)
        payslip_dec = self.env['hr.payslip'].create({
            'employee_id': emp.id,
            'version_id': version_cp302.id,
            'date_from': date(2025, 12, 1),
            'date_to': date(2025, 12, 31),
            'company_id': self.belgian_company.id,
        })
        payslip_dec.compute_sheet()
        line_dec = payslip_dec.line_ids.filtered(lambda l: l.code == 'ECOVOUCHERS')
        self.assertTrue(line_dec)
        # Oct (31) + Nov (30) = 61 days
        # Expected amount: 61 / 365 * 250 = 41.78...
        self.assertAlmostEqual(line_dec.amount, 61 / 365 * 250, delta=1.0)
        payslip_dec.action_payslip_done()

        # 3. Pay in June 2026 (CP200 month)
        # Ref period: June 2025 - May 2026
        # CP200 portion: June 2025 - Sep 2025 (122 days)
        payslip_june_26 = self.env['hr.payslip'].create({
            'employee_id': emp.id,
            'version_id': version_cp302.id,
            'date_from': date(2026, 6, 1),
            'date_to': date(2026, 6, 30),
            'company_id': self.belgian_company.id,
        })
        payslip_june_26.compute_sheet()
        line_june_26 = payslip_june_26.line_ids.filtered(lambda l: l.code == 'ECOVOUCHERS')
        self.assertTrue(line_june_26)
        # 1 June 2025 to 30 Sep 2025 = 87 working days, out of the 260 the
        # calendar theoretically schedules over the reference period
        # Expected amount: 87 / 260 * 250 = 83.65...
        self.assertAlmostEqual(line_june_26.amount, 87 / 260 * 250, delta=1.0)

    def test_eco_vouchers_capped(self):
        # Employee with >100% work rate
        over_time_emp = self.create_employee({
            'name': 'Over Time Emp',
            'l10n_be_joint_committee_id': self.cp302.id,
            'contract_date_start': date(2024, 1, 1),
            'resource_calendar_id': self.env['resource.calendar'].create({
                'name': 'Overtime Calendar',
                'hours_per_week': 45.6,
                'full_time_required_hours': 38,  # 45.6 / 38.0 = 120%
            }).id,
            'l10n_be_salary_scale_id': self.env.ref('l10n_be_hr_payroll.cp302_4').id,
        })

        payslip = self.env['hr.payslip'].create({
            'employee_id': over_time_emp.id,
            'version_id': over_time_emp.version_id.id,
            'date_from': date(2025, 12, 1),
            'date_to': date(2025, 12, 31),
            'company_id': self.belgian_company.id,
        })
        payslip.compute_sheet()

        line = payslip.line_ids.filtered(lambda l: l.code == 'ECOVOUCHERS')
        self.assertTrue(line)
        # Should be exactly 250, not 1.2 * 250 = 300
        self.assertEqual(line.amount, 250.0)

    def test_eco_vouchers_individual_public_holidays(self):
        # A public holiday registered for the employee alone (a replacement day) is neither a worked nor a theoretical
        # working day, like the calendar's own: a full reference period still gets the full amount
        self.env['resource.calendar.leaves'].create([{
            'name': "Replacement public holiday",
            'calendar_id': self.employee_test.resource_calendar_id.id,
            'company_id': self.belgian_company.id,
            'resource_id': self.employee_test.resource_id.id,
            'date_from': datetime(2025, 3, day, 0, 0, 0),
            'date_to': datetime(2025, 3, day, 23, 59, 59),
            'work_entry_type_id': self.env.ref('hr_work_entry.l10n_be_work_entry_type_bank_holiday').id,
        } for day in (3, 4, 5)])
        payslip = self.env['hr.payslip'].create({
            'employee_id': self.employee_test.id,
            'version_id': self.employee_test.version_id.id,
            'date_from': date(2025, 6, 1),
            'date_to': date(2025, 6, 30),
            'company_id': self.belgian_company.id,
        })
        payslip.compute_sheet()
        line = payslip.line_ids.filtered(lambda l: l.code == 'ECOVOUCHERS')
        self.assertAlmostEqual(line.amount, 250.0, places=2)

    def test_eco_vouchers_individual_public_holidays_versions(self):
        # The public holidays registered for the employee alone leave the theoretical working days of the whole
        # reference period, whichever version they fall in: a full reference period split in versions still gets
        # the full amount
        self.env['resource.calendar.leaves'].create([{
            'name': "Public holiday",
            'calendar_id': self.employee_test.resource_calendar_id.id,
            'company_id': self.belgian_company.id,
            'resource_id': self.employee_test.resource_id.id,
            'date_from': datetime(day.year, day.month, day.day, 0, 0, 0),
            'date_to': datetime(day.year, day.month, day.day, 23, 59, 59),
            'work_entry_type_id': self.env.ref('hr_work_entry.l10n_be_work_entry_type_bank_holiday').id,
        } for day in (date(2025, 4, 21), date(2025, 5, 1), date(2025, 5, 29))])
        version = self.employee_test.create_version({'date_version': date(2025, 1, 1)})
        payslip = self.env['hr.payslip'].create({
            'employee_id': self.employee_test.id,
            'version_id': version.id,
            'date_from': date(2025, 6, 1),
            'date_to': date(2025, 6, 30),
            'company_id': self.belgian_company.id,
        })
        payslip.compute_sheet()
        line = payslip.line_ids.filtered(lambda l: l.code == 'ECOVOUCHERS')
        self.assertAlmostEqual(line.amount, 250.0, places=2)

    def test_eco_vouchers_partially_worked_days(self):
        # A day partly worked stays a working day: two hours of a reintegration journey (122.04, unpaid) on ten days
        # take none of them off the reference period, a whole day of it does
        self.env['resource.calendar.leaves'].create([{
            'name': "Reintegration journey",
            'calendar_id': self.employee_test.resource_calendar_id.id,
            'company_id': self.belgian_company.id,
            'resource_id': self.employee_test.resource_id.id,
            'date_from': date_from,
            'date_to': date_to,
            'work_entry_type_id': self.env.ref('hr_work_entry.l10n_be_work_entry_type_partial_incapacity').id,
        } for date_from, date_to in [
            (datetime(2025, 3, day, 12, 0, 0), datetime(2025, 3, day, 14, 0, 0)) for day in (3, 4, 5, 6, 7, 10, 11, 12, 13, 14)
        ] + [(datetime(2025, 3, 17, 0, 0, 0), datetime(2025, 3, 17, 23, 59, 59))]])
        payslip = self.env['hr.payslip'].create({
            'employee_id': self.employee_test.id,
            'version_id': self.employee_test.version_id.id,
            'date_from': date(2025, 6, 1),
            'date_to': date(2025, 6, 30),
            'company_id': self.belgian_company.id,
        })
        payslip.compute_sheet()
        line = payslip.line_ids.filtered(lambda l: l.code == 'ECOVOUCHERS')
        self.assertAlmostEqual(line.amount, 259 / 260 * 250, places=2)

    def test_eco_vouchers_cp302_student(self):
        # The Horeca agreement leaves out the students' contracts on the solidarity contribution
        student = self.create_employee({
            'name': 'CP302 Student',
            'l10n_be_joint_committee_id': self.cp302.id,
            'contract_date_start': date(2024, 1, 1),
            'l10n_be_dimona_category': 'stu',
            'l10n_be_salary_scale_id': self.env.ref('l10n_be_hr_payroll.cp302_4').id,
        })
        payslip = self.env['hr.payslip'].create({
            'employee_id': student.id,
            'version_id': student.version_id.id,
            'date_from': date(2025, 12, 1),
            'date_to': date(2025, 12, 31),
            'company_id': self.belgian_company.id,
        })
        payslip.compute_sheet()
        line = payslip.line_ids.filtered(lambda l: l.code == 'ECOVOUCHERS')
        self.assertFalse(line.amount if line else 0.0)

    def test_eco_vouchers_cp302_flexi(self):
        # The Horeca agreement grants the flexi-jobs too, on their days of work: 250 EUR / 260 per day
        flexi = self.create_employee({
            'name': 'CP302 Flexi',
            'l10n_be_joint_committee_id': self.cp302.id,
            'contract_date_start': date(2025, 10, 1),
            'contract_date_end': date(2025, 12, 31),
            'l10n_be_dimona_category': 'flx',
            'l10n_be_salary_scale_id': self.env.ref('l10n_be_hr_payroll.cp302_4').id,
        })
        payslip = self.env['hr.payslip'].create({
            'employee_id': flexi.id,
            'version_id': flexi.version_id.id,
            'date_from': date(2025, 12, 1),
            'date_to': date(2025, 12, 31),
            'company_id': self.belgian_company.id,
        })
        payslip.compute_sheet()
        line = payslip.line_ids.filtered(lambda l: l.code == 'ECOVOUCHERS')
        # 1 October - 30 November 2025: 43 working days
        self.assertAlmostEqual(line.amount, 250 * 43 / 260, places=2)

    def test_eco_vouchers_cp302_six_days_reference(self):
        # The divisor is 312 when the full-time workers work 6 days a week (CCT 302 eco-vouchers), whatever the
        # schedule of the flexi-job (Partena simulation SSBAEC: 250 x 133 / 312 = 106.57)
        flexi = self.create_employee({
            'name': 'CP302 Flexi 6 days',
            'l10n_be_joint_committee_id': self.cp302.id,
            'contract_date_start': date(2025, 10, 1),
            'contract_date_end': date(2025, 12, 31),
            'l10n_be_dimona_category': 'flx',
            'l10n_be_salary_scale_id': self.env.ref('l10n_be_hr_payroll.cp302_4').id,
        })
        six_days = self.env['resource.calendar'].create({
            'name': "Full time 38h, 6 days",
            'company_id': self.belgian_company.id,
            'hours_per_week': 38,
            'full_time_required_hours': 38,
            'attendance_ids': [(5, 0, 0)] + [(0, 0, {
                'dayofweek': str(day), 'hour_from': 8.0, 'hour_to': 14.3333,
            }) for day in range(6)],
        })
        self.assertEqual(six_days.days_per_week, 6)
        flexi.version_id.resource_calendar_id = flexi.version_id.resource_calendar_id.copy({
            'reference_calendar_id': six_days.id,
        })
        payslip = self.env['hr.payslip'].create({
            'employee_id': flexi.id,
            'version_id': flexi.version_id.id,
            'date_from': date(2025, 12, 1),
            'date_to': date(2025, 12, 31),
            'company_id': self.belgian_company.id,
        })
        payslip.compute_sheet()
        line = payslip.line_ids.filtered(lambda l: l.code == 'ECOVOUCHERS')
        # the 43 days worked from 1 October to 30 November 2025 over 312
        self.assertAlmostEqual(line.amount, 250 * 43 / 312, places=2)

    def test_eco_vouchers_cp200_student(self):
        student = self.create_employee({
            'name': 'CP200 Student',
            'contract_date_start': date(2024, 1, 1),
            'l10n_be_joint_committee_id': self.cp200.id,
            'l10n_be_dimona_category': 'stu',
        })
        payslip = self.env['hr.payslip'].create({
            'employee_id': student.id,
            'version_id': student.version_id.id,
            'date_from': date(2025, 6, 1),
            'date_to': date(2025, 6, 30),
            'company_id': self.belgian_company.id,
        })
        payslip.compute_sheet()
        self.assertFalse(payslip.line_ids.filtered(lambda line: line.code == 'ECOVOUCHERS'))

    def test_eco_vouchers_full_amount_cap(self):
        # A version planned day by day only schedules its own days: worked in full, it counts for the whole of its
        # calendar's reference period, and with the version before it the sum would pass the full amount (0.5 + 1 of
        # 250); one reference period never grants more than the full amount
        emp = self.create_employee({
            'name': 'Planned CP200',
            'l10n_be_joint_committee_id': self.cp200.id,
            'contract_date_start': date(2024, 1, 1),
        })
        attendance = self.env.ref('hr_work_entry.be_work_entry_type_attendance')
        planned = self.env['resource.calendar'].create({
            'name': "Planned day by day",
            'company_id': self.belgian_company.id,
            'calendar_type': 'variable',
            'hours_per_week': 38,
            'full_time_required_hours': 38,
            'attendance_ids': [(5, 0, 0)] + [(0, 0, {
                'date': day,
                'hour_from': 8.0,
                'hour_to': 15.6,
                'work_entry_type_id': attendance.id,
            }) for day in (date(2024, 12, 1) + relativedelta(days=offset) for offset in range(182)) if day.weekday() < 5],
        })
        emp.version_id.copy({'date_version': date(2024, 12, 1), 'resource_calendar_id': planned.id})
        payslip = self.env['hr.payslip'].create({
            'employee_id': emp.id,
            'version_id': emp.version_id.id,
            'date_from': date(2025, 6, 1),
            'date_to': date(2025, 6, 30),
            'company_id': self.belgian_company.id,
        })
        payslip.compute_sheet()
        line = payslip.line_ids.filtered(lambda l: l.code == 'ECOVOUCHERS')
        self.assertTrue(line)
        self.assertLessEqual(line.amount, 250.0)

    def test_eco_vouchers_departing_employee(self):
        """
        Employee (CP200, pays in June) leaves in March. Their last payslip is in March, which is not the normal
        JC month, but eco vouchers rule triggers since they have departure_date falls within the payslip period.
        """
        emp = self.create_employee({
            'name': 'Departing CP200 Emp',
            'l10n_be_joint_committee_id': self.cp200.id,
            'contract_date_start': date(2024, 1, 1),
            'contract_date_end': date(2025, 3, 31),
        })
        emp.departure_date = date(2025, 3, 31)

        payslip = self.env['hr.payslip'].create({
            'employee_id': emp.id,
            'version_id': emp.version_id.id,
            'date_from': date(2025, 3, 1),
            'date_to': date(2025, 3, 31),
            'company_id': self.belgian_company.id,
        })
        payslip.compute_sheet()

        line = payslip.line_ids.filtered(lambda l: l.code == 'ECOVOUCHERS')
        self.assertTrue(line, "Eco Vouchers should be paid on the last payslip for a departing employee")
        # Ref period: June 2024 - May 2025 (CP200)
        # Worked: June 1, 2024 to Mar 31, 2025 = 216 working days, out of the 260
        # the calendar theoretically schedules over the reference period
        # Expected amount: 216 / 260 * 250 = 207.69...
        self.assertAlmostEqual(line.amount, 216 / 260 * 250, delta=1.0)

    def test_eco_vouchers_other_company_public_holiday(self):
        # A public holiday of another company of the database (here on a Monday of the reference period) is not one of
        # the payslip's company: the theoretical working days stay 260
        other_company = self.env['res.company'].create({'name': 'Other Country Company'})
        self.env['resource.calendar.leaves'].create({
            'name': "Other country's public holiday",
            'company_id': other_company.id,
            'date_from': datetime(2024, 9, 2, 0, 0, 0),
            'date_to': datetime(2024, 9, 2, 23, 59, 59),
        })
        emp = self.create_employee({
            'name': 'Departing CP200 Emp',
            'l10n_be_joint_committee_id': self.cp200.id,
            'contract_date_start': date(2024, 1, 1),
            'contract_date_end': date(2025, 3, 31),
        })
        emp.departure_date = date(2025, 3, 31)
        payslip = self.env['hr.payslip'].create({
            'employee_id': emp.id,
            'version_id': emp.version_id.id,
            'date_from': date(2025, 3, 1),
            'date_to': date(2025, 3, 31),
            'company_id': self.belgian_company.id,
        })
        payslip.compute_sheet()
        line = payslip.line_ids.filtered(lambda l: l.code == 'ECOVOUCHERS')
        self.assertAlmostEqual(line.amount, 216 / 260 * 250, places=2)

    def test_eco_vouchers_departing_no_double_pay(self):
        """
        Departing employee whose last payslip is in June (the normal CP200 month).
        Eco-vouchers should only be paid once
        """
        emp = self.create_employee({
            'name': 'Departing CP200 Emp June',
            'l10n_be_joint_committee_id': self.cp200.id,
            'contract_date_start': date(2024, 1, 1),
            'contract_date_end': date(2025, 6, 15),
        })
        emp.departure_date = date(2025, 6, 15)

        # First payslip: paid and validated
        payslip1 = self.env['hr.payslip'].create({
            'employee_id': emp.id,
            'version_id': emp.version_id.id,
            'date_from': date(2025, 6, 1),
            'date_to': date(2025, 6, 15),
            'company_id': self.belgian_company.id,
        })
        payslip1.compute_sheet()
        payslip1.action_payslip_done()
        self.assertTrue(payslip1.line_ids.filtered(lambda l: l.code == 'ECOVOUCHERS'))

        # Second payslip in the same month — should NOT pay again
        payslip2 = self.env['hr.payslip'].create({
            'employee_id': emp.id,
            'version_id': emp.version_id.id,
            'date_from': date(2025, 6, 16),
            'date_to': date(2025, 6, 30),
            'company_id': self.belgian_company.id,
        })
        payslip2.compute_sheet()
        self.assertFalse(
            payslip2.line_ids.filtered(lambda l: l.code == 'ECOVOUCHERS'),
            "Should not pay eco-vouchers twice in the same month"
        )

    def test_eco_vouchers_wizard_batch_id(self):
        """
        The wizard can be opened from a payslip batch
        (action_l10n_be_eco_vouchers passes 'batch_id' in the context).
        In that case, only the ECOVOUCHERS lines of payslips belonging to that
        batch should be listed, even if they are still in draft state.
        Outside of that context, the wizard keeps its normal company/year-wide
        behaviour and only considers validated/paid payslips.
        """
        batch = self.env['hr.payslip.run'].create({
            'name': 'Batch',
            'date_start': date(2025, 6, 1),
            'date_end': date(2025, 6, 30),
            'company_id': self.belgian_company.id,
            'structure_id': self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_salary').id,
        })

        # Payslip inside the batch, left in draft state
        batch_payslip = self.env['hr.payslip'].create({
            'name': 'June Payslip (Batch)',
            'employee_id': self.employee_test.id,
            'version_id': self.employee_test.version_id.id,
            'date_from': date(2025, 6, 1),
            'date_to': date(2025, 6, 30),
            'company_id': self.belgian_company.id,
            'payslip_run_id': batch.id,
        })
        batch_payslip.compute_sheet()
        self.assertTrue(
            batch_payslip.line_ids.filtered(lambda l: l.code == 'ECOVOUCHERS'),
            "Eco Voucher line should be present on the batch payslip",
        )

        # Payslip of another employee, validated, but not part of the batch
        other_emp = self.create_employee({
            'name': 'Other Employee',
            'l10n_be_joint_committee_id': self.cp200.id,
            'contract_date_start': date(2023, 1, 1),
        })
        other_payslip = self.env['hr.payslip'].create({
            'name': 'June Payslip Other',
            'employee_id': other_emp.id,
            'version_id': other_emp.version_id.id,
            'date_from': date(2025, 6, 1),
            'date_to': date(2025, 6, 30),
            'company_id': self.belgian_company.id,
        })
        other_payslip.compute_sheet()
        other_payslip.action_payslip_done()

        # Without batch_id: normal year/company search, only validated/paid slips count
        wizard_default = self.env['l10n.be.eco.vouchers.wizard'].with_company(self.belgian_company).create({
            'company_id': self.belgian_company.id,
            'reference_year': '2025',
        })
        self.assertEqual(
            wizard_default.line_ids.employee_id, other_emp,
            "Without a batch context, only the validated payslip's employee should be listed",
        )

        # With batch_id: only the batch's slip counts, regardless of its (draft) state
        wizard_batch = self.env['l10n.be.eco.vouchers.wizard'].with_company(self.belgian_company).with_context(
            batch_id=batch.id
        ).create({
            'company_id': self.belgian_company.id,
            'reference_year': '2025',
        })
        self.assertEqual(
            wizard_batch.line_ids.employee_id, self.employee_test,
            "With a batch context, only employees from that batch's payslips should be listed",
        )

    def test_eco_vouchers_wizard_one_line_per_employee(self):
        # The wizard lists the eco vouchers to order per employee: a refunded payslip cancels its
        # eco vouchers, and the cancelled payslips of a batch are ignored.
        payslip = self.env['hr.payslip'].create({
            'employee_id': self.employee_test.id,
            'version_id': self.employee_test.version_id.id,
            'date_from': date(2025, 6, 1),
            'date_to': date(2025, 6, 30),
            'company_id': self.belgian_company.id,
        })
        payslip.compute_sheet()
        payslip.action_payslip_done()
        self.assertEqual(payslip.line_ids.filtered(lambda l: l.code == 'ECOVOUCHERS').total, 250)
        payslip.refund_sheet()

        other_emp = self.create_employee({
            'name': 'Other Employee',
            'l10n_be_joint_committee_id': self.cp200.id,
            'contract_date_start': date(2023, 1, 1),
        })
        other_payslips = self.env['hr.payslip'].create([{
            'name': 'June Payslip Other %s' % i,
            'employee_id': other_emp.id,
            'version_id': other_emp.version_id.id,
            'date_from': date(2025, 6, 1),
            'date_to': date(2025, 6, 30),
            'company_id': self.belgian_company.id,
        } for i in range(2)])
        other_payslips.compute_sheet()
        other_payslips.action_payslip_done()
        other_amount = sum(other_payslips.line_ids.filtered(lambda l: l.code == 'ECOVOUCHERS').mapped('total'))

        wizard = self.env['l10n.be.eco.vouchers.wizard'].with_company(self.belgian_company).create({
            'company_id': self.belgian_company.id,
            'reference_year': '2025',
        })
        self.assertRecordValues(wizard.line_ids, [{'employee_id': other_emp.id, 'amount': other_amount}])

        batch = self.env['hr.payslip.run'].create({
            'name': 'Batch',
            'date_start': date(2025, 6, 1),
            'date_end': date(2025, 6, 30),
            'company_id': self.belgian_company.id,
            'structure_id': self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_salary').id,
        })
        batch_payslip = self.env['hr.payslip'].create({
            'name': 'June Payslip (Batch)',
            'employee_id': self.employee_test.id,
            'version_id': self.employee_test.version_id.id,
            'date_from': date(2025, 6, 1),
            'date_to': date(2025, 6, 30),
            'company_id': self.belgian_company.id,
            'payslip_run_id': batch.id,
        })
        batch_payslip.compute_sheet()
        batch_payslip.state = 'cancel'
        wizard_batch = self.env['l10n.be.eco.vouchers.wizard'].with_company(self.belgian_company).with_context(
            batch_id=batch.id
        ).create({
            'company_id': self.belgian_company.id,
            'reference_year': '2025',
        })
        self.assertFalse(wizard_batch.line_ids)

    def _eco_vouchers_payslip(self, employee, date_from, manual_amount=None, validate=True, version=None):
        """ Compute (and validate) the monthly payslip starting on date_from,
        with an eco-vouchers amount encoded manually when manual_amount is given. """
        payslip = self.env['hr.payslip'].create({
            'employee_id': employee.id,
            'version_id': (version or employee.version_id).id,
            'date_from': date_from,
            'date_to': date_from + relativedelta(day=31),
            'company_id': self.belgian_company.id,
        })
        if manual_amount is not None:
            payslip.input_line_ids = [(0, 0, {
                'salary_rule_id': self.env.ref('l10n_be_hr_payroll.cp200_employees_salary_eco_voucher').id,
                'amount': manual_amount,
            })]
        payslip.compute_sheet()
        if validate:
            payslip.action_payslip_done()
        return payslip

    def _eco_vouchers_line(self, payslip):
        return payslip.line_ids.filtered(lambda l: l.code == 'ECOVOUCHERS')

    def _payslip_pdf_html(self, payslip):
        return self.env['ir.actions.report'].with_context(lang='en_US')._render_qweb_html(
            'l10n_be_hr_payroll.report_belgium_payslip_lang', payslip.ids)[0].decode()

    def test_eco_vouchers_manual_payslip_amount(self):
        """ An amount encoded on a payslip outside of the payment month is paid as is. """
        payslip = self._eco_vouchers_payslip(self.employee_test, date(2025, 2, 1), manual_amount=150)
        line = self._eco_vouchers_line(payslip)
        self.assertEqual(line.total, 150)
        self.assertIn("entered manually", line.explanation)
        html = self._payslip_pdf_html(payslip)
        self.assertIn('id="employee_eco_vouchers"', html)
        self.assertIn("<span>150.0</span>€", html, "The PDF header shows the encoded amount")

    def test_eco_vouchers_manual_payslip_amount_not_paid_not_in_pdf(self):
        """ The PDF header only shows the eco-vouchers paid by the payslip: nothing for a refund, nor for an amount
        encoded under a joint committee without eco-vouchers. """
        february_payslip = self._eco_vouchers_payslip(self.employee_test, date(2025, 2, 1), manual_amount=150)
        february_payslip.refund_sheet()
        refund = self.env['hr.payslip'].search([('origin_payslip_id', '=', february_payslip.id)])
        self.assertEqual(self._eco_vouchers_line(refund).total, -150)
        self.assertNotIn('id="employee_eco_vouchers"', self._payslip_pdf_html(refund))

        emp = self.create_employee({
            'name': 'Manual Out Of Scope Emp',
            'l10n_be_joint_committee_id': self.env.ref('l10n_be_hr_payroll.l10n_be_joint_committee_124').id,
            'contract_date_start': date(2024, 1, 1),
        })
        payslip = self._eco_vouchers_payslip(emp, date(2025, 2, 1), manual_amount=150)
        self.assertFalse(self._eco_vouchers_line(payslip))
        self.assertNotIn('id="employee_eco_vouchers"', self._payslip_pdf_html(payslip))

    def test_eco_vouchers_manual_payslip_amounts_same_payslip(self):
        """ Two amounts encoded on the same payslip are each paid once, and both are deducted in June. """
        payslip = self.env['hr.payslip'].create({
            'employee_id': self.employee_test.id,
            'version_id': self.employee_test.version_id.id,
            'date_from': date(2025, 2, 1),
            'date_to': date(2025, 2, 28),
            'company_id': self.belgian_company.id,
            'input_line_ids': [(0, 0, {
                'salary_rule_id': self.env.ref('l10n_be_hr_payroll.cp200_employees_salary_eco_voucher').id,
                'amount': amount,
            }) for amount in (100, 50)],
        })
        payslip.compute_sheet()
        payslip.action_payslip_done()
        self.assertEqual(sorted(self._eco_vouchers_line(payslip).mapped('total')), [50, 100])
        self.assertIn("<span>150.0</span>€", self._payslip_pdf_html(payslip),
                      "The PDF header shows the sum of the encoded amounts")

        june_line = self._eco_vouchers_line(self._eco_vouchers_payslip(self.employee_test, date(2025, 6, 1)))
        self.assertAlmostEqual(june_line.total, 250 - 150, places=2)

    def test_eco_vouchers_manual_payslip_amount_deducted(self):
        """ Entitled to 250€ in June, 150€ encoded in February: 250 - 150 = 100€ are paid in June. """
        self._eco_vouchers_payslip(self.employee_test, date(2025, 2, 1), manual_amount=150)

        june_line = self._eco_vouchers_line(self._eco_vouchers_payslip(self.employee_test, date(2025, 6, 1)))
        self.assertAlmostEqual(june_line.total, 100, places=2)
        self.assertIn("after subtracting 150.0€", june_line.explanation)

    def test_eco_vouchers_manual_payslip_amount_above_entitlement(self):
        """ Entitled to 250€ in June, 260€ encoded in February: nothing (not -10€) is paid in June. """
        self._eco_vouchers_payslip(self.employee_test, date(2025, 2, 1), manual_amount=260)

        june_payslip = self._eco_vouchers_payslip(self.employee_test, date(2025, 6, 1))
        self.assertEqual(sum(self._eco_vouchers_line(june_payslip).mapped('total')), 0)

    def test_eco_vouchers_manual_payslip_amounts_summed(self):
        """ Every validated payslip of the cycle with an encoded amount is deducted, a draft one is not. """
        self._eco_vouchers_payslip(self.employee_test, date(2025, 2, 1), manual_amount=100)
        self._eco_vouchers_payslip(self.employee_test, date(2025, 3, 1), manual_amount=70, validate=False)
        self._eco_vouchers_payslip(self.employee_test, date(2025, 4, 1), manual_amount=50)

        june_line = self._eco_vouchers_line(self._eco_vouchers_payslip(self.employee_test, date(2025, 6, 1)))
        self.assertAlmostEqual(june_line.total, 250 - 100 - 50, places=2)

    def test_eco_vouchers_manual_payslip_amount_in_payment_month(self):
        """ An amount encoded on the payslip of the payment month replaces the computed one. """
        self._eco_vouchers_payslip(self.employee_test, date(2025, 2, 1), manual_amount=100)

        june_line = self._eco_vouchers_line(self._eco_vouchers_payslip(self.employee_test, date(2025, 6, 1), manual_amount=80))
        self.assertEqual(june_line.total, 80, "The encoded amount is paid as is, without deduction")

    def test_eco_vouchers_previous_cycle_not_deducted(self):
        """ The amounts of the previous cycle, computed or encoded on its payment month, are not deducted: only the
        amounts encoded since the month following the previous payment month are. """
        self._eco_vouchers_payslip(self.employee_test, date(2025, 6, 1))
        june_2026_line = self._eco_vouchers_line(self._eco_vouchers_payslip(self.employee_test, date(2026, 6, 1)))
        self.assertEqual(june_2026_line.total, 250, "The computed amount of June 2025 belongs to the previous cycle")

        other_emp = self.create_employee({
            'name': 'Manual Previous Cycle Emp',
            'l10n_be_joint_committee_id': self.cp200.id,
            'contract_date_start': date(2023, 1, 1),
        })
        self._eco_vouchers_payslip(other_emp, date(2025, 6, 1), manual_amount=100)
        self._eco_vouchers_payslip(other_emp, date(2025, 7, 1), manual_amount=40)
        june_2026_line = self._eco_vouchers_line(self._eco_vouchers_payslip(other_emp, date(2026, 6, 1)))
        self.assertAlmostEqual(june_2026_line.total, 250 - 40, places=2,
                               msg="Only the amount encoded in July 2025 belongs to the June 2026 cycle")

    def test_eco_vouchers_manual_payslip_amount_departing_employee(self):
        """ A departing employee gets their prorated amount minus what was encoded earlier in the cycle. """
        emp = self.create_employee({
            'name': 'Departing Manual Emp',
            'l10n_be_joint_committee_id': self.cp200.id,
            'contract_date_start': date(2024, 1, 1),
            'contract_date_end': date(2025, 3, 31),
        })
        emp.departure_date = date(2025, 3, 31)
        self._eco_vouchers_payslip(emp, date(2025, 2, 1), manual_amount=50)

        march_line = self._eco_vouchers_line(self._eco_vouchers_payslip(emp, date(2025, 3, 1)))
        # Ref period: June 2024 - May 2025 (CP200), worked until 31 March 2025 (see test_eco_vouchers_departing_employee)
        self.assertAlmostEqual(march_line.total, 216 / 260 * 250 - 50, delta=1.0)

    def test_eco_vouchers_manual_payslip_amount_refunded(self):
        """ A refunded payslip cancels its encoded amount, which is no longer deducted. """
        february_payslip = self._eco_vouchers_payslip(self.employee_test, date(2025, 2, 1), manual_amount=150)
        february_payslip.refund_sheet()

        june_line = self._eco_vouchers_line(self._eco_vouchers_payslip(self.employee_test, date(2025, 6, 1)))
        self.assertAlmostEqual(june_line.total, 250, places=2)

    def test_eco_vouchers_manual_payslip_amount_per_joint_committee(self):
        """ An amount encoded under a joint committee is only deducted from that joint committee's eco-vouchers.
        Same history as test_eco_vouchers_transition_1: CP302 until September 2025, CP200 from October 2025. """
        emp = self.create_employee({
            'name': 'Transition Manual Emp',
            'l10n_be_joint_committee_id': self.cp302.id,
            'contract_date_start': date(2024, 1, 1),
            'contract_date_end': date(2025, 9, 30),
            'l10n_be_salary_scale_id': self.env.ref('l10n_be_hr_payroll.cp302_4').id,
        })
        version_cp302 = emp.version_id
        version_cp200 = emp.create_version({
            'date_version': date(2025, 10, 1),
            'contract_date_start': date(2025, 10, 1),
            'l10n_be_joint_committee_id': self.cp200.id,
        })

        # 100€ encoded in August 2025, under CP302
        self._eco_vouchers_payslip(emp, date(2025, 8, 1), manual_amount=100, version=version_cp302)

        dec_line = self._eco_vouchers_line(self._eco_vouchers_payslip(emp, date(2025, 12, 1), version=version_cp200))
        self.assertAlmostEqual(dec_line.total, 304 / 365 * 250 - 100, delta=1.0,
                               msg="The CP302 eco-vouchers are reduced by the amount encoded under CP302")

        june_line = self._eco_vouchers_line(self._eco_vouchers_payslip(emp, date(2026, 6, 1), version=version_cp200))
        self.assertAlmostEqual(june_line.total, 173 / 260 * 250, delta=1.0,
                               msg="The CP200 eco-vouchers are not reduced by the amount encoded under CP302")

    def test_eco_vouchers_manual_payslip_amount_departing_after_payment_month(self):
        """ An amount encoded before the payment month belongs to that payment's cycle: when the employee leaves
        later in the year, it is not deducted a second time from the eco-vouchers of the new cycle. """
        def departing_employee(name):
            emp = self.create_employee({
                'name': name,
                'l10n_be_joint_committee_id': self.cp200.id,
                'contract_date_start': date(2024, 1, 1),
                'contract_date_end': date(2025, 12, 31),
            })
            emp.departure_date = date(2025, 12, 31)
            return emp

        emp = departing_employee('Departing Manual Emp')
        self._eco_vouchers_payslip(emp, date(2025, 2, 1), manual_amount=150)
        june_line = self._eco_vouchers_line(self._eco_vouchers_payslip(emp, date(2025, 6, 1)))
        self.assertAlmostEqual(june_line.total, 250 - 150, places=2)

        # Cycle June 2025 - May 2026, worked until December: the same amount as without any encoded amount
        dec_line = self._eco_vouchers_line(self._eco_vouchers_payslip(emp, date(2025, 12, 1)))
        reference_line = self._eco_vouchers_line(
            self._eco_vouchers_payslip(departing_employee('Departing Reference Emp'), date(2025, 12, 1)))
        self.assertTrue(reference_line.total)
        self.assertAlmostEqual(dec_line.total, reference_line.total, places=2)
