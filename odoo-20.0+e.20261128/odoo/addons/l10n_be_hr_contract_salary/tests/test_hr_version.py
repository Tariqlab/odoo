from datetime import date

from freezegun import freeze_time

from odoo.tests import tagged, Form

from odoo.addons.http_routing.tests.common import MockRequest
from odoo.addons.l10n_be_hr_contract_salary.controllers.main import HrContractSalary
from odoo.addons.l10n_be_hr_payroll.tests.test_hr_version import TestPayrollHrVersion


@tagged('-at_install', 'post_install', 'post_install_l10n', 'salary')
class TestHrVersion(TestPayrollHrVersion):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.employment_sign_template = cls.env['sign.template'].create({
            'name': 'Test Employment Contract',
            'tag_ids': [cls.env.ref('sign.sign_template_tag_1').id]
        })

    @freeze_time('2025-12-01')
    def test_no_dimona_version_write_salary_simulation(self):
        """ Assert no dimona action is triggered when writing on a version while we are in a `hr_version_context` """
        self.test_company.l10n_be_dimona_environment = 'sandbox'
        self.student_emp.niss = '19082624244'

        # Assert no dimona has been created for that employee
        self.assertFalse(self.student_emp.l10n_be_last_dimona_declaration_id)
        self.assertEqual(len(self.student_emp.version_ids), 1)
        student_version = self.student_emp.version_ids[0].with_company(self.test_company)

        # Simulate a `hr_version_context` by setting 'salary_simulation' in the context
        # Assert writing on the employee with 'salary_simulation' set doesn't trigger a dimona action
        student_version.with_context(salary_simulation=True).write({
            'private_zip': 1367,
            'l10n_be_dimona_next_action': 'in',
            'l10n_be_dimona_planned_hours': 1,
            'contract_date_start': "2026-01-01",
            'contract_date_end': "2026-01-02",
        })
        self.assertFalse(self.student_emp.l10n_be_last_dimona_declaration_id, 'No dimona action should be triggered here!')

        # Assert creating a new offer doesn't trigger a dimona action
        with freeze_time('2026-01-02'):
            action_generate_offer = self.student_emp.action_generate_offer()
            with Form.from_action(self.student_emp.env, action_generate_offer) as offer_form:
                offer_form.sign_template_id = self.employment_sign_template
                offer_form.contract_end_date = '2026-01-03'
                offer_form.contract_end_date = '2026-01-03'

        self.assertFalse(self.student_emp.l10n_be_last_dimona_declaration_id, 'No dimona action should be triggered here!')

        # Assert writing on the version without 'salary_simulation' triggers a dimona action
        student_version.write({
            'contract_date_start': "2026-01-02",
        })
        self.assertTrue(self.student_emp.l10n_be_last_dimona_declaration_id, 'A dimona action should\'ve been triggered!')

    def test_salary_configurator_new_bike(self):
        version = self.employee.version_id
        bike_model = self._create_bike_model()
        version.write(version._get_benefit_values_company_bike_depreciated_cost({}, {
            'fold_company_bike_depreciated_cost': True,
            'select_company_bike_depreciated_cost': f'new-{bike_model.id}',
        }))
        self.assertTrue(version.transport_mode_bike)
        self.assertTrue(version.new_bike)
        self.assertEqual(version.company_bike_depreciated_cost, 50.0)
        # Still requested (and costing the employer) after a recompute of "Uses company bike"
        version.new_bike = True
        self.assertEqual(version.new_bike_model_id, bike_model)
        self.assertEqual(version.company_bike_depreciated_cost, 50.0)

    def test_salary_configurator_student_eco_checks(self):
        offer = self.env['hr.contract.salary.offer'].create({
            'employee_id': self.student_emp.id,
            'company_id': self.test_company.id,
        })
        with MockRequest(self.env):
            initial_values = HrContractSalary()._get_benefits_values(self.student_emp.version_id, offer)[-1]
        self.assertEqual(initial_values['eco_checks'], 0)

    def test_salary_configurator_benefits_order(self):
        """ The benefits without name are displayed in the section of the benefit before them. """
        custom_benefit = self.env['hr.contract.salary.benefit'].create({
            'name': 'Charging Station At Home',
            'structure_type_id': self.env.ref('hr.structure_type_employee_cp200').id,
            'is_configurable_benefit': True,
            'sequence': 23,
        })
        with MockRequest(self.env):
            benefits = HrContractSalary()._get_benefits(self.student_emp.version_id._get_values_dict(), self.env['hr.contract.salary.offer'])
        benefits = list(benefits)

        def position(xmlid):
            return benefits.index(self.env.ref(xmlid))

        company_car = position('l10n_be_hr_payroll.l10n_be_transport_company_car')
        self.assertEqual(position('l10n_be_hr_payroll.l10n_be_transport_temporary_car'), company_car + 1)
        self.assertGreater(position('l10n_be_hr_payroll.l10n_be_fuel_card'), company_car + 1)
        # Metro Kilometer shares its sequence with the custom benefit
        self.assertLess(position('l10n_be_hr_contract_salary.l10n_be_transport_public_metro_kilometer'), benefits.index(custom_benefit))

    def test_salary_configurator_keep_current_car(self):
        """ An employee ordering a new car keeps their current car as temporary car. """
        brand = self.env['fleet.vehicle.model.brand'].create({'name': 'Brand'})
        category = self.env['fleet.vehicle.model.category'].create({'name': 'Keep Current Car Category'})
        # can_be_requested is company dependent
        current_model, new_model = self.env['fleet.vehicle.model'].with_company(self.test_company).create([{
            'name': name,
            'brand_id': brand.id,
            'category_id': category.id,
            'vehicle_type': 'car',
            'can_be_requested': True,
            'default_recurring_cost_amount_depreciated': 450.0,
        } for name in ('Current Model', 'New Model')])
        current_car, pool_car = self.env['fleet.vehicle'].create([{
            'model_id': current_model.id,
            'company_id': self.test_company.id,
            'driver_id': self.student_emp.work_contact_id.id,
        }, {
            'model_id': current_model.id,
            'company_id': self.test_company.id,
            'plan_to_change_vehicle': True,
        }])
        version = self.student_emp.version_id
        version.write({'car_id': current_car.id, 'transport_mode_car': True})
        offer = self.env['hr.contract.salary.offer'].create({
            'employee_id': self.student_emp.id,
            'company_id': self.test_company.id,
        })
        controller = HrContractSalary()
        with MockRequest(self.env):
            self.assertEqual(controller._get_current_car(version, offer), current_car)
            values = controller._get_benefits_values(version, offer)
        dropdown_group_options, initial_values = values[-2], values[-1]

        temporary_cars = [
            value for options in dropdown_group_options['temporary_car_total_depreciated_cost'].values()
            for value, _label in options
        ]
        self.assertEqual(temporary_cars, [f'old-{current_car.id}'], "The pool cars are not proposed as temporary car")
        self.assertNotIn(f'old-{pool_car.id}', temporary_cars)
        self.assertEqual(initial_values['select_temporary_car_total_depreciated_cost'], f'old-{current_car.id}')

        # The cost of the car to order is displayed to the employee
        new_car_labels = dict(
            option for options in dropdown_group_options['company_car_total_depreciated_cost'].values()
            for option in options
        )
        self.assertIn(f'{round(new_model.default_total_depreciated_cost, 2)} €', new_car_labels[f'new-{new_model.id}'])

        # An applicant has no current car to keep
        applicant_offer = self.env['hr.contract.salary.offer'].create({'company_id': self.test_company.id})
        with MockRequest(self.env):
            self.assertFalse(controller._get_current_car(version, applicant_offer))

    def test_private_bicycle_cost(self):
        version = self.employee.version_id
        self.employee.km_home_work = 50
        self.assertEqual(version.l10n_be_bicyle_cost, 0)
        bike = self.env['fleet.vehicle'].create({
            'model_id': self._create_bike_model().id,
            'company_id': self.employee.company_id.id,
        })
        # The bicycle allowance is also due to the employees riding a company bike
        self.employee.bike_id = bike
        version.invalidate_recordset(['l10n_be_bicyle_cost'])
        with freeze_time('2026-05-01'):
            # 4 x min(10.80 € daily cap, 0.27 € x 50 km x 2)
            self.assertAlmostEqual(version.l10n_be_bicyle_cost, 43.2, places=2)
            self.assertAlmostEqual(self.env['hr.version']._get_private_bicycle_cost(50), 43.2, places=2)

    @freeze_time('2026-03-15')
    def test_offer_below_scale_warning_in_service_before_october_2009(self):
        """ The below scale warning of an offer uses the experience based on the age of the employees
        in service before 01/10/2009: 34 years old -> 13 years, not 17 years of seniority since 2009. """
        employee = self.create_employee({
            'name': 'In service since 2009',
            'birthday': date(1991, 10, 1),
            'date_version': date(2009, 1, 1),
            'contract_date_start': date(2009, 1, 1),
            'l10n_be_salary_scale_id': self.env.ref('l10n_be_hr_payroll.cp200_c').id,
            'wage': 3000,
        })
        offer = self.env['hr.contract.salary.offer'].create({
            'employee_id': employee.id,
            'company_id': employee.company_id.id,
        })
        self.assertEqual(offer.gross_wage, 3000)
        # Scale II, class C, 13 years: 3010.43 (17 years: 3163.20)
        self.assertEqual(
            offer.l10n_be_is_below_scale_warning,
            employee.version_id._get_min_wage_warning_message('seniority', 13, 3010.43, offer._fields['gross_wage'].string),
        )

    @freeze_time('2026-03-15')
    def test_offer_below_scale_warning_without_employee(self):
        """ The below scale warning of an offer for a contract template, without employee, uses the minimum
        wage without seniority. """
        template = self.env['hr.version'].create({
            'name': 'CP200 Template',
            'company_id': self.belgian_company.id,
            'structure_type_id': self.env.ref('hr.structure_type_employee_cp200').id,
            'l10n_be_joint_committee_id': self.env.ref('l10n_be_hr_payroll.l10n_be_joint_committee_200').id,
            'l10n_be_salary_scale_id': self.env.ref('l10n_be_hr_payroll.cp200_b').id,
            'contract_date_start': date(2026, 1, 1),
            'wage': 100,
        })
        offer = self.env['hr.contract.salary.offer'].create({
            'contract_template_id': template.id,
            'employee_version_id': template.id,
            'company_id': self.belgian_company.id,
        })
        self.assertFalse(offer.employee_id)
        self.assertEqual(offer.employee_version_id, template)
        # Scale I, class B, 0 year
        self.assertEqual(
            offer.l10n_be_is_below_scale_warning,
            template._get_min_wage_warning_message('seniority', 0, 2336.25, offer._fields['gross_wage'].string),
        )

    @freeze_time('2026-03-15')
    def test_offer_below_scale_warning_part_time(self):
        """ The minimum wage of a part-time offer is prorated with the exact work time ratio and rounded like
        the gross wage: 13h/40h, scale I, class A, 0 year: 2242.81 * 13 / 40 = 728.91. """
        calendar_13h = self.env['resource.calendar'].create({
            'name': '13h/40h',
            'company_id': self.belgian_company.id,
            'reference_calendar_id': self.resource_calendar_40.id,
            'attendance_ids': [
                (0, 0, {'dayofweek': '0', 'hour_from': 8, 'hour_to': 12}),
                (0, 0, {'dayofweek': '0', 'hour_from': 13, 'hour_to': 17}),
                (0, 0, {'dayofweek': '1', 'hour_from': 8, 'hour_to': 12}),
                (0, 0, {'dayofweek': '1', 'hour_from': 13, 'hour_to': 14}),
            ],
        })
        employee = self.create_employee({
            'name': 'Part-time 13h/40h',
            'date_version': date(2026, 1, 1),
            'contract_date_start': date(2026, 1, 1),
            'resource_calendar_id': calendar_13h.id,
            'l10n_be_salary_scale_id': self.env.ref('l10n_be_hr_payroll.cp200_a').id,
            'wage': 728.91,
        })
        offer = self.env['hr.contract.salary.offer'].create({
            'employee_id': employee.id,
            'company_id': employee.company_id.id,
        })
        self.assertEqual(offer.gross_wage, 728.91)
        self.assertFalse(offer.l10n_be_is_below_scale_warning, "The gross wage is the minimum wage")

    def test_offer_below_scale_warning_scale_ii_month_after_one_year(self):
        """ The below scale warning of an offer applies the CP200 salary scale II from the first day of the month
        following the month in which the employee has been active for 1 year. """
        with freeze_time('2025-02-15'):
            employee = self.create_employee({
                'name': 'Hired on 15/02/2025',
                'date_version': date(2025, 2, 15),
                'contract_date_start': date(2025, 2, 15),
                'l10n_be_salary_scale_id': self.env.ref('l10n_be_hr_payroll.cp200_a').id,
                'wage': 2249.57,
            })
        with freeze_time('2026-02-20'):
            offer = self.env['hr.contract.salary.offer'].create({
                'employee_id': employee.id,
                'company_id': employee.company_id.id,
            })
            self.assertEqual(offer.gross_wage, 2249.57)
            # Scale I, class A, 1 year: 2249.57 (scale II: 2310.30 from 01/03/2026)
            self.assertFalse(offer.l10n_be_is_below_scale_warning)
