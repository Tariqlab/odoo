# Part of Odoo. See LICENSE file for full copyright and licensing details.

from freezegun import freeze_time

from odoo.tests import tagged

from odoo.addons.hr_contract_salary.tests.test_employee_salary_configurator import (
    TestEmployeeSalaryConfigurator,
)
from odoo.addons.l10n_be_hr_payroll.tests.common import TestBelgiumCommon


@tagged('-at_install', 'post_install', 'post_install_l10n', 'salary')
class TestEmployeeSalaryConfiguratorBelgium(TestEmployeeSalaryConfigurator, TestBelgiumCommon):
    @classmethod
    @freeze_time('2022-01-01 09:00:00')
    def setUpClass(cls):
        super().setUpClass()

        cls.company_id.write({'country_id': cls.env.ref('base.be').id})
        cls.senior_dev_contract.structure_type_id = cls.env.ref('hr.structure_type_employee_cp200').id
        cls.employee_1.structure_type_id = cls.env.ref('hr.structure_type_employee_cp200').id
        cls.employee = cls.employee_1

        cls.company_id.current_payroll_config_id.l10n_be_employer_category_id = cls.env.ref('l10n_be_hr_payroll.l10n_be_employer_category_00010')

    def test_employee_salary_configurator_flow(self):
        with freeze_time("2022-01-01 12:00:00"):
            self.start_tour("/odoo", 'hr_contract_salary_employee_flow_tour_belgium', login='admin', timeout=350)
            self.assertEqual(self.employee.bank_account_ids.holder_name, "Mohamed Dallash", "Account Holder name should have the same value as the one on the salary configurator")

    def test_employee_salary_configurator_keep_current_car(self):
        """ An employee ordering a new car keeps their current car until the new one arrives. """
        self.env.ref('l10n_be_hr_payroll.l10n_be_transport_temporary_car').active = True
        brand = self.env['fleet.vehicle.model.brand'].create({'name': 'Brand'})
        category = self.env['fleet.vehicle.model.category'].create({'name': 'Keep Current Car Category'})
        current_model, _new_model = self.env['fleet.vehicle.model'].with_company(self.company_id).create([{
            'name': name,
            'brand_id': brand.id,
            'category_id': category.id,
            'vehicle_type': 'car',
            'can_be_requested': True,
            'default_recurring_cost_amount_depreciated': 450.0,
        } for name in ('Current Model', 'New Model')])
        current_car, _pool_car = self.env['fleet.vehicle'].create([{
            'model_id': current_model.id,
            'company_id': self.company_id.id,
            'driver_id': self.employee.work_contact_id.id,
        }, {
            'model_id': current_model.id,
            'company_id': self.company_id.id,
        }])
        self.employee.version_id.write({'car_id': current_car.id, 'transport_mode_car': True})
        offer = self.env['hr.contract.salary.offer'].create({
            'employee_id': self.employee.id,
            'employee_version_id': self.employee.version_id.id,
            'company_id': self.company_id.id,
            'new_car_options': 'all_options',
        })
        self.start_tour(f"/salary_package/simulation/offer/{offer.id}", 'hr_contract_salary_keep_current_car_tour', login='admin', timeout=100)
