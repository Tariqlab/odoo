# Part of Odoo. See LICENSE file for full copyright and licensing details.
{
    'name': "India - Tally Import",
    'summary': "Import Accounting Data from Tally",
    'description': """
Import the accounting history of a company from the XML exports of Tally (TallyPrime or Tally.ERP 9).

The masters create the accounts, with the groups of Tally as parent accounts, the partners (ledgers under Sundry
Debtors and Sundry Creditors), the bank and cash journals, the products (stock items), the analytic accounts
(cost centres) and the opening balances.
The transactions create one entry per accounting voucher, in one journal per voucher type. The sales, purchases,
credit notes and debit notes are invoices and bills with the GST taxes of the Indian localization, in the company
or the branch of their GST registration.
The bill-wise details reconcile the receivables and payables. The bills on both accounts are transferred by the
entries of a Tally Import journal.

The files are read and split in the browser, so they can be larger than the upload limit of the server.
    """,
    'category': 'Accounting/Localizations',
    'depends': [
        'l10n_in',
        'account_base_import',
    ],
    'data': [
        'security/ir.access.csv',
        'views/tally_import_wizard_views.xml',
    ],
    'author': 'Odoo S.A.',
    'license': 'OEEL-1',
    'assets': {
        'web.assets_backend': [
            'l10n_in_tally_import/static/src/**/*',
        ],
    },
}
