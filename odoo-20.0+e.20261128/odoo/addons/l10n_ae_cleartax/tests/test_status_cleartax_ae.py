from odoo.tests import freeze_time, tagged
from odoo.tools import mute_logger

from odoo.addons.l10n_ae_cleartax.tests.common import TestClearTaxAeCommon


@freeze_time('2025-03-05')
@tagged('post_install_l10n', 'post_install', '-at_install')
class TestStatusClearTaxAe(TestClearTaxAeCommon):

    def _create_sent_invoice(self, document_id='DOC-1', **values):
        """ An invoice sent to ClearTax in test mode, its status not fetched yet. """
        invoice = self._create_invoice(
            move_type='out_invoice',
            partner_id=self.partner_ae,
            invoice_line_ids=[self._prepare_invoice_line(product_id=self.product_a, tax_ids=self.tax_sale_a)],
            post=True,
        )
        invoice.write({
            'cleartax_send_state': 'pending',
            'cleartax_document_id': document_id,
            'cleartax_is_test_invoice': True,
            **values,
        })
        return invoice

    def _fetch_status(self, invoice, status_code, body):
        """ Fetch the invoice's status, ClearTax answering `body`. """
        with self._patch_cleartax(lambda endpoint, params: (status_code, body)):
            return invoice._cleartax_get_document_status()

    def test_status_delivered(self):
        invoice = self._create_sent_invoice()
        error = self._fetch_status(invoice, 200, {
            'Success': True,
            'Status': 'Delivered to Buyer',
            'ReportingDetails': [{'ActionType': 'TAX_REPORTING', 'Status': 'ACCEPTED'}],
        })

        self.assertFalse(error)
        self.assertRecordValues(invoice, [{
            'cleartax_send_state': 'delivered',
            'cleartax_authority_state': 'accepted',
            'cleartax_is_settled': True,
        }])
        self.assertIn("Test Invoice received by the buyer successfully", invoice.message_ids[0].body)

    def test_status_failed(self):
        invoice = self._create_sent_invoice()
        error = self._fetch_status(invoice, 200, {
            'Success': True,
            'Status': 'Failed',
            'ErrorDetails': [{'ErrorMessage': 'Buyer TRN is invalid'}],
        })

        self.assertFalse(error)
        self.assertRecordValues(invoice, [{
            'cleartax_send_state': 'failed',
            'cleartax_is_settled': False,
        }])
        self.assertIn("Test Invoice failed to be sent", invoice.message_ids[0].body)
        self.assertIn("Buyer TRN is invalid", invoice.message_ids[0].body)

    def test_status_authority_rejected(self):
        invoice = self._create_sent_invoice()
        self._fetch_status(invoice, 200, {
            'Success': True,
            'Status': 'Delivered to Buyer',
            'ReportingDetails': [{
                'ActionType': 'TAX_REPORTING',
                'Status': 'REJECTED',
                'StatusReasons': [{'Code': 'FTA-01', 'Messages': ['Seller TRN not registered']}],
            }],
        })

        self.assertRecordValues(invoice, [{
            'cleartax_send_state': 'delivered',
            'cleartax_authority_state': 'rejected',
            'cleartax_is_settled': False,
        }])
        rejection = invoice.message_ids.filtered(lambda message: 'Test Invoice reporting failed' in message.body)
        self.assertIn("FTA-01: Seller TRN not registered", rejection.body)

    def test_status_predefined_endpoint(self):
        """ A document sent to a predefined endpoint is settled once submitted and accepted. """
        invoice = self._create_sent_invoice(cleartax_predefined_endpoint='9900000098')
        self._fetch_status(invoice, 200, {
            'Success': True,
            'Status': 'Submitted to Exchange Network',
            'ReportingDetails': [{'ActionType': 'TAX_REPORTING', 'Status': 'ACCEPTED'}],
        })

        self.assertRecordValues(invoice, [{
            'cleartax_send_state': 'submitted',
            'cleartax_authority_state': 'accepted',
            'cleartax_is_settled': True,
        }])
        self.assertIn("delivered to the pre-defined endpoint, 9900000098", invoice.message_ids[0].body)

    @mute_logger('odoo.addons.account_cleartax.models.account_move')
    def test_status_not_fetched(self):
        """ Without a status, the document stays as it was, to be fetched again. """
        for case, status_code, body, expected_code in (
            ("no answer", None, None, 'UNREACHABLE'),
            ("gateway page", 502, None, 'UNREACHABLE'),
            ("refused", 404, {'ErrorDetails': [{'ErrorMessage': 'Document not found'}]}, 'STATUS_CHECK_FAILED'),
            ("unknown status", 200, {'Success': True, 'Status': 'Archived'}, False),
        ):
            with self.subTest(case=case):
                invoice = self._create_sent_invoice(f'DOC-{case}')
                error = self._fetch_status(invoice, status_code, body)

                self.assertEqual(error and error['code'], expected_code)
                self.assertRecordValues(invoice, [{'cleartax_send_state': 'pending', 'cleartax_authority_state': False}])

    def test_cron_refresh_status(self):
        """ The cron fetches the documents in flight in the current mode, one failing not stopping the others. """
        invoice_pending = self._create_sent_invoice('DOC-1')
        invoice_crashing = self._create_sent_invoice('DOC-2')
        self._create_sent_invoice('DOC-3', cleartax_is_test_invoice=False)  # Sent in production.
        self._create_sent_invoice('DOC-4', cleartax_send_state='delivered', cleartax_authority_state='accepted')

        fetched_document_ids = []

        def answer(endpoint, params):
            document_id = endpoint.split('/')[-2]
            fetched_document_ids.append(document_id)
            if document_id == 'DOC-2':
                raise ValueError("Unexpected answer")
            return 200, {
                'Success': True,
                'Status': 'Delivered to Buyer',
                'ReportingDetails': [{'ActionType': 'TAX_REPORTING', 'Status': 'ACCEPTED'}],
            }

        with self._patch_cleartax(answer), self.assertLogs('odoo.addons.account_cleartax.models.account_move', level='ERROR'):
            self.env['account.move']._cron_cleartax_get_document_status()

        self.assertCountEqual(fetched_document_ids, ['DOC-1', 'DOC-2'])
        self.assertEqual(invoice_pending.cleartax_send_state, 'delivered')
        self.assertEqual(invoice_crashing.cleartax_send_state, 'pending')
