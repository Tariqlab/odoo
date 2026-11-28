from odoo import Command
from odoo.tests.common import TransactionCase, tagged


@tagged('-at_install', 'post_install', 'salary')
class TestOffersAccess(TransactionCase):
    def test_salary_offer_access_rights(self):
        company = self.env.company
        hr_admin, payroll_user = self.env['res.users'].create([
            {
                'name': "HR Admin",
                'login': "hr_admin_access_check",
                'email': "hr_admin@example.com",
                'company_id': company.id,
                'company_ids': [Command.set([company.id])],
                'group_ids': [Command.set([
                    self.env.ref('base.group_user').id,
                    self.env.ref('hr.group_hr_manager').id,
                ])],
            },
            {
                'name': "Payroll Officer",
                'login': "payroll_user_access_check",
                'email': "payroll_user@example.com",
                'company_id': company.id,
                'company_ids': [Command.set([company.id])],
                'group_ids': [Command.set([
                    self.env.ref('base.group_user').id,
                    self.env.ref('hr_payroll.group_hr_payroll_user').id,
                ])],
            },
        ])

        salary_offer_model = self.env['hr.contract.salary.offer']

        self.assertFalse(salary_offer_model.with_user(hr_admin).has_access('read'))
        self.assertTrue(salary_offer_model.with_user(payroll_user).has_access('read'))

    def test_offer_form_without_sign_rights(self):
        """ A payroll officer without Sign rights can open the offer form """
        payroll_user = self.env['res.users'].create({
            'name': "Payroll Officer Without Sign",
            'login': "payroll_user_without_sign",
            'group_ids': [Command.set([self.env.ref('hr_payroll.group_hr_payroll_user').id])],
        })
        self.assertFalse(payroll_user.has_group('sign.group_sign_user'))
        offer_model = self.env['hr.contract.salary.offer'].with_user(payroll_user)
        values = offer_model.onchange({}, [], {'has_any_template': {}, 'sign_template_id': {'fields': {'display_name': {}}}})['value']
        # the upload of a first template is not proposed, the user could not do it
        self.assertTrue(values['has_any_template'])

    def test_recruiter_generate_offer(self):
        """ A recruiter who is not an HR officer generates the offer of an applicant """
        company = self.env.company
        recruiter = self.env['res.users'].create({
            'name': "Recruiter",
            'login': "recruiter_offer_access_check",
            'email': "recruiter@example.com",
            'company_id': company.id,
            'company_ids': [Command.set([company.id])],
            'group_ids': [Command.set([self.env.ref('hr_recruitment.group_hr_recruitment_user').id])],
        })
        self.assertFalse(recruiter.has_group('hr.group_hr_user'))
        contract_template = self.env['hr.version'].create({
            'name': "Developer Template",
            'company_id': company.id,
            'wage': 3000,
        })
        job = self.env['hr.job'].create({
            'name': "Developer",
            'company_id': company.id,
            'contract_template_id': contract_template.id,
        })
        applicant = self.env['hr.applicant'].with_user(recruiter).create({
            'partner_name': "Candidate",
            'job_id': job.id,
            'company_id': company.id,
        })
        action = applicant.action_generate_offer()
        offer = self.env['hr.contract.salary.offer'].with_user(recruiter).browse(action['res_id'])
        self.assertEqual(offer.contract_template_id, contract_template)
        self.assertFalse(offer.has_sign_template)

    def test_offer_chatter_payroll_user(self):
        """ The chatter of an employee offer loads for a payroll user, who is not a recruiter """
        payroll_user = self.env['res.users'].create({
            'name': "Payroll Officer Chatter",
            'login': "payroll_user_offer_chatter",
            'group_ids': [Command.set([self.env.ref('hr_payroll.group_hr_payroll_user').id])],
        })
        employee = self.env['hr.employee'].create({'name': "Offer Employee", 'work_email': "offer.employee@example.com"})
        offer = self.env['hr.contract.salary.offer'].create({'employee_id': employee.id})
        offer = offer.with_user(payroll_user)
        self.assertEqual(offer._mail_get_partners()[offer.id], employee.work_contact_id)
        self.assertEqual(offer._mail_get_primary_email()[offer.id], "offer.employee@example.com")
        offer._message_get_suggested_recipients()

    def test_recruiter_offer_signatories(self):
        """ A recruiter edits the signatories of the offers of the applicants """
        recruiter = self.env['res.users'].create({
            'name': "Recruiter Signatories",
            'login': "recruiter_offer_signatories",
            'group_ids': [Command.set([self.env.ref('hr_recruitment.group_hr_recruitment_user').id])],
        })
        contract_template = self.env['hr.version'].create({'name': "Signatories Template", 'wage': 3000})
        applicant = self.env['hr.applicant'].create({'partner_name': "Candidate"})
        offer = self.env['hr.contract.salary.offer'].create({
            'applicant_id': applicant.id,
            'contract_template_id': contract_template.id,
        })
        signatory = self.env['hr.contract.signatory'].with_user(recruiter).create({
            'offer_id': offer.id,
            'signatory': 'employee',
            'order': 1,
        })
        signatory.order = 2
        self.assertEqual(self.env['hr.contract.signatory'].with_user(recruiter).search([('offer_id', '=', offer.id)]), signatory)
        # the signatories of the contract templates stay managed by the payroll users
        template_signatory = self.env['hr.contract.signatory'].create({
            'contract_template_id': contract_template.id,
            'signatory': 'hr',
            'order': 1,
        })
        self.assertFalse(template_signatory.with_user(recruiter).has_access('read'))
