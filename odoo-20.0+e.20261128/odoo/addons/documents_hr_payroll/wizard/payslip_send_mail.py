# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_date


class HrPayslipSendMail(models.TransientModel):
    _name = 'hr.payslip.send.mail'
    _description = 'Send payslips to Employee by email'

    payslip_ids = fields.Many2many('hr.payslip', string='Payslips', required=True)
    employee_ids = fields.Many2many('hr.employee', string="Recipients", compute="_compute_employee_ids")
    custom_comment = fields.Html('Custom Comment', sanitize=True)
    body_html = fields.Html('Body', compute='_compute_body_html')

    @api.depends('payslip_ids')
    def _compute_employee_ids(self):
        self.employee_ids = self.payslip_ids.employee_id

    @api.depends('payslip_ids', 'employee_ids', 'custom_comment')
    def _compute_body_html(self):
        self.body_html = self._get_employee_body_html(self.payslip_ids.employee_id[0])

    @api.model
    def _get_employee_email(self, employee):
        """ Payslips are sent to the private email of the employee, or to their work email if there is none. """
        return employee.private_email or employee.work_email

    def action_send(self):
        # sudo: read the employees as hr.payslip.action_resend_payslips does, the
        # wizard is only accessible to payroll users
        employees_sudo = self.employee_ids.sudo()
        if invalid_employees := employees_sudo.filtered(lambda e: not self._get_employee_email(e)):
            raise UserError(self.env._(
                "Employee's private or work email must be set to send them their payslips:\n%s",
                '\n'.join(invalid_employees.mapped('name'))))
        mail_values_list = []
        for employee in employees_sudo:
            partner = employee.user_partner_id or employee.work_contact_id
            self_lang = self.with_context(lang=employee.lang or partner.lang)
            body = self_lang._get_employee_body_html(employee)
            mail_values_list.append({
                'subject': self_lang.env._("%(employee)s, your payslips are available", employee=employee.name),
                'email_from': self.env.user.email_formatted or employee.company_id.email_formatted,
                'email_to': self._get_employee_email(employee),
                'auto_delete': True,
                'body_html': self_lang.env['mail.render.mixin']._render_encapsulate(
                    'mail.mail_notification_light', body,
                    add_context={'company': employee.company_id, 'model_description': self_lang.env._("Payslip")},
                    context_record=employee,
                ),
                'body': body,
            })
        # sudo: payroll users can not create mail.mail records; the mails are not
        # linked to the employee to keep the payslip links out of their chatter
        self.env['mail.mail'].sudo().create(mail_values_list)
        for payslip in self.payslip_ids:
            payslip._message_log(body=self.env._("The payslip has been sent to the employee by email."))

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'message': self.env._("%(payslips)s payslip(s), sent to %(employees)s employee(s)",
                                      payslips=len(self.payslip_ids), employees=len(self.employee_ids)),
                'type': 'success',
                'sticky': False,
                'next': {'type': 'ir.actions.act_window_close'},
            }
        }

    def _get_employee_body_html(self, employee):
        payslips = self.payslip_ids.filtered(lambda p: p.employee_id == employee)
        partner = employee.user_partner_id or employee.work_contact_id
        period_by_payslip_id = {payslip.id: self.env._("Payslip %(date_from)s - %(date_to)s",
            date_from=format_date(self.env, payslip.date_from, lang_code=partner.lang, date_format='medium'),
            date_to=format_date(self.env, payslip.date_to, lang_code=partner.lang, date_format='medium')
        ) for payslip in payslips}
        return self.env['ir.qweb']._render(
            'documents_hr_payroll.documents_hr_payroll_resend_payslip_template', {
            'partner': partner,
            'payslips': payslips,
            'period_by_payslip_id': period_by_payslip_id,
            'custom_comment': self.custom_comment
        })
