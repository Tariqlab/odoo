# Part of Odoo. See LICENSE file for full copyright and licensing details.

import json
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import TransactionCase, tagged

from odoo.addons.base.tests.test_ir_cron import CronMixinCase


@tagged('post_install', '-at_install')
class TestPayrollDataReload(CronMixinCase, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['ir.config_parameter'].set_str('hr_payroll.data_file_hashes', '{}')
        # Use real imports while keeping the salary fixture independent of localizations.
        cls.classPatch(cls.registry['hr.payslip'], '_get_data_files_to_update', lambda self: [
            ('hr_payroll', ['data/hr_salary_rule_data.xml', 'data/hr_salary_rule_category_data.xml']),
        ])
        cls.rule = cls.env.ref('hr_payroll.default_basic_salary_rule')
        cls.formula = cls.rule.amount_python_compute
        cls.category = cls.env.ref('hr_payroll.BASIC')
        cls.category_name = cls.category.name

    def _get_stored_hashes(self):
        return self.env['hr.payslip']._get_stored_payroll_data_state()[0]

    def _set_stored_hashes(self, hashes, last_full_reload=None):
        self.env['hr.payslip']._set_stored_payroll_data_state(hashes, last_full_reload or fields.Datetime.now())

    def test_missing_hashes_reload_existing_database(self):
        self.env['ir.config_parameter'].search([('key', '=', 'hr_payroll.data_file_hashes')]).unlink()
        self.rule.amount_python_compute = 'result = -1'
        self.category.name = 'Changed in database'

        self.assertTrue(self.env['hr.payslip']._update_payroll_data())
        self.assertEqual(self.rule.amount_python_compute, self.formula)
        self.assertEqual(self.category.name, self.category_name)
        self.assertEqual(self._get_stored_hashes(), self.env['hr.payslip']._get_payroll_data_hashes())

    def test_invalid_stored_hashes_reload_existing_database(self):
        for value in ('not json', '[]', '{"files": []}', '{"files": {}, "last_full_reload": 42}'):
            with self.subTest(value=value):
                self.env['ir.config_parameter'].set_str('hr_payroll.data_file_hashes', value)
                self.rule.amount_python_compute = 'result = -1'

                self.assertTrue(self.env['hr.payslip']._update_payroll_data())
                self.assertEqual(self.rule.amount_python_compute, self.formula)
                self.assertEqual(self._get_stored_hashes(), self.env['hr.payslip']._get_payroll_data_hashes())

    def test_registry_loading_triggers_update_on_changes(self):
        self.env['hr.payslip']._update_payroll_data()
        # Only the loading of the registry checks the data files.
        self.patch(self.registry, 'ready', False)
        with self.capture_triggers('hr_payroll.ir_cron_update_payroll_data') as capture:
            self.env['hr.payslip']._register_hook()
        self.assertFalse(capture.records)

        changed = json.dumps({'files': self._get_stored_hashes() | {'hr_payroll/data/hr_salary_rule_data.xml': 'old contents'}})
        for value in (changed, 'not json', '[]', '{"hr_payroll/data/hr_salary_rule_data.xml": "old format"}'):
            with self.subTest(value=value[:10]):
                self.env['ir.config_parameter'].set_str('hr_payroll.data_file_hashes', value)
                with self.capture_triggers('hr_payroll.ir_cron_update_payroll_data') as capture:
                    self.env['hr.payslip']._register_hook()
                self.assertEqual(len(capture.records), 1)

    def test_unchanged_files_skip_reload(self):
        self.env['hr.payslip']._update_payroll_data()
        self.rule.amount_python_compute = 'result = -1'

        self.assertFalse(self.env['hr.payslip']._update_payroll_data())
        self.assertEqual(self.rule.amount_python_compute, 'result = -1')

    def test_new_file_triggers_full_reload(self):
        # Establish the baseline before the category file joins the reload declarations.
        with patch.object(self.registry['hr.payslip'], '_get_data_files_to_update', lambda self: [
            ('hr_payroll', ['data/hr_salary_rule_data.xml']),
        ]):
            self.env['hr.payslip']._update_payroll_data()
        self.assertNotIn('hr_payroll/data/hr_salary_rule_category_data.xml', self._get_stored_hashes())
        self.rule.amount_python_compute = 'result = -1'
        self.category.name = 'Changed in database'

        self.assertTrue(self.env['hr.payslip']._update_payroll_data())
        # The unchanged salary file must be replayed along with the newly declared file.
        self.assertEqual(self.rule.amount_python_compute, self.formula)
        self.assertEqual(self.category.name, self.category_name)
        self.assertEqual(self._get_stored_hashes(), self.env['hr.payslip']._get_payroll_data_hashes())

    def test_updated_file_triggers_full_reload(self):
        self.env['hr.payslip']._update_payroll_data()
        hashes = self._get_stored_hashes()
        # Simulate a deployment where only the salary file differs from its saved digest.
        self._set_stored_hashes(hashes | {'hr_payroll/data/hr_salary_rule_data.xml': 'previous version'})
        self.rule.amount_python_compute = 'result = -1'
        self.category.name = 'Changed in database'

        self.assertTrue(self.env['hr.payslip']._update_payroll_data())
        self.assertEqual(self.rule.amount_python_compute, self.formula)
        # The unchanged category file must also be replayed.
        self.assertEqual(self.category.name, self.category_name)
        self.assertEqual(self._get_stored_hashes(), hashes)
        self.assertFalse(self.env['hr.payslip']._update_payroll_data())

    def test_manual_reset_only_resets_rule_and_preserves_hashes(self):
        self.env['hr.payslip']._update_payroll_data()
        hashes = self._get_stored_hashes()
        other_rule = self.env.ref('hr_payroll.default_gross_salary_rule')
        other_rule.name = 'Custom rule name'
        self.category.name = 'Custom category name'
        for stored in (hashes, hashes | {'hr_payroll/data/hr_salary_rule_data.xml': 'old contents'}):
            with self.subTest(stored=stored):
                self._set_stored_hashes(stored)
                self.rule.amount_python_compute = 'result = -1'
                self.rule.action_reset_rule()
                self.assertEqual(self.rule.amount_python_compute, self.formula)
                self.assertEqual(other_rule.name, 'Custom rule name')
                self.assertEqual(self.category.name, 'Custom category name')
                # Resetting one record does not apply the rest of a pending deployment.
                self.assertEqual(self._get_stored_hashes(), stored)

    def test_country_filter_preserves_pending_hashes(self):
        self.env['hr.payslip']._update_payroll_data()
        hashes = self._get_stored_hashes()
        self.rule.amount_python_compute = 'result = -1'
        stale = hashes | {'hr_work_entry/data/hr_work_entry_type_data.xml': 'old contents'}
        self._set_stored_hashes(stale)
        self.env['hr.payslip']._update_payroll_data(country_code='US')
        self.assertEqual(self.rule.amount_python_compute, 'result = -1')
        self.assertEqual(self._get_stored_hashes(), stale)
        self.assertTrue(self.env['hr.payslip']._update_payroll_data())
        self.assertEqual(self.rule.amount_python_compute, self.formula)
        self.assertEqual(self._get_stored_hashes(), hashes)

    def test_force_reloads_unchanged_files(self):
        self.env['hr.payslip']._update_payroll_data()
        self.rule.amount_python_compute = 'result = -1'

        payslip = self.env['hr.payslip'].with_context(hr_payroll_force_data_reload=True)
        self.assertTrue(payslip._update_payroll_data())
        self.assertEqual(self.rule.amount_python_compute, self.formula)

    def test_unchanged_files_reload_weekly(self):
        self.env['hr.payslip']._update_payroll_data()
        hashes = self._get_stored_hashes()
        self.rule.amount_python_compute = 'result = -1'
        self._set_stored_hashes(hashes, fields.Datetime.now() - timedelta(days=5))
        self.assertFalse(self.env['hr.payslip']._update_payroll_data())
        self.assertEqual(self.rule.amount_python_compute, 'result = -1')

        # The scheduled run still reloads everything once a week, even without any changed source.
        self._set_stored_hashes(hashes, fields.Datetime.now() - timedelta(days=7))
        self.assertTrue(self.env['hr.payslip']._update_payroll_data())
        self.assertEqual(self.rule.amount_python_compute, self.formula)
        last_full_reload = self.env['hr.payslip']._get_stored_payroll_data_state()[1]
        self.assertGreater(last_full_reload, fields.Datetime.now() - timedelta(days=1))
        self.assertFalse(self.env['hr.payslip']._update_payroll_data())

        # Loading the registry only checks the sources, not the date of the last full reload.
        self._set_stored_hashes(hashes, fields.Datetime.now() - timedelta(days=30))
        self.patch(self.registry, 'ready', False)
        with self.capture_triggers('hr_payroll.ir_cron_update_payroll_data') as capture:
            self.env['hr.payslip']._register_hook()
        self.assertFalse(capture.records)

    def test_registry_loading_warns_when_cron_disabled(self):
        self.env['hr.payslip']._update_payroll_data()
        cron = self.env.ref('hr_payroll.ir_cron_update_payroll_data')
        cron.active = False
        self.patch(self.registry, 'ready', False)
        with self.assertNoLogs('odoo.addons.hr_payroll.models.hr_payslip', 'WARNING'):
            self.env['hr.payslip']._register_hook()

        self._set_stored_hashes(self._get_stored_hashes() | {'hr_payroll/data/hr_salary_rule_data.xml': 'old contents'})
        with (
            self.capture_triggers('hr_payroll.ir_cron_update_payroll_data') as capture,
            self.assertLogs('odoo.addons.hr_payroll.models.hr_payslip', 'WARNING') as logs,
        ):
            self.env['hr.payslip']._register_hook()
        self.assertFalse(capture.records)
        self.assertIn('is disabled', logs.output[0])
        self.assertFalse(cron.active)

    def test_bootstrap(self):
        # Reproduce the file declarations available when Payroll is first installed,
        # before localizations add their own time-type files.
        self.patch(self.registry['hr.work.entry.type'], '_get_data_files_to_update', lambda self: [
            ('hr_payroll', ['data/hr_work_entry_type_data.xml']),
        ])
        pending = {'l10n_us_hr_payroll/data/hr_salary_rule_data.xml': 'old contents'}
        self._set_stored_hashes(pending)
        self.env.ref('hr_work_entry.fr_work_entry_type_overtime').unlink()
        module = self.env['ir.module.module'].search([('name', '=', 'hr_payroll')])
        # Mimic an "install" flow.
        module.write({'state': 'to install'})
        module.write({'state': 'installed'})
        overtime = self.env.ref('hr_work_entry.fr_work_entry_type_overtime')
        self.assertEqual(overtime.category_ids, self.env.ref('hr_payroll.EXTRA_HOURS'))
        self.assertEqual(self._get_stored_hashes(), pending | self.env['hr.payslip']._get_payroll_data_hashes())
        self.assertFalse(self.env['hr.payslip']._update_payroll_data())
