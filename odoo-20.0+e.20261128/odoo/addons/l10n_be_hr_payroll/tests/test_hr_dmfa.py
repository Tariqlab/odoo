
from datetime import date, datetime
from dateutil.relativedelta import relativedelta
from freezegun import freeze_time
from unittest.mock import patch

from odoo.addons.base.models.ir_module import IrModuleModule
from odoo.tests import Form, new_test_user, tagged
from odoo.exceptions import UserError, ValidationError
from .common import TestPayrollCommon


@tagged('post_install_l10n', 'post_install', '-at_install', 'payroll_dmfa')
class TestPayrollDmfa(TestPayrollCommon):

    """
    Other dmfa tests there :
        test_l10n_be_hr_payroll_account/tests/test_dmfa.py
    """

    _multibranch_setup = True

    """
    Prerequisites for a dmfa report:
       Companies need following properties to be set:
            - employer_category_id.dmfa_code
            - onss_registration_number
            - l10n_be_company_number
       Employees need:
            - niss
            - address_id (that matches a l10n_be.dmfa.local.unit)
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

    def test_report_can_only_be_generated_from_root_company(self):
        companies = self.multibranch_company
        with self.assertRaises(UserError):
            self.env['l10n_be.dmfa'].with_company(companies[1]).create({})

    def test_web_dmfa_correction_keeps_reference(self):
        dmfa = self.env['l10n_be.dmfa'].with_company(self.belgian_company).create({
            'name': 'DMFA-REF-1',
            'year': '2026',
            'quarter': '1',
            'declaration_method': 'web',
        })
        modification = self.env['l10n_be.dmfa'].browse(dmfa.action_correct_web_dmfa()['res_id'])
        self.assertEqual(modification.parent_id, dmfa)
        self.assertEqual(modification.declaration_type, 'modification')
        self.assertEqual(modification.name, 'DMFA-REF-1')

    def test_natural_person_state_changes(self):
        """ The changes of a worker record since the last declaration are kept on the state of the natural person """
        state = self.env['l10n_be.dmfa.natural_person.state'].create({
            'niss': '93051822361',
            'quarter_start': date(2026, 4, 1),
            'quarter_end': date(2026, 6, 30),
            'worker_record_data': {'015': {'occupations': [{'date': '2026-04-01'}]}},
        })
        # Another worker code
        state.validate_changes({'occupations': [{'date': date(2026, 5, 1)}]}, '495')
        self.assertEqual(state.worker_record_data['495'], {'occupations': [{'date': '2026-05-01'}], 'update_action': 3})
        self.assertEqual(state.version_number, '1')
        # Unchanged, the dates being compared as stored
        state.validate_changes({'occupations': [{'date': date(2026, 4, 1)}]}, '015')
        self.assertEqual(state.worker_record_data['015']['update_action'], 9)
        self.assertEqual(state.version_number, '1')
        # Changed
        state.validate_changes({'occupations': [{'date': date(2026, 4, 2)}]}, '015')
        self.assertEqual(state.worker_record_data['015'], {'occupations': [{'date': '2026-04-02'}], 'update_action': 1})
        self.assertEqual(state.version_number, '2')

    def test_natural_person_state_consultation(self):
        """ The worker records of a DmfA consultation become the reference states of the natural persons """
        niss = '93051822361'
        state = self.env['l10n_be.dmfa.natural_person.state'].create({
            'niss': niss,
            'quarter_start': date(2026, 4, 1),
            'quarter_end': date(2026, 6, 30),
            'worker_record_data': {'015': {'occupations': [], 'update_action': 3}},
            'version_number': '4',
        })

        def worker_record(worker_code, contract_id):
            return {
                'WorkerCode': worker_code,
                'WorkerRecordVersionNbr': '2',
                'OccupationConsultation': {'OccupationUserReference': contract_id, 'OccupationVersionNbr': '3'},
            }

        self.env['l10n.be.onss.declaration']._sync_consultation_data({
            'Quarter': '20262',
            'NaturalPersonConsult': [{
                'INSS': niss,
                'NaturalPersonPID': '111',
                'DeclNaturalPersonPID': '222',
                'DeclNaturalPersonVersionNbr': '5',
                'WorkerRecordConsult': [worker_record('015', '1'), worker_record('495', '2')],
            }, {
                # Unknown natural person, ignored
                'INSS': '00000000000',
                'WorkerRecordConsult': worker_record('015', '3'),
            }],
        })
        self.assertEqual(set(state.worker_record_data), {'015', '495'})
        self.assertEqual(state.worker_record_data['495']['update_action'], 9)
        self.assertEqual(state.version_number, '5')
        self.assertEqual(state.occupation_version_map, {'1': '00000000003', '2': '00000000003'})

    def test_include_child_branches_in_report(self):
        companies = self.belgian_company | self.multibranch_company
        # company 0 -> root / no child
        # company 1 (is parent of) company 2 (is parent of) company 3
        target_company = companies[1]

        self.env['hr.work.location'].search([('company_id', 'in', companies.ids), ('location_type', '=', 'dmfa_unit')]).bce_code = '8888888374'

        employees = self.create_employee(
            [{
                'name': f'Employee {company.name}',
                'company_id': company.id,
                'contract_date_start': date(2026, 1, 1),
                'niss': self.generate_fake_niss(),
                'address_id': company.partner_id.id,
            }
            for company in companies])

        self.create_and_validate_payslips(employees=employees, year=2026, months=[1])

        dmfa = self.env['l10n_be.dmfa'].with_company(target_company).create({
            'year': 2026,
            'quarter': '1',
        })
        rendered_data = dmfa._get_rendering_data()

        reported_companies = rendered_data['data']['branch_ids']
        expected_branches = companies[1:]
        self.assertEqual(reported_companies, expected_branches, "DMFA report should include 3 companies 1-2-3")

        reported_employees = rendered_data['natural_persons']
        self.assertEqual(len(reported_employees), 3, "Expected 3 natural persons, one per company")

    def test_dmfa_reorganisation_measure_undefined_schedule(self):
        """
        An undefined working schedule has no attendances, so the reorganisation
        measure set by hand on the schedule is the one declared in the DmfA.
        """
        self.env['hr.work.location'].search([('company_id', '=', self.belgian_company.id), ('location_type', '=', 'dmfa_unit')]).bce_code = '8888888883'
        calendar = self.env['resource.calendar'].create({
            'name': 'Undefined Partial Career Break',
            'company_id': self.belgian_company.id,
            'calendar_type': 'undefined',
            'hours_per_week': 30.4,
            'days_per_week': 4,
        })
        calendar.l10n_be_reorganisation_measure_ids = self.env.ref('l10n_be_hr_payroll.l10n_be_reorganisation_measure_009_4')
        employee = self.create_employee({
            'name': 'Employee Undefined Schedule',
            'resource_calendar_id': calendar.id,
            'contract_date_start': date(2026, 1, 1),
            'date_version': date(2026, 1, 1),
            'niss': self.generate_fake_niss(),
            'address_id': self.belgian_company.partner_id.id,
        })
        self.create_and_validate_payslips(employees=employee, year=2026, months=[1])

        dmfa = self.env['l10n_be.dmfa'].with_company(self.belgian_company).create({
            'year': 2026,
            'quarter': '1',
        })
        natural_person = dmfa._get_rendering_data()['natural_persons'][0]
        occupation = natural_person.worker_records[0].occupations[0]
        # 4/5 time credit of a 38h / 5 days worker
        self.assertEqual(occupation.reorganisation_measure, 4)
        self.assertEqual(occupation.is_parttime, 0)
        self.assertEqual(occupation.days_per_week, '400')
        self.assertEqual(occupation.mean_working_hours, '3040')
        self.assertEqual(occupation.ref_mean_working_hours, '3800')

        # A complete career break: no hours a week, not derived from the services of the occupation
        calendar.write({'hours_per_week': 0, 'days_per_week': 0})
        calendar.l10n_be_reorganisation_measure_ids = self.env.ref('l10n_be_hr_payroll.l10n_be_reorganisation_measure_009_3')
        natural_person = dmfa._get_rendering_data()['natural_persons'][0]
        occupation = natural_person.worker_records[0].occupations[0]
        self.assertEqual(occupation.reorganisation_measure, 3)
        self.assertFalse(occupation.derived_hours)
        self.assertEqual(occupation.mean_working_hours, '0000')
        self.assertEqual(occupation.is_parttime, 0)

        # At 100%, there is no working time reorganisation to declare
        calendar.hours_per_week = 38
        calendar.days_per_week = 5
        natural_person = dmfa._get_rendering_data()['natural_persons'][0]
        occupation = natural_person.worker_records[0].occupations[0]
        self.assertEqual(occupation.reorganisation_measure, -1)

        # Back to 100% in the form, the measure set by hand is cleared
        calendar.write({'hours_per_week': 30.4, 'days_per_week': 4, 'full_time_required_hours': 38})
        calendar.l10n_be_reorganisation_measure_ids = self.env.ref('l10n_be_hr_payroll.l10n_be_reorganisation_measure_009_4')
        with Form(calendar) as calendar_form:
            calendar_form.hours_per_week = 38
        self.assertFalse(calendar.l10n_be_reorganisation_measure_ids)

    @freeze_time('2026-07-01')
    def test_dmfa_warnings(self):
        """
        We have 12 warnings, the conditions for 3 of which are already
        satisfied for Employee Test. These are the following:

        - Missing NISS for employee
        - Missing DIMONA for period
        - Quarter not ended (the report is of the current quarter)

        The rest need to be activated:
        - Invalid DMFA work address
        - Missing company employer class
        - Missing ONSS company ID
        - Invalid work entry type dmfa code
        - Invalid vehicle license plate
        - Quarter working days incompatibility
        - Quarter working schedule incompatibility
        - Missing termination dates
        - Missing employee worker code
        """
        self.env = self.env(context=dict(self.env.context, hr_payroll_force_compute_issue=True))
        # Change the employee address to a work address that is not linked to a location unit
        self.employee_test.address_id = self.env['res.partner'].create({'name': 'Invalid Work Address'})
        # Remove employer category from company
        self.env.company.current_payroll_config_id.l10n_be_employer_category_id = False
        # Remove ONSS company Id
        self.env.company.current_payroll_config_id.l10n_be_company_number = False
        # For some reason there is no record of res.config.settings for the company
        self.env['res.config.settings'].create({'company_id': self.env.company.id})
        # Pick a random employee, i.e. Employee Test and make a paid payslip for it to be eligible for DMFA.
        # The payslip needs to be paid because cars are only considered in that case, not validated
        emp_id = self.employee_test.id
        payslip = self.env['hr.payslip'].create({'employee_id': emp_id, 'name': 'test payslip 1'})
        payslip.state = 'paid'
        # Remove the DMFA code on the Attendance work entry type
        payslip.worked_days_line_ids.work_entry_type_id.dmfa_code = False
        # Take a car, assign it to our company, make the license plate too long and assign it to the employee
        brand = self.env["fleet.vehicle.model.brand"].create({
            "name": "Ferrari",
        })
        model = self.env["fleet.vehicle.model"].create({
            "brand_id": brand.id,
            "name": "A good one",
        })
        car = self.env["fleet.vehicle"].create({'model_id': model.id, 'license_plate': '2-ASD-345'})
        car.company_id = self.env.company.id
        car.license_plate += '0000000000'
        self.employee_test.car_id = car
        # Make 4 more payslips for the quarter (1 has already been created) to make the amount of worked days
        # higher than the amount of days present in the quarter
        payslips = self.env['hr.payslip'].create([
            {
                'employee_id': emp_id,
                'name': 'test payslip 2',
                'date_from': datetime.now() + relativedelta(months=1),
            },
            {
                'employee_id': emp_id,
                'name': 'test payslip 3',
                'date_from': datetime.now() + relativedelta(months=2),
            },
            {
                'employee_id': emp_id,
                'name': 'test payslip 4',
                'date_from': datetime.now() + relativedelta(months=1),
            },
            {
                'employee_id': emp_id,
                'name': 'test payslip 5',
                'date_from': datetime.now() + relativedelta(months=2),
            },
        ])
        payslips.state = 'paid'
        # Make a payslip with Termination Fees pay structure
        termination_fees_struct_id = self.env['hr.payroll.structure'].search([('name', '=', 'Termination Fees (BE)')]).id
        term_payslip = self.env['hr.payslip'].create(
            {
                'employee_id': emp_id,
                'name': 'termination test payslip',
                'date_from': datetime.now(),
                'struct_id': termination_fees_struct_id,
            }
        )
        term_payslip.state = 'paid'
        # Remove the worker code from the employee
        self.employee_test.l10n_be_worker_code_id = False

        # Create DMFA and compute issues
        dmfa = self.env['l10n_be.dmfa'].create({'company_id': self.env.company.id})
        dmfa._compute_issues()
        messages = [issue['message'] for issue in dmfa.issues.values()]
        self.assertEqual(len(messages), 11)
        expected_messages = [
            'Employees with work address missing ONSS code',
            'Missing NISS for employees',
            'Employees missing DMFA worker code',
            'Missing employer category for company',
            'Missing ONSS company ID for company',
            'Termination payslips missing notice period dates',
            'Employees exceeding quarterly occupation days',
            'Occupation days mismatch working schedule',
            'Time types missing DMFA code',
            'DMFA employees missing DIMONA',
            "The quarter isn't ended yet",
        ]
        for expected_message in expected_messages:
            self.assertTrue(any(msg.startswith(expected_message) for msg in messages), f"Expected warning starting with '{expected_message}' not found in messages.")

    def test_dmfa_blocking_issues(self):
        self.env = self.env(context=dict(self.env.context, hr_payroll_force_compute_issue=True))
        dmfa = self.env['l10n_be.dmfa'].create({
            'company_id': self.belgian_company.id,
            'year': 2026,
            'quarter': '1',
        })
        self.assertFalse(dmfa.is_invalid)

        # Missing ONSS company ID is a danger issue, only raised when the company has settings records
        self.belgian_company.current_payroll_config_id.l10n_be_company_number = False
        self.env['res.config.settings'].create({'company_id': self.belgian_company.id})
        dmfa.invalidate_recordset(['issues', 'is_invalid'])
        self.assertTrue(dmfa.is_invalid)
        with self.assertRaises(UserError):
            dmfa._get_rendering_data()

    @freeze_time('2026-05-15')
    def test_dmfa_new_form_issues(self):
        """ Opening a new DmfA form evaluates the issues of an unsaved record """
        self.env = self.env(context=dict(self.env.context, hr_payroll_force_compute_issue=True))
        # a validated payslip of the default quarter
        self.env['hr.payslip'].create({
            'employee_id': self.employee_test.id,
            'name': 'Payslip',
            'date_from': date(2026, 4, 1),
            'date_to': date(2026, 4, 30),
        }).state = 'validated'
        values = self.env['l10n_be.dmfa'].onchange({}, [], {'year': {}, 'quarter': {}, 'issues': {}})['value']
        self.assertEqual(values['year'], '2026')
        self.assertEqual(Form(self.env['l10n_be.dmfa']).quarter, '2')

    @freeze_time('2026-05-15')
    def test_dmfa_quarter_not_ended(self):
        """ The ONSS only accepts the declarations of the ended quarters """
        self.env = self.env(context=dict(self.env.context, hr_payroll_force_compute_issue=True))

        def messages(quarter):
            dmfa = self.env['l10n_be.dmfa'].create({'company_id': self.env.company.id, 'year': '2026', 'quarter': quarter})
            dmfa._compute_issues()
            return [issue['message'] for issue in (dmfa.issues or {}).values()]

        self.assertIn("The quarter isn't ended yet: it can only be declared from 01/07/2026.", messages('2'))
        self.assertFalse(any(message.startswith("The quarter isn't ended yet") for message in messages('1')))

    def test_dmfa_without_expeditor_number(self):
        """ A DmfA is created before the expeditor number of the company is configured """
        self.env.company.onss_expeditor_number = False
        self.assertFalse(Form(self.env['l10n_be.dmfa']).dmfa_pdf_filename)
        dmfa = self.env['l10n_be.dmfa'].create({'company_id': self.env.company.id, 'year': '2026', 'quarter': '1'})
        self.assertFalse(dmfa.dmfa_pdf_filename)

    @freeze_time('2026-05-15')
    def test_dmfa_draft_payslips(self):
        """ The payslips of the quarter that aren't validated aren't declared """
        self.env = self.env(context=dict(self.env.context, hr_payroll_force_compute_issue=True))
        payslip = self.env['hr.payslip'].create({
            'employee_id': self.employee_test.id,
            'name': 'Draft payslip',
            'date_from': date(2026, 2, 1),
            'date_to': date(2026, 2, 28),
        })

        dmfa = self.env['l10n_be.dmfa'].create({'company_id': self.env.company.id, 'year': '2026', 'quarter': '1'})

        def messages():
            dmfa._compute_issues()
            return [issue['message'] for issue in (dmfa.issues or {}).values()]

        self.assertIn("1 payslips of the quarter aren't validated, they won't be declared: %s" % self.employee_test.name, messages())
        payslip.state = 'validated'
        self.assertFalse(any("aren't validated" in message for message in messages()))

    @freeze_time('2026-05-15')
    def test_dmfa_payslip_of_archived_version(self):
        """ The issues are computed with a payslip of an archived version during an open-ended occupation """
        self.env = self.env(context=dict(self.env.context, hr_payroll_force_compute_issue=True))
        old_version = self.employee_test.version_id
        self.employee_test.create_version({'date_version': date(2026, 3, 1)})
        payslip = self.env['hr.payslip'].create({
            'employee_id': self.employee_test.id,
            'version_id': old_version.id,
            'name': 'Payslip',
            'date_from': date(2026, 2, 1),
            'date_to': date(2026, 2, 28),
        })
        old_version.active = False
        payslip.state = 'validated'
        dmfa = self.env['l10n_be.dmfa'].create({'company_id': self.env.company.id, 'year': '2026', 'quarter': '1'})
        self.assertIn(payslip, dmfa.payslip_ids)
        dmfa._compute_issues()
        self.assertFalse(any("Wrong warning computation code" in issue['message'] for issue in (dmfa.issues or {}).values()))

    @freeze_time('2026-05-15')
    def test_dmfa_missing_employer_class_and_company_number(self):
        """ The employer class and the company number of the configuration are declared """
        self.env = self.env(context=dict(self.env.context, hr_payroll_force_compute_issue=True))
        self.env.company.current_payroll_config_id.write({
            'l10n_be_employer_category_id': False,
            'l10n_be_company_number': False,
        })
        dmfa = self.env['l10n_be.dmfa'].create({'company_id': self.env.company.id, 'year': '2026', 'quarter': '1'})
        dmfa._compute_issues()
        messages = [issue['message'] for issue in (dmfa.issues or {}).values()]
        self.assertIn("Missing employer category for company: %s." % self.env.company.name, messages)
        self.assertIn("Missing ONSS company ID for company: %s." % self.env.company.name, messages)

    @freeze_time('2026-05-15')
    def test_dmfa_invalid_niss(self):
        """ A NISS with a wrong check number is refused by the ONSS """
        self.env = self.env(context=dict(self.env.context, hr_payroll_force_compute_issue=True))
        self.env['hr.payslip'].create({
            'employee_id': self.employee_test.id,
            'name': 'Payslip',
            'date_from': date(2026, 2, 1),
            'date_to': date(2026, 2, 28),
        }).state = 'validated'
        dmfa = self.env['l10n_be.dmfa'].create({'company_id': self.env.company.id, 'year': '2026', 'quarter': '1'})

        def messages():
            dmfa._compute_issues()
            return [issue['message'] for issue in (dmfa.issues or {}).values()]

        # The NISS are checked when saved, but not the ones saved before that check
        self.env.cr.execute("UPDATE hr_employee SET niss = '85010100116' WHERE id = %s", [self.employee_test.id])
        self.employee_test.invalidate_recordset(['niss'])
        self.assertIn("Invalid NISS for employees %s" % self.employee_test.name, messages())
        self.employee_test.niss = '85010100115'
        self.assertFalse(any(message.startswith("Invalid NISS") for message in messages()))

    @freeze_time('2026-05-15')
    def test_dmfa_warning_archived_employees(self):
        """ The archived employees should be shown when we click to the action of the warning Missing NISS for employees """
        self.env = self.env(context=dict(self.env.context, hr_payroll_force_compute_issue=True))
        employees = self.employee_test | self.employee_a
        employees.niss = False
        self.env['hr.payslip'].create([{
            'employee_id': employee.id,
            'name': 'Payslip',
            'date_from': date(2026, 2, 1),
            'date_to': date(2026, 2, 28),
        } for employee in employees]).state = 'validated'
        self.employee_a.action_archive()
        dmfa = self.env['l10n_be.dmfa'].create({'company_id': self.env.company.id, 'year': '2026', 'quarter': '1'})
        dmfa._compute_issues()

        issue = next(issue for issue in dmfa.issues.values() if issue['message'].startswith("Missing NISS for employees"))
        self.assertEqual(self.env['hr.employee'].search(issue['action']['domain']), employees)

    @freeze_time('2026-05-15')
    def test_dmfa_warning_invalid_niss_archived_employees(self):
        """ The archived employees are also shown by the other DMFA warnings opening a list of employees """
        self.env = self.env(context=dict(self.env.context, hr_payroll_force_compute_issue=True))
        employees = self.employee_test | self.employee_a
        self.env['hr.payslip'].create([{
            'employee_id': employee.id,
            'name': 'Payslip',
            'date_from': date(2026, 2, 1),
            'date_to': date(2026, 2, 28),
        } for employee in employees]).state = 'validated'
        # The NISS are checked when saved, but not the ones saved before that check
        self.env.cr.execute("UPDATE hr_employee SET niss = '85010100116' WHERE id IN %s", [tuple(employees.ids)])
        employees.invalidate_recordset(['niss'])
        self.employee_a.action_archive()
        dmfa = self.env['l10n_be.dmfa'].create({'company_id': self.env.company.id, 'year': '2026', 'quarter': '1'})
        dmfa._compute_issues()

        issue = next(issue for issue in dmfa.issues.values() if issue['message'].startswith("Invalid NISS for employees"))
        self.assertEqual(self.env['hr.employee'].search(issue['action']['domain']), employees)

    @freeze_time('2026-05-15')
    def test_dmfa_unit_without_code(self):
        """ The establishment unit code of the work address is declared on each occupation """
        self.env = self.env(context=dict(self.env.context, hr_payroll_force_compute_issue=True))
        self.env['hr.payslip'].create({
            'employee_id': self.employee_test.id,
            'name': 'Payslip',
            'date_from': date(2026, 2, 1),
            'date_to': date(2026, 2, 28),
        }).state = 'validated'
        unit = self.env['hr.work.location'].search([
            ('address_id', '=', self.employee_test.address_id.id), ('location_type', '=', 'dmfa_unit')])
        self.assertTrue(unit)
        dmfa = self.env['l10n_be.dmfa'].create({'company_id': self.env.company.id, 'year': '2026', 'quarter': '1'})

        def messages():
            dmfa._compute_issues()
            return [issue['message'] for issue in (dmfa.issues or {}).values()]

        unit.bce_code = False
        self.assertIn("DMFA units without establishment unit code %s" % unit.name, messages())
        unit.bce_code = '8888888374'
        self.assertFalse(any(message.startswith("DMFA units without") for message in messages()))

    def test_work_location_does_not_replace_dmfa_unit(self):
        """ Only a DmfA unit of the version's company is the location unit of the version: creating another
            kind of work location at the same address, or a DmfA unit of another company, doesn't replace it. """
        version = self.employee_test.version_id
        unit = self.env['hr.work.location'].search([
            ('address_id', '=', version.address_id.id), ('location_type', '=', 'dmfa_unit')])
        self.assertEqual(version.l10n_be_location_unit, unit)

        self.env['hr.work.location'].create({
            'name': 'Home',
            'location_type': 'home',
            'company_id': version.company_id.id,
            'address_id': version.address_id.id,
        })
        self.assertEqual(version.l10n_be_location_unit, unit)

        other_company = self.env['res.company'].create({'name': 'Other Company', 'country_id': self.env.ref('base.be').id})
        self.env['hr.work.location'].create({
            'name': 'Other Unit',
            'location_type': 'dmfa_unit',
            'company_id': other_company.id,
            'address_id': version.address_id.id,
        })
        self.assertEqual(version.l10n_be_location_unit, unit)

        version.address_id = self.env['res.partner'].create({'name': 'Other Address'})
        self.assertFalse(version.l10n_be_location_unit)
        unit.address_id = version.address_id
        self.assertEqual(version.l10n_be_location_unit, unit)

    def test_dmfa_unit_competence_from_address_city(self):
        """ The competence of a DmfA unit is proposed from the city of its address, also without a city record. """
        address = self.env['res.partner'].create({
            'name': 'Floreffe Site',
            'country_id': self.env.ref('base.be').id,
            'zip': '5150',
            'city': 'Floreffe',
        })
        with Form(self.env['hr.work.location'].with_company(self.belgian_company)) as unit_form:
            unit_form.name = 'Floreffe Unit'
            unit_form.location_type = 'dmfa_unit'
            unit_form.address_id = address
            self.assertEqual(unit_form.competence, 'wa')

    def test_dmfa_unit_language_installed_by_payroll_manager(self):
        """ A payroll manager who isn't an administrator can give an inactive payslip language to a DmfA unit:
            the language is installed for him. """
        payroll_manager = new_test_user(
            self.env, login='be_payroll_manager', groups='hr_payroll.group_hr_payroll_manager',
            company_id=self.belgian_company.id, company_ids=[(6, 0, self.belgian_company.ids)])
        lang_de = self.env.ref('base.lang_de').with_context(active_test=False)
        lang_de.active = False
        with patch.object(self.registry['base.language.install'], 'lang_install', autospec=True) as lang_install:
            self.env['hr.work.location'].with_user(payroll_manager).with_company(self.belgian_company).create({
                'name': 'German Speaking Unit',
                'location_type': 'dmfa_unit',
                'company_id': self.belgian_company.id,
                'address_id': self.env['res.partner'].create({'name': 'Eupen'}).id,
                'payslip_language_id': lang_de.id,
            })
        lang_install.assert_called_once()

    @freeze_time('2026-05-15')
    def test_dmfa_refused_flexi_worker_code(self):
        """ A flexi-job whose Dimona flexi was refused is declared as an ordinary worker """
        self.env = self.env(context=dict(self.env.context, hr_payroll_force_compute_issue=True))
        self.env['hr.payslip'].create({
            'employee_id': self.employee_test.id,
            'name': 'Payslip',
            'date_from': date(2026, 2, 1),
            'date_to': date(2026, 2, 28),
        }).state = 'validated'
        version = self.employee_test.version_id
        worker_codes = self.env['l10n.be.worker.code'].search([('dmfa_code', 'in', ('450', '495'))]).grouped('dmfa_code')
        self.env.cr.execute("""
            UPDATE hr_version SET l10n_be_dimona_category = 'flx', l10n_be_refused_flexijob = TRUE, l10n_be_worker_code_id = %s
            WHERE id = %s""", [worker_codes['450'].id, version.id])
        version.invalidate_recordset()
        dmfa = self.env['l10n_be.dmfa'].create({'company_id': self.env.company.id, 'year': '2026', 'quarter': '1'})

        def messages():
            dmfa._compute_issues()
            return [issue['message'] for issue in (dmfa.issues or {}).values()]

        self.assertTrue(any(message.startswith("Refused flexi-jobs are declared as ordinary workers") for message in messages()))
        self.env.cr.execute("UPDATE hr_version SET l10n_be_worker_code_id = %s WHERE id = %s", [worker_codes['495'].id, version.id])
        version.invalidate_recordset()
        self.assertFalse(any(message.startswith("Refused flexi-jobs") for message in messages()))

    @freeze_time('2026-05-15')
    def test_dmfa_flexi_worker_code(self):
        """ A flexi-job is declared with the worker code 050 or 450, and only the flexi-jobs are """
        self.env = self.env(context=dict(self.env.context, hr_payroll_force_compute_issue=True))
        self.env['hr.payslip'].create({
            'employee_id': self.employee_test.id,
            'name': 'Payslip',
            'date_from': date(2026, 2, 1),
            'date_to': date(2026, 2, 28),
        }).state = 'validated'
        version = self.employee_test.version_id
        worker_codes = self.env['l10n.be.worker.code'].search([('dmfa_code', 'in', ('450', '495'))]).grouped('dmfa_code')
        dmfa = self.env['l10n_be.dmfa'].create({'company_id': self.env.company.id, 'year': '2026', 'quarter': '1'})

        def has_warning(dimona_category, worker_code):
            self.env.cr.execute("""
                UPDATE hr_version SET l10n_be_dimona_category = %s, l10n_be_worker_code_id = %s
                WHERE id = %s""", [dimona_category, worker_codes[worker_code].id, version.id])
            version.invalidate_recordset()
            dmfa._compute_issues()
            return any(issue['message'].startswith("The flexi-jobs are declared with the worker code 050 or 450")
                       for issue in (dmfa.issues or {}).values())

        self.assertTrue(has_warning('flx', '495'))
        self.assertFalse(has_warning('flx', '450'))
        self.assertTrue(has_warning('oth', '450'))
        self.assertFalse(has_warning('oth', '495'))

    @freeze_time('2026-05-15')
    def test_dmfa_work_exemption_date(self):
        """ The start date of an exemption from work is mandatory in the block of the activation contribution """
        self.env = self.env(context=dict(self.env.context, hr_payroll_force_compute_issue=True))
        self.env['hr.payslip'].create({
            'employee_id': self.employee_test.id,
            'name': 'Payslip',
            'date_from': date(2026, 2, 1),
            'date_to': date(2026, 2, 28),
        }).state = 'validated'
        version = self.employee_test.version_id
        version.l10n_be_work_exemption = '2'
        dmfa = self.env['l10n_be.dmfa'].create({'company_id': self.env.company.id, 'year': '2026', 'quarter': '1'})

        def messages():
            dmfa._compute_issues()
            return [issue['message'] for issue in (dmfa.issues or {}).values()]

        self.assertTrue(any(message.startswith("The exemption from work of these employees has no start date") for message in messages()))
        version.l10n_be_work_exemption_date = date(2025, 12, 1)
        self.assertFalse(any(message.startswith("The exemption from work") for message in messages()))

    @freeze_time('2026-05-15')
    def test_dmfa_complementary_indemnity_worker_code(self):
        """ The complementary indemnities (RCC/RCIC) can't be declared by Odoo """
        self.env = self.env(context=dict(self.env.context, hr_payroll_force_compute_issue=True))
        self.env['hr.payslip'].create({
            'employee_id': self.employee_test.id,
            'name': 'Payslip',
            'date_from': date(2026, 2, 1),
            'date_to': date(2026, 2, 28),
        }).state = 'validated'
        rcc_code = self.env['l10n.be.worker.code'].search([('dmfa_code', '=', '879')])
        self.assertTrue(rcc_code)
        self.env.cr.execute("UPDATE hr_version SET l10n_be_worker_code_id = %s WHERE id = %s", [rcc_code.id, self.employee_test.version_id.id])
        self.employee_test.version_id.invalidate_recordset()
        dmfa = self.env['l10n_be.dmfa'].create({'company_id': self.env.company.id, 'year': '2026', 'quarter': '1'})
        dmfa._compute_issues()
        messages = [issue['message'] for issue in (dmfa.issues or {}).values()]
        self.assertTrue(any(message.startswith("The complementary indemnities (RCC, RCIC") for message in messages))

    @freeze_time('2026-05-15')
    def test_dmfa_unit_invalid_code(self):
        """ The last 2 digits of the establishment unit code are its check number (97 - the first 8 digits modulo 97) """
        self.env = self.env(context=dict(self.env.context, hr_payroll_force_compute_issue=True))
        self.env['hr.payslip'].create({
            'employee_id': self.employee_test.id,
            'name': 'Payslip',
            'date_from': date(2026, 2, 1),
            'date_to': date(2026, 2, 28),
        }).state = 'validated'
        unit = self.env['hr.work.location'].search([
            ('address_id', '=', self.employee_test.address_id.id), ('location_type', '=', 'dmfa_unit')])
        dmfa = self.env['l10n_be.dmfa'].create({'company_id': self.env.company.id, 'year': '2026', 'quarter': '1'})

        def messages():
            dmfa._compute_issues()
            return [issue['message'] for issue in (dmfa.issues or {}).values()]

        unit.bce_code = '8888888375'
        self.assertIn("DMFA units with an invalid establishment unit code %s" % unit.name, messages())
        unit.bce_code = '8999999104'  # an official fictitious code
        self.assertFalse(any(message.startswith("DMFA units with an invalid") for message in messages()))

    @freeze_time('2026-05-15')
    def test_dmfa_student_hours(self):
        """ The student hours of a quarter can't exceed 650 """
        self.env = self.env(context=dict(self.env.context, hr_payroll_force_compute_issue=True))
        version = self.employee_test.version_id
        self.env.cr.execute("UPDATE hr_version SET l10n_be_dimona_category = 'stu' WHERE id = %s", [version.id])
        version.invalidate_recordset()
        attendance = self.env.ref('hr_work_entry.be_work_entry_type_attendance')
        self.assertEqual(attendance.code, '002.00')
        payslip = self.env['hr.payslip'].create({
            'employee_id': self.employee_test.id,
            'name': 'Payslip',
            'date_from': date(2026, 2, 1),
            'date_to': date(2026, 2, 28),
            'worked_days_line_ids': [(0, 0, {
                'work_entry_type_id': attendance.id,
                'version_id': version.id,
                'number_of_days': 92,
                'number_of_hours': 700,
            })],
        })
        payslip.state = 'validated'
        dmfa = self.env['l10n_be.dmfa'].create({'company_id': self.env.company.id, 'year': '2026', 'quarter': '1'})

        def messages():
            dmfa._compute_issues()
            return [issue['message'] for issue in (dmfa.issues or {}).values()]

        self.assertTrue(any(message.startswith("Students with more than 650 hours") for message in messages()))
        work = payslip.worked_days_line_ids
        work.number_of_hours = 600
        self.assertFalse(any(message.startswith("Students with more than 650 hours") for message in messages()))
        # a paid public holiday not worked isn't deducted from the quota
        public_holiday = work.copy({
            'payslip_id': payslip.id, 'number_of_days': 13, 'number_of_hours': 100,
            'work_entry_type_id': self.env.ref('hr_work_entry.l10n_be_work_entry_type_bank_holiday').id,
        })
        self.assertTrue(public_holiday.is_paid)
        self.assertFalse(any(message.startswith("Students with more than 650 hours") for message in messages()))
        # the hours worked on a public holiday are, and the hours of the quarter are rounded up: 650h30 counts 651h
        work.copy({
            'payslip_id': payslip.id, 'number_of_days': 7, 'number_of_hours': 50.5,
            'work_entry_type_id': self.env.ref('hr_work_entry.l10n_be_work_entry_type_public_holiday_working_with_recovery').id,
        })
        self.assertTrue(any(message.startswith("Students with more than 650 hours") for message in messages()))

    @freeze_time('2026-05-15')
    def test_dmfa_student_worker_code(self):
        """ The students are declared with the worker codes 840 and 841 """
        self.env = self.env(context=dict(self.env.context, hr_payroll_force_compute_issue=True))
        version = self.employee_test.version_id
        self.env.cr.execute("UPDATE hr_version SET l10n_be_dimona_category = 'stu' WHERE id = %s", [version.id])
        version.invalidate_recordset()
        payslip = self.env['hr.payslip'].create({
            'employee_id': self.employee_test.id,
            'name': 'Payslip',
            'date_from': date(2026, 2, 1),
            'date_to': date(2026, 2, 28),
        })
        payslip.state = 'validated'
        dmfa = self.env['l10n_be.dmfa'].create({'company_id': self.env.company.id, 'year': '2026', 'quarter': '1'})

        def messages():
            dmfa._compute_issues()
            return [issue['message'] for issue in (dmfa.issues or {}).values()]

        self.assertNotIn(version.l10n_be_worker_code_id.dmfa_code, ['840', '841'])
        self.assertTrue(any(message.startswith("The students (Dimona STU) must have the worker code 840 or 841") for message in messages()))
        self.env.cr.execute("UPDATE hr_version SET l10n_be_worker_code_id = %s WHERE id = %s", [
            self.env['l10n.be.worker.code'].search([('dmfa_code', '=', '841')]).id, version.id])
        version.invalidate_recordset()
        self.assertFalse(any(message.startswith("The students (Dimona STU) must have the worker code 840 or 841") for message in messages()))

    def test_too_old_pupil_worker_code(self):
        """ The worker codes of the pupils and trainees (027, 022) are used until the end of the year they turn 18 """
        employee = self.employee_test
        employee.birthday = date(2000, 1, 1)
        WorkerCode = self.env['l10n.be.worker.code']
        for young_code, adult_code in (('027', '015'), ('022', '011')):
            employee.l10n_be_worker_code_id = WorkerCode.search([('dmfa_code', '=', young_code)])
            self.assertIn(employee, self.env['hr.employee']._get_l10n_be_too_old_worker_code_employees(employees=employee))
            employee.l10n_be_action_update_worker_codes()
            self.assertEqual(employee.l10n_be_worker_code_id.dmfa_code, adult_code)

    @freeze_time('2026-05-15')
    def test_dmfa_flexi_already_employed(self):
        """ A flexi-job can't be held at the employer already employing the worker in the quarter """
        self.env = self.env(context=dict(self.env.context, hr_payroll_force_compute_issue=True))
        ordinary_version = self.employee_test.version_id
        flexi_version = self.employee_test.create_version({'date_version': date(2026, 2, 1)})
        self.env.cr.execute("UPDATE hr_version SET l10n_be_dimona_category = 'flx' WHERE id = %s", [flexi_version.id])
        flexi_version.invalidate_recordset()
        self.assertTrue(flexi_version.is_flexi())
        payslips = self.env['hr.payslip'].create([{
            'employee_id': self.employee_test.id,
            'version_id': version.id,
            'name': 'Payslip',
            'date_from': date_from,
            'date_to': date_from + relativedelta(day=31),
        } for version, date_from in ((ordinary_version, date(2026, 1, 1)), (flexi_version, date(2026, 2, 1)))])
        payslips.write({'state': 'validated'})
        dmfa = self.env['l10n_be.dmfa'].create({'company_id': self.env.company.id, 'year': '2026', 'quarter': '1'})

        def messages():
            dmfa._compute_issues()
            return [issue['message'] for issue in (dmfa.issues or {}).values()]

        self.assertTrue(any(message.startswith("Flexi-jobs at the employer already employing the worker") for message in messages()))
        # a flexi-job can become an ordinary employment
        payslips[0].write({'version_id': flexi_version.id})
        payslips[1].write({'version_id': ordinary_version.id})
        self.assertFalse(any(message.startswith("Flexi-jobs at the employer already employing the worker") for message in messages()))

    @freeze_time('2026-05-15')
    def test_dmfa_excludes_not_subject_workers(self):
        """ The workers not subject to the ONSS (article 17, internships...) aren't declared """
        payslip = self.env['hr.payslip'].create({
            'employee_id': self.employee_test.id,
            'name': 'Payslip',
            'date_from': date(2026, 2, 1),
            'date_to': date(2026, 2, 28),
        })
        payslip.state = 'validated'
        dmfa = self.env['l10n_be.dmfa'].create({'company_id': self.env.company.id, 'year': '2026', 'quarter': '1'})
        self.assertIn(payslip, dmfa.payslip_ids)
        self.employee_test.version_id.l10n_be_dimona_category = 'o17'
        self.assertTrue(self.employee_test.version_id.no_onss)
        dmfa._compute_eligible_payslip_ids()
        self.assertNotIn(payslip, dmfa.payslip_ids)

    @freeze_time('2027-01-15')
    def test_dmfa_holiday_starting_date(self):
        """ The date of the start of the holidays is mandatory in the fourth quarter with manual workers """
        self.env = self.env(context=dict(self.env.context, hr_payroll_force_compute_issue=True))
        payslip = self.env['hr.payslip'].create({
            'employee_id': self.employee_test.id,
            'name': 'Payslip',
            'date_from': date(2026, 11, 1),
            'date_to': date(2026, 11, 30),
        })
        payslip.state = 'validated'
        dmfa = self.env['l10n_be.dmfa'].create({'company_id': self.env.company.id, 'year': '2026', 'quarter': '4'})

        def messages():
            dmfa._compute_issues()
            return [issue['message'] for issue in (dmfa.issues or {}).values()]

        self.assertFalse(self.employee_test.version_id.is_worker())
        self.assertFalse(any(message.startswith("The date of the start of the holidays") for message in messages()))
        self.employee_test.version_id.l10n_be_worker_code_id = self.env['l10n.be.worker.code'].search([('dmfa_code', '=', '015')])
        self.assertTrue(any(message.startswith("The date of the start of the holidays") for message in messages()))

    @freeze_time('2026-05-15')
    def test_dmfa_percentage_paid(self):
        """ The reductions of the working time with an unpaid compensatory rest (service code 20) need the
        percentage of the increased pay """
        self.env = self.env(context=dict(self.env.context, hr_payroll_force_compute_issue=True))
        reduction = self.env['hr.work.entry.type'].search([('code', '=', '181.00')])
        self.assertEqual(reduction.dmfa_code, '20')
        payslip = self.env['hr.payslip'].create({
            'employee_id': self.employee_test.id,
            'name': 'Payslip',
            'date_from': date(2026, 2, 1),
            'date_to': date(2026, 2, 28),
            'worked_days_line_ids': [(0, 0, {
                'work_entry_type_id': reduction.id,
                'version_id': self.employee_test.version_id.id,
                'number_of_days': 1,
                'number_of_hours': 7.6,
            })],
        })
        payslip.state = 'validated'
        dmfa = self.env['l10n_be.dmfa'].create({'company_id': self.env.company.id, 'year': '2026', 'quarter': '1'})
        dmfa._compute_issues()
        self.assertTrue(any(issue['message'].startswith("The percentage of the increased hourly pay") for issue in dmfa.issues.values()))

    @freeze_time('2026-05-15')
    def test_dmfa_correction_needed(self):
        """ A declared DMFA needs a correction for a new or a cancelled payslip of its company in its quarter """
        dmfa = self.env['l10n_be.dmfa'].create({'company_id': self.env.company.id, 'year': '2026', 'quarter': '1'})
        other_company = self.env['res.company'].create({
            'name': 'Other Belgian Company',
            'country_id': self.env.ref('base.be').id,
            'onss_expeditor_number': self.env.company.onss_expeditor_number or '123456',
        })
        other_dmfa = self.env['l10n_be.dmfa'].with_company(other_company).create({'company_id': other_company.id, 'year': '2026', 'quarter': '1'})
        (dmfa | other_dmfa).write({'state': 'done'})

        payslip = self.env['hr.payslip'].create({
            'employee_id': self.employee_test.id,
            'name': 'Payslip',
            'date_from': date(2026, 2, 1),
            'date_to': date(2026, 2, 28),
        })
        payslip.compute_sheet()
        payslip.action_payslip_done()
        self.assertTrue(dmfa.is_correction_needed)
        self.assertFalse(other_dmfa.is_correction_needed)

        dmfa.is_correction_needed = False
        payslip.l10n_be_dmfa_id = dmfa
        payslip.action_payslip_cancel()
        self.assertTrue(dmfa.is_correction_needed)

    def test_dmfa_quarter_dates(self):
        # the dates of both are computed together
        dmfa_q1 = self.env['l10n_be.dmfa'].create({'company_id': self.env.company.id, 'year': '2026', 'quarter': '1'})
        dmfa_q2 = self.env['l10n_be.dmfa'].create({'company_id': self.env.company.id, 'year': '2026', 'quarter': '2'})
        self.assertEqual((dmfa_q1.quarter_start, dmfa_q1.quarter_end), (date(2026, 1, 1), date(2026, 3, 31)))
        self.assertEqual((dmfa_q2.quarter_start, dmfa_q2.quarter_end), (date(2026, 4, 1), date(2026, 6, 30)))

    @freeze_time('2026-07-15')
    def test_dmfa_termination_quarter(self):
        """ A termination indemnity is declared in the quarter of the end of the contract, the notice
        period starting after it """
        self.env = self.env(context=dict(self.env.context, hr_payroll_force_compute_issue=True))
        version = self.employee_test.version_id
        version.contract_date_end = date(2026, 3, 30)
        payslip = self.env['hr.payslip'].create({
            'employee_id': self.employee_test.id,
            'name': 'Termination Fees',
            'version_id': version.id,
            'date_from': date(2026, 4, 6),
            'date_to': date(2026, 4, 6),
            'struct_id': self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_termination_fees').id,
        })
        payslip.state = 'validated'
        dmfa_q1 = self.env['l10n_be.dmfa'].create({'company_id': self.env.company.id, 'year': '2026', 'quarter': '1'})
        dmfa_q2 = self.env['l10n_be.dmfa'].create({'company_id': self.env.company.id, 'year': '2026', 'quarter': '2'})
        self.assertIn(payslip, dmfa_q1.payslip_ids)
        self.assertNotIn(payslip, dmfa_q2.payslip_ids)

        # The DMFA of the quarter of the end of the contract is already declared
        dmfa_q2._compute_issues()
        self.assertTrue(any(issue['message'].startswith("Termination indemnities to declare with a modification")
                            for issue in (dmfa_q2.issues or {}).values()))
        payslip.l10n_be_is_dmfa_reported = True
        dmfa_q2._compute_issues()
        self.assertFalse(any(issue['message'].startswith("Termination indemnities to declare with a modification")
                             for issue in (dmfa_q2.issues or {}).values()))

    def test_dmfa_service_codes(self):
        """ The service codes of the ONSS working time codification """
        for xmlid, dmfa_code in [
            ('l10n_be_work_entry_type_temporary_unemployment_strike', '70'),  # temporary unemployment, not economic
            ('l10n_be_work_entry_type_adoption_company', '1'),  # paid by the employer, not by the INAMI
            ('l10n_be_work_entry_type_training_social_promotion', '13'),
            ('l10n_be_work_entry_type_public_holiday_temporary_unemployment_no_onss', '10'),
            ('l10n_be_work_entry_type_overtime_no_onss', '80'),  # Horeca overtime without ONSS
        ]:
            self.assertEqual(self.env.ref(f'hr_work_entry.{xmlid}').dmfa_code, dmfa_code, xmlid)

    def test_dmfa_service_code_bad_weather_first_day(self):
        """ The first day of bad weather in the construction is declared under the service code 1
        from the quarter 3/2024, under the code 4 before """
        bad_weather = self.env.ref('hr_work_entry.l10n_be_work_entry_type_construction_bad_weather_first_day')
        self.assertEqual(bad_weather._get_l10n_be_dmfa_code(date(2024, 4, 1)), '4')
        self.assertEqual(bad_weather._get_l10n_be_dmfa_code(date(2024, 7, 1)), '1')
        self.assertEqual(bad_weather._get_l10n_be_dmfa_code(date(2026, 1, 1)), '1')
        attendance = self.env.ref('hr_work_entry.be_work_entry_type_attendance')
        self.assertEqual(attendance._get_l10n_be_dmfa_code(date(2024, 4, 1)), attendance.dmfa_code)

    def test_structural_reduction_wage_year_end_bonus_paid_by_fund(self):
        """ The wage W of the 4th quarter of a worker whose year-end bonus is paid by a fund (CP 124) is increased
        by 25% for the structural reduction; nothing changes for the other quarters """
        employee = self.create_employee({
            'name': 'Construction Worker',
            'date_version': date(2025, 1, 1),
            'contract_date_start': date(2025, 1, 1),
            'wage': 2000,
        })
        version = employee.version_id
        dmfa = self.env['l10n_be.dmfa']

        def quarter_payslips(quarter_start):
            payslips = self.env['hr.payslip'].create([{
                'name': f'Payslip {quarter_start + relativedelta(months=month)}',
                'employee_id': employee.id,
                'version_id': version.id,
                'date_from': quarter_start + relativedelta(months=month),
                'date_to': quarter_start + relativedelta(months=month + 1, days=-1),
            } for month in range(3)])
            payslips.compute_sheet()
            return payslips

        def structural_reductions(payslips):
            amounts = []
            for joint_committee in ('l10n_be_joint_committee_200', 'l10n_be_joint_committee_124'):
                version.l10n_be_joint_committee_id = self.env.ref(f'l10n_be_hr_payroll.{joint_committee}')
                amounts.append(dmfa._get_l10n_be_structural_deduction_3000(payslips, 1.0))
            return amounts

        q3_cp200, q3_cp124 = structural_reductions(quarter_payslips(date(2025, 7, 1)))
        self.assertTrue(q3_cp200)
        self.assertEqual(q3_cp124, q3_cp200)
        q4_payslips = quarter_payslips(date(2025, 10, 1))
        q4_cp200, q4_cp124 = structural_reductions(q4_payslips)
        self.assertLess(q4_cp124, q4_cp200)

    def test_dmfa_establishment_unit_code_format(self):
        """
        Test that checks if a validation error is raised when trying to write an invalid code on an establishment unit.
        """
        with self.assertRaises(ValidationError) as error:
            self.env['hr.work.location'].create({
                "company_id": self.belgian_company.id,
                "bce_code": 1234567890,
                "address_id": self.belgian_company.partner_id.id,
            })
        self.assertIn('The DMFA establishment unit code must be 10 digits long. The first digit must be between 2 and 8.', str(error.exception))

        with self.assertRaises(ValidationError) as error:
            self.env['hr.work.location'].create({
                "company_id": self.belgian_company.id,
                "bce_code": 888888888,
                "address_id": self.belgian_company.partner_id.id,
            })
        self.assertIn('The DMFA establishment unit code must be 10 digits long. The first digit must be between 2 and 8.', str(error.exception))

        establishment_unit = self.env['hr.work.location'].create({
            "company_id": self.belgian_company.id,
            "bce_code": 8888888888,
            "address_id": self.belgian_company.partner_id.id,
        })
        with self.assertRaises(ValidationError) as error:
            establishment_unit.write({'bce_code': 123})
        self.assertIn('The DMFA establishment unit code must be 10 digits long. The first digit must be between 2 and 8.', str(error.exception))

    def test_dmfa_establishment_unit_valid_location_dates(self):
        """
        Checks that a validation error is raised when:
        1. Trying to change the location date after the contract start date of an employee working in the related EU.
        2. Trying to change the contract start date of an employee working in an EU before its location date.
        """
        self.employee_a.write({'work_location_id': self.env['hr.work.location'].search([
            ('company_id', '=', self.belgian_company.id),
        ], limit=1).id})
        establishment_unit = self.env['hr.work.location'].create({
            "company_id": self.belgian_company.id,
            "bce_code": 8234567890,
            "address_id": self.belgian_company.partner_id.id,
            "date_start": "2016-12-05"
        })
        establishment_unit.write({"date_start": datetime.now()})
        with self.assertRaises(ValidationError):
            self.employee_a.write({'work_location_id': establishment_unit.id})
        self.employee_a.version_id.work_location_id.write({'date_start': self.employee_a.version_id.date_start})
        with self.assertRaises(ValidationError):
            self.employee_a.version_id.write({'contract_date_start': "2019-12-05"})

    # the translations of the installed modules are loaded by base: not reloaded here (half a minute)
    @patch.object(IrModuleModule, '_update_translations')
    def test_dmfa_establishment_unit_competence_computation(self, update_translations):
        """
        Checks that the correct competence and payslip language are set on an establishment unit when setting its
        address.
        """
        # the languages to install, unless already active
        inactive_codes = self.env['res.lang'].with_context(active_test=False).search([
            ('code', 'in', ('nl_BE', 'de_DE')), ('active', '=', False)]).mapped('code')
        nl_partner = self.env['res.partner'].create({
            'name': 'NL partner',
            'city': 'Machelen',
            'zip': 1830
        })
        de_partner = self.env['res.partner'].create({
            'name': 'DE partner',
            'city': 'Eupen',
            'zip': 4700
        })
        with Form(self.env['hr.work.location']) as eu:
            eu.bce_code = 8234567890
            eu.address_id = self.belgian_company.partner_id
        self.assertEqual(eu.competence, 'wa')
        self.assertEqual(eu.payslip_language_id.code, 'fr_BE')
        with Form(self.env['hr.work.location']) as eu:
            eu.bce_code = 8234567890
            eu.address_id = nl_partner
        self.assertEqual(eu.competence, 'fl')
        self.assertEqual(eu.payslip_language_id.code, 'nl_BE')
        with Form(self.env['hr.work.location']) as eu:
            eu.bce_code = 8234567890
            eu.address_id = de_partner
        self.assertEqual(eu.competence, 'cg')
        self.assertEqual(eu.payslip_language_id.code, 'de_DE')
        self.assertEqual(
            [call.args[0] for call in update_translations.call_args_list],
            [[code] for code in ('nl_BE', 'de_DE') if code in inactive_codes])
