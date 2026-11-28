from datetime import date

from odoo import Command
from odoo.tools import file_open
from odoo.tests.common import tagged, TransactionCase, new_test_user

from odoo.addons.sign.tests.sign_controller_common import TestSignControllerCommon


@tagged('at_install', '-post_install', 'salary')  # LEGACY at_install
class TestSignRequestCancel(TransactionCase):

    def setUp(cls):
        super().setUp()

        with file_open('hr_contract_salary/static/src/demo/employee_contract.pdf', "rb") as f:
            pdf_content = f.read()

        cls.attachment = cls.env['ir.attachment'].create({
            'type': 'binary',
            'raw': pdf_content,
            'name': 'test_employee_contract.pdf',
        })

        cls.template_id = cls.env['sign.template'].create({
            'name': 'Employee Contract Template',
        })

        cls.document_id = cls.env['sign.document'].create({
            'attachment_id': cls.attachment.id,
            'template_id': cls.template_id.id,
        })

        cls.structure_type = cls.env['hr.payroll.structure.type'].create({'name': 'struct'})
        cls.job = cls.env['hr.job'].create({'name': 'Software Developer'})
        cls.contract_template = cls.env['hr.version'].create({
            'name': "Contract Template",
            'wage': 6500,
            'structure_type_id': cls.structure_type.id,
            'job_id': cls.job.id,
        })

        cls.sign_item = cls.env['sign.item'].create([{
            'type_id': cls.env.ref('sign.sign_item_type_text').id,
            'required': True,
            'responsible_id': cls.env.ref('hr_sign.sign_item_role_default').id,
            'page': 1,
            'posX': 0.273,
            'posY': 0.158,
            'document_id': cls.document_id.id,
            'width': 0.150,
            'height': 0.015,
        }])

        cls.partner = cls.env['res.partner'].create({'name': 'Employee', 'email': 'employee@example.com'})

        cls.salary_offer = cls.env['hr.contract.salary.offer'].create({
            'contract_template_id': cls.contract_template.id,
        })

    def test_cancel_sign_request(self):
        new_test_user(self.env, login='user1', groups='sign.group_sign_user')
        with self.with_user("user1"):
            # sudo() to avoid recreating everything again and instead use already present record
            template_id = self.env['sign.template'].sudo().create({
                'name': 'Employee Contract Template(1)',
            })
            self.env['sign.document'].sudo().create({
                'template_id': template_id.id,
                'attachment_id': self.attachment.id,
                'sign_item_ids': self.sign_item
            })
            sign_request = self.env['sign.request'].create({
                'template_id': template_id.id,
                'reference': 'Test Offer',
                'request_item_ids': [Command.create({
                    'partner_id': self.partner.id,
                    'role_id': self.env.ref('hr_sign.sign_item_role_default').id,
                })],
            })
        self.salary_offer.sign_request_ids = sign_request

        with self.with_user("user1"):
            sign_request.cancel()
            self.assertEqual(sign_request.state, 'canceled', "User should be able to cancel his Sign Request.")
        self.assertEqual(self.salary_offer.state, 'cancelled', "The offer should be cancelled when the sign request is cancelled.")

    def test_activity_close_on_sign_request_cancel(self):
        user = new_test_user(
            self.env,
            login='user_activity',
            groups='sign.group_sign_user'
        )
        template = self.env['sign.template'].create({
            'name': 'Template Activity Test',
        })
        self.env['sign.document'].create({
            'template_id': template.id,
            'attachment_id': self.attachment.id,
            'sign_item_ids': self.sign_item,
        })
        sign_request = self.env['sign.request'].create({
            'template_id': template.id,
            'reference': 'Test Activity Removal',
            'request_item_ids': [Command.create({
                'partner_id': user.partner_id.id,
                'role_id': self.env.ref('hr_sign.sign_item_role_default').id,
            })],
        })
        sign_request._schedule_activity(user)
        activities = self.env['mail.activity'].search([
            ('res_model', '=', 'sign.request'),
            ('res_id', '=', sign_request.id),
            ('activity_type_id', '=', self.env.ref('sign.mail_activity_data_signature_request').id),
        ])
        self.assertTrue(activities, "Activity should exist before cancellation.")

        sign_request.write({
            'state': 'canceled'
        })
        activities_after = self.env['mail.activity'].search([
            ('res_model', '=', 'sign.request'),
            ('res_id', '=', sign_request.id),
            ('activity_type_id', '=', self.env.ref('sign.mail_activity_data_signature_request').id),
        ])
        self.assertFalse(
            activities_after,
            "Activity should be closed when sign request is cancelled."
        )


@tagged('post_install', '-at_install')
class TestSignContractController(TestSignControllerCommon):

    def test_sign_offer_tracking_message_date(self):
        """ When an offer is signed, the changes tracked on the employee (such as the wage)
        must mention the start date of the new version, not the one of the current version. """
        employee = self.env['hr.employee'].create({
            'name': 'Arthur Morgan',
            'work_contact_id': self.partner_1.id,
            'date_version': date(2024, 1, 1),
            'contract_date_start': date(2024, 1, 1),
            'wage': 3000,
        })
        sign_request = self.create_sign_request_1_role(self.partner_1, self.env['res.partner'])
        sign_request_item = sign_request.request_item_ids
        new_version = self.env['hr.version'].create({
            'name': 'New version - Arthur Morgan',
            'employee_id': employee.id,
            'active': False,
            'date_version': date(2025, 10, 26),
            'contract_date_start': date(2024, 1, 1),
            'wage': 4000,
            'hr_responsible_id': self.user_2.id,
            'sign_template_id': sign_request.template_id.id,
            'sign_request_ids': [(4, sign_request.id)],
        })
        offer = self.env['hr.contract.salary.offer'].create({
            'employee_id': employee.id,
            'contract_template_id': employee.version_id.id,
            'contract_start_date': date(2025, 10, 26),
            'sign_request_ids': [(4, sign_request.id)],
            'state': 'half_signed',
        })

        response = self._json_url_open(
            '/sign/sign/%d/%s' % (sign_request.id, sign_request_item.access_token),
            data={'signature': self.create_sign_values(sign_request.template_id.sign_item_ids, sign_request_item.role_id.id)},
        ).json()['result']

        self.assertTrue(response.get('success'))
        self.assertEqual(offer.state, 'full_signed')
        self.assertTrue(new_version.active)
        self.assertEqual(employee.current_version_id, new_version)
        # the activation of the new version is tracked in its own message, after the one of the wage
        wage_message = employee.message_ids.filtered(lambda m: '4,000.00' in m.body)
        self.assertEqual(len(wage_message), 1)
        self.assertIn('As of Oct 26, 2025', wage_message.body)
