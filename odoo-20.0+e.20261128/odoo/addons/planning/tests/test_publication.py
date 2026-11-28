# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details
from datetime import datetime
from dateutil.relativedelta import relativedelta

from .common import TestCommonPlanning
from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import Form, tagged

from odoo.addons.mail.tests.common import MailCase, mail_new_test_user


@tagged('at_install', '-post_install')  # LEGACY at_install
class TestPlanningPublishing(TestCommonPlanning, MailCase):

    @classmethod
    def setUpClass(cls):
        super(TestPlanningPublishing, cls).setUpClass()

        cls.setUpEmployees()

        # employee without work email
        cls.employee_dirk_no_mail = cls.env['hr.employee'].create({
            'user_id': False,
            'name': 'Dirk',
            'work_email': False,
            'tz': 'UTC'
        })
        cls.resource_dirk = cls.employee_dirk_no_mail.resource_id

        values = {
            'resource_ids': cls.resource_joseph.ids,
            'allocated_hours': 8,
            'start_datetime': datetime(2019, 6, 6, 8, 0, 0),
            'end_datetime': datetime(2019, 6, 6, 17, 0, 0)
        }
        cls.shift = cls.env['planning.slot'].create(values)

    def test_planning_publication(self):
        self.shift.write({
            'allocated_hours': 10
        })

        Mails = self.env['mail.mail'].sudo()
        before_mails = Mails.search([])

        with self.mock_mail_gateway():
            self.shift.action_send()
        self.assertEqual(self.shift.state, '2_published', 'planning is published when we call its action_send')

        shift_mails = set(Mails.search([])) ^ set(before_mails)
        self.assertEqual(len(shift_mails), 1, 'only one mail is created when publishing planning')

    def test_sending_planning_do_not_create_mail_if_employee_has_no_email(self):
        self.shift.write({'resource_ids': self.resource_dirk.ids})

        self.assertFalse(self.employee_dirk_no_mail.work_email)  # if no work_email

        Mails = self.env['mail.mail'].sudo()
        before_mails = Mails.search([])

        action = self.shift.with_user(self.planning_manager_user).action_send()
        shift_mails = set(Mails.search([])) ^ set(before_mails)
        self.assertEqual(len(shift_mails), 0, 'no mail should be sent when the employee has no work email')
        self.assertEqual(action["params"]["type"], "warning")
        self.assertEqual(self.shift.state, "2_published")

    def test_send_shift_without_hr_rights(self):
        self.assertFalse(self.planning_manager_user.has_group("hr.group_hr_user"))
        with self.mock_mail_gateway():
            self.shift.with_user(self.planning_manager_user).action_send()
        self.assertEqual(self._new_mails.mapped("email_to"), ["joseph@a.be"])
        self.assertEqual(self._new_mails.subject, "Planning: new shift on 06/06/2019 08:00 AM")

    def test_reassign_published_shift_without_hr_rights(self):
        self.shift.resource_ids |= self.resource_bert
        self.shift.action_send()
        self.assertFalse(self.planning_manager_user.has_group('hr.group_hr_user'))
        with self.mock_mail_gateway():
            self.shift.with_user(self.planning_manager_user).write({
                'resource_ids': [Command.set((self.resource_bert | self.resource_janice).ids)],
            })
        self.assertEqual(self._new_mails.mapped('email_to'), ['joseph@a.be'])
        self.assertIn('joseph', self._new_mails.body_html)
        self.assertIn('janice', self._new_mails.body_html)

    def test_reassign_published_shift_mail_subject(self):
        self.shift.action_send()
        with self.mock_mail_gateway():
            self.shift.resource_ids = self.resource_bert
        self.assertEqual(len(self._new_mails), 1)
        self.assertEqual(
            self._new_mails.subject,
            "Your shift on 06/06/2019 08:00 AM was re-assigned to bert",
        )

    def test_reset_to_draft_without_hr_rights(self):
        self.shift.action_send()
        self.assertFalse(self.planning_manager_user.has_group("hr.group_hr_user"))
        self.shift.with_user(self.planning_manager_user).action_unpublish()
        self.assertEqual(self.shift.state, "1_draft")

    def test_publish_and_send_without_hr_rights(self):
        self.assertFalse(self.planning_manager_user.has_group("hr.group_hr_user"))
        with self.mock_mail_gateway():
            self.shift.with_user(self.planning_manager_user).action_planning_publish_and_send()
        self.assertEqual(self._new_mails.mapped("email_to"), ["joseph@a.be"])
        self.assertIn(".ics", self._new_mails.body_html)

    def test_print_slot_title_without_hr_rights(self):
        self.assertFalse(self.planning_manager_user.has_group("hr.group_hr_user"))
        shift = self.shift.with_user(self.planning_manager_user)
        for group_by in (False, "role_id"):
            title = shift._print_planning_get_slot_title(
                shift.start_datetime,
                shift.end_datetime,
                None,
                group_by,
            )
            self.assertIn("joseph", title)

    def test_self_assign_without_hr_rights(self):
        janice_user = mail_new_test_user(
            self.env,
            login="janice_user",
            groups="planning.group_planning_user",
        )
        self.employee_janice.user_id = janice_user
        self.assertFalse(janice_user.has_group("hr.group_hr_user"))
        shift = self.env["planning.slot"].create({
            "resource_ids": self.resource_joseph.ids,
            "start_datetime": datetime.now() + relativedelta(days=2),
            "end_datetime": datetime.now() + relativedelta(days=3),
            "state": "2_published",
        })
        with self.assertRaisesRegex(UserError, "already assigned shift"):
            shift.with_user(janice_user).action_self_assign()

    def test_unassign_switching_employee_without_hr_rights(self):
        shift = self.env["planning.slot"].create({
            "resource_ids": (self.resource_joseph | self.resource_bert).ids,
            "switch_employee_ids": (self.employee_joseph | self.employee_bert).ids,
            "start_datetime": datetime.now() + relativedelta(days=2),
            "end_datetime": datetime.now() + relativedelta(days=3),
            "state": "2_published",
        })
        self.assertFalse(self.planning_manager_user.has_group("hr.group_hr_user"))
        shift.with_user(self.planning_manager_user).write({
            "resource_ids": [Command.unlink(self.resource_joseph.id)],
        })
        self.assertEqual(shift.switch_employee_ids, self.employee_bert)

    def test_gantt_progress_bar_material_without_hr_rights(self):
        drill = self.env["resource.resource"].create({"name": "Drill", "resource_type": "material"})
        self.shift.resource_ids |= drill
        self.assertFalse(self.planning_manager_user.has_group("hr.group_hr_user"))
        progress_bar = (
            self.env["planning.slot"]
            .with_user(self.planning_manager_user)
            ._gantt_progress_bar(
                "resource_ids",
                (self.resource_joseph | drill).ids,
                datetime(2019, 6, 3),
                datetime(2019, 6, 9, 23, 59),
            )
        )
        self.assertEqual(progress_bar[self.resource_joseph.id]["value"], 8)
        self.assertEqual(progress_bar[drill.id]["value"], 0)

    def test_copy_previous_week_with_leave_without_hr_rights(self):
        monday = datetime(2023, 8, 14)
        self.env["planning.slot"].create([
            {
                "resource_ids": self.resource_bert.ids,
                "start_datetime": monday + relativedelta(hours=8),
                "end_datetime": monday + relativedelta(hours=17),
            },
            {
                "resource_ids": self.resource_joseph.ids,
                "start_datetime": monday + relativedelta(hours=8),
                "end_datetime": monday + relativedelta(days=2, hours=17),
            },
        ])
        next_monday = monday + relativedelta(weeks=1)
        self.env["resource.calendar.leaves"].create([
            {
                "resource_id": self.resource_bert.id,
                "date_from": next_monday + relativedelta(hours=7),
                "date_to": next_monday + relativedelta(hours=18),
            },
            {
                "resource_id": self.resource_joseph.id,
                "date_from": next_monday + relativedelta(days=1, hours=7),
                "date_to": next_monday + relativedelta(days=1, hours=18),
            },
        ])
        self.assertFalse(self.planning_manager_user.has_group("hr.group_hr_user"))
        copied_ids, _dummy = (
            self.env["planning.slot"]
            .with_user(self.planning_manager_user)
            .action_copy_previous_week(
                str(next_monday),
                [
                    ["start_datetime", "<=", next_monday],
                    ["end_datetime", ">=", monday],
                ],
            )
        )
        copied_slots = self.env["planning.slot"].browse(copied_ids)
        self.assertEqual(
            sorted((slot.start_datetime.day, slot.resource_ids.ids) for slot in copied_slots),
            [
                (21, []),
                (21, self.resource_joseph.ids),
                (22, []),
                (22, []),
                (23, self.resource_joseph.ids),
            ],
        )

    def test_send_wizard_without_hr_rights(self):
        self.assertFalse(self.planning_manager_user.has_group("hr.group_hr_user"))
        wizard_form = Form(
            self.env["planning.send"].with_user(self.planning_manager_user).with_context(
                default_start_datetime=datetime(2019, 6, 6, 0, 0, 0),
                default_end_datetime=datetime(2019, 6, 7, 0, 0, 0),
            ),
            view="planning.planning_send_view_form",
        )
        with self.mock_mail_gateway():
            wizard_form.save().action_check_emails()
        self.assertEqual(self._new_mails.mapped("email_to"), ["joseph@a.be"])
        self.assertEqual(self.shift.state, "2_published")

    def test_reassign_published_shift_with_plain_ids(self):
        self.shift.action_send()
        with self.mock_mail_gateway():
            self.shift.write({'resource_ids': self.resource_bert.ids})
        self.assertEqual(self.shift.resource_ids, self.resource_bert)
        self.assertEqual(self._new_mails.mapped('email_to'), ['joseph@a.be'])
