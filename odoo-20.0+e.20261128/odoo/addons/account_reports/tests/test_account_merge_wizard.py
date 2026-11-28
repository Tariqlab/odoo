from odoo import Command
from odoo.addons.account.tests.common import TestAccountMergeCommon
from odoo.addons.account_reports.tests.common import TestAccountReportsCommon
from odoo.tests import tagged


@tagged('post_install', '-at_install')
class TestAccountMergeWizardSnapshots(TestAccountMergeCommon, TestAccountReportsCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_1 = cls.company_data['company']
        cls.company_2 = cls.company_data_2['company']

        cls.company_1.write({
            'account_fiscal_country_id': cls.fake_country.id,
            'fiscalyear_lock_date': '2026-01-01',
        })
        cls.company_2.write({
            'account_fiscal_country_id': cls.fake_country.id,
            'fiscalyear_lock_date': '2026-01-01',
        })

        cls.accounts = cls.env['account.account'].create([
            {
                'name': 'My First Account',
                'code': '111111',
                'account_type': 'asset_receivable',
                'company_ids': [Command.link(cls.company_1.id)],
            },
            {
                'name': 'My First Account',
                'code': '111112',
                'account_type': 'asset_receivable',
                'company_ids': [Command.link(cls.company_2.id)],
            }
        ])

        cls.snapshot_creation_cron = cls.env.ref('account_reports.ir_cron_create_snapshots')

    def test_merge_clears_snapshots_and_triggers_cron(self):
        """ Check that merging accounts clears snapshots for impacted companies and triggers the creation cron. """
        report = self._create_report([
                self._prepare_test_report_line(self._prepare_test_expression_account_codes('111111', date_scope='to_beginning_of_period')),
                self._prepare_test_report_line(self._prepare_test_expression_account_codes('111112', date_scope='to_beginning_of_period')),
            ],
            filter_date_range=False,
            enable_snapshots=True,
            availability_condition='country',
            country_id=self.fake_country.id,
        )

        # Create snapshots for both companies
        self.snapshot_creation_cron._trigger()
        self._run_snapshot_crons()

        snapshots = self.env['account.report.snapshot'].search([('report_id', '=', report.id)])
        self.assertEqual(len(snapshots), 2, "The cron should have generated a snapshot for both companies.")

        # Clear pre-existing cron triggers
        self._cleanup_snapshot_cron_triggers()

        # Perform the merge
        wizard = self._create_account_merge_wizard(self.accounts)
        wizard.action_merge()

        # Assert snapshots were successfully deleted
        snapshots_after_merge = self.env['account.report.snapshot'].search([('report_id', '=', report.id)])
        self.assertFalse(snapshots_after_merge, "Snapshots for both companies should have been deleted by the account merge.")

        # Assert the cron was triggered to recreate them
        triggers = self.env['ir.cron.trigger'].search([('cron_id', '=', self.snapshot_creation_cron.id)])
        self.assertTrue(triggers, "The snapshot creation cron should have been triggered by the merge.")
