# Part of Odoo. See LICENSE file for full copyright and licensing details.

from datetime import date, datetime
from dateutil.relativedelta import relativedelta
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.addons.l10n_be_hr_payroll.models.hr_employee_departure import HrEmployeeDeparture
from .common import TestPayrollCommon


@tagged('post_install_l10n', 'post_install', '-at_install')
class TestTerminationDocumentsPayrun(TestPayrollCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.be_monthly_structure = cls.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_salary')
        cls.termination_structures = (
            cls.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_termination_fees')
            + cls.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_thirteen_month')
            + cls.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_departure_n_holidays')
        )

    def _create_departure(self, employee, departure_date, reason='hr.departure_fired', apply=True):
        departure = self.env['hr.employee.departure'].create({
            'employee_id': employee.id,
            'dismissal_date': departure_date,
            'departure_reason_id': self.env.ref(reason).id,
            'l10n_be_notice_respect': 'without',
            'departure_description': 'Test',
        })
        if apply:
            departure.action_register()
        return departure

    def test_generate_payslips_in_payrun_creates_termination_documents_in_same_run(self):
        """ Generating the payslips of a monthly payrun that contains an employee's last
        payslip should generate the termination documents right away, in the same payrun,
        instead of waiting for that payslip to be validated. """
        employee = self.create_employee({
            'name': 'Termination On Payrun Creation',
            'wage': 3000.0,
            'contract_date_start': date(2020, 1, 1),
        })
        departure = self._create_departure(employee, date(2026, 6, 15))

        payrun = self.env['hr.payslip.run'].create({
            'name': 'June 2026',
            'date_start': date(2026, 6, 1),
            'date_end': date(2026, 6, 30),
            'company_id': self.belgian_company.id,
            'structure_id': self.be_monthly_structure.id,
            'version_ids': [(6, 0, employee.version_id.ids)],
        })
        payrun._generate_payslips()

        self.assertTrue(departure.l10n_be_termination_documents_generated,
            "The termination documents should be marked as generated once the payrun creates the last payslip.")

        generated_payslips = self.env['hr.payslip'].search([
            ('employee_id', '=', employee.id),
            ('struct_id', 'in', self.termination_structures.ids),
        ])
        self.assertEqual(len(generated_payslips), 3,
            "The termination fees, holiday attest and 13th month payslips should all be generated.")
        self.assertEqual(set(generated_payslips.payslip_run_id.ids), {payrun.id},
            "The generated termination documents should be added to the same payrun as the main payslip.")

        # The holiday attest N-1 waits for the 13th month, still in draft
        main_payslip = payrun.slip_ids.filtered(lambda p: p.struct_id == self.be_monthly_structure)
        main_payslip.action_validate()

        self.assertEqual(
            self.env['hr.payslip'].search_count([
                ('employee_id', '=', employee.id),
                ('struct_id', 'in', self.termination_structures.ids),
            ]),
            len(generated_payslips),
            "Validating the main payslip afterwards should not regenerate or duplicate the termination documents.")

    def test_no_termination_fees_on_resignation_without_notice(self):
        """ The notice indemnity is owed by the party ending the contract without notice: an employee who
        resigns without working his notice doesn't get termination fees from the employer. """
        employee = self.create_employee({
            'name': 'Resignation Without Notice',
            'wage': 3000.0,
            'contract_date_start': date(2016, 1, 1),
        })
        departure = self._create_departure(employee, date(2026, 6, 15), reason='hr.departure_resigned')
        self.assertTrue(departure.l10n_be_notice_duration_week_after_2014)

        payrun = self.env['hr.payslip.run'].create({
            'name': 'June 2026',
            'date_start': date(2026, 6, 1),
            'date_end': date(2026, 6, 30),
            'company_id': self.belgian_company.id,
            'structure_id': self.be_monthly_structure.id,
            'version_ids': [(6, 0, employee.version_id.ids)],
        })
        payrun._generate_payslips()

        self.assertTrue(departure.l10n_be_termination_documents_generated)
        self.assertFalse(self.env['hr.payslip'].search_count([
            ('employee_id', '=', employee.id),
            ('struct_id', '=', self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_termination_fees').id),
        ]))

    def test_add_missing_employee_to_holiday_attest_payrun(self):
        """ Adding a missing employee to a holiday attest payrun only generates his payslips,
        not those of the other employees of the payrun. """
        employees = self.env['hr.employee']
        for name in ('Attest Missing', 'Attest Other'):
            employee = self.create_employee({
                'name': name,
                'wage': 3000.0,
                'contract_date_start': date(2020, 1, 1),
            })
            # Mark the departure as handled, otherwise the holiday attests can't be generated.
            self._create_departure(employee, date(2026, 6, 15)).l10n_be_termination_documents_generated = True
            employees |= employee
        payrun = self.env['hr.payslip.run'].create({
            'name': 'Holiday Attests',
            'date_start': date(2026, 6, 1),
            'date_end': date(2026, 6, 30),
            'company_id': self.belgian_company.id,
            'structure_id': self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_departure_n_holidays').id,
            'version_ids': [(6, 0, employees.version_id.ids)],
        })

        generated_for = []

        def _generate_termination_holidays(departures, payrun_id=False):
            generated_for.append(departures.employee_id)
            return self.env['hr.payslip']

        with patch.object(HrEmployeeDeparture, '_generate_termination_holidays', _generate_termination_holidays):
            payrun._generate_payslips(versions=employees[0].version_id)
        self.assertEqual(generated_for, [employees[0]])

    def _create_june_payrun_with_departures(self, names):
        """
        Create employees fired on 10/06/2026, paid from January to May, with 5 days of unpaid leave in June
        for the fictitious remuneration. Return them and their generated June pay run.
        """
        unpaid_leave_type = self.env['hr.work.entry.type'].search([('code', '=', '122.00')], limit=1)
        employees = self.env['hr.employee']
        for name in names:
            employee = self.create_employee({
                'name': name,
                'wage': 3000.0,
                'contract_date_start': date(2020, 1, 1),
            })
            self.env['hr.leave'].create({
                'work_entry_type_id': unpaid_leave_type.id,
                'date_from': datetime(2026, 6, 1, 7, 0, 0),
                'date_to': datetime(2026, 6, 5, 16, 0, 0),
                'request_date_from': date(2026, 6, 1),
                'request_date_to': date(2026, 6, 5),
                'number_of_days': 5,
                'employee_id': employee.id,
            }).action_approve()
            for month in range(1, 6):
                self.env['hr.payslip'].create({
                    'employee_id': employee.id,
                    'date_from': date(2026, month, 1),
                    'date_to': date(2026, month, 1) + relativedelta(day=31),
                    'struct_id': self.be_monthly_structure.id,
                }).action_validate()
            self._create_departure(employee, date(2026, 6, 10))
            employees |= employee
        payrun = self.env['hr.payslip.run'].create({
            'name': 'June 2026',
            'date_start': date(2026, 6, 1),
            'date_end': date(2026, 6, 30),
            'company_id': self.belgian_company.id,
            'structure_id': self.be_monthly_structure.id,
            'version_ids': [(6, 0, employees.version_id.ids)],
        })
        payrun._generate_payslips()
        return employees, payrun

    def test_holiday_attest_gross_reference_counts_payrun_payslips(self):
        """
        The N attest of a pay run counts the draft departure-month payslip and 13th month. Validating the
        whole pay run gives the same amount as validating them first.
        """
        struct_n = self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_departure_n_holidays')
        thirteen_month_struct = self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_thirteen_month')
        (employee_at_once, employee_in_order), payrun = self._create_june_payrun_with_departures([
            'Gross Reference At Once',
            'Gross Reference In Order',
        ])
        attest_at_once, attest_in_order = (
            payrun.slip_ids.filtered(lambda p: p.struct_id == struct_n and p.employee_id == employee)
            for employee in (employee_at_once, employee_in_order)
        )
        history_payslips = payrun.slip_ids.filtered(
            lambda p: (
                p.employee_id == employee_at_once and p.struct_id in self.be_monthly_structure + thirteen_month_struct
            )
        )
        self.assertEqual(len(history_payslips), 2, "The departure-month payslip and the 13th month")
        gross_ref_draft = attest_at_once._get_input_line_amount('GROSS_REF')
        self.assertGreater(
            gross_ref_draft,
            sum(history_payslips.mapped('gross_wage')),
            "The draft attest counts the departure-month payslip, the 13th month and the fictitious remuneration",
        )

        # Validate the regular payslip and the 13th month first, then the attest.
        payslips_in_order = payrun.slip_ids.filtered(lambda p: p.employee_id == employee_in_order)
        (payslips_in_order - attest_in_order).action_validate()
        self.assertEqual(attest_in_order.state, 'draft')
        # Validate the rest of the pay run at once.
        payrun.slip_ids.filtered(lambda p: p.state == 'draft').action_validate()

        self.assertIn(attest_at_once.state, ('validated', 'paid'))
        self.assertIn(attest_in_order.state, ('validated', 'paid'))
        self.assertAlmostEqual(attest_at_once._get_input_line_amount('GROSS_REF'), gross_ref_draft, places=2)
        self.assertAlmostEqual(
            gross_ref_draft, employee_at_once.departure_id.l10n_be_gross_reference_remuneration_n, places=2,
        )
        self.assertAlmostEqual(gross_ref_draft, attest_in_order._get_input_line_amount('GROSS_REF'), places=2)
        self.assertAlmostEqual(
            attest_at_once._get_line_values(['PAY_SIMPLE'])['PAY_SIMPLE'][attest_at_once.id]['total'],
            attest_in_order._get_line_values(['PAY_SIMPLE'])['PAY_SIMPLE'][attest_in_order.id]['total'],
            places=2,
        )

    def test_validate_payrun_holiday_attest_gross_reference(self):
        """
        Validating the whole pay run still counts the departure-month payslip and 13th month in the N attest,
        and the blocking warnings of the attest don't block it.
        """
        struct_n = self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_departure_n_holidays')
        employee, payrun = self._create_june_payrun_with_departures(['Gross Reference Pay Run'])
        attest = payrun.slip_ids.filtered(lambda p: p.struct_id == struct_n)

        payrun.with_context(hr_payroll_force_compute_issue=True).action_validate()

        self.assertIn(attest.state, ('validated', 'paid'))
        self.assertAlmostEqual(
            attest._get_input_line_amount('GROSS_REF'),
            employee.departure_id.l10n_be_gross_reference_remuneration_n,
            places=2,
        )
        self.assertGreater(attest._get_line_values(['PAY_SIMPLE'])['PAY_SIMPLE'][attest.id]['total'], 0)

    def test_holiday_attest_not_validated_before_year_payslips(self):
        """
        The N attest can't be validated while the departure-month payslip or 13th month is a draft.
        """
        struct_n = self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_departure_n_holidays')
        thirteen_month_struct = self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_thirteen_month')
        employee, payrun = self._create_june_payrun_with_departures(['Gross Reference Too Early'])
        attest = payrun.slip_ids.filtered(lambda p: p.struct_id == struct_n)

        with self.assertRaises(UserError):
            attest.action_validate()
        # Moving the departure date to another month doesn't skip the check.
        employee.departure_id.departure_date = date(2026, 7, 3)
        with self.assertRaises(UserError):
            attest.action_validate()
        employee.departure_id.departure_date = date(2026, 6, 10)
        payrun.slip_ids.filtered(lambda p: p.struct_id == self.be_monthly_structure).action_validate()
        with self.assertRaises(UserError):
            attest.action_validate()
        (attest | payrun.slip_ids.filtered(lambda p: p.struct_id == thirteen_month_struct)).action_validate()
        self.assertIn(attest.state, ('validated', 'paid'))

    def test_holiday_attest_not_validated_without_thirteen_month(self):
        """
        The N attest of an employee eligible for a 13th month needs that 13th month, generated or cancelled.
        """
        struct_n = self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_departure_n_holidays')
        thirteen_month_struct = self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_thirteen_month')
        employee, payrun = self._create_june_payrun_with_departures(['Gross Reference No 13th Month'])
        self.assertTrue(employee.departure_id.l10n_be_thirteen_month_eligible)
        payrun.slip_ids.filtered(lambda p: p.struct_id == thirteen_month_struct).unlink()
        attest = payrun.slip_ids.filtered(lambda p: p.struct_id == struct_n)
        june_payslip = payrun.slip_ids.filtered(lambda p: p.struct_id == self.be_monthly_structure)

        with self.assertRaises(UserError):
            (attest | june_payslip).action_validate()
        employee.departure_id._generate_termination_thirteen_month().action_payslip_cancel()
        (attest | june_payslip).action_validate()
        self.assertIn(attest.state, ('validated', 'paid'))

    def test_holiday_attest_payrun_needs_departure_month(self):
        """
        A holiday attest pay run can't be generated while the departure month has no validated payslip.
        """
        employee = self.create_employee({
            'name': 'Attest Pay Run Too Early',
            'wage': 3000.0,
            'contract_date_start': date(2020, 1, 1),
        })
        self._create_departure(employee, date(2026, 6, 10))
        payrun = self.env['hr.payslip.run'].create({
            'name': 'Holiday Attests',
            'date_start': date(2026, 6, 1),
            'date_end': date(2026, 6, 30),
            'company_id': self.belgian_company.id,
            'structure_id': self.env.ref(
                'l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_departure_n_holidays'
            ).id,
            'version_ids': [(6, 0, employee.version_id.ids)],
        })
        with self.assertRaises(UserError):
            payrun._generate_payslips()

    def test_payrun_october_excludes_future_november_departure(self):
        """ Ensure a regular monthly payrun for October generates termination documents
        only for employees effectively leaving in October, not for future November leavers. """
        employee_oct = self.create_employee({
            'name': 'October Leaver',
            'wage': 3000.0,
            'contract_date_start': date(2020, 1, 1),
        })
        departure_oct = self._create_departure(employee_oct, date(2026, 10, 20), apply=False)

        employee_nov = self.create_employee({
            'name': 'November Leaver',
            'wage': 3000.0,
            'contract_date_start': date(2020, 1, 1),
        })
        departure_nov = self._create_departure(employee_nov, date(2026, 11, 15), apply=False)

        payrun_oct = self.env['hr.payslip.run'].create({
            'name': 'October 2026',
            'date_start': date(2026, 10, 1),
            'date_end': date(2026, 10, 31),
            'company_id': self.belgian_company.id,
            'structure_id': self.be_monthly_structure.id,
            'version_ids': [(6, 0, (employee_oct.version_id + employee_nov.version_id).ids)],
        })
        payrun_oct._generate_payslips()

        self.assertTrue(departure_oct.l10n_be_termination_documents_generated,
                        "October leaver termination documents should be marked as generated.")
        self.assertFalse(departure_nov.l10n_be_termination_documents_generated,
                         "November leaver termination documents must NOT be marked as generated in the October payrun.")

        oct_termination_slips = payrun_oct.slip_ids.filtered(
            lambda s: s.employee_id == employee_oct and s.struct_id in self.termination_structures,
        )
        self.assertEqual(len(oct_termination_slips), 3,
                         "The October leaver should have all 3 termination documents in the October payrun.")

        nov_slips = payrun_oct.slip_ids.filtered(lambda s: s.employee_id == employee_nov)
        self.assertEqual(len(nov_slips), 1,
                         "The November leaver should only receive their regular monthly payslip in the October payrun.")
        self.assertEqual(nov_slips.struct_id, self.be_monthly_structure,
                         "The only payslip for the November leaver should be the regular monthly payslip.")

    def test_payrun_dedicated_termination_structure_excludes_future_departure(self):
        """ Ensure a payrun created specifically for the holiday attests structure excludes
        employees who are not leaving during the payrun period. """
        employee_oct = self.create_employee({
            'name': 'October Leaver Dedicated',
            'wage': 3000.0,
            'contract_date_start': date(2020, 1, 1),
        })
        # Mark the departure as handled, otherwise the holiday attests can't be generated.
        self._create_departure(employee_oct, date(2026, 10, 20), apply=False).l10n_be_termination_documents_generated = True

        employee_nov = self.create_employee({
            'name': 'November Leaver Dedicated',
            'wage': 3000.0,
            'contract_date_start': date(2020, 1, 1),
        })
        self._create_departure(employee_nov, date(2026, 11, 15), apply=False)

        struct_beholn = self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_departure_n_holidays')

        payrun = self.env['hr.payslip.run'].create({
            'name': 'Holiday Attests October 2026',
            'date_start': date(2026, 10, 1),
            'date_end': date(2026, 10, 31),
            'company_id': self.belgian_company.id,
            'structure_id': struct_beholn.id,
        })

        payrun._generate_payslips()

        generated_employees = payrun.slip_ids.employee_id
        self.assertIn(employee_oct, generated_employees, "The October leaver should have an attest generated.")
        self.assertNotIn(employee_nov, generated_employees, "The November leaver must not have an attest generated.")

    def test_payrun_dedicated_termination_fees_structure_excludes_future_departure(self):
        """ Ensure a payrun created specifically for the termination fees structure excludes
        employees who are not leaving during the payrun period. """
        employee_oct = self.create_employee({
            'name': 'October Leaver Termination Fees',
            'wage': 3000.0,
            'contract_date_start': date(2020, 1, 1),
        })
        self._create_departure(employee_oct, date(2026, 10, 20), apply=False)

        employee_nov = self.create_employee({
            'name': 'November Leaver Termination Fees',
            'wage': 3000.0,
            'contract_date_start': date(2020, 1, 1),
        })
        self._create_departure(employee_nov, date(2026, 11, 15), apply=False)

        struct_beterm = self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_termination_fees')

        payrun = self.env['hr.payslip.run'].create({
            'name': 'Termination Fees October 2026',
            'date_start': date(2026, 10, 1),
            'date_end': date(2026, 10, 31),
            'company_id': self.belgian_company.id,
            'structure_id': struct_beterm.id,
        })
        payrun._generate_payslips()

        generated_employees = payrun.slip_ids.employee_id
        self.assertIn(employee_oct, generated_employees, "The October leaver should have a termination payslip generated.")
        self.assertNotIn(employee_nov, generated_employees, "The November leaver must not have a termination payslip generated.")

    def test_payrun_october_excludes_past_september_departure(self):
        """ Ensure a regular monthly payrun for October does not generate termination documents
        for an employee who left in September. """
        employee_sep = self.create_employee({
            'name': 'September Leaver',
            'wage': 3000.0,
            'contract_date_start': date(2020, 1, 1),
        })
        departure_sep = self._create_departure(employee_sep, date(2026, 9, 15), apply=False)

        payrun_oct = self.env['hr.payslip.run'].create({
            'name': 'October 2026',
            'date_start': date(2026, 10, 1),
            'date_end': date(2026, 10, 31),
            'company_id': self.belgian_company.id,
            'structure_id': self.be_monthly_structure.id,
            'version_ids': [(6, 0, employee_sep.version_id.ids)],
        })
        payrun_oct._generate_payslips()

        self.assertFalse(departure_sep.l10n_be_termination_documents_generated,
                         "September leaver termination documents must NOT be marked as generated in the October payrun.")
        termination_slips = payrun_oct.slip_ids.filtered(lambda s: s.struct_id in self.termination_structures)
        self.assertFalse(termination_slips,
                         "The September leaver should not receive any termination document in the October payrun.")

    def test_payrun_dedicated_n1_holidays_structure_excludes_future_departure(self):
        """ Ensure a payrun created specifically for the BEHOLN1 structure
        excludes employees who are not leaving during the payrun period. """
        employee_oct = self.create_employee({
            'name': 'October Leaver N-1 Dedicated',
            'wage': 3000.0,
            'contract_date_start': date(2020, 1, 1),
        })
        # Mark the departure as handled, otherwise the holiday attests can't be generated.
        self._create_departure(employee_oct, date(2026, 10, 20), apply=False).l10n_be_termination_documents_generated = True

        employee_nov = self.create_employee({
            'name': 'November Leaver N-1 Dedicated',
            'wage': 3000.0,
            'contract_date_start': date(2020, 1, 1),
        })
        self._create_departure(employee_nov, date(2026, 11, 15), apply=False)

        struct_beholn1 = self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_departure_n1_holidays')

        payrun = self.env['hr.payslip.run'].create({
            'name': 'Holiday Attests N-1 October 2026',
            'date_start': date(2026, 10, 1),
            'date_end': date(2026, 10, 31),
            'company_id': self.belgian_company.id,
            'structure_id': struct_beholn1.id,
        })
        payrun._generate_payslips()

        generated_employees = payrun.slip_ids.employee_id
        self.assertIn(employee_oct, generated_employees, "The October leaver should have an N-1 attest generated.")
        self.assertNotIn(employee_nov, generated_employees,
                         "The November leaver must not have an N-1 attest generated.")

    def test_payrun_dedicated_holiday_attest_generates_both_n_and_n1(self):
        """ Ensure a dedicated holiday attest payrun (BEHOLN) generates both
        Termination Holidays N (BEHOLN) and N-1 (BEHOLN1) payslips for departing employees. """
        employee = self.create_employee({
            'name': 'October Leaver Holidays Pair',
            'wage': 3000.0,
            'contract_date_start': date(2020, 1, 1),
        })
        # Mark the departure as handled, otherwise the holiday attests can't be generated.
        self._create_departure(employee, date(2026, 10, 20), apply=False).l10n_be_termination_documents_generated = True

        struct_beholn = self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_departure_n_holidays')
        struct_beholn1 = self.env.ref('l10n_be_hr_payroll.hr_payroll_structure_cp200_employee_departure_n1_holidays')

        payrun = self.env['hr.payslip.run'].create({
            'name': 'Holiday Attests October 2026',
            'date_start': date(2026, 10, 1),
            'date_end': date(2026, 10, 31),
            'company_id': self.belgian_company.id,
            'structure_id': struct_beholn.id,
        })
        payrun._generate_payslips()

        employee_slips = payrun.slip_ids.filtered(lambda s: s.employee_id == employee)
        self.assertEqual(len(employee_slips), 2, "The employee must receive exactly 2 holiday attest payslips.")
        self.assertEqual(
            set(employee_slips.struct_id.ids),
            {struct_beholn.id, struct_beholn1.id},
            "The generated attests must include both BEHOLN and BEHOLN1 structures.",
        )
