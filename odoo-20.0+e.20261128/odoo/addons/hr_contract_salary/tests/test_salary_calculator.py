# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo.tests import HttpCase, tagged, Form
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from odoo.addons.hr_contract_salary.utils.hr_version import hr_version_context


@tagged('-at_install', 'post_install', 'salary')
class TestSalarySimulation(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.calendar_38h = cls.env['resource.calendar'].create({
            'name': 'Standard 38 hours/week',
            'company_id': False,
            'hours_per_day': 7.6,
            # a calendar without company is its own full time, unless told otherwise
            'full_time_required_hours': 40,
            'attendance_ids': [(5, 0, 0),
                               (0, 0, {'dayofweek': '0', 'hour_from': 8, 'hour_to': 12}),
                               (0, 0, {'dayofweek': '0', 'hour_from': 13, 'hour_to': 16.6}),
                               (0, 0, {'dayofweek': '1', 'hour_from': 8, 'hour_to': 12}),
                               (0, 0, {'dayofweek': '1', 'hour_from': 13, 'hour_to': 16.6}),
                               (0, 0, {'dayofweek': '2', 'hour_from': 8, 'hour_to': 12}),
                               (0, 0, {'dayofweek': '2', 'hour_from': 13, 'hour_to': 16.6}),
                               (0, 0, {'dayofweek': '3', 'hour_from': 8, 'hour_to': 12}),
                               (0, 0, {'dayofweek': '3', 'hour_from': 13, 'hour_to': 16.6}),
                               (0, 0, {'dayofweek': '4', 'hour_from': 8, 'hour_to': 12}),
                               (0, 0, {'dayofweek': '4', 'hour_from': 13, 'hour_to': 16.6})
                               ],
        })
        cls.struct_type = cls.env['hr.payroll.structure.type'].create({'name': 'Regular'})
        cls.structure = cls.env['hr.payroll.structure'].create({
            'name': 'Regular structure',
            'type_id': cls.struct_type.id,
        })
        cls.struct_type.default_struct_id = cls.structure
        cls.employee = cls.env["hr.employee"].create(
            {
                "tz": 'Europe/Brussels',
                "name": "Moul Rayeb",
                "work_phone": "999-231-3324",
                "work_email": "ash@example.com",
                "wage_type": "monthly",
                "wage": 8700,
                "resource_calendar_id": cls.calendar_38h.id,
                'structure_type_id': cls.struct_type.id,
                'contract_date_start': date.today()
            },
        )

    def test_salary_calculator_logic(self):
        self.start_tour(
            "/odoo/payroll",
            "hr_salary_calculator_tour",
            login="admin",
        )

    def test_employee_salary_configurator_switch_budget_type(self):
        offer = self.env['hr.contract.salary.offer'].create({
            'employee_id': self.employee.id,
            'structure_id': self.structure.id,
            'final_yearly_costs': 54000.0,
            'salary_amount': 54000.0,
            'budget_type': 'yearly_employer',
            'resource_calendar_id': self.calendar_38h.id,
            'is_simulation_offer': True,
        })
        with Form(offer) as offer_form:
            offer_form.budget_type = 'monthly_net'
            self.assertEqual(offer_form.salary_amount, 4275.0)
            offer_form.budget_type = 'yearly_employer'
            self.assertEqual(offer_form.salary_amount, 51300.0)
            offer_form.budget_type = 'monthly_gross'
            self.assertEqual(offer_form.salary_amount, 4275.0)

    def test_salary_calculator_flexible_schedule(self):
        """An employee with a flexible schedule (no attendances) simulates the days of the company schedule at its own
        hours, not zero hours."""
        flexible_calendar = self.env['resource.calendar'].create({
            'name': 'Flexible 38 hours/week',
            'calendar_type': 'undefined',
            'hours_per_week': 38,
        })
        self.employee.version_id.resource_calendar_id = flexible_calendar
        calculator_form = Form(
            self.env['hr.contract.salary.offer'].with_context(default_is_simulation_offer=True),
            view='hr_contract_salary.hr_contract_salary_offer_view_form_calculator',
        )
        calculator_form.employee_id = self.employee
        calculator_form.salary_amount = 54000.0
        offer = calculator_form.save()
        self.assertTrue(offer.gross_wage)
        self.assertTrue(offer.net_wage)
        company_calendar = self.env.company.resource_calendar_id
        with hr_version_context(offer) as simulated_offer:
            payslip = simulated_offer._get_version()._generate_salary_simulation_payslip()
            # the days of the company schedule, in the timezone of the employee
            tz = ZoneInfo(self.employee.tz)
            company_work = company_calendar.get_work_duration_data(
                datetime.combine(payslip.date_from, time.min, tzinfo=tz),
                datetime.combine(payslip.date_to, time.max, tzinfo=tz),
                compute_leaves=False)
            worked_days = payslip.worked_days_line_ids
            self.assertTrue(worked_days.number_of_days)
            self.assertEqual(worked_days.number_of_days, company_work['days'])
            self.assertAlmostEqual(
                worked_days.number_of_hours, company_work['hours'] * 38 / company_calendar.hours_per_week, places=2)

    def test_salary_calculator_remove_employee(self):
        """Removing the employee simulates a new hire, not the version of the removed employee."""
        flexible_calendar = self.env['resource.calendar'].create({
            'name': 'Flexible 38 hours/week',
            'calendar_type': 'undefined',
            'hours_per_week': 38,
        })
        self.employee.version_id.resource_calendar_id = flexible_calendar
        with Form(
            self.env['hr.contract.salary.offer'].with_context(default_is_simulation_offer=True),
            view='hr_contract_salary.hr_contract_salary_offer_view_form_calculator',
        ) as calculator_form:
            calculator_form.employee_id = self.employee
            self.assertEqual(calculator_form.resource_calendar_id, flexible_calendar)
            calculator_form.employee_id = self.env['hr.employee']
            self.assertEqual(calculator_form.resource_calendar_id, self.env.company.resource_calendar_id)
            self.assertEqual(calculator_form.structure_id, self.env['hr.contract.salary.offer']._get_default_struct_id())
        offer = calculator_form.record
        self.assertFalse(offer.employee_version_id)
