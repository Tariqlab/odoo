from unittest.mock import patch

from odoo.tests import freeze_time, tagged
from odoo.tools import file_open

from odoo.addons.l10n_ae_cleartax.tests.common import TestClearTaxAeCommon


@freeze_time('2025-03-05')
@tagged('post_install_l10n', 'post_install', '-at_install')
class TestImportClearTaxAe(TestClearTaxAeCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        # As ClearTax's Get XML Artefacts API returns it: the PINT AE invoice in its Peppol envelope.
        with file_open('l10n_ae_cleartax/tests/test_files/import/purchase_invoice.xml', 'rb') as file:
            cls.received_document = file.read()

        # Fetched up to yesterday: one window, from yesterday to today.
        cls.company_data['company'].cleartax_last_fetched_date = '2025-03-04'

    def _import_documents(self, document_numbers, contents):
        """ Fetch the purchase documents, ClearTax listing `document_numbers` and answering their
        XML from `contents`: document number -> (HTTP status, XML body).

        :returns: the numbers of the documents whose content was fetched.
        """
        fetched_numbers = []

        def answer(endpoint, params):
            if endpoint == 'einvoice/v1/documents/query':
                return 200, {'Documents': [
                    {'DocumentNumber': number, 'DocumentId': f'ID-{number}'} for number in document_numbers
                ]}
            number = params['document-id'].removeprefix('ID-')
            fetched_numbers.append(number)
            return contents[number]

        with self._patch_cleartax(answer):
            self.env['account.move']._cron_cleartax_get_new_purchase_documents()
        return fetched_numbers

    def _get_bills(self, document_numbers):
        return self.env['account.move'].search(
            [('cleartax_document_id', 'in', [f'ID-{number}' for number in document_numbers])], order='cleartax_document_id')

    def test_import_purchase_documents(self):
        fetched_numbers = self._import_documents(['PUR-1', 'PUR-2'], {
            'PUR-1': (200, self.received_document),
            'PUR-2': (200, self.received_document.replace(b'BILL/2025/00001', b'BILL/2025/00002')),
        })

        self.assertEqual(fetched_numbers, ['PUR-1', 'PUR-2'])
        bills = self._get_bills(['PUR-1', 'PUR-2'])
        self.assertRecordValues(bills, [{
            'move_type': 'in_invoice',
            'state': 'draft',
            'cleartax_document_id': f'ID-{number}',
            'partner_id': self.partner_ae.id,
            'ref': ref,
            'amount_untaxed': 1000.0,
            'amount_total': 1050.0,
        } for number, ref in (('PUR-1', 'BILL/2025/00001'), ('PUR-2', 'BILL/2025/00002'))])
        self.assertEqual(bills.message_main_attachment_id.mapped('name'), ['BILL/2025/00001.xml', 'BILL/2025/00002.xml'])
        # Read up to today.
        self.assertEqual(str(self.company_data['company'].cleartax_last_fetched_date), '2025-03-05')

    def test_import_skips_known_documents(self):
        """ A document imported already, or sent by the company as a self-billed invoice, isn't imported again. """
        self.env['account.move'].create({'move_type': 'in_invoice', 'cleartax_document_id': 'ID-PUR-1'})
        self.env['account.move'].create({'move_type': 'in_invoice', 'cleartax_document_id': 'ID-PUR-3'})

        fetched_numbers = self._import_documents(['PUR-1', 'PUR-2', 'PUR-3'], {'PUR-2': (200, self.received_document)})

        self.assertEqual(fetched_numbers, ['PUR-2'])
        self.assertEqual(len(self._get_bills(['PUR-1', 'PUR-2', 'PUR-3'])), 3)

    def test_import_document_not_fetched(self):
        """ A document whose content ClearTax doesn't return is skipped, and the window read again on the next run. """
        with self.assertLogs('odoo.addons.account_cleartax.models.account_move', level='WARNING'):
            self._import_documents(['PUR-1', 'PUR-2'], {
                'PUR-1': (500, None),
                'PUR-2': (200, self.received_document),
            })

        self.assertEqual(self._get_bills(['PUR-1', 'PUR-2']).mapped('cleartax_document_id'), ['ID-PUR-2'])
        self.assertEqual(str(self.company_data['company'].cleartax_last_fetched_date), '2025-03-04')

    def test_import_document_failing(self):
        """ A document failing to decode is still imported, the error logged on its bill. """
        import_invoice = self.env.registry['account.edi.xml.pint_ae']._import_invoice_ubl_cii

        def _import_invoice_ubl_cii(builder, invoice, file_data, new=False):
            if invoice.cleartax_document_id == 'ID-PUR-1':
                raise ValueError("Unexpected document")
            return import_invoice(builder, invoice, file_data, new=new)

        with (
            patch.object(self.env.registry['account.edi.xml.pint_ae'], '_import_invoice_ubl_cii', _import_invoice_ubl_cii),
            self.assertLogs('odoo.addons.account.models.account_document_import_mixin', level='ERROR'),
        ):
            self._import_documents(['PUR-1', 'PUR-2'], {
                'PUR-1': (200, self.received_document),
                'PUR-2': (200, self.received_document.replace(b'BILL/2025/00001', b'BILL/2025/00002')),
            })

        bills = self._get_bills(['PUR-1', 'PUR-2'])
        self.assertEqual(bills.mapped('cleartax_document_id'), ['ID-PUR-1', 'ID-PUR-2'])
        self.assertTrue(bills[0].message_ids.filtered(lambda message: "Unexpected document" in message.body))
        self.assertEqual(str(self.company_data['company'].cleartax_last_fetched_date), '2025-03-05')

    def test_import_undecodable_document(self):
        """ A document Odoo can't read is still imported, as an empty bill with its XML to fill it in. """
        self._import_documents(['PUR-1'], {'PUR-1': (200, b'<Document/>')})

        bill = self._get_bills(['PUR-1'])
        self.assertRecordValues(bill, [{'state': 'draft', 'partner_id': False, 'amount_total': 0.0}])
        self.assertEqual(bill.message_main_attachment_id.name, 'attachment.xml')
        self.assertTrue(bill.message_ids.filtered(lambda message: "There was an error while importing the bill" in message.body))
