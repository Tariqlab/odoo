# Part of Odoo. See LICENSE file for full copyright and licensing details.

import re
from datetime import date
from urllib.parse import parse_qs, urlsplit

import lxml.html

from odoo import Command
from odoo.exceptions import RedirectWarning, UserError
from odoo.tests import tagged
from odoo.tools import file_open, format_amount, html2plaintext, split_every

from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.addons.l10n_in_tally_import.wizard.tally_import_wizard import _parse_amounts

GUID_PREFIX = 'c0ffee00-0000-0000-0000-000000000000-00000'


@tagged('post_install_l10n', 'post_install', '-at_install')
class TestTallyImport(AccountTestInvoicingCommon):

    @classmethod
    @AccountTestInvoicingCommon.setup_country('in')
    def setUpClass(cls):
        super().setUpClass()
        cls.company_data['company'].write({
            'state_id': cls.env.ref('base.state_in_gj').id,
            'vat': '24AAGCC7144L6ZE',
            'l10n_in_gst_registration_type': 'regular',
        })
        cls.wizard = cls.env['l10n_in.tally.import.wizard'].create({})
        # The cost category of 'masters.xml', created once: every new plan adds fields and reloads the registry
        cls.regions_plan = cls.env['account.analytic.plan'].create({'name': 'Regions'})

    def _get_tax(self, xmlid):
        return self.env['account.chart.template'].ref(xmlid)

    def _read_messages(self, file_name):
        """ Split the file in TALLYMESSAGE elements, like the import button. """
        with file_open(f'l10n_in_tally_import/tests/data/{file_name}') as file:
            return re.findall(r'<TALLYMESSAGE.*?</TALLYMESSAGE>', file.read(), re.DOTALL)

    def _import(self, messages, chunk_size=1):
        for chunk in split_every(chunk_size, messages):
            self.wizard.process_chunk(list(chunk))

    def _get_imported(self, kind, model, keys):
        records = self.wizard._get_imported_records(kind, model, keys)
        return self.env[model].concat(records[key] for key in keys)

    def _get_journals(self, voucher_types, company=None):
        company = company or self.env.company
        return self._get_imported('voucher_type_journal', 'account.journal', [f'{company.id}/{voucher_type}' for voucher_type in voucher_types])

    def test_import_masters(self):
        self.wizard.date_from = date(2024, 4, 1)
        # Ledgers of the same group and the opening balances are spread across chunks
        self._import(self._read_messages('masters.xml'), chunk_size=4)

        accounts = self._get_imported('ledger_account', 'account.account', [
            'Profit & Loss A/c', 'Capital', 'HDFC Bank', 'Cash', 'IGST', 'Sales', 'Office Expenses', 'Customer A', 'Supplier B',
        ])
        self.assertRecordValues(accounts[1:7], [
            {'name': 'Capital', 'account_type': 'equity', 'reconcile': False},
            {'name': 'HDFC Bank', 'account_type': 'asset_cash', 'reconcile': False},
            {'name': 'Cash', 'account_type': 'asset_cash', 'reconcile': False},
            {'name': 'IGST', 'account_type': 'liability_current', 'reconcile': False},
            {'name': 'Sales', 'account_type': 'income', 'reconcile': False},
            {'name': 'Office Expenses', 'account_type': 'expense', 'reconcile': False},
        ])
        # The groups of Tally are the parent accounts, except the groups of the parties
        capital_account, current_assets, bank_accounts, cash_in_hand, current_liabilities, duties_taxes, sales_accounts, expenses = group_accounts = self._get_imported('group_account', 'account.account', [
            'Capital Account', 'Current Assets', 'Bank Accounts', 'Cash-in-Hand', 'Current Liabilities', 'Duties & Taxes', 'Sales Accounts', 'Expenses',
        ])
        self.assertRecordValues(group_accounts, [
            {'name': 'Capital Account', 'account_type': 'equity', 'parent_id': False},
            {'name': 'Current Assets', 'account_type': 'asset_current', 'parent_id': False},
            # Not liquidity accounts
            {'name': 'Bank Accounts', 'account_type': 'asset_current', 'parent_id': current_assets.id},
            {'name': 'Cash-in-Hand', 'account_type': 'asset_current', 'parent_id': current_assets.id},
            {'name': 'Current Liabilities', 'account_type': 'liability_current', 'parent_id': False},
            {'name': 'Duties & Taxes', 'account_type': 'liability_current', 'parent_id': current_liabilities.id},
            {'name': 'Sales Accounts', 'account_type': 'income', 'parent_id': False},
            {'name': 'Expenses', 'account_type': 'expense', 'parent_id': False},
        ])
        self.assertEqual(accounts[1:7].parent_id, capital_account + bank_accounts + cash_in_hand + duties_taxes + sales_accounts + expenses)
        self.assertFalse(self.wizard._get_imported_records('group_account', 'account.account', ['Sundry Debtors', 'Debtors - Mumbai', 'Sundry Creditors']))
        # The party ledgers use the receivable/payable account, the Profit & Loss A/c the unaffected earnings
        self.assertEqual(accounts[0], self.env.company.get_unaffected_earnings_account())
        self.assertEqual(accounts[7], self.company_data['default_account_receivable'])
        self.assertEqual(accounts[8], self.company_data['default_account_payable'])

        customer_a, _supplier_b, foreign_customer = partners = self._get_imported('ledger_partner', 'res.partner', [
            'Customer A', 'Supplier B', 'Foreign Customer',
        ])
        self.assertRecordValues(partners, [
            {
                'name': 'Customer A',
                'street': '12 MG Road',
                'street2': 'Andheri East, Mumbai',
                'zip': '400069',
                'state_id': self.env.ref('base.state_in_mh').id,
                'country_id': self.env.ref('base.in').id,
                'vat': '27DJMPM8965E1ZE',
                'l10n_in_gst_treatment': 'regular',
                'email': 'accounts@customer-a.example.com',
                'customer_rank': 1,
                'supplier_rank': 0,
            },
            {
                # Without the line break that Tally keeps at the end of some names
                'name': 'Supplier B',
                'street': 'Plot 4, GIDC',
                'street2': False,
                'zip': '382010',
                'state_id': self.env.ref('base.state_in_gj').id,
                'country_id': self.env.ref('base.in').id,
                'vat': '24ABCPM8965E1ZE',
                'l10n_in_gst_treatment': 'regular',
                'email': False,
                'customer_rank': 0,
                'supplier_rank': 1,
            },
            {
                'name': 'Foreign Customer',
                'street': False,
                'street2': False,
                'zip': False,
                'state_id': False,
                'country_id': self.env.ref('base.us').id,
                'vat': False,
                'l10n_in_gst_treatment': 'overseas',
                'email': False,
                'customer_rank': 1,
                'supplier_rank': 0,
            },
        ])
        self.assertEqual(customer_a.l10n_in_pan_entity_id.name, 'DJMPM8965E')

        hdfc_journal, cash_journal = self._get_imported('ledger_journal', 'account.journal', ['HDFC Bank', 'Cash'])
        self.assertRecordValues(hdfc_journal + cash_journal, [
            {'name': 'HDFC Bank', 'type': 'bank', 'default_account_id': accounts[2].id},
            {'name': 'Cash', 'type': 'cash', 'default_account_id': accounts[3].id},
        ])
        # Without the journal that Odoo creates by default for a new bank account
        self.assertEqual(self.env['account.journal'].search([('default_account_id', 'in', accounts[2:4].ids)]), hdfc_journal + cash_journal)
        # The bank account of the company, with the IFSC of the bank
        self.assertRecordValues(hdfc_journal.bank_account_id, [{
            'account_number': '50100012345678',
            'bank_bic': 'HDFC0001234',
            'holder_name': 'Test Company Pvt Ltd',
            'partner_id': self.env.company.partner_id.id,
            'allow_out_payment': True,
        }])
        self.assertFalse(cash_journal.bank_account_id)

        # Like Tally's "Difference in opening balances", the opening move is balanced on the unaffected earnings
        opening_move = self.env.company.account_opening_move_id
        self.assertRecordValues(opening_move, [{'date': date(2024, 3, 31), 'state': 'draft'}])
        self.assertEqual(self.env.company.account_opening_date, date(2024, 4, 1))
        inr = self.env.company.currency_id
        usd = self.env.ref('base.USD')
        self.assertRecordValues(opening_move.line_ids.sorted('balance'), [
            {'account_id': accounts[1].id, 'partner_id': False, 'currency_id': inr.id, 'amount_currency': -13000.0, 'balance': -13000.0, 'matching_number': False, 'date_maturity': False},
            {'account_id': accounts[0].id, 'partner_id': False, 'currency_id': inr.id, 'amount_currency': -11200.0, 'balance': -11200.0, 'matching_number': False, 'date_maturity': False},
            {'account_id': accounts[0].id, 'partner_id': False, 'currency_id': inr.id, 'amount_currency': -10000.0, 'balance': -10000.0, 'matching_number': False, 'date_maturity': False},
            # The cheques not cleared by the bank yet are in the outstanding accounts
            {'account_id': hdfc_journal.outbound_payment_method_line_ids.payment_account_id.id, 'partner_id': False, 'currency_id': inr.id, 'amount_currency': -500.0, 'balance': -500.0, 'matching_number': False, 'date_maturity': False},
            {'account_id': hdfc_journal.inbound_payment_method_line_ids.payment_account_id.id, 'partner_id': False, 'currency_id': inr.id, 'amount_currency': 1500.0, 'balance': 1500.0, 'matching_number': False, 'date_maturity': False},
            {'account_id': accounts[7].id, 'partner_id': customer_a.id, 'currency_id': inr.id, 'amount_currency': 2000.0, 'balance': 2000.0, 'matching_number': False, 'date_maturity': False},
            # The bills are named by fiscal year: the opening bill is from March 2024, due 30 days later
            {'account_id': accounts[7].id, 'partner_id': customer_a.id, 'currency_id': inr.id, 'amount_currency': 3000.0, 'balance': 3000.0, 'matching_number': f'I{customer_a.id}:2023-2024/OB-1', 'date_maturity': date(2024, 3, 31)},
            # The opening stock is the value of the items, also detailed by godown
            {'account_id': self.env['account.chart.template'].ref('p10031').id, 'partner_id': False, 'currency_id': inr.id, 'amount_currency': 4400.0, 'balance': 4400.0, 'matching_number': False, 'date_maturity': False},
            # The bill in foreign currency: $60.00 at 80.00
            {'account_id': accounts[7].id, 'partner_id': foreign_customer.id, 'currency_id': usd.id, 'amount_currency': 60.0, 'balance': 4800.0, 'matching_number': f'I{foreign_customer.id}:2023-2024/EXP-0', 'date_maturity': False},
            {'account_id': accounts[2].id, 'partner_id': False, 'currency_id': inr.id, 'amount_currency': 19000.0, 'balance': 19000.0, 'matching_number': False, 'date_maturity': False},
        ])

    def test_import_party_country_and_state(self):
        """ Some countries and states have another name in Tally than in Odoo, the unknown countries are overseas too.
        Without state in Tally, a party has the state of its GSTIN, the place of supply of its invoices. The PAN of a
        party is the one of its GSTIN if it has one.
        """
        ledgers = [(
                '<TALLYMESSAGE><LEDGER NAME="Party Without State" RESERVEDNAME=""><PARENT>Sundry Debtors</PARENT>'
                '<INCOMETAXNUMBER>ABCPS1234D</INCOMETAXNUMBER>'
                '<LEDGSTREGDETAILS.LIST><APPLICABLEFROM>20240401</APPLICABLEFROM><GSTREGISTRATIONTYPE>Regular</GSTREGISTRATIONTYPE>'
                '<GSTIN>27AAACJ1022G1Z5</GSTIN></LEDGSTREGDETAILS.LIST></LEDGER></TALLYMESSAGE>'
            ), (
                '<TALLYMESSAGE><LEDGER NAME="Kashmir Party" RESERVEDNAME=""><PARENT>Sundry Debtors</PARENT>'
                '<INCOMETAXNUMBER>abcps1234d</INCOMETAXNUMBER><LEDMAILINGDETAILS.LIST><APPLICABLEFROM>20240401</APPLICABLEFROM>'
                '<STATE>Jammu &amp; Kashmir</STATE><COUNTRY>India</COUNTRY></LEDMAILINGDETAILS.LIST></LEDGER></TALLYMESSAGE>'
            ),
            *(
                f'<TALLYMESSAGE><LEDGER NAME="{name}" RESERVEDNAME=""><PARENT>Sundry Debtors</PARENT><LEDMAILINGDETAILS.LIST>'
                f'<APPLICABLEFROM>20240401</APPLICABLEFROM><COUNTRY>{country}</COUNTRY></LEDMAILINGDETAILS.LIST></LEDGER></TALLYMESSAGE>'
                for name, country in (('American Party', 'United States of America'), ('Faraway Party', 'Atlantis'))
            ),
        ]
        self._import([*self._read_messages('masters.xml'), *ledgers], chunk_size=100)
        partners = self._get_imported('ledger_partner', 'res.partner', ['Party Without State', 'Kashmir Party', 'American Party', 'Faraway Party'])
        self.assertRecordValues(partners, [
            {'country_id': self.env.ref('base.in').id, 'state_id': self.env.ref('base.state_in_mh').id, 'l10n_in_gst_treatment': 'regular'},
            {'country_id': self.env.ref('base.in').id, 'state_id': self.env.ref('base.state_in_jk').id, 'l10n_in_gst_treatment': False},
            {'country_id': self.env.ref('base.us').id, 'state_id': False, 'l10n_in_gst_treatment': 'overseas'},
            {'country_id': False, 'state_id': False, 'l10n_in_gst_treatment': 'overseas'},
        ])
        self.assertEqual(partners.mapped('l10n_in_pan_entity_id.name'), ['AAACJ1022G', 'ABCPS1234D'])

    def test_import_place_of_supply(self):
        """ The place of supply of an invoice is the one of Tally, e.g. the state of a consignee, unless the party is
        foreign. Without it, l10n_in takes the state of the party for a sale, the one of the company for a purchase.
        """
        overseas_customer = (
            '<TALLYMESSAGE><LEDGER NAME="Overseas Customer" RESERVEDNAME=""><PARENT>Sundry Debtors</PARENT><LEDMAILINGDETAILS.LIST>'
            '<APPLICABLEFROM>20240401</APPLICABLEFROM><COUNTRY>United States of America</COUNTRY></LEDMAILINGDETAILS.LIST></LEDGER></TALLYMESSAGE>'
        )

        def voucher(index, voucher_type, party, ledger, amount, place_of_supply):
            return (
                f'<TALLYMESSAGE><VOUCHER VCHTYPE="{voucher_type}"><DATE>20240421</DATE><GUID>{GUID_PREFIX}{index}</GUID>'
                f'<VOUCHERTYPENAME>{voucher_type}</VOUCHERTYPENAME><VOUCHERNUMBER>{index}</VOUCHERNUMBER>'
                f'<PARTYLEDGERNAME>{party}</PARTYLEDGERNAME>{place_of_supply and f"<PLACEOFSUPPLY>{place_of_supply}</PLACEOFSUPPLY>"}'
                f'<LEDGERENTRIES.LIST><LEDGERNAME>{party}</LEDGERNAME><AMOUNT>{-amount:.2f}</AMOUNT></LEDGERENTRIES.LIST>'
                f'<LEDGERENTRIES.LIST><LEDGERNAME>{ledger}</LEDGERNAME><AMOUNT>{amount:.2f}</AMOUNT></LEDGERENTRIES.LIST>'
                '</VOUCHER></TALLYMESSAGE>'
            )

        self._import([*self._read_messages('masters.xml'), overseas_customer], chunk_size=100)
        guids = [f'{GUID_PREFIX}{index}' for index in range(291, 296)]
        self._import([
            # Customer A is in Maharashtra, the goods are delivered in Karnataka
            voucher(291, 'Sales', 'Customer A', 'Sales', 1000.0, 'Karnataka'),
            voucher(292, 'Sales', 'Customer A', 'Sales', 1000.0, ''),
            voucher(293, 'Sales', 'Overseas Customer', 'Sales', 1000.0, 'Other Territory'),
            voucher(294, 'Purchase', 'Supplier B', 'Purchases', -1000.0, 'Dadra &amp; Nagar Haveli and Daman &amp; Diu'),
            voucher(295, 'Purchase', 'Supplier B', 'Purchases', -1000.0, ''),
        ])
        moves = self.wizard._get_imported_records('voucher', 'account.move', guids)
        self.assertRecordValues(self.env['account.move'].concat(moves[guid] for guid in guids), [
            {'move_type': 'out_invoice', 'l10n_in_state_id': self.env.ref('base.state_in_ka').id},
            {'move_type': 'out_invoice', 'l10n_in_state_id': self.env.ref('base.state_in_mh').id},
            {'move_type': 'out_invoice', 'l10n_in_state_id': self.env.ref('l10n_in.state_in_oc').id},
            {'move_type': 'in_invoice', 'l10n_in_state_id': self.env.ref('base.state_in_dn').id},
            {'move_type': 'in_invoice', 'l10n_in_state_id': self.env.ref('base.state_in_gj').id},
        ])

    def test_import_opening_stock_ledgers(self):
        """ Without integration of the accounts with the inventory, Tally values the stock on the ledgers under
        Stock-in-Hand, not from the items.
        """
        self._import([
            '<TALLYMESSAGE><GROUP NAME="Stock-in-Hand" RESERVEDNAME="Stock-in-Hand"><PARENT>Current Assets</PARENT></GROUP></TALLYMESSAGE>',
            '<TALLYMESSAGE><LEDGER NAME="Closing Stock" RESERVEDNAME=""><PARENT>Stock-in-Hand</PARENT><OPENINGBALANCE>-3000.00</OPENINGBALANCE></LEDGER></TALLYMESSAGE>',
            *self._read_messages('masters.xml'),
        ])
        stock_ledger = self._get_imported('ledger_account', 'account.account', ['Closing Stock'])
        self.assertRecordValues(stock_ledger, [{'account_type': 'asset_current'}])
        stock_accounts = stock_ledger + self.env['account.chart.template'].ref('p10031')
        stock_lines = self.env.company.account_opening_move_id.line_ids.filtered(lambda line: line.account_id in stock_accounts)
        self.assertRecordValues(stock_lines, [{'account_id': stock_ledger.id, 'balance': 3000.0}])

    def _get_stock_ledger_messages(self, closing_stock=(('20240331', '-3200.00'), ('20240405', '-3300.00'), ('20250331', '-3500.00'), ('20250630', '-3400.00'))):
        """ A ledger under Stock-in-Hand with an opening stock of 3000 and its closing stock by date, like Tally exports
        it (with an empty list).
        """
        closing_values = ''.join(
            f'<LEDGERCLOSINGVALUES.LIST><DATE>{stock_date}</DATE><AMOUNT>{amount}</AMOUNT></LEDGERCLOSINGVALUES.LIST>'
            for stock_date, amount in closing_stock
        )
        return [
            '<TALLYMESSAGE><GROUP NAME="Stock-in-Hand" RESERVEDNAME="Stock-in-Hand"><PARENT>Current Assets</PARENT></GROUP></TALLYMESSAGE>',
            (
                '<TALLYMESSAGE><LEDGER NAME="Closing Stock" RESERVEDNAME=""><PARENT>Stock-in-Hand</PARENT><OPENINGBALANCE>-3000.00</OPENINGBALANCE>'
                f'{closing_values}<LEDGERCLOSINGVALUES.LIST> </LEDGERCLOSINGVALUES.LIST></LEDGER></TALLYMESSAGE>'
            ),
        ]

    def _get_stock_lines(self):
        """ The journal items of the stock booked by the import, by date. """
        stock_moves = self.env['account.move'].search([('id', 'in', self.wizard._get_imported_moves_query()), ('ref', '=like', '%Stock: Closing Stock')])
        return stock_moves.line_ids.sorted(lambda line: (line.date, line.balance))

    def test_import_closing_stock(self):
        """ Tally values the stock of the ledgers under Stock-in-Hand from their closing stock by date. The import books
        it on the account of the ledger and on the Closing Stock account, from which the Indian profit and loss shows
        the opening and closing stock of each fiscal year.
        """
        self._import([*self._get_stock_ledger_messages(), *self._read_messages('masters.xml')], chunk_size=100)
        self._import(self._read_messages('transactions.xml'), chunk_size=100)
        while self.wizard.post_chunk():
            pass
        self.wizard.finish_import()

        stock_ledger = self._get_imported('ledger_account', 'account.account', ['Closing Stock'])
        opening_stock, closing_stock = self.wizard._get_stock_accounts()
        earnings = self.env.company.get_unaffected_earnings_account()
        import_journal = self.wizard._get_import_journal()
        self.assertEqual(self.wizard._get_opening_move().date, date(2024, 4, 9))
        self.assertEqual(stock_ledger.account_stock_variation_id, closing_stock)
        stock_lines = self._get_stock_lines()
        self.assertRecordValues(stock_lines, [
            # The stock of Tally on the day before the first fiscal year of the vouchers, the opening stock of 2024-2025
            {'date': date(2024, 3, 31), 'account_id': closing_stock.id, 'balance': -3200.0},
            {'date': date(2024, 3, 31), 'account_id': opening_stock.id, 'balance': 3200.0},
            # The stock on the date of the opening balances: the variation since 31 March is in 2024-2025, the one of the
            # earlier fiscal years in the earnings
            {'date': date(2024, 4, 9), 'account_id': earnings.id, 'balance': -200.0},
            {'date': date(2024, 4, 9), 'account_id': closing_stock.id, 'balance': -100.0},
            {'date': date(2024, 4, 9), 'account_id': stock_ledger.id, 'balance': 300.0},
            {'date': date(2025, 3, 31), 'account_id': closing_stock.id, 'balance': -200.0},
            {'date': date(2025, 3, 31), 'account_id': stock_ledger.id, 'balance': 200.0},
            {'date': date(2025, 6, 30), 'account_id': stock_ledger.id, 'balance': -100.0},
            {'date': date(2025, 6, 30), 'account_id': closing_stock.id, 'balance': 100.0},
        ])
        self.assertRecordValues(stock_lines.move_id, [{'state': 'posted', 'journal_id': import_journal.id}] * 4)
        self.assertIn("the stock of Closing Stock is ₹\N{NO-BREAK SPACE}3,300.00 on 04/09/2024", html2plaintext(stock_lines[2].move_id.narration))

        # The balance of the Closing Stock account is the stock of Tally on each date
        def get_balance(account, until):
            return sum(self.env['account.move.line'].search([('account_id', '=', account.id), ('date', '<=', until), ('parent_state', '=', 'posted')]).mapped('balance'))

        self.assertEqual(get_balance(closing_stock, '2024-03-31'), -3200.0)
        self.assertEqual(get_balance(closing_stock, '2025-03-31'), -3500.0)
        self.assertEqual(get_balance(stock_ledger, '2025-03-31'), 3500.0)
        self.assertEqual(get_balance(stock_ledger, '2025-12-31'), 3400.0)

        # Importing again books nothing
        move_count = self.env['account.move'].search_count([])
        self._import([*self._get_stock_ledger_messages(), *self._read_messages('masters.xml')], chunk_size=100)
        while self.wizard.post_chunk():
            pass
        self.wizard.finish_import()
        self.assertEqual(self.env['account.move'].search_count([]), move_count)

    def test_import_closing_stock_from_date(self):
        """ The vouchers of the fiscal year before the import date keep their income and expenses in the opening balances:
        its variation of the stock too.
        """
        self.wizard.date_from = '2025-04-01'
        self._import([*self._get_stock_ledger_messages(), *self._read_messages('masters.xml')], chunk_size=100)
        self._import(self._read_messages('transactions.xml'), chunk_size=100)
        while self.wizard.post_chunk():
            pass
        self.wizard.finish_import()

        stock_ledger = self._get_imported('ledger_account', 'account.account', ['Closing Stock'])
        opening_stock, closing_stock = self.wizard._get_stock_accounts()
        earnings = self.env.company.get_unaffected_earnings_account()
        self.assertRecordValues(self._get_stock_lines(), [
            {'date': date(2024, 3, 31), 'account_id': closing_stock.id, 'balance': -3200.0},
            {'date': date(2024, 3, 31), 'account_id': opening_stock.id, 'balance': 3200.0},
            {'date': date(2025, 3, 31), 'account_id': closing_stock.id, 'balance': -300.0},
            {'date': date(2025, 3, 31), 'account_id': earnings.id, 'balance': -200.0},
            {'date': date(2025, 3, 31), 'account_id': stock_ledger.id, 'balance': 500.0},
            {'date': date(2025, 6, 30), 'account_id': stock_ledger.id, 'balance': -100.0},
            {'date': date(2025, 6, 30), 'account_id': closing_stock.id, 'balance': 100.0},
        ])

    def test_import_closing_stock_sessions(self):
        """ The stock is booked once the opening balances are final, and a later export only adds its new closing
        stock: a closing stock changed in Tally after its import is in the difference of the next one.
        """
        self._import([*self._get_stock_ledger_messages(), *self._read_messages('masters.xml')], chunk_size=100)
        while self.wizard.post_chunk():
            pass
        self.wizard.finish_import()
        # Without vouchers, the opening balances can still change date
        self.assertFalse(self._get_stock_lines())

        self.wizard = self.env['l10n_in.tally.import.wizard'].create({})
        self._import([*self._get_stock_ledger_messages(), *self._read_messages('masters.xml'), *self._read_messages('transactions.xml')], chunk_size=100)
        while self.wizard.post_chunk():
            pass
        self.wizard.finish_import()
        stock_lines = self._get_stock_lines()
        self.assertEqual(len(stock_lines.move_id), 4)

        self.wizard = self.env['l10n_in.tally.import.wizard'].create({})
        later_stock = (('20240331', '-3200.00'), ('20240405', '-3300.00'), ('20250331', '-3500.00'), ('20250630', '-3450.00'), ('20260331', '-4000.00'))
        self._import([*self._get_stock_ledger_messages(later_stock), *self._read_messages('masters.xml'), *self._read_messages('transactions.xml')], chunk_size=100)
        while self.wizard.post_chunk():
            pass
        self.wizard.finish_import()
        stock_ledger = self._get_imported('ledger_account', 'account.account', ['Closing Stock'])
        self.assertRecordValues((self._get_stock_lines() - stock_lines).filtered(lambda line: line.account_id == stock_ledger), [
            {'date': date(2026, 3, 31), 'balance': 600.0},
        ])

    def test_import_closing_stock_without_closing_values(self):
        """ Without closing stock, the stock of Tally stays its opening balance: only the opening stock is booked. """
        self._import([*self._get_stock_ledger_messages(()), *self._read_messages('masters.xml'), *self._read_messages('transactions.xml')], chunk_size=100)
        while self.wizard.post_chunk():
            pass
        self.wizard.finish_import()
        opening_stock, closing_stock = self.wizard._get_stock_accounts()
        self.assertRecordValues(self._get_stock_lines(), [
            {'date': date(2024, 3, 31), 'account_id': closing_stock.id, 'balance': -3000.0},
            {'date': date(2024, 3, 31), 'account_id': opening_stock.id, 'balance': 3000.0},
        ])

        # Without difference with Tally, finishing again books nothing
        move_count = self.env['account.move'].search_count([])
        self.wizard.finish_import()
        self.assertEqual(self.env['account.move'].search_count([]), move_count)

    def test_import_closing_stock_lock_date(self):
        """ Posting would move the stock out of a locked period, out of its fiscal year. """
        self.env.company.fiscalyear_lock_date = '2024-12-31'
        self._import([*self._get_stock_ledger_messages(), *self._read_messages('masters.xml'), *self._read_messages('transactions.xml')], chunk_size=100)
        while self.wizard.post_chunk():
            pass
        with self.assertRaisesRegex(UserError, "The stock of the ledger Closing Stock in Tally can't be booked on 03/31/2024, in a locked period"):
            self.wizard.finish_import()

    def test_import_group_before_parent(self):
        """ Tally doesn't always export the groups before their sub-groups: they still inherit the predefined group
        (the account type) and the HSN/SAC of their parent group.
        """
        self._import([
            '<TALLYMESSAGE><GROUP NAME="Furniture" RESERVEDNAME=""><PARENT>Office Assets</PARENT></GROUP></TALLYMESSAGE>',
            '<TALLYMESSAGE><GROUP NAME="Office Assets" RESERVEDNAME=""><PARENT>Fixed Assets</PARENT><HSNDETAILS.LIST><APPLICABLEFROM>20240401</APPLICABLEFROM><HSNCODE>9403</HSNCODE></HSNDETAILS.LIST></GROUP></TALLYMESSAGE>',
            '<TALLYMESSAGE><GROUP NAME="Fixed Assets" RESERVEDNAME="Fixed Assets"><PARENT></PARENT></GROUP></TALLYMESSAGE>',
            '<TALLYMESSAGE><LEDGER NAME="Chairs" RESERVEDNAME=""><PARENT>Furniture</PARENT></LEDGER></TALLYMESSAGE>',
            *self._read_messages('masters.xml'),
        ], chunk_size=100)

        chairs = self._get_imported('ledger_account', 'account.account', ['Chairs'])
        furniture, office_assets, fixed_assets = self._get_imported('group_account', 'account.account', ['Furniture', 'Office Assets', 'Fixed Assets'])
        self.assertRecordValues(chairs + furniture + office_assets, [
            {'account_type': 'asset_fixed', 'parent_id': furniture.id},
            {'account_type': 'asset_fixed', 'parent_id': office_assets.id},
            {'account_type': 'asset_fixed', 'parent_id': fixed_assets.id},
        ])
        self.assertEqual(self.wizard.tally_masters['hsn_codes'].get('GROUP/Furniture'), '9403')

    def test_import_vouchers(self):
        self._import(self._read_messages('masters.xml'), chunk_size=100)
        # Tally separates some words with a control character, invalid in XML
        self._import([message.replace('Cash sale', 'Cash\x05sale') for message in self._read_messages('transactions.xml')])

        receivable = self.company_data['default_account_receivable']
        payable = self.company_data['default_account_payable']
        sales, purchases, igst, cgst, sgst, hdfc_bank, cash = self._get_imported('ledger_account', 'account.account', [
            'Sales', 'Purchases', 'IGST', 'CGST', 'SGST', 'HDFC Bank', 'Cash',
        ])
        customer_a, supplier_b, foreign_customer = self._get_imported('ledger_partner', 'res.partner', ['Customer A', 'Supplier B', 'Foreign Customer'])
        mumbai_sales, receipt, sales_journal, purchase_journal = journals = self._get_journals(['Mumbai Sales', 'Receipt', 'Sales', 'Purchase'])
        # The codes are the abbreviations of the voucher types, numbered when already used
        self.assertRecordValues(journals, [
            {'type': 'sale', 'code': 'Sale'},
            {'type': 'general', 'code': 'Rcpt'},
            {'type': 'sale', 'code': 'Sale2'},
            {'type': 'purchase', 'code': 'Purc'},
        ])

        # The cancelled voucher (205), the memorandum voucher (206) and the receipt without amounts (224) are not imported
        moves = self.wizard._get_imported_records('voucher', 'account.move', [f'{GUID_PREFIX}{index}' for index in range(201, 225)])
        self.assertEqual(sorted(moves), [f'{GUID_PREFIX}{index}' for index in (201, 202, 203, 204, *range(207, 224))])
        invoice, receipt_1, receipt_2, duplicated_number, cash_sale, bill, export, wrong_gst, next_year_invoice, next_year_receipt = (
            moves[f'{GUID_PREFIX}{index}'] for index in (201, 202, 203, 204, 207, 208, 209, 210, 214, 215)
        )
        # Tally restarts the voucher numbers every fiscal year
        self.assertRecordValues(invoice + receipt_1 + receipt_2 + duplicated_number + cash_sale + bill + export + wrong_gst + next_year_invoice + next_year_receipt, [
            {'move_type': 'out_invoice', 'name': '2024-2025/1', 'journal_id': mumbai_sales.id, 'date': date(2024, 4, 10), 'partner_id': customer_a.id, 'review_state': 'no_review'},
            {'move_type': 'entry', 'name': '2024-2025/1', 'journal_id': receipt.id, 'date': date(2024, 4, 20), 'partner_id': False, 'review_state': 'no_review'},
            {'move_type': 'entry', 'name': '2024-2025/2', 'journal_id': receipt.id, 'date': date(2024, 5, 1), 'partner_id': False, 'review_state': 'no_review'},
            {'move_type': 'out_invoice', 'name': '2024-2025/1 (204)', 'journal_id': mumbai_sales.id, 'date': date(2024, 4, 12), 'partner_id': foreign_customer.id, 'review_state': 'no_review'},
            # Without a party, a cash sale can't be an invoice
            {'move_type': 'entry', 'name': '2024-2025/(207)', 'journal_id': sales_journal.id, 'date': date(2024, 4, 15), 'partner_id': False, 'review_state': 'no_review'},
            {'move_type': 'in_invoice', 'name': '2024-2025/1', 'journal_id': purchase_journal.id, 'date': date(2024, 4, 16), 'partner_id': supplier_b.id, 'review_state': 'no_review'},
            {'move_type': 'out_invoice', 'name': '2024-2025/2', 'journal_id': sales_journal.id, 'date': date(2024, 4, 17), 'partner_id': foreign_customer.id, 'review_state': 'no_review'},
            {'move_type': 'out_invoice', 'name': '2024-2025/3', 'journal_id': sales_journal.id, 'date': date(2024, 4, 18), 'partner_id': foreign_customer.id, 'review_state': 'todo'},
            {'move_type': 'out_invoice', 'name': '2025-2026/1', 'journal_id': mumbai_sales.id, 'date': date(2025, 4, 10), 'partner_id': customer_a.id, 'review_state': 'no_review'},
            {'move_type': 'entry', 'name': '2025-2026/1', 'journal_id': receipt.id, 'date': date(2025, 4, 20), 'partner_id': False, 'review_state': 'no_review'},
        ])
        # Without import date, the opening balances are the day before the first voucher
        self.assertEqual(self.env.company.account_opening_move_id.date, date(2024, 4, 9))

        # The sales ledger of an invoice is in the accounting allocations of its inventory entries
        igst_sale_18 = self._get_tax('igst_sale_18')
        self.assertRecordValues(invoice.line_ids, [
            {
                'display_type': 'product',
                'name': 'Laptop',
                'account_id': sales.id,
                'tax_ids': igst_sale_18.ids,
                'tax_repartition_line_id': False,
                'balance': -10000.0,
                # The HSN of the voucher, not the one of the stock group of the item (847130)
                'l10n_in_hsn_code': '8471',
                'matching_number': False,
            },
            {
                'display_type': 'tax',
                'name': igst_sale_18.name,
                'account_id': igst.id,
                'tax_ids': [],
                'tax_repartition_line_id': igst_sale_18.invoice_repartition_line_ids.filtered(lambda line: line.repartition_type == 'tax').id,
                'balance': -1800.0,
                'l10n_in_hsn_code': False,
                'matching_number': False,
            },
            {
                'display_type': 'payment_term',
                'name': False,
                'account_id': receivable.id,
                'tax_ids': [],
                'tax_repartition_line_id': False,
                'balance': 11800.0,
                'l10n_in_hsn_code': False,
                'matching_number': f'I{customer_a.id}:2024-2025/1',
            },
        ])
        self.assertEqual(invoice.line_ids[1].tax_tag_ids, self.env.ref('l10n_in.tax_tag_igst'))
        # The credit period of the bill: 30 days
        self.assertEqual(invoice.line_ids[2].date_maturity, date(2024, 5, 10))
        self.assertEqual(invoice.invoice_date_due, date(2024, 5, 10))
        # The item, its quantity and rate in Tally
        laptop = self._get_imported('stock_item_product', 'product.product', ['Laptop'])
        self.assertRecordValues(invoice.invoice_line_ids, [{
            'product_id': laptop.id,
            'product_uom_id': self._get_imported('unit', 'uom.uom', ['Nos']).id,
            'quantity': 2.0,
            'price_unit': 5000.0,
            'discount': 0.0,
            'price_subtotal': 10000.0,
        }])

        # The tax amounts of Tally are kept: 9% of 10002.22 is 900.20 in Odoo, but Tally rounded it to 900.00
        sgst_purchase_18 = self._get_tax('sgst_purchase_18')
        self.assertRecordValues(bill.line_ids, [
            {'display_type': 'product', 'account_id': purchases.id, 'tax_ids': sgst_purchase_18.ids, 'balance': 10002.22, 'tax_base_amount': 0.0},
            {'display_type': 'tax', 'account_id': cgst.id, 'tax_ids': [], 'balance': 900.0, 'tax_base_amount': 10002.22},
            {'display_type': 'tax', 'account_id': sgst.id, 'tax_ids': [], 'balance': 900.0, 'tax_base_amount': 10002.22},
            {'display_type': 'payment_term', 'account_id': payable.id, 'tax_ids': [], 'balance': -11802.22, 'tax_base_amount': 0.0},
        ])
        # The number and date of the invoice of the supplier, the accounting date is the date of the voucher.
        # The bill is due on the date set in Tally.
        self.assertRecordValues(bill, [{'ref': 'SB/001', 'invoice_date': date(2024, 4, 10), 'date': date(2024, 4, 16), 'invoice_date_due': date(2024, 6, 1)}])
        self.assertEqual(bill.line_ids[3].date_maturity, date(2024, 6, 1))
        self.assertEqual(bill.line_ids[1:3].tax_repartition_line_id.tax_id, sgst_purchase_18.children_tax_ids)

        # Without rate in Tally, the rate is deduced from the amounts
        self.assertEqual(export.invoice_line_ids.tax_ids, self._get_tax('igst_sale_12'))
        # The GST of Tally doesn't match its rates: the invoice keeps the GST of Tally, to review
        self.assertRecordValues(wrong_gst.line_ids, [
            {'display_type': 'product', 'account_id': sales.id, 'tax_ids': igst_sale_18.ids, 'balance': -1000.0},
            {'display_type': 'tax', 'account_id': igst.id, 'tax_ids': [], 'balance': -100.0},
            {'display_type': 'payment_term', 'account_id': receivable.id, 'tax_ids': [], 'balance': 1100.0},
        ])
        currency = self.env.company.currency_id
        messages = '\n'.join(html2plaintext(body) for body in wrong_gst.message_ids.mapped('body'))
        self.assertIn(
            f"(IGST: {format_amount(self.env, 100.0, currency)}) doesn't match the GST rates of its lines (18% IGST S: {format_amount(self.env, 180.0, currency)})",
            messages,
        )
        # Tally leaves it out of the GST returns
        self.assertIn("Tally marks the GST of this voucher as uncertain", messages)

        self.assertRecordValues(receipt_1.line_ids, [
            {'account_id': receivable.id, 'partner_id': customer_a.id, 'balance': -4000.0, 'matching_number': f'I{customer_a.id}:2024-2025/1'},
            {'account_id': receivable.id, 'partner_id': customer_a.id, 'balance': -1000.0, 'matching_number': f'I{customer_a.id}:2023-2024/OB-1'},
            {'account_id': hdfc_bank.id, 'partner_id': False, 'balance': 5000.0, 'matching_number': False},
        ])
        # The cheque not cleared by the bank in Tally is in the outstanding receipts, to match with the bank statements
        outstanding_receipts = self._get_imported('ledger_journal', 'account.journal', ['HDFC Bank']).inbound_payment_method_line_ids.payment_account_id
        self.assertRecordValues(receipt_2.line_ids, [
            {'account_id': receivable.id, 'balance': -7800.0},
            {'account_id': receivable.id, 'balance': -2000.0},
            {'account_id': hdfc_bank.id, 'balance': 4800.0},
            {'account_id': outstanding_receipts.id, 'balance': 5000.0},
        ])
        self.assertRecordValues(cash_sale.line_ids, [
            {'name': 'Cash sale', 'account_id': cash.id, 'balance': 1000.0},
            {'name': 'Cash sale', 'account_id': sales.id, 'balance': -1000.0},
        ])

        # Post one entry at a time: the bills are only reconciled once all their entries are posted
        while self.wizard.post_chunk(limit=1):
            pass
        self.assertEqual(set((self.env.company.account_opening_move_id + self.env['account.move'].concat(moves.values())).mapped('state')), {'posted'})
        customer_lines = self.env['account.move.line'].search([('partner_id', '=', customer_a.id), ('account_id', '=', receivable.id)], order='date, balance')
        self.assertRecordValues(customer_lines, [
            {'move_id': self.env.company.account_opening_move_id.id, 'balance': 2000.0, 'amount_residual': 2000.0},
            {'move_id': self.env.company.account_opening_move_id.id, 'balance': 3000.0, 'amount_residual': 0.0},
            {'move_id': invoice.id, 'balance': 11800.0, 'amount_residual': 0.0},
            {'move_id': receipt_1.id, 'balance': -4000.0, 'amount_residual': 0.0},
            {'move_id': receipt_1.id, 'balance': -1000.0, 'amount_residual': 0.0},
            # The invoice of the branch, see 'test_import_gst_registrations'
            {'move_id': moves[f'{GUID_PREFIX}218'].id, 'balance': 1180.0, 'amount_residual': 0.0},
            {'move_id': moves[f'{GUID_PREFIX}219'].id, 'balance': -1180.0, 'amount_residual': 0.0},
            {'move_id': receipt_2.id, 'balance': -7800.0, 'amount_residual': 0.0},
            {'move_id': receipt_2.id, 'balance': -2000.0, 'amount_residual': 0.0},
            {'move_id': next_year_invoice.id, 'balance': 1180.0, 'amount_residual': 0.0},
            {'move_id': next_year_receipt.id, 'balance': -1180.0, 'amount_residual': 0.0},
        ])
        opening_bill_reconcile = customer_lines[1].full_reconcile_id
        invoice_reconcile = customer_lines[2].full_reconcile_id
        next_year_reconcile = customer_lines[9].full_reconcile_id
        self.assertTrue(opening_bill_reconcile)
        self.assertTrue(invoice_reconcile)
        self.assertTrue(next_year_reconcile)
        self.assertEqual((customer_lines[1] + customer_lines[4] + customer_lines[8]).full_reconcile_id, opening_bill_reconcile)
        self.assertEqual((customer_lines[2] + customer_lines[3] + customer_lines[7]).full_reconcile_id, invoice_reconcile)
        # The bill 1 of 2025-2026 is not the bill 1 of 2024-2025
        self.assertEqual((customer_lines[9] + customer_lines[10]).full_reconcile_id, next_year_reconcile)
        self.assertRecordValues(invoice, [{'payment_state': 'paid', 'invoice_date_due': date(2024, 5, 10)}])
        self.assertRecordValues(bill, [{'state': 'posted', 'invoice_date': date(2024, 4, 10), 'date': date(2024, 4, 16), 'invoice_date_due': date(2024, 6, 1)}])
        self.assertEqual(bill.line_ids[3].date_maturity, date(2024, 6, 1))
        # Posted with the GST of Tally, still to review
        self.assertRecordValues(wrong_gst, [{'state': 'posted', 'review_state': 'todo', 'amount_tax': 100.0}])

        # The invoices are in the GST returns
        self.assertRecordValues(invoice.line_ids + bill.line_ids[:2] + export.line_ids[:2], [
            {'l10n_in_gstr_section': 'sale_b2b_regular'},
            {'l10n_in_gstr_section': 'sale_b2b_regular'},
            {'l10n_in_gstr_section': False},
            {'l10n_in_gstr_section': 'purchase_b2b_regular'},
            {'l10n_in_gstr_section': 'purchase_b2b_regular'},
            {'l10n_in_gstr_section': 'sale_exp_wp'},
            {'l10n_in_gstr_section': 'sale_exp_wp'},
        ])

    def test_import_bill_on_other_side(self):
        """ A sale to a ledger of Sundry Creditors is on the receivable account, while the advance and the receipt of
        its bills stay on the payable account of the ledger, as in Tally, even when the advance is posted by an earlier
        import: entries of the import journal transfer them to the receivable account, to reconcile them.
        """
        self._import(self._read_messages('masters.xml'), chunk_size=100)
        transactions = self._read_messages('transactions.xml')
        # The sale and its receipt are imported later
        self._import([message for message in transactions if f'{GUID_PREFIX}212' not in message and f'{GUID_PREFIX}213' not in message])
        while self.wizard.post_chunk():
            pass
        self._import(transactions)

        receivable = self.company_data['default_account_receivable']
        payable = self.company_data['default_account_payable']
        hdfc_bank = self._get_imported('ledger_account', 'account.account', ['HDFC Bank'])
        supplier_b = self._get_imported('ledger_partner', 'res.partner', ['Supplier B'])
        moves = self.wizard._get_imported_records('voucher', 'account.move', [f'{GUID_PREFIX}{index}' for index in (211, 212, 213)])
        advance, invoice, receipt = (moves[f'{GUID_PREFIX}{index}'] for index in (211, 212, 213))
        self.assertRecordValues(invoice, [{'move_type': 'out_invoice', 'partner_id': supplier_b.id, 'amount_tax': 180.0}])
        self.assertRecordValues(advance.line_ids + invoice.line_ids.filtered(lambda line: line.display_type == 'payment_term') + receipt.line_ids, [
            {'account_id': payable.id, 'partner_id': supplier_b.id, 'balance': -590.0, 'matching_number': f'I{supplier_b.id}:2024-2025/ADV-1'},
            {'account_id': hdfc_bank.id, 'partner_id': False, 'balance': 590.0, 'matching_number': False},
            {'account_id': receivable.id, 'partner_id': supplier_b.id, 'balance': 590.0, 'matching_number': f'I{supplier_b.id}:2024-2025/ADV-1'},
            {'account_id': receivable.id, 'partner_id': supplier_b.id, 'balance': 590.0, 'matching_number': f'I{supplier_b.id}:2024-2025/4'},
            {'account_id': payable.id, 'partner_id': supplier_b.id, 'balance': -590.0, 'matching_number': f'I{supplier_b.id}:2024-2025/4'},
            {'account_id': hdfc_bank.id, 'partner_id': False, 'balance': 590.0, 'matching_number': False},
        ])

        while self.wizard.post_chunk(limit=1):
            pass
        self.assertEqual(invoice.payment_state, 'paid')
        transfers = self.env['account.move'].search([('journal_id', '=', self.wizard._get_import_journal().id)], order='date')
        self.assertRecordValues(transfers, [
            {'date': advance.date, 'ref': "Bill ADV-1"},
            {'date': receipt.date, 'ref': "Bill 4"},
        ])
        supplier_lines = self.env['account.move.line'].search([('partner_id', '=', supplier_b.id), ('account_id', 'in', (receivable + payable).ids)])
        self.assertRecordValues(supplier_lines.sorted(lambda line: (line.account_id.account_type, line.balance)), [
            {'account_id': receivable.id, 'balance': -590.0, 'amount_residual': 0.0},
            {'account_id': receivable.id, 'balance': -590.0, 'amount_residual': 0.0},
            {'account_id': receivable.id, 'balance': 590.0, 'amount_residual': 0.0},
            {'account_id': receivable.id, 'balance': 590.0, 'amount_residual': 0.0},
            # The purchase from Supplier B, not paid in Tally
            {'account_id': payable.id, 'balance': -11802.22, 'amount_residual': -11802.22},
            {'account_id': payable.id, 'balance': -2360.0, 'amount_residual': -2360.0},
            {'account_id': payable.id, 'balance': -590.0, 'amount_residual': 0.0},
            {'account_id': payable.id, 'balance': -590.0, 'amount_residual': 0.0},
            {'account_id': payable.id, 'balance': 590.0, 'amount_residual': 0.0},
            {'account_id': payable.id, 'balance': 590.0, 'amount_residual': 0.0},
        ])

    def test_import_bills_of_ledgers_without_party(self):
        """ The bills of the bill-wise ledgers that aren't parties, e.g. the advances to the employees, are by ledger: the
        repayments of bills of the same name of two ledgers stay on their ledger.
        """
        advance_ledgers = [
            f'<TALLYMESSAGE><LEDGER NAME="{name}" RESERVEDNAME=""><PARENT>Current Assets</PARENT><ISBILLWISEON>Yes</ISBILLWISEON>'
            f'<OPENINGBALANCE>{amount}</OPENINGBALANCE><BILLALLOCATIONS.LIST><BILLDATE>20240301</BILLDATE><NAME>ADV-1</NAME>'
            f'<OPENINGBALANCE>{amount}</OPENINGBALANCE></BILLALLOCATIONS.LIST></LEDGER></TALLYMESSAGE>'
            for name, amount in (('Advance A', '-1000.00'), ('Advance B', '-500.00'))
        ]
        receipt = (
            f'<TALLYMESSAGE><VOUCHER VCHTYPE="Receipt"><DATE>20240420</DATE><GUID>{GUID_PREFIX}299</GUID>'
            '<VOUCHERTYPENAME>Receipt</VOUCHERTYPENAME><VOUCHERNUMBER>99</VOUCHERNUMBER>'
            '<ALLLEDGERENTRIES.LIST><LEDGERNAME>Advance A</LEDGERNAME><AMOUNT>400.00</AMOUNT><BILLALLOCATIONS.LIST>'
            '<NAME>ADV-1</NAME><BILLTYPE>Agst Ref</BILLTYPE><AMOUNT>400.00</AMOUNT></BILLALLOCATIONS.LIST></ALLLEDGERENTRIES.LIST>'
            '<ALLLEDGERENTRIES.LIST><LEDGERNAME>Advance B</LEDGERNAME><AMOUNT>500.00</AMOUNT><BILLALLOCATIONS.LIST>'
            '<NAME>ADV-1</NAME><BILLTYPE>Agst Ref</BILLTYPE><AMOUNT>500.00</AMOUNT></BILLALLOCATIONS.LIST></ALLLEDGERENTRIES.LIST>'
            '<ALLLEDGERENTRIES.LIST><LEDGERNAME>Cash</LEDGERNAME><AMOUNT>-900.00</AMOUNT></ALLLEDGERENTRIES.LIST>'
            '</VOUCHER></TALLYMESSAGE>'
        )
        self._import([*self._read_messages('masters.xml'), *advance_ledgers], chunk_size=100)
        self._import([receipt])

        advance_a, advance_b = self._get_imported('ledger_account', 'account.account', ['Advance A', 'Advance B'])
        receipt_move = self.wizard._get_imported_records('voucher', 'account.move', [f'{GUID_PREFIX}299'])[f'{GUID_PREFIX}299']
        self.assertRecordValues(receipt_move.line_ids.filtered('matching_number'), [
            {'account_id': advance_a.id, 'partner_id': False, 'balance': -400.0, 'matching_number': f'IA{advance_a.id}:2023-2024/ADV-1'},
            {'account_id': advance_b.id, 'partner_id': False, 'balance': -500.0, 'matching_number': f'IA{advance_b.id}:2023-2024/ADV-1'},
        ])
        while self.wizard.post_chunk(limit=1):
            pass
        advance_lines = self.env['account.move.line'].search([('account_id', 'in', (advance_a + advance_b).ids)])
        self.assertRecordValues(advance_lines.sorted(lambda line: (line.account_id.name, line.balance)), [
            {'account_id': advance_a.id, 'balance': -400.0, 'amount_residual': 0.0},
            {'account_id': advance_a.id, 'balance': 1000.0, 'amount_residual': 600.0},
            {'account_id': advance_b.id, 'balance': -500.0, 'amount_residual': 0.0},
            {'account_id': advance_b.id, 'balance': 500.0, 'amount_residual': 0.0},
        ])

    def test_import_bill_on_both_accounts(self):
        """ Tally can allocate a sales credit note to a purchase bill of the same party, while the credit note is on the
        receivable account and the purchase on the payable account in Odoo, like the payment of a ledger of Sundry
        Creditors. An entry of the import journal transfers the credit note to the payable account: the bill is on
        the payable account, as in Tally. Same for a sale settling a purchase bill, reconciled with it.
        """
        voucher_types = [
            f'<TALLYMESSAGE><VOUCHERTYPE NAME="{name}" RESERVEDNAME="{name}"><PARENT>{name}</PARENT></VOUCHERTYPE></TALLYMESSAGE>'
            for name in ('Credit Note', 'Payment')
        ]

        def voucher(index, voucher_type, day, amount, bill_type, ledger, bill='X-1'):
            return (
                f'<TALLYMESSAGE><VOUCHER VCHTYPE="{voucher_type}"><DATE>202404{day}</DATE><GUID>{GUID_PREFIX}{index}</GUID>'
                f'<VOUCHERTYPENAME>{voucher_type}</VOUCHERTYPENAME><VOUCHERNUMBER>{index}</VOUCHERNUMBER>'
                f'<PARTYLEDGERNAME>Supplier B</PARTYLEDGERNAME><LEDGERENTRIES.LIST><LEDGERNAME>Supplier B</LEDGERNAME>'
                f'<AMOUNT>{amount:.2f}</AMOUNT><BILLALLOCATIONS.LIST><NAME>{bill}</NAME><BILLTYPE>{bill_type}</BILLTYPE>'
                f'<AMOUNT>{amount:.2f}</AMOUNT></BILLALLOCATIONS.LIST></LEDGERENTRIES.LIST>'
                f'<LEDGERENTRIES.LIST><LEDGERNAME>{ledger}</LEDGERNAME><AMOUNT>{-amount:.2f}</AMOUNT></LEDGERENTRIES.LIST>'
                '</VOUCHER></TALLYMESSAGE>'
            )

        self._import([*self._read_messages('masters.xml'), *voucher_types], chunk_size=100)
        self._import([
            voucher(296, 'Purchase', 20, 2000.0, 'New Ref', 'Purchases'),
            voucher(297, 'Credit Note', 25, 300.0, 'Agst Ref', 'Sales'),
            voucher(298, 'Payment', 28, -1000.0, 'Agst Ref', 'HDFC Bank'),
        ])
        self._import([
            voucher(299, 'Purchase', 20, 800.0, 'New Ref', 'Purchases', 'X-2'),
            voucher(300, 'Sales', 29, -800.0, 'Agst Ref', 'Sales', 'X-2'),
        ])
        receivable = self.company_data['default_account_receivable']
        payable = self.company_data['default_account_payable']
        supplier_b = self._get_imported('ledger_partner', 'res.partner', ['Supplier B'])
        # Another import, with a temporary matching number of Odoo on both accounts
        other_import = self.env['account.move'].create({'line_ids': [
            Command.create({'account_id': receivable.id, 'partner_id': supplier_b.id, 'balance': 100.0, 'matching_number': 'X-1'}),
            Command.create({'account_id': payable.id, 'partner_id': supplier_b.id, 'balance': -100.0, 'matching_number': 'X-1'}),
        ]})
        while self.wizard.post_chunk(limit=1):
            pass
        self.assertRecordValues(other_import, [{'state': 'draft'}])
        moves = self.wizard._get_imported_records('voucher', 'account.move', [f'{GUID_PREFIX}{index}' for index in range(296, 301)])
        purchase, credit_note, payment, settled_purchase, sale = (moves[f'{GUID_PREFIX}{index}'] for index in range(296, 301))
        self.assertRecordValues(purchase + credit_note + settled_purchase + sale, [
            {'move_type': 'in_invoice', 'amount_residual': 1000.0, 'payment_state': 'partial'},
            {'move_type': 'out_refund', 'amount_residual': 0.0, 'payment_state': 'reversed'},
            {'move_type': 'in_invoice', 'amount_residual': 0.0, 'payment_state': 'paid'},
            {'move_type': 'out_invoice', 'amount_residual': 0.0, 'payment_state': 'paid'},
        ])
        self.assertRecordValues(payment.line_ids.filtered('partner_id'), [{'account_id': payable.id, 'balance': 1000.0, 'reconciled': True}])
        journal = self.wizard._get_import_journal()
        self.assertRecordValues(journal, [{'name': "Tally Import", 'code': 'TALLY', 'type': 'general'}])
        transfer, settling_transfer = self.env['account.move'].search([('journal_id', '=', journal.id)], order='date')
        self.assertRecordValues(transfer + settling_transfer, [
            {'state': 'posted', 'date': date(2024, 4, 25), 'ref': "Bill X-1"},
            {'state': 'posted', 'date': date(2024, 4, 29), 'ref': "Bill X-2"},
        ])
        self.assertEqual(
            html2plaintext(transfer.narration),
            f"In Tally, the bill X-1 of Supplier B groups Purchase 2024-2025/296, Credit Note 2024-2025/297, and Payment "
            f"2024-2025/298. In Odoo, the sales are on the receivable account and the purchases on the payable account, "
            f"the other vouchers on the account of the party's group in Tally: this entry transfers the amounts of the bill "
            f"on {receivable.display_name} to {payable.display_name}, the account of its first invoice, so that the bill "
            f"is on one account as in Tally.",
        )
        self.assertRecordValues(transfer.line_ids, [
            {'account_id': receivable.id, 'partner_id': supplier_b.id, 'balance': 300.0, 'amount_residual': 0.0},
            # The credit note adds to the bill: Odoo can't reconcile it with the purchase, both stay open
            {'account_id': payable.id, 'partner_id': supplier_b.id, 'balance': -300.0, 'amount_residual': -300.0},
        ])
        self.assertRecordValues(settling_transfer.line_ids, [
            {'account_id': receivable.id, 'partner_id': supplier_b.id, 'balance': -800.0, 'amount_residual': 0.0},
            {'account_id': payable.id, 'partner_id': supplier_b.id, 'balance': 800.0, 'amount_residual': 0.0},
        ])

    def test_import_masters_then_transactions(self):
        """ Imported alone, the masters leave the opening balances in draft, dated today: the transactions, imported
        later with the masters, date them before the first voucher and post them.
        """
        self._import(self._read_messages('masters.xml'), chunk_size=100)
        while self.wizard.post_chunk():
            pass
        opening_move = self.wizard._get_opening_move()
        self.assertEqual(opening_move.state, 'draft')

        # Like opening the import dialog again
        self.wizard = self.env['l10n_in.tally.import.wizard'].create({})
        self._import([*self._read_messages('masters.xml'), *self._read_messages('transactions.xml')], chunk_size=100)
        while self.wizard.post_chunk():
            pass
        self.assertRecordValues(opening_move, [{'state': 'posted', 'date': date(2024, 4, 9)}])
        self.assertEqual(self.env.company.account_opening_date, date(2024, 4, 10))

        # Once posted, the opening balances keep their date
        receipt = next(message for message in self._read_messages('transactions.xml') if f'{GUID_PREFIX}213"' in message)
        earlier_receipt = receipt.replace(f'{GUID_PREFIX}213', f'{GUID_PREFIX}293').replace('<DATE>20240425</DATE>', '<DATE>20240401</DATE>')
        with self.assertRaisesRegex(UserError, "The opening balances were posted on .* by an earlier import .*, but this import has vouchers until that date"):
            self._import([earlier_receipt])

    def test_import_opening_balances_after_posting(self):
        """ The opening balances of a later import, e.g. of a new ledger, are added to the posted opening balances,
        until their bills are reconciled.
        """
        self.wizard.date_from = date(2024, 4, 1)
        self._import(self._read_messages('masters.xml'), chunk_size=100)
        while self.wizard.post_chunk():
            pass
        opening_move = self.wizard._get_opening_move()
        self.assertRecordValues(opening_move, [{'state': 'posted', 'date': date(2024, 3, 31)}])

        deposit_ledger = (
            '<TALLYMESSAGE><LEDGER NAME="Security Deposit" RESERVEDNAME=""><PARENT>Current Assets</PARENT>'
            '<OPENINGBALANCE>-700.00</OPENINGBALANCE></LEDGER></TALLYMESSAGE>'
        )
        self._import([*self._read_messages('masters.xml'), deposit_ledger], chunk_size=100)
        while self.wizard.post_chunk():
            pass
        deposit = self._get_imported('ledger_account', 'account.account', ['Security Deposit'])
        self.assertEqual(opening_move.state, 'posted')
        self.assertRecordValues(opening_move.line_ids.filtered(lambda line: line.account_id == deposit), [{'balance': 700.0}])

        # The receipts of the transactions settle bills of the opening balances
        self._import(self._read_messages('transactions.xml'), chunk_size=100)
        while self.wizard.post_chunk():
            pass
        rent_ledger = deposit_ledger.replace('Security Deposit', 'Rent Deposit')
        with self.assertRaisesRegex(UserError, "The opening balances were posted by an earlier import .*, and their bills are reconciled"):
            self._import([*self._read_messages('masters.xml'), rent_ledger], chunk_size=100)

    def test_import_undated_opening_bill(self):
        """ An opening bill without date has no fiscal year: the vouchers of any fiscal year settle it, e.g. the ones of
        an earlier fiscal year added to the opening balances.
        """
        advance_ledger = (
            '<TALLYMESSAGE><LEDGER NAME="Advance C" RESERVEDNAME=""><PARENT>Current Assets</PARENT><ISBILLWISEON>Yes</ISBILLWISEON>'
            '<OPENINGBALANCE>-1000.00</OPENINGBALANCE><BILLALLOCATIONS.LIST><NAME>ADV-9</NAME>'
            '<OPENINGBALANCE>-1000.00</OPENINGBALANCE></BILLALLOCATIONS.LIST></LEDGER></TALLYMESSAGE>'
        )
        receipt = (
            f'<TALLYMESSAGE><VOUCHER VCHTYPE="Receipt"><DATE>20240301</DATE><GUID>{GUID_PREFIX}297</GUID>'
            '<VOUCHERTYPENAME>Receipt</VOUCHERTYPENAME><VOUCHERNUMBER>97</VOUCHERNUMBER>'
            '<ALLLEDGERENTRIES.LIST><LEDGERNAME>Advance C</LEDGERNAME><AMOUNT>400.00</AMOUNT><BILLALLOCATIONS.LIST>'
            '<NAME>ADV-9</NAME><BILLTYPE>Agst Ref</BILLTYPE><AMOUNT>400.00</AMOUNT></BILLALLOCATIONS.LIST></ALLLEDGERENTRIES.LIST>'
            '<ALLLEDGERENTRIES.LIST><LEDGERNAME>Cash</LEDGERNAME><AMOUNT>-400.00</AMOUNT></ALLLEDGERENTRIES.LIST>'
            '</VOUCHER></TALLYMESSAGE>'
        )
        self.wizard.date_from = date(2024, 4, 19)
        self._import([*self._read_messages('masters.xml'), advance_ledger], chunk_size=100)
        self._import([receipt])

        advance = self._get_imported('ledger_account', 'account.account', ['Advance C'])
        opening_move = self.wizard._get_opening_move()
        self.assertRecordValues(opening_move.line_ids.filtered(lambda line: line.account_id == advance), [
            {'balance': 600.0, 'matching_number': f'IA{advance.id}:/ADV-9'},
        ])

    def test_import_sez_without_gstin(self):
        """ Odoo requires the GSTIN of a Special Economic Zone to post its invoices: without it, the party is unregistered,
        and its sales of the nature of SEZ supplies are to review.
        """
        ledger = (
            '<TALLYMESSAGE><LEDGER NAME="SEZ Without GSTIN" RESERVEDNAME=""><PARENT>Sundry Debtors</PARENT>'
            '<ISBILLWISEON>Yes</ISBILLWISEON><LEDGSTREGDETAILS.LIST><APPLICABLEFROM>20240401</APPLICABLEFROM>'
            '<GSTREGISTRATIONTYPE>Regular - SEZ</GSTREGISTRATIONTYPE></LEDGSTREGDETAILS.LIST></LEDGER></TALLYMESSAGE>'
        )
        sale = (
            f'<TALLYMESSAGE><VOUCHER VCHTYPE="Sales"><DATE>20240421</DATE><GUID>{GUID_PREFIX}296</GUID>'
            '<VOUCHERTYPENAME>Sales</VOUCHERTYPENAME><VOUCHERNUMBER>96</VOUCHERNUMBER><PARTYLEDGERNAME>SEZ Without GSTIN</PARTYLEDGERNAME>'
            '<LEDGERENTRIES.LIST><LEDGERNAME>SEZ Without GSTIN</LEDGERNAME><AMOUNT>-10000.00</AMOUNT></LEDGERENTRIES.LIST>'
            '<LEDGERENTRIES.LIST><LEDGERNAME>Sales</LEDGERNAME><AMOUNT>10000.00</AMOUNT><GSTOVRDNTAXABILITY>Exempt</GSTOVRDNTAXABILITY>'
            '<GSTOVRDNSTOREDNATURE>Sales to SEZ - LUT/Bond</GSTOVRDNSTOREDNATURE><RATEDETAILS.LIST><GSTRATEDUTYHEAD>IGST</GSTRATEDUTYHEAD>'
            '<GSTRATE> 18</GSTRATE></RATEDETAILS.LIST></LEDGERENTRIES.LIST></VOUCHER></TALLYMESSAGE>'
        )
        self._import([*self._read_messages('masters.xml'), ledger], chunk_size=100)
        self._import([sale])

        partner = self._get_imported('ledger_partner', 'res.partner', ['SEZ Without GSTIN'])
        self.assertEqual(partner.l10n_in_gst_treatment, 'unregistered')
        invoice = self.wizard._get_imported_records('voucher', 'account.move', [f'{GUID_PREFIX}296'])[f'{GUID_PREFIX}296']
        self.assertRecordValues(invoice, [{'l10n_in_gst_treatment': 'unregistered', 'review_state': 'todo'}])
        self.assertIn("supply to a Special Economic Zone, but its party has no GSTIN", invoice.message_ids[0].body)
        while self.wizard.post_chunk():
            pass
        self.assertRecordValues(invoice, [{'state': 'posted', 'review_state': 'todo'}])

    def test_import_voucher_number_of_another_year(self):
        """ Unlike the sequences of Odoo, a Tally voucher number can contain another fiscal year than the one of its date:
        the date rule of the sequences only applies after these entries.
        """
        ICP = self.env['ir.config_parameter'].sudo()
        ICP.set_str('sequence.mixin.constraint_start_date', '2020-01-01')
        receipt = (
            f'<TALLYMESSAGE><VOUCHER VCHTYPE="Receipt"><DATE>20240420</DATE><GUID>{GUID_PREFIX}295</GUID>'
            '<VOUCHERTYPENAME>Receipt</VOUCHERTYPENAME><VOUCHERNUMBER>RC/23-24/5</VOUCHERNUMBER>'
            '<ALLLEDGERENTRIES.LIST><LEDGERNAME>Customer A</LEDGERNAME><AMOUNT>400.00</AMOUNT></ALLLEDGERENTRIES.LIST>'
            '<ALLLEDGERENTRIES.LIST><LEDGERNAME>Cash</LEDGERNAME><AMOUNT>-400.00</AMOUNT></ALLLEDGERENTRIES.LIST>'
            '</VOUCHER></TALLYMESSAGE>'
        )
        self._import(self._read_messages('masters.xml'), chunk_size=100)
        # The other entries follow the date rule
        while self.wizard.post_chunk():
            pass
        self.assertEqual(ICP.get_str('sequence.mixin.constraint_start_date'), '2020-01-01')
        self._import([receipt])
        while self.wizard.post_chunk():
            pass
        move = self.wizard._get_imported_records('voucher', 'account.move', [f'{GUID_PREFIX}295'])[f'{GUID_PREFIX}295']
        self.assertRecordValues(move, [{'name': '2024-2025/RC/23-24/5', 'state': 'posted'}])
        self.assertEqual(ICP.get_str('sequence.mixin.constraint_start_date'), '2024-04-20')

    def test_parse_amounts(self):
        """ The amounts in foreign currency have their value in company currency, with its symbol. """
        self.assertEqual(_parse_amounts('-$100.00 @ ₹ 83/$ = -₹ 8300.00'), (-8300.0, -100.0, '$'))
        # The symbol of the rupee in Tally.ERP 9
        self.assertEqual(_parse_amounts('U$1,000.50 @ Rs. 83/U$ = Rs. 83,041.50'), (83041.5, 1000.5, 'U$'))
        self.assertEqual(_parse_amounts('-1,23,456.78'), (-123456.78, -123456.78, None))
        self.assertEqual(_parse_amounts(''), (0.0, 0.0, None))

    def test_import_note_of_the_other_side(self):
        """ Tally reports a Debit Note with a GST nature of sales in the returns of the sales, e.g. for a price increase,
        while its journal is a purchase journal: it is a journal entry to review, not a refund of a bill.
        """
        voucher_type = '<TALLYMESSAGE><VOUCHERTYPE NAME="Debit Note" RESERVEDNAME="Debit Note"><PARENT>Debit Note</PARENT></VOUCHERTYPE></TALLYMESSAGE>'
        debit_note = (
            f'<TALLYMESSAGE><VOUCHER VCHTYPE="Debit Note"><DATE>20240421</DATE><GUID>{GUID_PREFIX}294</GUID>'
            '<VOUCHERTYPENAME>Debit Note</VOUCHERTYPENAME><VOUCHERNUMBER>94</VOUCHERNUMBER><PARTYLEDGERNAME>Customer A</PARTYLEDGERNAME>'
            '<LEDGERENTRIES.LIST><LEDGERNAME>Customer A</LEDGERNAME><AMOUNT>-1180.00</AMOUNT></LEDGERENTRIES.LIST>'
            '<LEDGERENTRIES.LIST><LEDGERNAME>Sales</LEDGERNAME><AMOUNT>1000.00</AMOUNT><GSTOVRDNTAXABILITY>Taxable</GSTOVRDNTAXABILITY>'
            '<GSTOVRDNSTOREDNATURE>Interstate Sales - Taxable</GSTOVRDNSTOREDNATURE><RATEDETAILS.LIST><GSTRATEDUTYHEAD>IGST</GSTRATEDUTYHEAD>'
            '<GSTRATE> 18</GSTRATE></RATEDETAILS.LIST></LEDGERENTRIES.LIST>'
            '<LEDGERENTRIES.LIST><LEDGERNAME>IGST</LEDGERNAME><AMOUNT>180.00</AMOUNT></LEDGERENTRIES.LIST>'
            '</VOUCHER></TALLYMESSAGE>'
        )
        self._import([*self._read_messages('masters.xml'), voucher_type], chunk_size=100)
        self._import([debit_note])

        move = self.wizard._get_imported_records('voucher', 'account.move', [f'{GUID_PREFIX}294'])[f'{GUID_PREFIX}294']
        self.assertRecordValues(move, [{'move_type': 'entry', 'review_state': 'todo'}])
        self.assertIn("Its GST nature (Interstate Sales - Taxable) is the one of a sale, unlike its voucher type", move.message_ids[0].body)
        self.assertRecordValues(move.line_ids.filtered('partner_id'), [{'account_id': self.company_data['default_account_receivable'].id, 'balance': 1180.0}])

    def test_import_from_date(self):
        """ The vouchers before the import date are in the opening balances, with their bills still open. """
        self.wizard.date_from = date(2024, 4, 19)
        self._import(self._read_messages('masters.xml'), chunk_size=100)
        transactions = self._read_messages('transactions.xml')
        self._import(transactions)

        receivable = self.company_data['default_account_receivable']
        payable = self.company_data['default_account_payable']
        sales = self._get_imported('ledger_account', 'account.account', ['Sales'])
        customer_a, supplier_b, foreign_customer = self._get_imported('ledger_partner', 'res.partner', ['Customer A', 'Supplier B', 'Foreign Customer'])
        opening_move = self.env.company.account_opening_move_id
        self.assertEqual(opening_move.date, date(2024, 4, 18))
        moves = self.wizard._get_imported_records('voucher', 'account.move', [f'{GUID_PREFIX}{index}' for index in (201, 204, 207, 208, 209, 210, 211)])
        self.assertEqual(set(moves.values()) - {moves[f'{GUID_PREFIX}211']}, {opening_move})
        self.assertRecordValues(opening_move.line_ids.filtered(lambda line: line.account_id in receivable + payable + sales).sorted('balance'), [
            {'account_id': sales.id, 'partner_id': False, 'balance': -13500.0, 'matching_number': False},
            {'account_id': payable.id, 'partner_id': supplier_b.id, 'balance': -11802.22, 'matching_number': f'I{supplier_b.id}:2024-2025/SB/001'},
            {'account_id': receivable.id, 'partner_id': customer_a.id, 'balance': 2000.0, 'matching_number': False},
            {'account_id': receivable.id, 'partner_id': foreign_customer.id, 'balance': 2720.0, 'matching_number': False},
            {'account_id': receivable.id, 'partner_id': customer_a.id, 'balance': 3000.0, 'matching_number': f'I{customer_a.id}:2023-2024/OB-1'},
            {'account_id': receivable.id, 'partner_id': foreign_customer.id, 'balance': 4800.0, 'matching_number': f'I{foreign_customer.id}:2023-2024/EXP-0'},
            {'account_id': receivable.id, 'partner_id': customer_a.id, 'balance': 11800.0, 'matching_number': f'I{customer_a.id}:2024-2025/1'},
        ])

        # Importing again doesn't add the vouchers to the opening balances twice
        move_count = self.env['account.move'].search_count([])
        opening_lines = opening_move.line_ids.read(['account_id', 'partner_id', 'balance'])
        self._import(transactions, chunk_size=100)
        self.assertEqual(self.env['account.move'].search_count([]), move_count)
        self.assertEqual(opening_move.line_ids.read(['account_id', 'partner_id', 'balance']), opening_lines)

        # The receipts after the import date settle the bills of the opening balances
        while self.wizard.post_chunk(limit=1):
            pass
        customer_lines = self.env['account.move.line'].search([('partner_id', '=', customer_a.id), ('account_id', '=', receivable.id)])
        # Only the opening balance of Customer A without bill stays open
        self.assertRecordValues(customer_lines.filtered(lambda line: not line.reconciled), [{'balance': 2000.0, 'amount_residual': 2000.0}])

    def test_import_from_date_previous_fiscal_years(self):
        """ Tally starts the income and expense ledgers at zero every fiscal year: the ones of the vouchers of the
        previous fiscal years are in the earnings of the opening balances.
        """
        self.wizard.date_from = date(2025, 6, 1)
        self._import(self._read_messages('masters.xml'), chunk_size=100)
        self._import(self._read_messages('transactions.xml'), chunk_size=100)

        sales = self._get_imported('ledger_account', 'account.account', ['Sales'])
        opening_move = self.env.company.account_opening_move_id
        self.assertEqual(opening_move.date, date(2025, 5, 31))
        # Only the sale of April 2025 is in the income of 2025-2026
        self.assertRecordValues(opening_move.line_ids.filtered(lambda line: line.account_id.internal_group in ('income', 'expense')), [
            {'account_id': sales.id, 'balance': -1000.0},
        ])
        # The opening balance of the Profit & Loss A/c (10000.0), and the sales (25500.0) and purchases (22002.22) of 2024-2025
        earnings_line = opening_move.line_ids.filtered(lambda line: line.account_id == self.env.company.get_unaffected_earnings_account() and line.name == 'Opening Balance')
        self.assertRecordValues(earnings_line, [{'balance': -13497.78}])

    def test_import_accounting_voucher_items(self):
        """ The items of an accounting voucher are allocated to its ledger entries, with their GST details: the
        invoice gets one line by item. Without HSN/SAC or GST rates on the voucher, they are the ones of the masters.
        """
        self._import(self._read_messages('masters.xml'), chunk_size=100)
        self._import([message for message in self._read_messages('transactions.xml') if f'{GUID_PREFIX}220"' in message])

        purchases, cgst, sgst = self._get_imported('ledger_account', 'account.account', ['Purchases', 'CGST', 'SGST'])
        sgst_purchase_18 = self._get_tax('sgst_purchase_18')
        bill = self.wizard._get_imported_records('voucher', 'account.move', [f'{GUID_PREFIX}220'])[f'{GUID_PREFIX}220']
        self.assertRecordValues(bill, [{'move_type': 'in_invoice', 'amount_untaxed': 2000.0, 'amount_tax': 360.0}])
        self.assertEqual(bill.invoice_line_ids.mapped('name'), ['Laptop', 'Mouse', 'Purchases'])
        # The billed quantity, rate and discount of the items, the amount of the ledger at the quantity 1
        laptop, mouse = self._get_imported('stock_item_product', 'product.product', ['Laptop', 'Mouse'])
        self.assertRecordValues(bill.invoice_line_ids, [
            {'product_id': laptop.id, 'quantity': 3.0, 'price_unit': 500.0, 'discount': 0.0, 'price_subtotal': 1500.0},
            {'product_id': mouse.id, 'quantity': 5.0, 'price_unit': 100.0, 'discount': 20.0, 'price_subtotal': 400.0},
            {'product_id': False, 'quantity': 1.0, 'price_unit': 100.0, 'discount': 0.0, 'price_subtotal': 100.0},
        ])
        self.assertRecordValues(bill.line_ids, [
            # The HSN and GST rates of the stock group of the item
            {'display_type': 'product', 'account_id': purchases.id, 'tax_ids': sgst_purchase_18.ids, 'balance': 1500.0, 'l10n_in_hsn_code': '847130'},
            # The HSN of the voucher
            {'display_type': 'product', 'account_id': purchases.id, 'tax_ids': sgst_purchase_18.ids, 'balance': 400.0, 'l10n_in_hsn_code': '847160'},
            # The amount of the ledger not allocated to items, with the SAC of the ledger
            {'display_type': 'product', 'account_id': purchases.id, 'tax_ids': sgst_purchase_18.ids, 'balance': 100.0, 'l10n_in_hsn_code': '998314'},
            {'display_type': 'tax', 'account_id': cgst.id, 'tax_ids': [], 'balance': 180.0, 'l10n_in_hsn_code': False},
            {'display_type': 'tax', 'account_id': sgst.id, 'tax_ids': [], 'balance': 180.0, 'l10n_in_hsn_code': False},
            {'display_type': 'payment_term', 'account_id': self.company_data['default_account_payable'].id, 'tax_ids': [], 'balance': -2360.0, 'l10n_in_hsn_code': False},
        ])

    def test_import_bank_entry_with_items(self):
        """ The cheques not cleared of a bank entry are taken from the whole entry, not from each of its items. """
        self._import(self._read_messages('masters.xml'), chunk_size=100)
        self._import([(
            f'<TALLYMESSAGE><VOUCHER VCHTYPE="Receipt"><DATE>20240501</DATE><GUID>{GUID_PREFIX}299</GUID>'
            '<VOUCHERTYPENAME>Receipt</VOUCHERTYPENAME><VOUCHERNUMBER>99</VOUCHERNUMBER>'
            '<ALLLEDGERENTRIES.LIST><LEDGERNAME>Sales</LEDGERNAME><AMOUNT>1000.00</AMOUNT></ALLLEDGERENTRIES.LIST>'
            '<ALLLEDGERENTRIES.LIST><LEDGERNAME>HDFC Bank</LEDGERNAME><AMOUNT>-1000.00</AMOUNT>'
            '<INVENTORYALLOCATIONS.LIST><STOCKITEMNAME>Laptop</STOCKITEMNAME><AMOUNT>-600.00</AMOUNT></INVENTORYALLOCATIONS.LIST>'
            '<INVENTORYALLOCATIONS.LIST><STOCKITEMNAME>Mouse</STOCKITEMNAME><AMOUNT>-400.00</AMOUNT></INVENTORYALLOCATIONS.LIST>'
            '<BANKALLOCATIONS.LIST><DATE>20240501</DATE><TRANSACTIONTYPE>Cheque</TRANSACTIONTYPE><AMOUNT>-1000.00</AMOUNT></BANKALLOCATIONS.LIST>'
            '</ALLLEDGERENTRIES.LIST></VOUCHER></TALLYMESSAGE>'
        )])

        sales = self._get_imported('ledger_account', 'account.account', ['Sales'])
        outstanding_receipts = self._get_imported('ledger_journal', 'account.journal', ['HDFC Bank']).inbound_payment_method_line_ids.payment_account_id
        receipt = self.wizard._get_imported_records('voucher', 'account.move', [f'{GUID_PREFIX}299'])[f'{GUID_PREFIX}299']
        self.assertRecordValues(receipt.line_ids, [
            {'account_id': sales.id, 'balance': -1000.0},
            {'account_id': outstanding_receipts.id, 'balance': 1000.0},
        ])

    def test_import_stock_items(self):
        """ The units of Tally are the units of Odoo with the same unit quantity code (UQC) or name, else new units. The
        stock groups are product categories, the stock items products with their part number, standard rates and GST.
        """
        self._import(self._read_messages('masters.xml'), chunk_size=4)

        nos, kgs, hrs = self._get_imported('unit', 'uom.uom', ['Nos', 'Kgs', 'Hrs'])
        self.assertRecordValues(nos, [{'name': 'Nos', 'l10n_in_code': 'NOS-NUMBERS', 'relative_uom_id': False}])
        # Same UQC, and same formal name (the code 'OTH-OTHERS' is shared by many units)
        self.assertEqual(kgs, self.env.ref('uom.product_uom_kgm'))
        self.assertEqual(hrs, self.env.ref('uom.product_uom_hour'))

        computers, notebooks = self._get_imported('stock_group', 'product.category', ['Computers', 'Notebooks'])
        self.assertRecordValues(computers + notebooks, [
            {'name': 'Computers', 'parent_id': False},
            {'name': 'Notebooks', 'parent_id': computers.id},
        ])

        products = self._get_imported('stock_item_product', 'product.product', ['Laptop', 'Mouse', 'Copper Wire', 'Installation'])
        self.assertRecordValues(products, [
            {
                'name': 'Laptop',
                # The first part number
                'default_code': 'LAP-001',
                'description_sale': '14 inch laptop',
                'type': 'consu',
                'is_storable': True,
                'categ_id': notebooks.id,
                'uom_id': nos.id,
                # The HSN/SAC of the stock groups
                'l10n_in_hsn_code': '847130',
                # The latest standard price. Valued at average cost, the cost of the opening stock, not the standard cost.
                'list_price': 700.0,
                'standard_price': 500.0,
                'company_id': self.env.company.id,
            },
            {
                'name': 'Mouse',
                'default_code': False,
                'description_sale': False,
                'type': 'consu',
                'is_storable': True,
                'categ_id': False,
                'uom_id': nos.id,
                'l10n_in_hsn_code': False,
                'list_price': 1.0,
                # Valued at standard cost, the standard cost, not the cost of the opening stock
                'standard_price': 150.0,
                'company_id': self.env.company.id,
            },
            {
                'name': 'Copper Wire',
                'default_code': False,
                'description_sale': False,
                'type': 'consu',
                'is_storable': True,
                'categ_id': False,
                'uom_id': kgs.id,
                'l10n_in_hsn_code': False,
                'list_price': 1.0,
                'standard_price': 0.0,
                'company_id': self.env.company.id,
            },
            {
                'name': 'Installation',
                'default_code': False,
                'description_sale': False,
                'type': 'service',
                'is_storable': False,
                'categ_id': False,
                'uom_id': hrs.id,
                'l10n_in_hsn_code': False,
                'list_price': 1.0,
                'standard_price': 0.0,
                'company_id': self.env.company.id,
            },
        ])
        # The taxes of the GST rates within the state, of the stock groups of the laptop. Without GST rates in Tally,
        # the default taxes of the company.
        self.assertEqual(
            [(product.taxes_id, product.supplier_taxes_id) for product in products],
            [
                (self._get_tax('sgst_sale_18'), self._get_tax('sgst_purchase_18')),
                (self.env.company.account_sale_tax_id, self.env.company.account_purchase_tax_id),
                (self._get_tax('sgst_sale_12'), self._get_tax('sgst_purchase_12')),
                (self._get_tax('exempt_sale'), self._get_tax('exempt_purchase')),
            ],
        )

    def test_import_foreign_currency(self):
        """ The amounts in foreign currency keep their amount in company currency in Tally. An invoice is in the currency
        of its party, its amounts in company currency (e.g. the GST) are converted at the rate of the party.
        """
        gbp = self.env.ref('base.GBP')
        gbp.active = False
        self._import(self._read_messages('masters.xml'), chunk_size=100)
        self._import([message for message in self._read_messages('transactions.xml') if f'{GUID_PREFIX}222"' in message or f'{GUID_PREFIX}223"' in message])

        # By ISO code, symbol (Tally renamed '$' to 'U$') and formal name. The currencies of Tally are activated.
        inr = self.env.company.currency_id
        usd = self.env.ref('base.USD')
        self.assertEqual(self.wizard.tally_masters['currencies'], {'₹': inr.id, 'U$': usd.id, '£': gbp.id})
        self.assertTrue(gbp.active)

        receivable = self.company_data['default_account_receivable']
        sales, igst, hdfc_bank = self._get_imported('ledger_account', 'account.account', ['Sales', 'IGST', 'HDFC Bank'])
        foreign_customer = self._get_imported('ledger_partner', 'res.partner', ['Foreign Customer'])
        laptop = self._get_imported('stock_item_product', 'product.product', ['Laptop'])
        moves = self.wizard._get_imported_records('voucher', 'account.move', [f'{GUID_PREFIX}222', f'{GUID_PREFIX}223'])
        invoice, receipt = moves[f'{GUID_PREFIX}222'], moves[f'{GUID_PREFIX}223']
        self.assertRecordValues(invoice, [{
            'move_type': 'out_invoice',
            'currency_id': usd.id,
            'amount_untaxed': 100.0,
            'amount_tax': 18.0,
            'amount_total': 118.0,
            'amount_total_signed': 9794.0,
        }])
        self.assertAlmostEqual(invoice.invoice_currency_rate, 1 / 83.0)
        self.assertRecordValues(invoice.line_ids, [
            {'display_type': 'product', 'product_id': laptop.id, 'account_id': sales.id, 'currency_id': usd.id, 'quantity': 1.0, 'price_unit': 100.0, 'amount_currency': -100.0, 'balance': -8300.0, 'matching_number': False},
            # The GST in company currency, at the rate of the invoice
            {'display_type': 'tax', 'product_id': False, 'account_id': igst.id, 'currency_id': usd.id, 'quantity': 0.0, 'price_unit': 0.0, 'amount_currency': -18.0, 'balance': -1494.0, 'matching_number': False},
            {'display_type': 'payment_term', 'product_id': False, 'account_id': receivable.id, 'currency_id': usd.id, 'quantity': 0.0, 'price_unit': 0.0, 'amount_currency': 118.0, 'balance': 9794.0, 'matching_number': f'I{foreign_customer.id}:2025-2026/EXP-1'},
        ])
        self.assertEqual(invoice.line_ids[1].tax_repartition_line_id.tax_id, self._get_tax('igst_sale_18'))
        # Each bill at the rate of the receipt
        self.assertRecordValues(receipt.line_ids, [
            {'account_id': receivable.id, 'currency_id': usd.id, 'amount_currency': -118.0, 'balance': -10030.0, 'matching_number': f'I{foreign_customer.id}:2025-2026/EXP-1'},
            {'account_id': receivable.id, 'currency_id': usd.id, 'amount_currency': -60.0, 'balance': -5100.0, 'matching_number': f'I{foreign_customer.id}:2023-2024/EXP-0'},
            {'account_id': hdfc_bank.id, 'currency_id': inr.id, 'amount_currency': 15130.0, 'balance': 15130.0, 'matching_number': False},
        ])

        while self.wizard.post_chunk(limit=1):
            pass
        # Like in Tally, the difference of rates (236.00 and 300.00) stays on the party until a forex gain or loss is
        # booked on the bills: Odoo doesn't book exchange differences when reconciling imported bills.
        opening_line = self.env.company.account_opening_move_id.line_ids.filtered(lambda line: line.partner_id == foreign_customer)
        self.assertRecordValues((receipt.line_ids[:2] + opening_line + invoice.line_ids[2]).sorted('balance'), [
            {'balance': -10030.0, 'amount_residual': -236.0, 'amount_residual_currency': -2.78, 'reconciled': False},
            {'balance': -5100.0, 'amount_residual': -300.0, 'amount_residual_currency': -3.53, 'reconciled': False},
            {'balance': 4800.0, 'amount_residual': 0.0, 'amount_residual_currency': 0.0, 'reconciled': True},
            {'balance': 9794.0, 'amount_residual': 0.0, 'amount_residual_currency': 0.0, 'reconciled': True},
        ])
        self.assertEqual(invoice.payment_state, 'paid')

    def test_import_cost_centres(self):
        """ The cost categories are analytic plans, the primary one being the default plan, and their cost centres are
        analytic accounts. The allocations of the vouchers to the cost centres are analytic distributions.
        """
        departments = (
            '<TALLYMESSAGE><COSTCATEGORY NAME="Departments" RESERVEDNAME=""></COSTCATEGORY></TALLYMESSAGE>',
            '<TALLYMESSAGE><COSTCENTRE NAME="Accounting" RESERVEDNAME=""><CATEGORY>Departments</CATEGORY></COSTCENTRE></TALLYMESSAGE>',
        )
        self._import([*self._read_messages('masters.xml'), *departments], chunk_size=4)
        self._import([message for message in self._read_messages('transactions.xml') if f'{GUID_PREFIX}207"' in message or f'{GUID_PREFIX}220"' in message])

        project_plan, _other_plans = self.env['account.analytic.plan']._get_all_plans()
        # The plan of the same name is used, the other cost categories are new plans
        regions, departments = self._get_imported('cost_category', 'account.analytic.plan', ['Regions', 'Departments'])
        self.assertEqual(regions, self.regions_plan)
        self.assertRecordValues(departments, [{'name': 'Departments', 'parent_id': False}])
        marketing, operations, mumbai, accounting = self._get_imported('cost_centre', 'account.analytic.account', ['Marketing', 'Operations', 'Mumbai', 'Accounting'])
        self.assertRecordValues(marketing + operations + mumbai + accounting, [
            {'name': 'Marketing', 'plan_id': project_plan.id, 'company_id': self.env.company.id},
            {'name': 'Operations', 'plan_id': project_plan.id, 'company_id': self.env.company.id},
            {'name': 'Mumbai', 'plan_id': regions.id, 'company_id': self.env.company.id},
            {'name': 'Accounting', 'plan_id': departments.id, 'company_id': self.env.company.id},
        ])

        moves = self.wizard._get_imported_records('voucher', 'account.move', [f'{GUID_PREFIX}207', f'{GUID_PREFIX}220'])
        cash_sale, bill = moves[f'{GUID_PREFIX}207'], moves[f'{GUID_PREFIX}220']
        cash, sales = self._get_imported('ledger_account', 'account.account', ['Cash', 'Sales'])
        # Allocated to Marketing and Operations, and half of it to Mumbai in another cost category: the plans are
        # combined like the distributions of Odoo
        self.assertRecordValues(cash_sale.line_ids, [
            {'account_id': cash.id, 'analytic_distribution': False},
            {'account_id': sales.id, 'analytic_distribution': {
                f'{marketing.id},{mumbai.id}': 30.0,
                f'{operations.id},{mumbai.id}': 20.0,
                str(marketing.id): 30.0,
                str(operations.id): 20.0,
            }},
        ])
        # The items allocated to a ledger have its cost centres
        self.assertEqual(bill.invoice_line_ids.mapped('analytic_distribution'), [{str(operations.id): 100.0}] * 3)

        while self.wizard.post_chunk():
            pass
        regions_column = regions._column_name()
        self.assertEqual(
            sorted((line.amount, line.account_id.name, line[regions_column].name or '') for line in cash_sale.line_ids[1].analytic_line_ids),
            [(200.0, 'Operations', ''), (200.0, 'Operations', 'Mumbai'), (300.0, 'Marketing', ''), (300.0, 'Marketing', 'Mumbai')],
        )
        self.assertEqual(sum(bill.invoice_line_ids.analytic_line_ids.mapped('amount')), -2000.0)

    def test_import_missing_gst_rate(self):
        """ The GST rates of Tally missing in the chart of accounts are created like the taxes of 18%. """
        self._import(self._read_messages('masters.xml'), chunk_size=100)
        self._import([message for message in self._read_messages('transactions.xml') if f'{GUID_PREFIX}216"' in message or f'{GUID_PREFIX}217"' in message])

        moves = self.wizard._get_imported_records('voucher', 'account.move', [f'{GUID_PREFIX}216', f'{GUID_PREFIX}217'])
        sale, purchase = moves[f'{GUID_PREFIX}216'], moves[f'{GUID_PREFIX}217']
        self.assertRecordValues(sale + purchase, [
            {'move_type': 'out_invoice', 'amount_tax': 300.0},
            {'move_type': 'in_invoice', 'amount_tax': 300.0},
        ])
        igst_sale_3 = sale.invoice_line_ids.tax_ids
        self.assertRecordValues(igst_sale_3, [{
            'name': '3% IGST S',
            'invoice_label': 'IGST 3%',
            'amount_type': 'percent',
            'amount': 3.0,
            'type_tax_use': 'sale',
            'tax_group_id': self._get_tax('igst_sale_18').tax_group_id.id,
        }])
        gst_purchase_3 = purchase.invoice_line_ids.tax_ids
        self.assertRecordValues(gst_purchase_3, [{'name': '3% GST P', 'amount_type': 'group', 'amount': 3.0, 'type_tax_use': 'purchase'}])
        self.assertRecordValues(gst_purchase_3.children_tax_ids, [
            {'name': '1.5% SGST P', 'amount': 1.5, 'type_tax_use': 'none'},
            {'name': '1.5% CGST P', 'amount': 1.5, 'type_tax_use': 'none'},
        ])
        # Copied from the taxes of 18%, they have the tags of the GST returns
        self.assertEqual(sale.line_ids.filtered(lambda line: line.display_type == 'tax').tax_tag_ids, self.env.ref('l10n_in.tax_tag_igst'))
        self.assertEqual(
            purchase.line_ids.filtered(lambda line: line.display_type == 'tax').tax_tag_ids,
            self.env.ref('l10n_in.tax_tag_sgst') + self.env.ref('l10n_in.tax_tag_cgst'),
        )
        # The next vouchers use the same taxes
        self.assertEqual(self.wizard._get_gst_tax('igst', 'sale', 3.0, create=False), igst_sale_3)

    def test_import_invoice_round_off(self):
        """ The entries without GST, e.g. the round off, are lines without taxes of the invoice: Tally exports empty rate
        details on them, which aren't a rate of 0.
        """
        round_off_ledger = (
            '<TALLYMESSAGE><LEDGER NAME="Round Off" RESERVEDNAME=""><PARENT>Expenses</PARENT>'
            '<GSTAPPLICABLE>&#4; Not Applicable</GSTAPPLICABLE></LEDGER></TALLYMESSAGE>'
        )
        sale = (
            f'<TALLYMESSAGE><VOUCHER VCHTYPE="Sales"><DATE>20240421</DATE><GUID>{GUID_PREFIX}298</GUID>'
            '<VOUCHERTYPENAME>Sales</VOUCHERTYPENAME><VOUCHERNUMBER>98</VOUCHERNUMBER><PARTYLEDGERNAME>Customer A</PARTYLEDGERNAME>'
            '<LEDGERENTRIES.LIST><LEDGERNAME>Customer A</LEDGERNAME><AMOUNT>-1179.60</AMOUNT></LEDGERENTRIES.LIST>'
            '<LEDGERENTRIES.LIST><LEDGERNAME>Sales</LEDGERNAME><GSTOVRDNTAXABILITY>Taxable</GSTOVRDNTAXABILITY><AMOUNT>1000.00</AMOUNT>'
            '<RATEDETAILS.LIST><GSTRATEDUTYHEAD>IGST</GSTRATEDUTYHEAD><GSTRATE> 18</GSTRATE></RATEDETAILS.LIST></LEDGERENTRIES.LIST>'
            '<LEDGERENTRIES.LIST><LEDGERNAME>IGST</LEDGERNAME><AMOUNT>180.00</AMOUNT><RATEDETAILS.LIST>       </RATEDETAILS.LIST></LEDGERENTRIES.LIST>'
            '<LEDGERENTRIES.LIST><LEDGERNAME>Round Off</LEDGERNAME><AMOUNT>-0.40</AMOUNT><RATEDETAILS.LIST>       </RATEDETAILS.LIST></LEDGERENTRIES.LIST>'
            '</VOUCHER></TALLYMESSAGE>'
        )
        self._import([*self._read_messages('masters.xml'), round_off_ledger], chunk_size=100)
        self._import([sale])

        invoice = self.wizard._get_imported_records('voucher', 'account.move', [f'{GUID_PREFIX}298'])[f'{GUID_PREFIX}298']
        self.assertRecordValues(invoice, [{'move_type': 'out_invoice', 'review_state': 'no_review', 'amount_untaxed': 999.6, 'amount_tax': 180.0}])
        self.assertRecordValues(invoice.invoice_line_ids, [
            {'name': 'Sales', 'price_unit': 1000.0, 'tax_ids': self._get_tax('igst_sale_18').ids},
            {'name': 'Round Off', 'price_unit': -0.4, 'tax_ids': []},
        ])

    def test_import_invoice_line_without_rate(self):
        """ Along lines with a GST rate, the lines with rate details but no rate (e.g. a freight) aren't taxed: the
        voucher is still an invoice, to review if Tally has GST on these lines.
        """
        freight_ledger = '<TALLYMESSAGE><LEDGER NAME="Freight" RESERVEDNAME=""><PARENT>Sales Accounts</PARENT></LEDGER></TALLYMESSAGE>'

        def sale(index, igst_amount):
            return (
                f'<TALLYMESSAGE><VOUCHER VCHTYPE="Sales"><DATE>20240421</DATE><GUID>{GUID_PREFIX}{index}</GUID>'
                f'<VOUCHERTYPENAME>Sales</VOUCHERTYPENAME><VOUCHERNUMBER>{index}</VOUCHERNUMBER><PARTYLEDGERNAME>Customer A</PARTYLEDGERNAME>'
                f'<LEDGERENTRIES.LIST><LEDGERNAME>Customer A</LEDGERNAME><AMOUNT>-{1100 + igst_amount:.2f}</AMOUNT></LEDGERENTRIES.LIST>'
                '<LEDGERENTRIES.LIST><LEDGERNAME>Sales</LEDGERNAME><AMOUNT>1000.00</AMOUNT>'
                '<RATEDETAILS.LIST><GSTRATEDUTYHEAD>IGST</GSTRATEDUTYHEAD><GSTRATE> 18</GSTRATE></RATEDETAILS.LIST></LEDGERENTRIES.LIST>'
                '<LEDGERENTRIES.LIST><LEDGERNAME>Freight</LEDGERNAME><AMOUNT>100.00</AMOUNT>'
                '<RATEDETAILS.LIST><GSTRATEDUTYHEAD>IGST</GSTRATEDUTYHEAD></RATEDETAILS.LIST></LEDGERENTRIES.LIST>'
                f'<LEDGERENTRIES.LIST><LEDGERNAME>IGST</LEDGERNAME><AMOUNT>{igst_amount:.2f}</AMOUNT></LEDGERENTRIES.LIST>'
                '</VOUCHER></TALLYMESSAGE>'
            )

        self._import([*self._read_messages('masters.xml'), freight_ledger], chunk_size=100)
        self._import([sale(294, 180.0), sale(295, 198.0)])

        moves = self.wizard._get_imported_records('voucher', 'account.move', [f'{GUID_PREFIX}294', f'{GUID_PREFIX}295'])
        untaxed_freight, taxed_freight = moves[f'{GUID_PREFIX}294'], moves[f'{GUID_PREFIX}295']
        self.assertRecordValues(untaxed_freight + taxed_freight, [
            {'move_type': 'out_invoice', 'review_state': 'no_review', 'amount_untaxed': 1100.0, 'amount_tax': 180.0},
            {'move_type': 'out_invoice', 'review_state': 'todo', 'amount_untaxed': 1100.0, 'amount_tax': 198.0},
        ])
        self.assertRecordValues(untaxed_freight.invoice_line_ids + taxed_freight.invoice_line_ids, [
            {'name': 'Sales', 'tax_ids': self._get_tax('igst_sale_18').ids},
            {'name': 'Freight', 'tax_ids': []},
            {'name': 'Sales', 'tax_ids': self._get_tax('igst_sale_18').ids},
            {'name': 'Freight', 'tax_ids': []},
        ])

    def test_import_sez(self):
        """ The sales to a Special Economic Zone are zero-rated: with payment of the IGST, or under a letter of
        undertaking (LUT) without IGST, which Tally marks exempt.
        """
        sez_customer = (
            '<TALLYMESSAGE><LEDGER NAME="SEZ Customer" RESERVEDNAME=""><PARENT>Sundry Debtors</PARENT><ISBILLWISEON>Yes</ISBILLWISEON>'
            '<LEDGSTREGDETAILS.LIST><APPLICABLEFROM>20240401</APPLICABLEFROM><GSTREGISTRATIONTYPE>Regular - SEZ</GSTREGISTRATIONTYPE>'
            '<STATE>Gujarat</STATE><GSTIN>24AABCS1234M1ZI</GSTIN></LEDGSTREGDETAILS.LIST></LEDGER></TALLYMESSAGE>'
        )

        def sale(index, sales_details, gst_entries, total, party='SEZ Customer'):
            return (
                f'<TALLYMESSAGE><VOUCHER VCHTYPE="Sales"><DATE>20240421</DATE><GUID>{GUID_PREFIX}{index}</GUID>'
                f'<VOUCHERTYPENAME>Sales</VOUCHERTYPENAME><VOUCHERNUMBER>{index}</VOUCHERNUMBER><PARTYLEDGERNAME>{party}</PARTYLEDGERNAME>'
                f'<LEDGERENTRIES.LIST><LEDGERNAME>{party}</LEDGERNAME><AMOUNT>-{total}</AMOUNT></LEDGERENTRIES.LIST>'
                f'<LEDGERENTRIES.LIST><LEDGERNAME>Sales</LEDGERNAME><AMOUNT>10000.00</AMOUNT>{sales_details}'
                '<RATEDETAILS.LIST><GSTRATEDUTYHEAD>IGST</GSTRATEDUTYHEAD><GSTRATE> 18</GSTRATE></RATEDETAILS.LIST></LEDGERENTRIES.LIST>'
                f'{gst_entries}</VOUCHER></TALLYMESSAGE>'
            )

        self._import([*self._read_messages('masters.xml'), sez_customer], chunk_size=100)
        self._import([
            sale(296, '<GSTOVRDNTAXABILITY>Taxable</GSTOVRDNTAXABILITY><GSTOVRDNSTOREDNATURE>Sales to SEZ - Taxable</GSTOVRDNSTOREDNATURE>',
                 '<LEDGERENTRIES.LIST><LEDGERNAME>IGST</LEDGERNAME><AMOUNT>1800.00</AMOUNT></LEDGERENTRIES.LIST>', '11800.00'),
            sale(297, '<GSTOVRDNTAXABILITY>Exempt</GSTOVRDNTAXABILITY><GSTOVRDNSTOREDNATURE>Sales to SEZ - LUT/Bond</GSTOVRDNSTOREDNATURE>', '', '10000.00'),
            # Tally reports a supply to an SEZ by its nature, even when the party isn't registered as an SEZ
            sale(298, '<GSTOVRDNTAXABILITY>Exempt</GSTOVRDNTAXABILITY><GSTOVRDNSTOREDNATURE>Sales to SEZ - LUT/Bond</GSTOVRDNSTOREDNATURE>', '', '10000.00', 'Customer A'),
            # Same for an export under LUT
            sale(295, '<GSTOVRDNTAXABILITY>Exempt</GSTOVRDNTAXABILITY><GSTOVRDNSTOREDNATURE>Exports - LUT/Bond</GSTOVRDNSTOREDNATURE>', '', '10000.00', 'Customer A'),
        ])

        partner = self._get_imported('ledger_partner', 'res.partner', ['SEZ Customer'])
        self.assertRecordValues(partner, [{'vat': '24AABCS1234M1ZI', 'l10n_in_gst_treatment': 'special_economic_zone'}])
        moves = self.wizard._get_imported_records('voucher', 'account.move', [f'{GUID_PREFIX}{index}' for index in (296, 297, 298)])
        with_payment, under_lut, regular_party = (moves[f'{GUID_PREFIX}{index}'] for index in (296, 297, 298))
        self.assertRecordValues(with_payment + under_lut + regular_party, [
            {'move_type': 'out_invoice', 'review_state': 'no_review', 'amount_untaxed': 10000.0, 'amount_tax': 1800.0, 'l10n_in_gst_treatment': 'special_economic_zone'},
            {'move_type': 'out_invoice', 'review_state': 'no_review', 'amount_untaxed': 10000.0, 'amount_tax': 0.0, 'l10n_in_gst_treatment': 'special_economic_zone'},
            {'move_type': 'out_invoice', 'review_state': 'no_review', 'amount_untaxed': 10000.0, 'amount_tax': 0.0, 'l10n_in_gst_treatment': 'special_economic_zone'},
        ])
        self.assertRecordValues(with_payment.invoice_line_ids + under_lut.invoice_line_ids + regular_party.invoice_line_ids, [
            {'tax_ids': self._get_tax('igst_sale_18').ids, 'l10n_in_gstr_section': 'sale_sez_wp'},
            {'tax_ids': self._get_tax('igst_sale_18_sez_lut').ids, 'l10n_in_gstr_section': 'sale_sez_wop'},
            {'tax_ids': self._get_tax('igst_sale_18_sez_lut').ids, 'l10n_in_gstr_section': 'sale_sez_wop'},
        ])
        export = self.wizard._get_imported_records('voucher', 'account.move', [f'{GUID_PREFIX}295'])[f'{GUID_PREFIX}295']
        self.assertRecordValues(export, [{'move_type': 'out_invoice', 'amount_tax': 0.0, 'l10n_in_gst_treatment': 'overseas'}])
        self.assertRecordValues(export.invoice_line_ids, [{'tax_ids': self._get_tax('igst_sale_18_exp_lut').ids, 'l10n_in_gstr_section': 'sale_exp_wop'}])

    def _get_einvoice_sale(self, index, einvoice):
        return (
            f'<TALLYMESSAGE><VOUCHER VCHTYPE="Sales"><DATE>20240421</DATE><GUID>{GUID_PREFIX}{index}</GUID>'
            f'<VOUCHERTYPENAME>Sales</VOUCHERTYPENAME><VOUCHERNUMBER>{index}</VOUCHERNUMBER><PARTYLEDGERNAME>Customer A</PARTYLEDGERNAME>'
            f'{einvoice}<LEDGERENTRIES.LIST><LEDGERNAME>Customer A</LEDGERNAME><AMOUNT>-11800.00</AMOUNT></LEDGERENTRIES.LIST>'
            '<LEDGERENTRIES.LIST><LEDGERNAME>Sales</LEDGERNAME><AMOUNT>10000.00</AMOUNT><RATEDETAILS.LIST>'
            '<GSTRATEDUTYHEAD>IGST</GSTRATEDUTYHEAD><GSTRATE> 18</GSTRATE></RATEDETAILS.LIST></LEDGERENTRIES.LIST>'
            '<LEDGERENTRIES.LIST><LEDGERNAME>IGST</LEDGERNAME><AMOUNT>1800.00</AMOUNT></LEDGERENTRIES.LIST></VOUCHER></TALLYMESSAGE>'
        )

    def test_import_einvoices(self):
        """ The IRN of the sales registered on the Invoice Registration Portal in Tally are imported as the e-invoices
        sent by l10n_in_edi: posting them doesn't mark them to send.
        """
        if 'l10n_in_edi_status' not in self.env['account.move']._fields:
            self.skipTest("Requires l10n_in_edi")
        self.env.company.l10n_in_edi_feature = True

        irn = 'b01a25cdf1f5075d62d2919dd5e817916d31041d189d91eda184517d508e23e2'
        self._import(self._read_messages('masters.xml'), chunk_size=100)
        self._import([
            self._get_einvoice_sale(296, f'<IRN>{irn}</IRN><IRNACKNO>162520249606388</IRNACKNO><IRNACKDATE>20240421</IRNACKDATE><IRNQRCODE>eyJhbGciOiJSUzI1NiJ9</IRNQRCODE><IRNCANCELLED>No</IRNCANCELLED>'),
            # Tally keeps no QR code for the IRNs registered outside of Tally
            self._get_einvoice_sale(297, f'<IRN>{irn[::-1]}</IRN><IRNACKNO>162520249606389</IRNACKNO><IRNACKDATE>20240421</IRNACKDATE><IRNCANCELLED>No</IRNCANCELLED>'),
            self._get_einvoice_sale(298, '<IRN> </IRN><IRNCANCELLED>No</IRNCANCELLED>'),
            self._get_einvoice_sale(299, f'<IRN>{irn}</IRN><IRNACKNO>162520249606390</IRNACKNO><IRNACKDATE>20240421</IRNACKDATE><IRNCANCELLED>Yes</IRNCANCELLED>'),
        ], chunk_size=4)
        while self.wizard.post_chunk():
            pass

        invoices = self._get_imported('voucher', 'account.move', [f'{GUID_PREFIX}{index}' for index in (296, 297, 298, 299)])
        self.assertRecordValues(invoices, [
            {'state': 'posted', 'l10n_in_edi_status': 'sent'},
            {'state': 'posted', 'l10n_in_edi_status': 'sent'},
            {'state': 'posted', 'l10n_in_edi_status': 'to_send'},
            {'state': 'posted', 'l10n_in_edi_status': 'to_send'},
        ])
        self.assertEqual([invoice._get_l10n_in_edi_response_json() for invoice in invoices], [
            {'Irn': irn, 'AckNo': '162520249606388', 'AckDt': '2024-04-21', 'SignedQRCode': 'eyJhbGciOiJSUzI1NiJ9'},
            {'Irn': irn[::-1], 'AckNo': '162520249606389', 'AckDt': '2024-04-21', 'SignedQRCode': ''},
            {},
            {},
        ])
        # The invoice report shows the IRN and the QR code, as for the e-invoices sent by Odoo
        html = self.env['ir.actions.report']._render_qweb_html('account.account_invoices', invoices[0].ids)[0]
        self.assertIn(irn, html.decode())
        qr_codes = [
            parse_qs(urlsplit(src).query)['value']
            for src in lxml.html.fromstring(html).xpath('//img/@src')
            if src.startswith('/report/barcode/') and 'barcode_type=QR' in src
        ]
        self.assertEqual(qr_codes, [['eyJhbGciOiJSUzI1NiJ9']])
        html = self.env['ir.actions.report']._render_qweb_html('account.account_invoices', invoices[1].ids)[0].decode()
        self.assertIn(irn[::-1], html)

    def test_import_irn_numbers(self):
        """ With l10n_in_reports, the IRN of the invoices and of the bills registered on the Invoice Registration Portal
        in Tally is their IRN number, in lowercase as l10n_in_reports stores it, with or without l10n_in_edi.
        """
        if 'l10n_in_irn_number' not in self.env['account.move']._fields:
            self.skipTest("Requires l10n_in_reports")
        irn = 'b01a25cdf1f5075d62d2919dd5e817916d31041d189d91eda184517d508e23e2'
        purchase = (
            f'<TALLYMESSAGE><VOUCHER VCHTYPE="Purchase"><DATE>20240421</DATE><GUID>{GUID_PREFIX}300</GUID>'
            '<VOUCHERTYPENAME>Purchase</VOUCHERTYPENAME><VOUCHERNUMBER>300</VOUCHERNUMBER><PARTYLEDGERNAME>Supplier B</PARTYLEDGERNAME>'
            f'<IRN>{irn[::-1].upper()}</IRN><IRNACKNO>162520249606389</IRNACKNO><IRNACKDATE>20240420</IRNACKDATE>'
            '<LEDGERENTRIES.LIST><LEDGERNAME>Supplier B</LEDGERNAME><AMOUNT>11800.00</AMOUNT></LEDGERENTRIES.LIST>'
            '<LEDGERENTRIES.LIST><LEDGERNAME>Purchases</LEDGERNAME><AMOUNT>-10000.00</AMOUNT>'
            '<RATEDETAILS.LIST><GSTRATEDUTYHEAD>CGST</GSTRATEDUTYHEAD><GSTRATE> 9</GSTRATE></RATEDETAILS.LIST>'
            '<RATEDETAILS.LIST><GSTRATEDUTYHEAD>SGST/UTGST</GSTRATEDUTYHEAD><GSTRATE> 9</GSTRATE></RATEDETAILS.LIST></LEDGERENTRIES.LIST>'
            '<LEDGERENTRIES.LIST><LEDGERNAME>CGST</LEDGERNAME><AMOUNT>-900.00</AMOUNT></LEDGERENTRIES.LIST>'
            '<LEDGERENTRIES.LIST><LEDGERNAME>SGST</LEDGERNAME><AMOUNT>-900.00</AMOUNT></LEDGERENTRIES.LIST></VOUCHER></TALLYMESSAGE>'
        )
        self._import(self._read_messages('masters.xml'), chunk_size=100)
        self._import([
            self._get_einvoice_sale(296, f'<IRN>{irn}</IRN><IRNACKNO>162520249606388</IRNACKNO><IRNACKDATE>20240421</IRNACKDATE>'),
            purchase,
            self._get_einvoice_sale(298, '<IRN> </IRN><IRNCANCELLED>No</IRNCANCELLED>'),
            self._get_einvoice_sale(299, f'<IRN>{irn}</IRN><IRNACKNO>162520249606390</IRNACKNO><IRNACKDATE>20240421</IRNACKDATE><IRNCANCELLED>Yes</IRNCANCELLED>'),
        ], chunk_size=4)
        while self.wizard.post_chunk():
            pass

        moves = self._get_imported('voucher', 'account.move', [f'{GUID_PREFIX}{index}' for index in (296, 300, 298, 299)])
        self.assertRecordValues(moves, [
            {'state': 'posted', 'move_type': 'out_invoice', 'l10n_in_irn_number': irn},
            {'state': 'posted', 'move_type': 'in_invoice', 'l10n_in_irn_number': irn[::-1]},
            {'state': 'posted', 'move_type': 'out_invoice', 'l10n_in_irn_number': False},
            {'state': 'posted', 'move_type': 'out_invoice', 'l10n_in_irn_number': False},
        ])

    def test_import_gst_rate_not_set(self):
        """ Without GST rate on the voucher nor on the masters, the rate is deduced from the amounts. The taxes of these
        rates are not created: an IGST of 10.00 typed on a purchase of 34550.00 is not a tax of 0.03%.
        """
        self._import(self._read_messages('masters.xml'), chunk_size=100)
        self._import([message for message in self._read_messages('transactions.xml') if f'{GUID_PREFIX}221"' in message])

        purchase = self.wizard._get_imported_records('voucher', 'account.move', [f'{GUID_PREFIX}221'])[f'{GUID_PREFIX}221']
        self.assertRecordValues(purchase, [{'move_type': 'entry', 'review_state': 'todo'}])
        self.assertIn("10.00) is 0.03% of their amount", purchase.message_ids[0].body)
        self.assertFalse(self.wizard._get_gst_tax('igst', 'purchase', 0.03, create=False))

    def test_import_gst_registrations(self):
        """ The vouchers are in the company or the branch of their GST registration: the GST returns are by GSTIN. """
        self._import(self._read_messages('masters.xml'), chunk_size=100)
        self._import(self._read_messages('transactions.xml'), chunk_size=100)

        company = self.env.company
        registrations = self.wizard._get_imported_records('gst_registration', 'res.company', ['24AAGCC7144L6ZE', '27AAGCC7144L1ZC'])
        self.assertEqual(registrations['24AAGCC7144L6ZE'], company)
        branch = registrations['27AAGCC7144L1ZC']
        self.assertRecordValues(branch, [{
            'name': f'{company.name} (Maharashtra Registration)',
            'parent_id': company.id,
            'vat': '27AAGCC7144L1ZC',
            'state_id': self.env.ref('base.state_in_mh').id,
            'country_id': self.env.ref('base.in').id,
        }])

        moves = self.wizard._get_imported_records('voucher', 'account.move', [f'{GUID_PREFIX}{index}' for index in (209, 218, 219)])
        sale, branch_sale, receipt = (moves[f'{GUID_PREFIX}{index}'] for index in (209, 218, 219))
        branch_sales_journal = self._get_journals(['Sales'], branch)
        self.assertRecordValues(branch_sales_journal, [{'name': 'Sales', 'type': 'sale', 'company_id': branch.id}])
        # Tally numbers the vouchers by GST registration
        self.assertRecordValues(sale + branch_sale + receipt, [
            {'company_id': company.id, 'journal_id': self._get_journals(['Sales']).id, 'name': '2024-2025/2', 'move_type': 'out_invoice'},
            {'company_id': branch.id, 'journal_id': branch_sales_journal.id, 'name': '2024-2025/2', 'move_type': 'out_invoice'},
            {'company_id': company.id, 'journal_id': self._get_journals(['Receipt']).id, 'name': '2024-2025/5', 'move_type': 'entry'},
        ])
        # Sold within Maharashtra
        self.assertEqual(branch_sale.invoice_line_ids.tax_ids, self._get_tax('sgst_sale_18'))

        while self.wizard.post_chunk(limit=1):
            pass
        # The receipt of the company settles the invoice of its branch
        self.assertEqual(branch_sale.payment_state, 'paid')
        self.assertEqual(set(branch_sale.line_ids.filtered(lambda line: line.display_type in ('product', 'tax')).mapped('l10n_in_gstr_section')), {'sale_b2b_regular'})

    def test_import_gst_registrations_existing_companies(self):
        """ A registration goes to the branch with its GSTIN, the company without GSTIN gets the registration of its state. """
        company = self.env.company
        company.vat = False
        branch = self.env['res.company'].create({
            'name': "Mumbai Branch",
            'parent_id': company.id,
            'vat': '27AAGCC7144L1ZC',
            'country_id': self.env.ref('base.in').id,
            'state_id': self.env.ref('base.state_in_mh').id,
        })
        self._import(self._read_messages('masters.xml'), chunk_size=100)
        self._import([message for message in self._read_messages('transactions.xml') if f'{GUID_PREFIX}218"' in message or f'{GUID_PREFIX}219"' in message])

        self.assertEqual(company.vat, '24AAGCC7144L6ZE')
        self.assertEqual(self.env['res.company'].search_count([('id', 'child_of', company.id)]), 2)
        moves = self.wizard._get_imported_records('voucher', 'account.move', [f'{GUID_PREFIX}218', f'{GUID_PREFIX}219'])
        self.assertRecordValues(moves[f'{GUID_PREFIX}218'] + moves[f'{GUID_PREFIX}219'], [{'company_id': branch.id}, {'company_id': company.id}])

    def test_import_twice(self):
        """ An interrupted import can be resumed by importing the same files again. """
        masters = self._read_messages('masters.xml')
        transactions = self._read_messages('transactions.xml')
        self._import(masters, chunk_size=100)
        self._import(transactions[:3], chunk_size=100)

        def get_counts():
            return {
                model: self.env[model].search_count([])
                for model in (
                    'res.company', 'account.account', 'res.partner', 'account.journal', 'account.move', 'account.move.line', 'account.analytic.plan',
                    'account.analytic.account', 'uom.uom', 'product.category', 'product.product',
                )
            }

        counts = get_counts()
        opening_lines = self.env.company.account_opening_move_id.line_ids.read(['account_id', 'balance'])
        self._import(masters, chunk_size=100)
        self._import(transactions[:3], chunk_size=100)
        self.assertEqual(get_counts(), counts)
        # The opening balances of the ledgers and the stock items are not added twice
        self.assertEqual(self.env.company.account_opening_move_id.line_ids.read(['account_id', 'balance']), opening_lines)

        self._import(transactions, chunk_size=100)
        self.assertEqual(get_counts()['account.move'], counts['account.move'] + 18)

    def test_import_errors(self):
        masters = self._read_messages('masters.xml')
        invoice = self._read_messages('transactions.xml')[0]
        other_company = self.env['res.company'].create({'name': "Company without Indian chart of accounts"})
        other_wizard = self.env['l10n_in.tally.import.wizard'].with_company(other_company).create({})
        with self.assertRaisesRegex(RedirectWarning, "Install the Indian fiscal localization"):
            other_wizard.process_chunk(masters)

        with self.assertRaisesRegex(UserError, "The voucher type Mumbai Sales is not in the masters. Select the export of the masters with the transactions"):
            self._import([invoice])

        self._import([message for message in masters if 'LEDGER NAME="Customer A"' not in message and 'STOCKITEM NAME="Laptop"' not in message], chunk_size=100)
        with self.assertRaisesRegex(UserError, "The following ledgers are unknown.*\nCustomer A"):
            self._import([invoice])
        export_invoice = next(message for message in self._read_messages('transactions.xml') if f'{GUID_PREFIX}222"' in message)
        with self.assertRaisesRegex(UserError, "The following stock items are unknown.*\nLaptop"):
            self._import([export_invoice])

        self._import(masters, chunk_size=100)
        with self.assertRaisesRegex(UserError, "The Mumbai Sales voucher 2024-2025/1 is not balanced"):
            self._import([invoice.replace('<AMOUNT>1800.00</AMOUNT>', '<AMOUNT>1700.00</AMOUNT>')])
        with self.assertRaisesRegex(UserError, r"The currency A\$ of Tally doesn't match any currency of Odoo"):
            self._import([export_invoice.replace('U$', 'A$')])
        with self.assertRaisesRegex(UserError, "The file is not a valid XML export of Tally"):
            self._import(['<TALLYMESSAGE><VOUCHER VCHTYPE="Sales"></TALLYMESSAGE>'])
        branch_sale = next(message for message in self._read_messages('transactions.xml') if f'{GUID_PREFIX}218"' in message)
        with self.assertRaisesRegex(UserError, "The GSTIN 99AAGCC7144L1ZC of the GST registration Maharashtra Registration doesn't start with the code of a state"):
            self._import([branch_sale.replace('27AAGCC7144L1ZC', '99AAGCC7144L1ZC')])
