from datetime import date, datetime
from dateutil.relativedelta import relativedelta
from freezegun import freeze_time
from unittest.mock import patch

from odoo.tests import tagged
from odoo import Command
from odoo.addons.l10n_be_hr_payroll.models.utils import xml_str_to_dict

from .common import TestPayrollCommon


@tagged('post_install_l10n', 'post_install', '-at_install')
class TestDecemberRegularization(TestPayrollCommon):

    _minimal_payroll_setup = True

    @classmethod
    def _create_and_validate_payslip(cls, employee, version, date_from, date_to):
        """ Helper to create a payslip, compute it and validate it."""
        payslip = cls.env['hr.payslip'].create({
            'name': f"Payslip {date_from.strftime('%Y-%m')}",
            'employee_id': employee.id,
            'version_id': version.id,
            'date_from': date_from,
            'date_to': date_to,
        })
        payslip.compute_sheet()
        payslip.action_payslip_done()
        return payslip

    @classmethod
    def _get_month_dates(cls, year, month):
        date_from = date(year, month, 1)
        date_to = date_from + relativedelta(months=1, days=-1)
        return date_from, date_to

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        be_attendance_type = cls.env.ref('hr_work_entry.be_work_entry_type_attendance')
        cls.half_time_resource_calendar = cls.env['resource.calendar'].create({
            'name': 'My Test Calendar',
            'company_id': cls.belgian_company.id,
            'hours_per_day': 3.8,
            'hours_per_week': 19,
            'full_time_required_hours': 38,
            'attendance_ids': [
                (0, 0, {'dayofweek': '0', 'hour_from': 8, 'hour_to': 12, 'work_entry_type_id': be_attendance_type.id}),
                (0, 0, {'dayofweek': '1', 'hour_from': 8, 'hour_to': 12, 'work_entry_type_id': be_attendance_type.id}),
                (0, 0, {'dayofweek': '2', 'hour_from': 8, 'hour_to': 12, 'work_entry_type_id': be_attendance_type.id}),
                (0, 0, {'dayofweek': '3', 'hour_from': 8, 'hour_to': 12, 'work_entry_type_id': be_attendance_type.id}),
                (0, 0, {'dayofweek': '4', 'hour_from': 8, 'hour_to': 11, 'work_entry_type_id': be_attendance_type.id})
            ]
        })
        cls.paid_time_off_type = cls.env.ref('hr_work_entry.be_work_entry_type_legal_leave')
        cls.sick_time_off_type = cls.env.ref('hr_work_entry.l10n_be_work_entry_type_common_law_illness_after_legal_period')
        cls.structure_holidays_n1 = cls.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_departure_n1_holidays')

        """ Employee 1 data (full time -> halftime) """
        cls.employee_1 = cls.env['hr.employee'].create({
            'name': 'Test Employee 1',
            'company_id': cls.belgian_company.id,
            'l10n_be_joint_committee_id': cls.env.ref('l10n_be_hr_payroll.l10n_be_joint_committee_200').id,
            'niss': '85073003328',
        })
        # force the Annual CP200 sectorial bonus to 0 -> to not influence the calculation of the regularization
        cls.employee_1.version_id.l10n_be_sectorial_bonus_compensatory_amount = cls.env['hr.rule.parameter']._get_parameter_from_code(
                                                                                        'l10n_be_sectorial_bonus', date.today(),
                                                                                        ) + 100

        cls.version_2024_empl_1 = cls.employee_1.create_version({
            'date_version': date(2024, 1, 1),
            'contract_date_start': date(2024, 1, 1),
            'wage': 3000,
            'resource_calendar_id': cls.resource_calendar.id,
        })
        cls.version_2025_empl_1 = cls.employee_1.create_version({
            'date_version': date(2025, 1, 1),
            'wage': 2000,
            'resource_calendar_id': cls.half_time_resource_calendar.id,  # 50%
        })

        cls.env['hr.leave.allocation'].create({
            'work_entry_type_id': cls.paid_time_off_type.id,
            'number_of_days': 20,
            'employee_id': cls.employee_1.id,
            'date_from': date(2025, 1, 1),
            'date_to': date(2025, 12, 31),
        }).action_approve()

        cls.env['hr.leave'].create({
            'work_entry_type_id': cls.paid_time_off_type.id,
            'date_from': datetime(2025, 8, 4, 1, 0, 0),
            'date_to': datetime(2025, 8, 27, 23, 0, 0),
            'request_date_from': datetime(2025, 8, 4, 1, 0, 0),
            'request_date_to': datetime(2025, 8, 27, 23, 0, 0),
            'number_of_days': 18,
            'employee_id': cls.employee_1.id,
        }).action_approve()

        cls.october_leave = cls.env['hr.leave'].create({
            'work_entry_type_id': cls.paid_time_off_type.id,
            'date_from': datetime(2025, 10, 2, 1, 0, 0),
            'date_to': datetime(2025, 10, 3, 23, 0, 0),
            'request_date_from': datetime(2025, 10, 2, 1, 0, 0),
            'request_date_to': datetime(2025, 10, 3, 23, 0, 0),
            'number_of_days': 2,
            'employee_id': cls.employee_1.id,
        })
        cls.october_leave.action_approve()

        # Monthly payslips (payslips for Oct - Dec 2025 will be created in tests)
        for month in range(1, 13):
            date_from, date_to = cls._get_month_dates(2024, month)
            cls._create_and_validate_payslip(
                cls.employee_1,
                cls.version_2024_empl_1,
                date_from,
                date_to
            )
        for month in range(1, 10):
            date_from, date_to = cls._get_month_dates(2025, month)
            cls._create_and_validate_payslip(
                cls.employee_1,
                cls.version_2025_empl_1,
                date_from,
                date_to
            )
        # Double Holiday payslip in June 2025
        june_double_2025_payslip_emp_1 = cls.env['hr.payslip'].create({
            'name': 'June 2025 - Double Holiday Payslip',
            'version_id': cls.version_2025_empl_1.id,
            'date_from': datetime(2025, 6, 1),
            'date_to': datetime(2025, 6, 30),
            'employee_id': cls.employee_1.id,
            'struct_id': cls.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_double_holiday').id
        })
        june_double_2025_payslip_emp_1.compute_sheet()
        june_double_2025_payslip_emp_1.action_payslip_done()

        """ Employee 2 data (salary raise scenario) """
        cls.employee_2 = cls.env['hr.employee'].create({
            'name': 'Test Employee 2',
            'company_id': cls.belgian_company.id,
            'date_version': date(2024, 1, 1),
            'contract_date_start': date(2024, 1, 1),
            'wage': 3000,
            'resource_calendar_id': cls.resource_calendar.id,
            'l10n_be_joint_committee_id': cls.env.ref('l10n_be_hr_payroll.l10n_be_joint_committee_200').id,
            'niss': '90010100123',
        })
        cls.version_2024_empl_2 = cls.employee_2.version_id
        cls.version_2025_empl_2 = cls.employee_2.create_version({
            'date_version': date(2025, 7, 1),
            'wage': 4000,
            'resource_calendar_id': cls.resource_calendar.id,
        })

        cls.env['hr.leave.allocation'].create({
            'work_entry_type_id': cls.paid_time_off_type.id,
            'number_of_days': 20,
            'employee_id': cls.employee_2.id,
            'date_from': date(2025, 1, 1),
            'date_to': date(2025, 12, 31),
        }).action_approve()

        cls.env['hr.leave'].create([
            {
                'work_entry_type_id': cls.paid_time_off_type.id,
                'date_from': datetime(2025, 3, 4, 1, 0, 0),
                'date_to': datetime(2025, 3, 10, 23, 0, 0),
                'request_date_from': datetime(2025, 3, 4, 1, 0, 0),
                'request_date_to': datetime(2025, 3, 10, 23, 0, 0),
                'number_of_days': 5,
                'employee_id': cls.employee_2.id,
            },
            {
                'work_entry_type_id': cls.paid_time_off_type.id,
                'date_from': datetime(2025, 8, 4, 1, 0, 0),
                'date_to': datetime(2025, 8, 15, 23, 0, 0),
                'request_date_from': datetime(2025, 8, 4, 1, 0, 0),
                'request_date_to': datetime(2025, 8, 15, 23, 0, 0),
                'number_of_days': 10,
                'employee_id': cls.employee_2.id,
            },
            {
                'work_entry_type_id': cls.paid_time_off_type.id,
                'date_from': datetime(2025, 10, 4, 1, 0, 0),
                'date_to': datetime(2025, 10, 10, 23, 0, 0),
                'request_date_from': datetime(2025, 10, 4, 1, 0, 0),
                'request_date_to': datetime(2025, 10, 10, 23, 0, 0),
                'number_of_days': 5,
                'employee_id': cls.employee_2.id
            }
        ]).action_approve()

        # Monthly payslips
        for month in range(1, 13):
            date_from, date_to = cls._get_month_dates(2024, month)
            cls._create_and_validate_payslip(
                cls.employee_2,
                cls.version_2024_empl_2,
                date_from,
                date_to
            )
        for month in range(1, 7):
            date_from, date_to = cls._get_month_dates(2025, month)
            cls._create_and_validate_payslip(
                cls.employee_2,
                cls.version_2024_empl_2,
                date_from,
                date_to
            )
        for month in range(7, 11):
            date_from, date_to = cls._get_month_dates(2025, month)
            cls._create_and_validate_payslip(
                cls.employee_2,
                cls.version_2025_empl_2,
                date_from,
                date_to
            )
        # Double Holiday payslip in June 2025
        june_double_2025_payslip_emp_2 = cls.env['hr.payslip'].create({
            'name': 'June 2025 - Double Holiday Payslip',
            'version_id': cls.version_2024_empl_2.id,
            'date_from': datetime(2025, 6, 1),
            'date_to': datetime(2025, 6, 30),
            'employee_id': cls.employee_2.id,
            'struct_id': cls.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_double_holiday').id
        })
        june_double_2025_payslip_emp_2.compute_sheet()
        june_double_2025_payslip_emp_2.action_payslip_done()

        # Employee 3: holiday attest + full-time to half-time + postponed legal leave
        cls.employee_3 = cls.env['hr.employee'].create({
            'name': 'Test Employee 3',
            'company_id': cls.belgian_company.id,
            'l10n_be_joint_committee_id': cls.env.ref('l10n_be_hr_payroll.l10n_be_joint_committee_200').id,
            'niss': '90010100222',
        })
        cls.employee_3.version_id.l10n_be_sectorial_bonus_compensatory_amount = cls.env['hr.rule.parameter']._get_parameter_from_code(
                                                                                        'l10n_be_sectorial_bonus', date.today(),
                                                                                        ) + 100
        # Joined us in the middle of 2024, full-time
        cls.version_2024_empl_3 = cls.employee_3.create_version({
            'date_version': date(2024, 7, 1),
            'contract_date_start': date(2024, 7, 1),
            'wage': 3000,
            'resource_calendar_id': cls.resource_calendar.id,
        })
        # Reduced working schedule to 50% in 2025
        cls.version_2025_empl_3 = cls.employee_3.create_version({
            'date_version': date(2025, 1, 1),
            'wage': 1500,
            'resource_calendar_id': cls.half_time_resource_calendar.id,
        })
        # Holiday attest from previous employer
        cls.employee_3.l10n_be_holiday_attest_ids = [
            Command.create({
                'date_from': date(2024, 1, 1),
                'date_to': date(2024, 6, 30),
                'prev_work_time_rate': 1,
                'prev_work_days_per_week': 5,
                'prev_days_earned': 10,
                'prev_simple_holiday_pay_paid': 1000,
                'prev_double_holiday_pay_paid': 0,
            }),
        ]
        cls.employee_3.l10n_be_holiday_attest_ids.leave_allocation_id._action_validate()

        # Another 10 days of 2025 holiday entitlement were earned with us in 2024.
        cls.employee_3_allocation = cls.env['hr.leave.allocation'].create({
            'work_entry_type_id': cls.paid_time_off_type.id,
            'number_of_days': 10,
            'employee_id': cls.employee_3.id,
            'date_from': date(2025, 1, 1),
            'date_to': date(2025, 12, 31),
        })
        cls.employee_3_allocation._action_validate()

        # The employee takes 8 of the 20 legal leave days during the summer
        cls.employee_3_summer_leave = cls.env['hr.leave'].create({
            'work_entry_type_id': cls.paid_time_off_type.id,
            'date_from': datetime(2025, 8, 4, 1, 0, 0),
            'date_to': datetime(2025, 8, 13, 23, 0, 0),
            'request_date_from': datetime(2025, 8, 4, 1, 0, 0),
            'request_date_to': datetime(2025, 8, 13, 23, 0, 0),
            'number_of_days': 8,
            'employee_id': cls.employee_3.id,
        })
        cls.employee_3_summer_leave.action_approve()

        # Sickness from November through December prevents the employee from taking the 12 remaining legal leave days before year-end.
        cls.employee_3_sick_leave = cls.env['hr.leave'].create({
            'work_entry_type_id': cls.sick_time_off_type.id,
            'employee_id': cls.employee_3.id,
            'request_date_from': date(2025, 11, 1),
            'request_date_to': date(2025, 12, 31),
        })
        cls.employee_3_sick_leave.action_approve()

        # Monthly payslips from July to December 2024
        for month in range(7, 13):
            date_from, date_to = cls._get_month_dates(2024, month)
            cls._create_and_validate_payslip(
                cls.employee_3,
                cls.version_2024_empl_3,
                date_from,
                date_to,
            )
        # Monthly payslips from January to October 2025
        for month in range(1, 11):
            date_from, date_to = cls._get_month_dates(2025, month)
            cls._create_and_validate_payslip(
                cls.employee_3,
                cls.version_2025_empl_3,
                date_from,
                date_to,
            )
        june_double_2025_payslip_emp_3 = cls.env['hr.payslip'].create({
            'name': 'June 2025 - Double Holiday Payslip',
            'version_id': cls.version_2025_empl_3.id,
            'date_from': datetime(2025, 6, 1),
            'date_to': datetime(2025, 6, 30),
            'employee_id': cls.employee_3.id,
            'struct_id': cls.env.ref(
                'l10n_be_hr_payroll.hr_payroll_structure_cp200_double_holiday'
            ).id,
        })
        june_double_2025_payslip_emp_3.compute_sheet()
        june_double_2025_payslip_emp_3.action_payslip_done()

    def _generate_dmfa_declaration(self, environment='S', declaration_type='original', year='2025', quarter='4', parent=None, return_declaration=False, skip_signature=True):
        dmfa = self.env['l10n_be.dmfa'].with_user(self.env.user).create({
            'name': 'TESTDMFA',
            'company_id': self.belgian_company.id,
            'year': year,
            'quarter': quarter,
            'declaration_method': 'batch',
            'declaration_type': declaration_type,
            'environment': environment,
            'parent_id': parent.id if parent else False,
        })
        with patch('time.strftime', return_value='10:00:00.000'):
            dmfa.with_context(onss_skip_signature=skip_signature).generate_declaration_xml_report()
        self.assertFalse(dmfa.error_message)
        self.assertEqual(dmfa.state, 'ready')
        if return_declaration:
            return dmfa
        return xml_str_to_dict(dmfa.xml_file.content)

    def _get_dmfa_remunerations(self, employee):
        dmfa_dict = self._generate_dmfa_declaration()
        natural_persons = dmfa_dict['DmfAOriginal']['Form']['EmployerDeclaration']['NaturalPerson']
        employee_dmfa = next(person for person in natural_persons if person['INSS'] == employee.niss)
        return {
            remuneration['RemunCode']: remuneration['RemunAmount']
            for remuneration in employee_dmfa['WorkerRecord']['Occupation']['Remun']
        }

    @freeze_time("2026-01-01")
    def test_01_december_regularization_after_switch_from_full_time_to_half_time(self):
        """
        Scenario 1: the employee worked full time during the first year with a wage of 3000
        and switched to a 50% work regime with a wage of 2000 in the second year.
        The employee accrued 20 full days of leave but, due to the 50% work schedule,
        could only take 20 half-days off during the second year.
        If the employee has not received sufficient Double Holiday Pay (7.67% of the first-year remuneration),
        the missing amount should be compensated.
        """
        for month in range(10, 12):
            date_from, date_to = self._get_month_dates(2025, month)
            self._create_and_validate_payslip(
                self.employee_1,
                self.version_2025_empl_1,
                date_from,
                date_to
            )
        december_2025_payslip = self._create_and_validate_payslip(
            self.employee_1,
            self.version_2025_empl_1,
            date_from=date(2025, 12, 1),
            date_to=date(2025, 12, 31)
        )

        # 1. Check regularization in the december payslip
        simple_december_line = december_2025_payslip.line_ids.filtered(lambda l: l.code == 'SIMPLE_DECEMBER')
        double_december_basic_line = december_2025_payslip.line_ids.filtered(lambda l: l.code == 'DOUBLE_DECEMBER_BASIC')

        self.assertTrue(simple_december_line, "The December payslip should contain SIMPLE_DECEMBER.")
        self.assertTrue(double_december_basic_line, "The December payslip should contain DOUBLE_DECEMBER_BASIC.")

        self.assertAlmostEqual(simple_december_line.total, 915.05, places=0,
                               msg="December Payslip: Simple Holiday Regularization amount mismatch")

        # 7.67% of the remuneration of 2024 (36000) - double holiday pay paid in 2025 (1840), split between
        # the double holiday pay (6.80% - 85/92 of the paid one) and the complementary one (0.87% - 7/92)
        double_december_complementary_line = december_2025_payslip.line_ids.filtered(lambda l: l.code == 'DOUBLE_DECEMBER_COMPLEMENTARY')
        self.assertAlmostEqual(double_december_basic_line.total, 748.0, places=2,
                               msg="December Payslip: Double Holiday Regularization amount mismatch")
        self.assertAlmostEqual(double_december_complementary_line.total, 173.2, places=2,
                               msg="December Payslip: Complementary Double Holiday Regularization amount mismatch")
        # only the double holiday pay bears the special ONSS contribution, not the complementary one
        dh_salary_line = december_2025_payslip.line_ids.filtered(lambda l: l.code == 'DH_SALARY')
        self.assertAlmostEqual(dh_salary_line.total, 748.0, places=2)

        # 2. Check DMFA
        empl_1_remunerations = self._get_dmfa_remunerations(self.employee_1)
        self.assertEqual(empl_1_remunerations, {'001': '00000600000', '007': '00000091505'})

        # 3. Check that holiday regularization is not computed twice if an employee leaves in December
        departure_notice = self.env['hr.employee.departure'].create({
            'employee_id': self.employee_1.id,
            'departure_reason_id': self.env.ref('hr.departure_fired').id,
            'dismissal_date': date(2025, 12, 31),
            'l10n_be_notice_respect': 'without'
        })
        departure_notice._generate_termination_holidays()
        departure_payslip_n1 = self.env['hr.payslip'].search([
            ('employee_id', '=', self.employee_1.id),
            ('struct_id', '=', self.structure_holidays_n1.id),
        ])
        for code in ['PAY_SIMPLE', 'PAY_DOUBLE', 'PAY_DOUBLE_COMPLEMENTARY']:
            total = sum(departure_payslip_n1.line_ids.filtered(lambda l: l.code == code).mapped('total'))
            self.assertAlmostEqual(total, 0.0, places=0, msg=f"Departure in December: {code} amount mismatch")

    def test_01b_december_regularization_other_joint_committee(self):
        """ The December settlement of the holiday pay concerns the employees of all the joint committees """
        (self.version_2024_empl_1 | self.version_2025_empl_1).l10n_be_joint_committee_id = self.env.ref('l10n_be_hr_payroll.l10n_be_joint_committee_220')
        self._create_and_validate_payslip(
            self.employee_1,
            self.version_2025_empl_1,
            date_from=date(2025, 11, 1),
            date_to=date(2025, 11, 30)
        )
        december_2025_payslip = self._create_and_validate_payslip(
            self.employee_1,
            self.version_2025_empl_1,
            date_from=date(2025, 12, 1),
            date_to=date(2025, 12, 31)
        )
        simple_december_line = december_2025_payslip.line_ids.filtered(lambda l: l.code == 'SIMPLE_DECEMBER')
        double_december_basic_line = december_2025_payslip.line_ids.filtered(lambda l: l.code == 'DOUBLE_DECEMBER_BASIC')
        double_december_complementary_line = december_2025_payslip.line_ids.filtered(lambda l: l.code == 'DOUBLE_DECEMBER_COMPLEMENTARY')
        self.assertAlmostEqual(simple_december_line.total, 1085.09, places=0)
        self.assertAlmostEqual(double_december_basic_line.total, 748.0, places=2)
        self.assertAlmostEqual(double_december_complementary_line.total, 173.2, places=2)

    @freeze_time("2026-01-01")
    def test_december_regularization_full_to_half_time_and_postponed_days_off(self):
        """
        Scenario 1 (like in test_01) + employee was sick in December and couldn't take 2 allocated days off because of illness.
        The employee should therefore also receive compensation for the remaining leave days.
        """
        self.october_leave.action_refuse()
        self.env['hr.leave'].create({
            'work_entry_type_id': self.sick_time_off_type.id,
            'employee_id': self.employee_1.id,
            'request_date_from': date(2025, 12, 1),
            'request_date_to': date(2025, 12, 31),
        }).action_approve()

        for month in range(10, 12):
            date_from, date_to = self._get_month_dates(2025, month)
            self._create_and_validate_payslip(
                self.employee_1,
                self.version_2025_empl_1,
                date_from,
                date_to
            )
        december_2025_payslip = self.env['hr.payslip'].create({
            'name': f"Payslip {date(2025, 12, 1).strftime('%Y-%m')}",
            'employee_id': self.employee_1.id,
            'version_id': self.version_2025_empl_1.id,
            'date_from': date(2025, 12, 1),
            'date_to': date(2025, 12, 31),
        })
        december_2025_payslip._set_input_value('PPTO1', 2)
        december_2025_payslip.compute_sheet()
        december_2025_payslip.action_payslip_done()

        # 1. Check regularization in the december payslip
        simple_december_ws_line = december_2025_payslip.line_ids.filtered(lambda l: l.code == 'SIMPLE_DEC_WS')
        simple_december_line = december_2025_payslip.line_ids.filtered(lambda l: l.code == 'SIMPLE_DECEMBER')
        double_december_basic_line = december_2025_payslip.line_ids.filtered(lambda l: l.code == 'DOUBLE_DECEMBER_BASIC')
        double_december_complementary_line = december_2025_payslip.line_ids.filtered(lambda l: l.code == 'DOUBLE_DECEMBER_COMPLEMENTARY')

        self.assertAlmostEqual(simple_december_ws_line.total, 900.47, places=0)
        self.assertAlmostEqual(simple_december_line.total, 1085.09, places=0)
        self.assertAlmostEqual(double_december_basic_line.total, 748.0, places=0)
        self.assertAlmostEqual(double_december_complementary_line.total, 173.2, places=0)

        # 2. Check dmfa
        empl_1_remunerations = self._get_dmfa_remunerations(self.employee_1)
        self.assertEqual(empl_1_remunerations, {'001': '00000400000', '015': '00000018462', '007': '00000090047'})

    @freeze_time("2026-01-01")
    def test_december_regularization_with_holiday_attest_and_postponed_leave(self):
        """
        The employee joined in July 2024 at full-time (wage 3,000) and switched to half-time in January 2025 (wage 1,500).
        His holiday attest from the previous employer for the first half of 2024 includes EUR 1,000 (simple holiday pay)
        and 10 leave days. At 50% working time the attest covers 38 hours (10 * 3.8 h), capped at EUR 500.
        He also earned 10 leave days with us.
        He takes 8 days in 2025, then sickness prevents taking the remaining 12 days before year-end.

        Simple holiday pay due is EUR 1,380.60 (3,000 * 6 * 7.67%).

        The half-time calendar is 4 h from Monday to Thursday and 3 h on Friday (19 h/week), so the 8 leave days
        (04/08 - 13/08, one Friday) are 31 hours, paid EUR 564.78 (31 * 1,500 * 3 / 13 / 19).
        HolPayRec deducted EUR 508.30 (= 0.9 * 564.78).
        The cap of the attest is prorated to the hours taken: 500 * 31 / 38 = EUR 407.89,
        so HolPayReg refunds 508.30 - 407.89 = EUR 100.41.
        The amount paid by us after regularization is:
            564.78 - 508.30 + 100.41 = EUR 156.89.
        The remaining simple holiday balance is:
            1,380.60 - 156.89 = EUR 1,223.71.

        The 12 unused days off cost EUR 830.77:
            1,500 * 3 / 13 / 5 * 12.
        The unused part of the attest covers 500 - 407.89 = EUR 92.11:
            PPTO1_ATT = EUR 92.11 (remuneration code 16).
            PPTO1_PAY = 830.77 - 92.11 = EUR 738.66 (remuneration code 15).

        SIMPLE_DECEMBER = 1,223.71  (total amount of December simple holiday regularization)
        SIMPLE_DEC_WS = 1,223.71 - 738.66 = EUR 485.05 (part of regularization related to working schedule change)
        """
        self._create_and_validate_payslip(
            self.employee_3,
            self.version_2025_empl_3,
            date_from=date(2025, 11, 1),
            date_to=date(2025, 11, 30),
        )
        december_payslip = self.env['hr.payslip'].create({
            'name': f"Payslip {date(2025, 12, 1).strftime('%Y-%m')}",
            'employee_id': self.employee_3.id,
            'version_id': self.version_2025_empl_3.id,
            'date_from': date(2025, 12, 1),
            'date_to': date(2025, 12, 31),
        })
        december_payslip._set_input_value('PPTO1', 12)
        december_payslip.compute_sheet()
        december_payslip.action_payslip_done()

        # Check payslip
        line_values = december_payslip._get_line_values(['SIMPLE_DEC_WS', 'SIMPLE_DECEMBER', 'PPTO1_PAY', 'PPTO1_ATT', 'HolPayReg'], compute_sum=True)
        self.assertAlmostEqual(line_values['SIMPLE_DEC_WS']['sum']['total'], 485.05, places=2)
        self.assertAlmostEqual(line_values['PPTO1_PAY']['sum']['total'], 738.66, places=2)
        self.assertAlmostEqual(line_values['PPTO1_ATT']['sum']['total'], 92.11, places=2)
        self.assertAlmostEqual(line_values['HolPayReg']['sum']['total'], 100.41, places=2)
        self.assertAlmostEqual(line_values['SIMPLE_DECEMBER']['sum']['total'], 1223.71, places=2)

        # Check DMFA
        empl_3_remunerations = self._get_dmfa_remunerations(self.employee_3)
        self.assertEqual(empl_3_remunerations,
                         {'001': '00000150000', '007': '00000048505', '014': '00000010041', '015': '00000073866', '016': '00000009211'})

    @freeze_time("2025-11-01")
    def test_02_departure_holiday_attest_n1_after_switch_from_full_time_to_half_time(self):
        """ Scenario 1: check regularization in the holiday attest by departure """
        self._create_and_validate_payslip(
            self.employee_1,
            self.version_2025_empl_1,
            date_from=date(2025, 10, 1),
            date_to=date(2025, 10, 31),
        )

        departure_notice = self.env['hr.employee.departure'].create({
            'employee_id': self.employee_1.id,
            'departure_reason_id': self.env.ref('hr.departure_fired').id,
            'dismissal_date': date(2025, 11, 1),
            'l10n_be_notice_respect': 'without'
        })
        departure_notice._generate_termination_holidays()

        departure_payslip_n1 = self.env['hr.payslip'].search([
            ('employee_id', '=', self.employee_1.id),
            ('struct_id', '=', self.structure_holidays_n1.id),
        ])
        simple_december_line = departure_payslip_n1.line_ids.filtered(lambda l: l.code == 'PAY_SIMPLE')
        double_december_basic_line = departure_payslip_n1.line_ids.filtered(
            lambda l: l.code == 'PAY_DOUBLE')
        double_december_complementary_line = departure_payslip_n1.line_ids.filtered(
            lambda l: l.code == 'PAY_DOUBLE_COMPLEMENTARY')
        self.assertTrue(simple_december_line, "The Termination Holiday Attest N-1 payslip should contain PAY_SIMPLE.")
        self.assertTrue(double_december_basic_line, "The Termination Holiday Attest N-1 payslip should contain PAY_DOUBLE.")
        self.assertTrue(double_december_complementary_line, "The Termination Holiday Attest N-1 payslip should contain PAY_DOUBLE_COMPLEMENTARY.")
        # the 20 days of entitlement are taken: the simple holiday pay of 2024 is settled, whatever the half-time
        # wage paid for the days (the social secretariats deduct the days taken at the value of a day of the due)
        self.assertAlmostEqual(simple_december_line.total, 0.0, places=2,
                               msg="Departure: Simple Holiday Regularization amount mismatch")
        self.assertAlmostEqual(double_december_basic_line.total, 851.11, places=0,
                               msg="Departure: Double Holiday Regularization amount mismatch")
        self.assertAlmostEqual(double_december_complementary_line.total, 70.09, places=0,
                               msg="Departure: Double Complementary Holiday Regularization amount mismatch")

        # The holiday certificate handed to the next employer prints the double holiday pay amounts
        departure_payslip_n = self.env['hr.payslip'].search([
            ('employee_id', '=', self.employee_1.id),
            ('struct_id', '=', self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_departure_n_holidays').id),
        ])
        for payslip, report in (
            (departure_payslip_n, 'l10n_be_hr_payroll.action_report_termination_holidays_n'),
            (departure_payslip_n1, 'l10n_be_hr_payroll.action_report_termination_holidays_n1'),
        ):
            html = str(self.env['ir.actions.report']._render_qweb_html(report, payslip.ids)[0])
            for code in ['PAY_DOUBLE', 'PAY_DOUBLE_COMPLEMENTARY']:
                total = payslip.line_ids.filtered(lambda l: l.code == code).total
                self.assertTrue(total)
                amount = f"{total:,.2f}"
                self.assertTrue(amount in html or amount.translate(str.maketrans(',.', '.,')) in html,
                                f"{report}: the certificate should print {code} ({amount})")

    @freeze_time("2025-12-20")
    def test_03_december_regularization_after_salary_raise(self):
        """
        Scenario 2: the employee receives Double Holiday Pay in June, gets a salary raise in July,
        and takes their main holiday in August.
        The Double Holiday Pay must be recalculated based on the August wage, and the employee should receive
        the corresponding compensation.
        """
        self._create_and_validate_payslip(
            self.employee_2,
            self.version_2025_empl_2,
            date_from=date(2025, 11, 1),
            date_to=date(2025, 11, 30)
        )
        december_2025_payslip = self._create_and_validate_payslip(
            self.employee_2,
            self.version_2025_empl_2,
            date_from=date(2025, 12, 1),
            date_to=date(2025, 12, 31)
        )

        # 1. Check regularization in the december payslip
        simple_december_line = december_2025_payslip.line_ids.filtered(lambda l: l.code == 'SIMPLE_DECEMBER')
        double_december_basic_line = december_2025_payslip.line_ids.filtered(lambda l: l.code == 'DOUBLE_DECEMBER_BASIC')

        self.assertFalse(simple_december_line, "The December payslip should not contain SIMPLE_DECEMBER.")
        self.assertTrue(double_december_basic_line, "The December payslip should contain DOUBLE_DECEMBER_BASIC.")
        # the due amount is the 92% of the August wage: the balance splits 85/92 and 7/92
        double_december_complementary_line = december_2025_payslip.line_ids.filtered(lambda l: l.code == 'DOUBLE_DECEMBER_COMPLEMENTARY')
        self.assertAlmostEqual(double_december_basic_line.total, 850.0, places=2,
                               msg="December Payslip: Double Holiday December amount mismatch")
        self.assertAlmostEqual(double_december_complementary_line.total, 70.0, places=2,
                               msg="December Payslip: Complementary Double Holiday December amount mismatch")

        # 2. Check that holiday regularization is not computed twice if an employee leaves in December
        departure_notice = self.env['hr.employee.departure'].create({
            'employee_id': self.employee_2.id,
            'departure_reason_id': self.env.ref('hr.departure_fired').id,
            'dismissal_date': date(2025, 12, 31),
            'l10n_be_notice_respect': 'without'
        })
        departure_notice._generate_termination_holidays()
        departure_payslip_n1 = self.env['hr.payslip'].search([
            ('employee_id', '=', self.employee_2.id),
            ('struct_id', '=', self.structure_holidays_n1.id),
        ])
        for code in ['PAY_SIMPLE', 'PAY_DOUBLE', 'PAY_DOUBLE_COMPLEMENTARY']:
            total = sum(departure_payslip_n1.line_ids.filtered(lambda l: l.code == code).mapped('total'))
            self.assertAlmostEqual(total, 0.0, places=0, msg=f"Departure in December: {code} amount mismatch")

    @freeze_time("2025-11-01")
    def test_04_departure_holiday_attest_n1_after_salary_raise(self):
        """
        Scenario 2 : check regularization in the holiday attest by departure
        """
        employee_departure = self.env['hr.employee.departure'].create({
            'employee_id': self.employee_2.id,
            'departure_reason_id': self.env.ref('hr.departure_fired').id,
            'dismissal_date': date(2025, 11, 1),
            'l10n_be_notice_respect': 'without'
        })
        employee_departure._generate_termination_holidays()

        departure_payslip_n1 = self.env['hr.payslip'].search([
            ('employee_id', '=', self.employee_2.id),
            ('struct_id', '=', self.structure_holidays_n1.id),
        ])

        simple_december_line = departure_payslip_n1.line_ids.filtered(lambda l: l.code == 'PAY_SIMPLE')
        double_december_basic_line = departure_payslip_n1.line_ids.filtered(
            lambda l: l.code == 'PAY_DOUBLE')
        double_december_complementary_line = departure_payslip_n1.line_ids.filtered(
            lambda l: l.code == 'PAY_DOUBLE_COMPLEMENTARY')

        self.assertAlmostEqual(simple_december_line.total, 0.0, places=0,
                               msg="Departure: Simple Holiday Regularization amount mismatch")
        self.assertAlmostEqual(double_december_basic_line.total, 850.0, places=0,
                               msg="Departure: Double Holiday Regularization amount mismatch")
        self.assertAlmostEqual(double_december_complementary_line.total, 70.0, places=0,
                               msg="Departure: Double Complementary Holiday Regularization amount mismatch")

    def test_05_fictitious_remuneration_mid_year_salary_increase(self):
        """
        Ensure that fictive remuneration for assimilated unpaid absences (N-1)
        evaluates historical wages strictly based on the absence period,
        preventing inflated bases when an employee receives a mid-year raise.
        """
        employee = self.env['hr.employee'].create({
            'name': 'Test Employee (Fictitious Remuneration)',
            'company_id': self.belgian_company.id,
            'l10n_be_joint_committee_id': self.env.ref('l10n_be_hr_payroll.l10n_be_joint_committee_200').id,
        })
        version_before_raise = employee.create_version({
            'date_version': date(2024, 1, 1),
            'contract_date_start': date(2024, 1, 1),
            'wage': 3000,
            'resource_calendar_id': self.resource_calendar.id,
        })

        unpaid_leave_type = self.env['hr.work.entry.type'].search([('code', '=', '122.00')], limit=1)
        self.env['hr.leave'].create({
            'work_entry_type_id': unpaid_leave_type.id,
            'date_from': datetime(2024, 7, 1, 7, 0, 0),
            'date_to': datetime(2024, 7, 5, 16, 0, 0),
            'request_date_from': date(2024, 7, 1),
            'request_date_to': date(2024, 7, 5),
            'number_of_days': 5,
            'employee_id': employee.id,
        }).action_approve()

        version_after_raise = employee.create_version({
            'date_version': date(2024, 7, 15),
            'wage': 4000,
            'resource_calendar_id': self.resource_calendar.id,
        })

        self.env['hr.leave'].create({
            'work_entry_type_id': unpaid_leave_type.id,
            'date_from': datetime(2024, 7, 22, 7, 0, 0),
            'date_to': datetime(2024, 7, 26, 16, 0, 0),
            'request_date_from': date(2024, 7, 22),
            'request_date_to': date(2024, 7, 26),
            'number_of_days': 5,
            'employee_id': employee.id,
        }).action_approve()

        self._create_and_validate_payslip(employee, version_before_raise, date(2024, 7, 1), date(2024, 7, 31))

        fictitious_remuneration = employee._get_fictitious_remuneration_previous_year(date(2025, 6, 1))
        expected_fictitious_remuneration = ((5 * version_before_raise.wage) + (5 * version_after_raise.wage)) * 3 / 13 / 5

        self.assertAlmostEqual(fictitious_remuneration, expected_fictitious_remuneration, places=2,
                                msg="Fictitious remuneration did not evaluate the wages period-by-period.")

    def test_05b_fictitious_remuneration_four_days_week(self):
        """
        The fictitious remuneration of an assimilated day is the daily wage of the employee's own week: a fourth of
        the weekly wage on a 4-day week, not a fifth.
        """
        employee = self.env['hr.employee'].create({
            'name': 'Test Employee (4/5)',
            'company_id': self.belgian_company.id,
            'l10n_be_joint_committee_id': self.env.ref('l10n_be_hr_payroll.l10n_be_joint_committee_200').id,
        })
        version = employee.create_version({
            'date_version': date(2024, 1, 1),
            'contract_date_start': date(2024, 1, 1),
            'wage': 2400,
            'resource_calendar_id': self.env['resource.calendar'].create({
                'name': '4 days a week',
                'company_id': self.belgian_company.id,
                'attendance_ids': [(0, 0, {
                    'dayofweek': str(day), 'hour_from': 8, 'hour_to': 15.6,
                }) for day in range(4)],
            }).id,
        })
        unpaid_leave_type = self.env['hr.work.entry.type'].search([('code', '=', '122.00')], limit=1)
        self.env['hr.leave'].create({
            'work_entry_type_id': unpaid_leave_type.id,
            'request_date_from': date(2024, 7, 1),
            'request_date_to': date(2024, 7, 11),
            'employee_id': employee.id,
        }).action_approve()
        payslip = self._create_and_validate_payslip(employee, version, date(2024, 7, 1), date(2024, 7, 31))
        days = sum(payslip.worked_days_line_ids.filtered(lambda wd: wd.code == '122.00').mapped('number_of_days'))
        self.assertEqual(days, 8)

        fictitious_remuneration = employee._get_fictitious_remuneration_previous_year(date(2025, 6, 1))
        self.assertAlmostEqual(fictitious_remuneration, days * 2400 * 3 / 13 / 4, places=2)

    @freeze_time("2025-12-20")
    def test_06b_december_regularization_student_without_double_holiday_pay(self):
        """ A student earns no double holiday pay: no double holiday pay balance in December """
        self.version_2025_empl_1.l10n_be_dimona_category = 'stu'
        december_2025_payslip = self._create_and_validate_payslip(
            self.employee_1,
            self.version_2025_empl_1,
            date_from=date(2025, 12, 1),
            date_to=date(2025, 12, 31)
        )
        simple_line = december_2025_payslip.line_ids.filtered(lambda l: l.code == 'SIMPLE_DECEMBER')
        double_line = december_2025_payslip.line_ids.filtered(lambda l: l.code == 'DOUBLE_DECEMBER_BASIC')
        self.assertTrue(simple_line)
        self.assertEqual(double_line.total, 0)

    def test_07_departure_n1_simple_holiday_pay_from_gross_reference(self):
        """
        The payroll of the previous year is not in Odoo: the departure passes the gross reference remuneration of
        that year as GROSS_REF, and the simple holiday pay balance of the N-1 payslip follows it (7.67 %).
        """
        employee = self.env['hr.employee'].create({
            'name': 'Employee Without Previous Payroll',
            'company_id': self.belgian_company.id,
            'date_version': date(2025, 1, 1),
            'contract_date_start': date(2025, 1, 1),
            'wage': 3000,
            'l10n_be_joint_committee_id': self.env.ref('l10n_be_hr_payroll.l10n_be_joint_committee_200').id,
        })
        departure_payslip_n1 = self.env['hr.payslip'].create({
            'name': 'Holiday pay N-1',
            'employee_id': employee.id,
            'version_id': employee.version_id.id,
            'struct_id': self.structure_holidays_n1.id,
            'date_from': date(2026, 9, 1),
            'date_to': date(2026, 9, 30),
        })
        departure_payslip_n1._set_input_values({'GROSS_REF': 40000})
        departure_payslip_n1.compute_sheet()
        simple_line = departure_payslip_n1.line_ids.filtered(lambda l: l.code == 'PAY_SIMPLE')
        self.assertAlmostEqual(simple_line.total, 3068.0, places=2,
                               msg="The simple holiday pay balance should follow the gross reference of the previous year")

    def test_07b_departure_n1_simple_holiday_pay_minus_days_taken(self):
        """
        The legal leave days taken this year are deducted from the simple holiday pay of the previous year at their
        value, the simple holiday pay due divided by the days of entitlement, as the social secretariats compute
        the exit holiday pay: 15.34% of 67,866.95 = 10,410.79, of which 5,205.40 (7.67%) is the simple holiday pay;
        24 days of entitlement (6-day schedule), 6 taken: 5,205.395 x 6 / 24 = 1,301.35 deducted.
        """
        employee = self.env['hr.employee'].create({
            'name': 'Employee Leaving With Days Taken',
            'company_id': self.belgian_company.id,
            'date_version': date(2025, 1, 1),
            'contract_date_start': date(2025, 1, 1),
            'wage': 3000,
            'l10n_be_joint_committee_id': self.env.ref('l10n_be_hr_payroll.l10n_be_joint_committee_200').id,
        })
        departure_payslip_n1 = self.env['hr.payslip'].create({
            'name': 'Holiday pay N-1',
            'employee_id': employee.id,
            'version_id': employee.version_id.id,
            'struct_id': self.structure_holidays_n1.id,
            'date_from': date(2026, 9, 1),
            'date_to': date(2026, 9, 30),
        })
        for allocation, taken, expected in [
            (24, 6, 5205.40 - 1301.35),
            (24, 0, 5205.40),
            (24, 30, 0.0),  # more days taken than the entitlement
            (0, 0, 5205.40),  # no entitlement given: nothing to deduct
            (0, 3, 0.0),
        ]:
            with self.subTest(allocation=allocation, taken=taken):
                departure_payslip_n1._set_input_values({'GROSS_REF': 67866.95, 'ALLOCATION': allocation, 'TIME_OFF_TAKEN': taken})
                departure_payslip_n1.compute_sheet()
                simple_line = departure_payslip_n1.line_ids.filtered(lambda l: l.code == 'PAY_SIMPLE')
                self.assertAlmostEqual(simple_line.total, expected, places=2)

    def test_08_december_double_holiday_balance_split_compensation(self):
        """
        The double holiday pay balance and the complementary one are computed separately: when one of them is
        negative, it is deducted from the other one, which carries the whole balance; nothing is paid when
        the total is negative.
        """
        split = self.env['hr.payslip']._l10n_be_split_double_holiday_balance
        # 7.67% of a remuneration of 45279.40 (3472.93), 3052.95 already paid:
        # 6.80% (3079.00) - 85/92 of 3052.95 (2820.66) and 0.87% (393.93) - 7/92 of 3052.95 (232.29)
        basic, complementary = split(3472.93, 3052.95)
        self.assertAlmostEqual(basic, 258.34, places=2)
        self.assertAlmostEqual(complementary, 161.64, places=2)
        # 6.80% (3079.00) - 85/92 of 3400 (3141.30) < 0: deducted from 0.87% (393.93) - 7/92 of 3400 (258.70)
        basic, complementary = split(3472.93, 3400)
        self.assertAlmostEqual(basic, 0.0, places=2)
        self.assertAlmostEqual(complementary, 72.93, places=2)
        # more paid than due
        self.assertEqual(split(3472.93, 3500), (0.0, 0.0))
        # due from the wage of the main holiday month: 85/92 and 7/92
        basic, complementary = split(3680, 2760, from_remuneration=False)
        self.assertAlmostEqual(basic, 850.0, places=2)
        self.assertAlmostEqual(complementary, 70.0, places=2)

    def test_09_remuneration_n1_without_previous_simple_december_balance(self):
        """
        The simple holiday pay balance paid in December of the previous year is holiday pay: it is not part of
        the remuneration of the previous year on which the holiday pay due is computed.
        """
        employee = self.env['hr.employee'].create({
            'name': 'Employee With A Previous December Balance',
            'company_id': self.belgian_company.id,
            'date_version': date(2024, 12, 1),
            'contract_date_start': date(2024, 12, 1),
            'wage': 3000,
            'resource_calendar_id': self.resource_calendar.id,
            'l10n_be_joint_committee_id': self.env.ref('l10n_be_hr_payroll.l10n_be_joint_committee_200').id,
        })
        december_2024_payslip = self.env['hr.payslip'].create({
            'name': "Payslip 2024-12",
            'employee_id': employee.id,
            'version_id': employee.version_id.id,
            'date_from': date(2024, 12, 1),
            'date_to': date(2024, 12, 31),
        })
        december_2024_payslip._set_input_values({'SIMPLE_DEC_WS': 500})
        december_2024_payslip.compute_sheet()
        december_2024_payslip.action_payslip_done()
        self.assertAlmostEqual(december_2024_payslip._get_line_values(['SIMPLE_DECEMBER'])['SIMPLE_DECEMBER'][december_2024_payslip.id]['total'], 500, places=2)
        salary_2024 = december_2024_payslip._get_line_values(['SALARY'])['SALARY'][december_2024_payslip.id]['total']

        december_2025_payslip = self.env['hr.payslip'].create({
            'name': "Payslip 2025-12",
            'employee_id': employee.id,
            'version_id': employee.version_id.id,
            'date_from': date(2025, 12, 1),
            'date_to': date(2025, 12, 31),
        })
        self.assertAlmostEqual(december_2025_payslip._l10n_be_get_remuneration_n1(), salary_2024 - 500, places=2)

    def _create_full_time_employee_without_reduction(self, name):
        """ Full time at 3000 in 2024 and in 2025 (payslips until November), 5 legal leave days taken out of 20 """
        employee = self.env['hr.employee'].create({
            'name': name,
            'company_id': self.belgian_company.id,
            'date_version': date(2024, 1, 1),
            'contract_date_start': date(2024, 1, 1),
            'wage': 3000,
            'resource_calendar_id': self.resource_calendar.id,
            'l10n_be_joint_committee_id': self.env.ref('l10n_be_hr_payroll.l10n_be_joint_committee_200').id,
        })
        employee.version_id.l10n_be_sectorial_bonus_compensatory_amount = self.employee_1.version_id.l10n_be_sectorial_bonus_compensatory_amount
        self.env['hr.leave.allocation'].create({
            'work_entry_type_id': self.paid_time_off_type.id,
            'number_of_days': 20,
            'employee_id': employee.id,
            'date_from': date(2025, 1, 1),
            'date_to': date(2025, 12, 31),
        }).action_approve()
        self.env['hr.leave'].create({
            'work_entry_type_id': self.paid_time_off_type.id,
            'request_date_from': date(2025, 3, 3),
            'request_date_to': date(2025, 3, 7),
            'employee_id': employee.id,
        }).action_approve()
        double_holiday_payslip = self.env['hr.payslip'].create({
            'name': 'June 2025 - Double Holiday Payslip',
            'version_id': employee.version_id.id,
            'date_from': date(2025, 6, 1),
            'date_to': date(2025, 6, 30),
            'employee_id': employee.id,
            'struct_id': self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_double_holiday').id,
        })
        return employee, double_holiday_payslip

    def _create_monthly_payslips(self, employee, months):
        for year, month in months:
            date_from, date_to = self._get_month_dates(year, month)
            self._create_and_validate_payslip(employee, employee.version_id, date_from, date_to)

    @freeze_time("2025-12-20")
    def test_11_no_december_settlement_without_reduced_occupation(self):
        """
        The December settlement concerns the employees whose holiday pay of the year was paid on a reduced
        occupation: a full time employee who didn't take all their legal leave days gets no balance for them.
        """
        employee, double_holiday_payslip = self._create_full_time_employee_without_reduction('Full Time Employee')
        self._create_monthly_payslips(employee, [(2024, month) for month in range(1, 13)] + [(2025, month) for month in range(1, 12)])
        double_holiday_payslip.compute_sheet()
        double_holiday_payslip.action_payslip_done()
        december_2025_payslip = self.env['hr.payslip'].create({
            'name': "Payslip 2025-12",
            'employee_id': employee.id,
            'version_id': employee.version_id.id,
            'date_from': date(2025, 12, 1),
            'date_to': date(2025, 12, 31),
        })
        december_2025_payslip.compute_sheet()
        line_codes = december_2025_payslip.line_ids.mapped('code')
        self.assertNotIn('SIMPLE_DECEMBER', line_codes)
        self.assertNotIn('DOUBLE_DECEMBER_BASIC', line_codes)
        self.assertNotIn('DOUBLE_DECEMBER_COMPLEMENTARY', line_codes)

    @freeze_time("2025-12-20")
    def test_12_no_december_settlement_for_legal_leave_left_after_incapacity(self):
        """
        Legal leave days left after an incapacity are no reason for the December settlement: they are paid
        only when carried over (Partena: automatically when absent the whole month of December, otherwise
        when the user fills in PPTO1).
        """
        employee, double_holiday_payslip = self._create_full_time_employee_without_reduction('Sick Full Time Employee')
        self.env['hr.leave'].create({
            'work_entry_type_id': self.env.ref('hr_work_entry.be_work_entry_type_sick_leave').id,
            'request_date_from': date(2025, 9, 1),
            'request_date_to': date(2025, 9, 12),
            'employee_id': employee.id,
        }).action_approve()
        self._create_monthly_payslips(employee, [(2024, month) for month in range(1, 13)] + [(2025, month) for month in
                                                                                             range(1, 12)])
        double_holiday_payslip.compute_sheet()
        double_holiday_payslip.action_payslip_done()
        december_2025_payslip = self.env['hr.payslip'].create({
            'name': "Payslip 2025-12",
            'employee_id': employee.id,
            'version_id': employee.version_id.id,
            'date_from': date(2025, 12, 1),
            'date_to': date(2025, 12, 31),
        })
        self.assertFalse(december_2025_payslip._l10n_be_is_december_settlement_due())
        self.assertNotIn('PPTO1', december_2025_payslip.input_line_ids.mapped('code'))
        december_2025_payslip.compute_sheet()
        line_codes = december_2025_payslip.line_ids.mapped('code')
        self.assertNotIn('SIMPLE_DECEMBER', line_codes)
        self.assertNotIn('PPTO1_PAY', line_codes)

    def test_13_december_settlement_due_after_time_credit(self):
        """ A part-time time credit reduces the occupation without changing the work time rate of the contract """
        employee = self._create_full_time_employee_without_reduction('Time Credit Employee')[0]
        december_2025_payslip = self.env['hr.payslip'].create({
            'name': "Payslip 2025-12",
            'employee_id': employee.id,
            'version_id': employee.version_id.id,
            'date_from': date(2025, 12, 1),
            'date_to': date(2025, 12, 31),
        })
        self.assertFalse(december_2025_payslip._l10n_be_is_december_settlement_due())
        time_credit_type = self.env['hr.work.entry.type'].search([('l10n_be_is_time_credit', '=', True)], limit=1)
        time_credit_calendar = self.resource_calendar.copy({'name': 'Time Credit 4/5'})
        time_credit_calendar.attendance_ids.filtered(lambda a: a.dayofweek == '4').work_entry_type_id = time_credit_type
        employee.create_version({
            'date_version': date(2025, 7, 1),
            'resource_calendar_id': time_credit_calendar.id,
        })
        self.assertTrue(december_2025_payslip._l10n_be_is_december_settlement_due())

    def test_14_fictitious_remuneration_without_carried_over_leave(self):
        """
        The legal leave days carried over from a previous year (142.24) were paid by the holiday pay of that year:
        taken during the previous year, they are no assimilated remuneration earning holiday pay again (the social
        secretariat documentation leaves the carried-over leave, code 206.24, out of the base).
        """
        employee = self.env['hr.employee'].create({
            'name': 'Employee Taking Carried Over Leave',
            'company_id': self.belgian_company.id,
            'date_version': date(2024, 1, 1),
            'contract_date_start': date(2024, 1, 1),
            'wage': 3000,
            'resource_calendar_id': self.resource_calendar.id,
            'l10n_be_joint_committee_id': self.env.ref('l10n_be_hr_payroll.l10n_be_joint_committee_200').id,
        })
        postponed_leave_type = self.env.ref('hr_work_entry.l10n_be_work_entry_type_postponed_paid_time_off_n1')
        self.env['hr.leave.allocation'].create({
            'work_entry_type_id': postponed_leave_type.id,
            'number_of_days': 5,
            'employee_id': employee.id,
            'date_from': date(2024, 1, 1),
            'date_to': date(2024, 12, 31),
        }).action_approve()
        self.env['hr.leave'].create({
            'work_entry_type_id': postponed_leave_type.id,
            'request_date_from': date(2024, 2, 5),
            'request_date_to': date(2024, 2, 9),
            'employee_id': employee.id,
        }).action_approve()
        payslip = self._create_and_validate_payslip(employee, employee.version_id, date(2024, 2, 1), date(2024, 2, 29))
        days = sum(payslip.worked_days_line_ids.filtered(lambda wd: wd.code == postponed_leave_type.code).mapped('number_of_days'))
        self.assertEqual(days, 5)

        self.assertAlmostEqual(employee._get_fictitious_remuneration_previous_year(date(2025, 12, 1)), 0.0, places=2)

    @freeze_time("2026-01-01")
    def test_15_december_postponed_days_absent_whole_month(self):
        """
        A full time employee is sick the whole month of December with 15 legal leave days left: the days are
        carried over automatically (PPTO1 filled in) and paid by the December settlement (code 15):
            3000 * 3 / 13 / 5 * 15 = 2,076.92.
        No reduced occupation: no part for a work schedule reduction (SIMPLE_DEC_WS).
        """
        employee, double_holiday_payslip = self._create_full_time_employee_without_reduction('Sick In December')
        self.env['hr.leave'].create({
            'work_entry_type_id': self.sick_time_off_type.id,
            'employee_id': employee.id,
            'request_date_from': date(2025, 12, 1),
            'request_date_to': date(2025, 12, 31),
        }).action_approve()
        self._create_monthly_payslips(employee, [(2024, month) for month in range(1, 13)] + [(2025, month) for month in range(1, 12)])
        double_holiday_payslip.compute_sheet()
        double_holiday_payslip.action_payslip_done()

        december_payslip = self.env['hr.payslip'].create({
            'name': "Payslip 2025-12",
            'employee_id': employee.id,
            'version_id': employee.version_id.id,
            'date_from': date(2025, 12, 1),
            'date_to': date(2025, 12, 31),
        })
        self.assertEqual(december_payslip._get_input_line_amount('PPTO1'), 15)

        december_payslip.compute_sheet()
        line_values = december_payslip._get_line_values(['PPTO1_PAY', 'PPTO1_ATT', 'SIMPLE_DEC_WS', 'SIMPLE_DECEMBER'], compute_sum=True)
        self.assertAlmostEqual(line_values['PPTO1_PAY']['sum']['total'], 2076.92, places=2)
        self.assertAlmostEqual(line_values['PPTO1_ATT']['sum']['total'], 0.0, places=2)
        self.assertAlmostEqual(line_values['SIMPLE_DEC_WS']['sum']['total'], 0.0, places=2)
        self.assertAlmostEqual(line_values['SIMPLE_DECEMBER']['sum']['total'], 2076.92, places=2)

    @freeze_time("2026-01-01")
    def test_16_december_postponed_days_absent_part_of_month(self):
        """ Sick only part of December: nothing is carried over automatically (Partena), the user decides """
        employee, double_holiday_payslip = self._create_full_time_employee_without_reduction('Sick Part Of December')
        self.env['hr.leave'].create({
            'work_entry_type_id': self.sick_time_off_type.id,
            'employee_id': employee.id,
            'request_date_from': date(2025, 12, 15),
            'request_date_to': date(2025, 12, 31),
        }).action_approve()
        self._create_monthly_payslips(employee, [(2024, month) for month in range(1, 13)] + [(2025, month) for month in range(1, 12)])
        double_holiday_payslip.compute_sheet()
        double_holiday_payslip.action_payslip_done()

        december_payslip = self.env['hr.payslip'].create({
            'name': "Payslip 2025-12",
            'employee_id': employee.id,
            'version_id': employee.version_id.id,
            'date_from': date(2025, 12, 1),
            'date_to': date(2025, 12, 31),
        })
        self.assertNotIn('PPTO1', december_payslip.input_line_ids.mapped('code'))
        december_payslip.compute_sheet()
        self.assertNotIn('PPTO1_PAY', december_payslip.line_ids.mapped('code'))

    @freeze_time("2026-01-01")
    def test_17_december_double_holiday_balance_with_recovery(self):
        """
        Joined in July 2024 at full time (3,000), half-time in 2025 (1,500). The previous employer paid the double
        holiday pay of January - June 2024: it is recovered from the double holiday pay of June 2025
        (DOUBLERECOVERY). The December balance is 7.67% of the remuneration of 2024 here (18,000: 1,380.60) minus
        the double holiday pay paid net of the recovery, split as the social secretariat does:
            301.01 = 1,380.60 * 6.8 / 7.67 + recovered * 6.8 / 7.67 - paid * 85 / 92
            365.01 = 1,380.60 * 0.87 / 7.67 + recovered * 0.87 / 7.67 - paid * 7 / 92
        """
        employee = self.env['hr.employee'].create({
            'name': 'Employee With A Double Holiday Pay Recovery',
            'company_id': self.belgian_company.id,
            'l10n_be_joint_committee_id': self.env.ref('l10n_be_hr_payroll.l10n_be_joint_committee_200').id,
        })
        employee.version_id.l10n_be_sectorial_bonus_compensatory_amount = self.employee_1.version_id.l10n_be_sectorial_bonus_compensatory_amount
        version_2024 = employee.create_version({
            'date_version': date(2024, 7, 1),
            'contract_date_start': date(2024, 7, 1),
            'wage': 3000,
            'resource_calendar_id': self.resource_calendar.id,
        })
        version_2025 = employee.create_version({
            'date_version': date(2025, 1, 1),
            'wage': 1500,
            'resource_calendar_id': self.half_time_resource_calendar.id,
        })
        employee.l10n_be_holiday_attest_ids = [Command.create({
            'date_from': date(2024, 1, 1),
            'date_to': date(2024, 6, 30),
            'prev_work_time_rate': 1,
            'prev_work_days_per_week': 5,
            'prev_days_earned': 10,
            'prev_simple_holiday_pay_paid': 1000,
            'prev_double_holiday_pay_paid': 1380,
        })]
        for month in range(7, 13):
            self._create_and_validate_payslip(employee, version_2024, *self._get_month_dates(2024, month))
        for month in range(1, 12):
            self._create_and_validate_payslip(employee, version_2025, *self._get_month_dates(2025, month))
        double_payslip = self.env['hr.payslip'].create({
            'name': 'June 2025 - Double Holiday Payslip',
            'version_id': version_2025.id,
            'date_from': date(2025, 6, 1),
            'date_to': date(2025, 6, 30),
            'employee_id': employee.id,
            'struct_id': self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_double_holiday').id,
        })
        double_payslip.compute_sheet()
        double_payslip.action_payslip_done()
        double_values = double_payslip._get_line_values(['DH_BASIC', 'DOUBLERECOVERYONSS', 'DOUBLERECOVERYNOONSS'], compute_sum=True)
        paid = double_values['DH_BASIC']['sum']['total']
        recovered = -(double_values['DOUBLERECOVERYONSS']['sum']['total'] + double_values['DOUBLERECOVERYNOONSS']['sum']['total'])
        self.assertTrue(recovered, "The double holiday pay of the previous employer's months should be recovered")

        december_payslip = self._create_and_validate_payslip(employee, version_2025, date(2025, 12, 1), date(2025, 12, 31))
        line_values = december_payslip._get_line_values(['DOUBLE_DECEMBER_BASIC', 'DOUBLE_DECEMBER_COMPLEMENTARY'], compute_sum=True)
        due = 18000 * 0.0767
        self.assertAlmostEqual(line_values['DOUBLE_DECEMBER_BASIC']['sum']['total'],
                               (due + recovered) * 6.8 / 7.67 - paid * 85 / 92, places=2)
        self.assertAlmostEqual(line_values['DOUBLE_DECEMBER_COMPLEMENTARY']['sum']['total'],
                               (due + recovered) * 0.87 / 7.67 - paid * 7 / 92, places=2)

    @freeze_time("2025-12-20")
    def test_18_december_postponed_days_carried_over_again_absent_whole_year(self):
        """
        5 legal leave days were carried over from 2024 (142.24). The employee is sick the whole year 2025 and
        can't take them: they are carried over again automatically (PPTO2, counter year-2).
        Working during the year, the user decides: nothing is filled in.
        """
        def create_employee(name):
            employee = self.env['hr.employee'].create({
                'name': name,
                'company_id': self.belgian_company.id,
                'date_version': date(2024, 1, 1),
                'contract_date_start': date(2024, 1, 1),
                'wage': 3000,
                'resource_calendar_id': self.resource_calendar.id,
                'l10n_be_joint_committee_id': self.env.ref('l10n_be_hr_payroll.l10n_be_joint_committee_200').id,
            })
            self.env['hr.leave.allocation'].create({
                'work_entry_type_id': self.env.ref('hr_work_entry.l10n_be_work_entry_type_postponed_paid_time_off_n1').id,
                'number_of_days': 5,
                'employee_id': employee.id,
                'date_from': date(2025, 1, 1),
                'date_to': date(2025, 12, 31),
            }).action_approve()
            return employee

        def create_december_payslip(employee):
            return self.env['hr.payslip'].create({
                'name': "Payslip 2025-12",
                'employee_id': employee.id,
                'version_id': employee.version_id.id,
                'date_from': date(2025, 12, 1),
                'date_to': date(2025, 12, 31),
            })

        # sick the whole year: carried over again automatically
        sick_employee = create_employee('Sick The Whole Year')
        self.env['hr.leave'].create({
            'work_entry_type_id': self.sick_time_off_type.id,
            'employee_id': sick_employee.id,
            'request_date_from': date(2025, 1, 1),
            'request_date_to': date(2025, 12, 31),
        }).action_approve()
        december_payslip = create_december_payslip(sick_employee)
        self.assertEqual(december_payslip._get_input_line_amount('PPTO2'), 5)

        # sick only from July: nothing automatic
        partly_sick_employee = create_employee('Sick From July')
        self.env['hr.leave'].create({
            'work_entry_type_id': self.sick_time_off_type.id,
            'employee_id': partly_sick_employee.id,
            'request_date_from': date(2025, 7, 1),
            'request_date_to': date(2025, 12, 31),
        }).action_approve()
        december_payslip = create_december_payslip(partly_sick_employee)
        self.assertNotIn('PPTO2', december_payslip.input_line_ids.mapped('code'))

    @freeze_time("2025-12-20")
    def test_19_december_double_holiday_balance_after_variable_rise(self):
        """ The double holiday pay is recomputed on the pay of the main holiday month: the fixed wage and the average
        of the variable revenues of the 12 months before it (Partena 302.00). Case of Partena (e77_040): paid in June
        2025 on the commissions of June 2024 - May 2025, main holidays from 22 July 2025 on the commissions of July
        2024 - June 2025, the same wage: 92 % * (2,502.40 - 450.41) / 12 = 157.32, split 85 / 92 and 7 / 92 like the
        double holiday pay. """
        employee, double_holiday_payslip = self._create_full_time_employee_without_reduction('Commission Employee')
        self.env['hr.leave'].create({
            'work_entry_type_id': self.paid_time_off_type.id,
            'request_date_from': date(2025, 7, 22),
            'request_date_to': date(2025, 8, 1),
            'employee_id': employee.id,
        }).action_approve()
        self._create_monthly_payslips(
            employee, [(2024, month) for month in range(1, 13)] + [(2025, month) for month in range(1, 12)])
        commissions = dict(zip(
            [date(2024, month, 1) for month in range(1, 13)] + [date(2025, month, 1) for month in range(1, 7)], [
                41.94, 2237.18, 364.67, 379.06, 2089.99, 450.41, 326.28, 2454.55, 426.51, 280.01, 2719.76, 664.56,
                48.06, 2846.54, 345.87, 369.86, 896.69, 2502.40,
            ]))

        def variable_revenues(date_from=None, **kwargs):
            # the commissions of the 12 months before the reference date
            return sum(amount for month, amount in commissions.items()
                       if date_from + relativedelta(months=-12, day=1) <= month < date_from + relativedelta(day=1))

        with patch.object(self.env.registry['hr.employee'], '_get_last_year_variable_revenues', side_effect=variable_revenues):
            double_holiday_payslip.compute_sheet()
            double_holiday_payslip.action_payslip_done()
            december_2025_payslip = self.env['hr.payslip'].create({
                'name': "Payslip 2025-12",
                'employee_id': employee.id,
                'version_id': employee.version_id.id,
                'date_from': date(2025, 12, 1),
                'date_to': date(2025, 12, 31),
            })
            self.assertEqual(december_2025_payslip._l10n_be_get_theoretical_double_holiday_pay_month(), 7)
            december_2025_payslip.compute_sheet()
        codes = ['DOUBLE_DECEMBER_BASIC', 'DOUBLE_DECEMBER_COMPLEMENTARY']
        line_values = december_2025_payslip._get_line_values(codes)
        totals = {code: line_values[code][december_2025_payslip.id]['total'] for code in codes}
        # (157.33: the double holiday pay paid in June is rounded line by line)
        self.assertAlmostEqual(totals['DOUBLE_DECEMBER_BASIC'] + totals['DOUBLE_DECEMBER_COMPLEMENTARY'], 157.32,
                               delta=0.015)
        self.assertAlmostEqual(totals['DOUBLE_DECEMBER_BASIC'], 145.35, delta=0.015)

    def test_19b_departure_double_holiday_balance_with_variables(self):
        """ At the exit, once the double holiday pay of the year was paid, the double holiday pay of the departure
        (302.00 of the social secretariat) is recomputed on the pay of the main holiday month as in December: the fixed
        wage and the average of the variable revenues of the 12 months before it (same case as test_19). """
        employee, double_holiday_payslip = self._create_full_time_employee_without_reduction('Commission Employee')
        self.env['hr.leave'].create({
            'work_entry_type_id': self.paid_time_off_type.id,
            'request_date_from': date(2025, 7, 22),
            'request_date_to': date(2025, 8, 1),
            'employee_id': employee.id,
        }).action_approve()
        self._create_monthly_payslips(
            employee, [(2024, month) for month in range(1, 13)] + [(2025, month) for month in range(1, 12)])
        commissions = dict(zip(
            [date(2024, month, 1) for month in range(1, 13)] + [date(2025, month, 1) for month in range(1, 7)], [
                41.94, 2237.18, 364.67, 379.06, 2089.99, 450.41, 326.28, 2454.55, 426.51, 280.01, 2719.76, 664.56,
                48.06, 2846.54, 345.87, 369.86, 896.69, 2502.40,
            ]))

        def variable_revenues(date_from=None, **kwargs):
            return sum(amount for month, amount in commissions.items()
                       if date_from + relativedelta(months=-12, day=1) <= month < date_from + relativedelta(day=1))

        with patch.object(self.env.registry['hr.employee'], '_get_last_year_variable_revenues', side_effect=variable_revenues):
            double_holiday_payslip.compute_sheet()
            double_holiday_payslip.action_payslip_done()
            departure_payslip_n1 = self.env['hr.payslip'].create({
                'name': 'Holiday pay N-1',
                'employee_id': employee.id,
                'version_id': employee.version_id.id,
                'struct_id': self.structure_holidays_n1.id,
                'date_from': date(2025, 12, 1),
                'date_to': date(2025, 12, 31),
            })
            departure_payslip_n1.compute_sheet()
        codes = ['PAY_DOUBLE', 'PAY_DOUBLE_COMPLEMENTARY']
        line_values = departure_payslip_n1._get_line_values(codes)
        totals = {code: line_values[code][departure_payslip_n1.id]['total'] for code in codes}
        self.assertAlmostEqual(totals['PAY_DOUBLE'] + totals['PAY_DOUBLE_COMPLEMENTARY'], 157.32, delta=0.015)

    @freeze_time("2025-12-20")
    def test_20_main_holiday_month_longest_uninterrupted_period(self):
        """ The main holidays are the longest period of uninterrupted legal leave, the week-end does not interrupt it:
        from Wednesday 30 July to Friday 8 August 2025, 8 days, longer than the 5 days of March. It starts in July,
        though August has more legal leave days (6) than July (2). """
        employee, _double_holiday_payslip = self._create_full_time_employee_without_reduction('Main Holidays Employee')
        leave_dates = [(date(2025, 7, 30), date(2025, 8, 1)), (date(2025, 8, 4), date(2025, 8, 8))]
        for request_date_from, request_date_to in leave_dates:
            self.env['hr.leave'].create({
                'work_entry_type_id': self.paid_time_off_type.id,
                'request_date_from': request_date_from,
                'request_date_to': request_date_to,
                'employee_id': employee.id,
            }).action_approve()
        december_2025_payslip = self.env['hr.payslip'].create({
            'name': "Payslip 2025-12",
            'employee_id': employee.id,
            'version_id': employee.version_id.id,
            'date_from': date(2025, 12, 1),
            'date_to': date(2025, 12, 31),
        })
        self.assertEqual(december_2025_payslip._l10n_be_get_legal_leave_periods(),
                         [(date(2025, 3, 3), 5.0), (date(2025, 7, 30), 8.0)])
        self.assertEqual(december_2025_payslip._l10n_be_get_theoretical_double_holiday_pay_month(), 7)
