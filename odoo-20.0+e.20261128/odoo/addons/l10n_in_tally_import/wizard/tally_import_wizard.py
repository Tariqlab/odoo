# Part of Odoo. See LICENSE file for full copyright and licensing details.

import json
import re
from collections import defaultdict
from datetime import datetime, timedelta
from math import copysign
from urllib.parse import quote

from dateutil.relativedelta import relativedelta
from lxml import etree
from stdnum.in_ import pan

from odoo import Command, fields, models
from odoo.exceptions import RedirectWarning, UserError
from odoo.fields import Domain
from odoo.tools import (
    SQL,
    float_round,
    format_date,
    format_list,
    plaintext2html,
)

from odoo.addons.web.controllers.utils import clean_action

MODULE = 'l10n_in_tally_import'

# Type of the accounts created for the ledgers, by predefined Tally group (RESERVEDNAME of the group).
# Ledgers under Sundry Debtors and Sundry Creditors become partners on the receivable/payable account.
TALLY_GROUP_ACCOUNT_TYPES = {
    'Bank Accounts': 'asset_cash',
    'Bank OD A/c': 'asset_cash',
    'Branch / Divisions': 'liability_current',
    'Capital Account': 'equity',
    'Cash-in-Hand': 'asset_cash',
    'Current Assets': 'asset_current',
    'Current Liabilities': 'liability_current',
    'Deposits (Asset)': 'asset_current',
    'Direct Expenses': 'expense_direct_cost',
    'Direct Incomes': 'income',
    'Duties & Taxes': 'liability_current',
    'Fixed Assets': 'asset_fixed',
    'Indirect Expenses': 'expense',
    'Indirect Incomes': 'income_other',
    'Investments': 'asset_non_current',
    'Loans & Advances (Asset)': 'asset_current',
    'Loans (Liability)': 'liability_non_current',
    'Misc. Expenses (ASSET)': 'asset_non_current',
    'Provisions': 'liability_current',
    'Purchase Accounts': 'expense_direct_cost',
    'Reserves & Surplus': 'equity',
    'Sales Accounts': 'income',
    'Secured Loans': 'liability_non_current',
    'Stock-in-Hand': 'asset_current',
    'Sundry Creditors': 'liability_payable',
    'Sundry Debtors': 'asset_receivable',
    'Suspense A/c': 'liability_current',
    'Unsecured Loans': 'liability_non_current',
}

# Predefined group to use for the groups without a known predefined ancestor,
# by nature of the group: (ISREVENUE, ISDEEMEDPOSITIVE).
TALLY_GROUP_BY_NATURE = {
    (True, True): 'Indirect Expenses',
    (True, False): 'Indirect Incomes',
    (False, True): 'Current Assets',
    (False, False): 'Current Liabilities',
}

# Journal type by predefined voucher type. The vouchers of the other types (orders, inventory, memorandum,
# reversing journals, ...) don't impact the books.
TALLY_VOUCHER_JOURNAL_TYPES = {
    'Contra': 'general',
    'Credit Note': 'sale',
    'Debit Note': 'purchase',
    'Journal': 'general',
    'Payment': 'general',
    'Payroll': 'general',
    'Purchase': 'purchase',
    'Receipt': 'general',
    'Sales': 'sale',
}

TALLY_GST_TREATMENTS = {
    'Composition': 'composition',
    'Consumer': 'consumer',
    'Regular': 'regular',
    'Regular - SEZ': 'special_economic_zone',
    'Unregistered': 'unregistered',
    'Unregistered/Consumer': 'unregistered',
}

# The countries named differently in Tally and in Odoo (in English), by ISO code
TALLY_COUNTRY_CODES = {
    'british virgin islands': 'VG',
    'brunei': 'BN',
    "cote d'ivoire (ivory coast)": 'CI',
    'east timor (timor-leste)': 'TL',
    'falkland islands (malvinas)': 'FK',
    'kingdom of bahrain': 'BH',
    'myanmar (burma)': 'MM',
    'north korea (dprk)': 'KP',
    'palestine': 'PS',
    'pitcairn': 'PN',
    'republic of the congo': 'CG',
    'republic of the congodemocratic': 'CD',
    'russia': 'RU',
    'saint barthélemy': 'BL',
    'saint martin': 'MF',
    'sao tome and principe': 'ST',
    'sint maarten': 'SX',
    'south korea (rok)': 'KR',
    'swaziland': 'SZ',
    'the bahamas': 'BS',
    'the gambia': 'GM',
    'turkey': 'TR',
    'u.s. outlying islands': 'UM',
    'u.s. virgin islands': 'VI',
    'uk': 'GB',
    'united kingdom (northern ireland)': 'XI',
    'united states of america': 'US',
    'vatican city': 'VA',
}

# The states of India named differently in Tally and in Odoo, by GST state code
TALLY_STATE_CODES = {
    'andaman & nicobar islands': '35',
    'chhattisgarh': '22',
    'dadra & nagar haveli and daman & diu': '26',
    'jammu & kashmir': '01',
}

# The GST treatments that require a GSTIN to post the invoices, see l10n_in's `_post`
GST_REGISTERED_TREATMENTS = ('regular', 'composition', 'special_economic_zone', 'deemed_export')

# Bill types used to match the bills together. 'On Account' amounts are not allocated to a bill.
MATCHED_BILL_TYPES = ('New Ref', 'Agst Ref', 'Advance')

# Side of the invoices, by predefined voucher type. These vouchers become invoices when they have a party.
TALLY_INVOICE_SIDES = {
    'Credit Note': 'sale',
    'Debit Note': 'purchase',
    'Purchase': 'purchase',
    'Sales': 'sale',
}

# Duty heads of the GST ledgers (GSTDUTYHEAD) and of the GST rates of the lines (GSTRATEDUTYHEAD)
GST_DUTY_HEADS = {
    'CGST': 'cgst',
    'Cess': 'cess',
    'IGST': 'igst',
    'SGST': 'sgst',
    'SGST/UTGST': 'sgst',
    'State Cess': 'cess',
    'UTGST': 'sgst',
}

# Prefix of the l10n_in taxes of the lines without GST, by taxability (GSTOVRDNTAXABILITY)
GST_ZERO_TAX_PREFIXES = {
    'Exempt': 'exempt',
    'Nil Rated': 'nil_rated',
    'Non-GST': 'non_gst_supplies',
}

# Natures of the supplies zero-rated without payment of IGST, under a letter of undertaking (LUT) or bond, by suffix of
# their taxes in Odoo, e.g. 'igst_sale_18_sez_lut'
GST_LUT_TAX_SUFFIXES = {
    'Exports - LUT/Bond': '_exp_lut',
    # Tally.ERP 9
    'Exports LUT/Bond': '_exp_lut',
    'Sales to SEZ - LUT/Bond': '_sez_lut',
}

# The supplies to a Special Economic Zone and the exports are reported as such by their nature, whatever the
# registration or the country of the party, e.g. 'Exports - Taxable' but not 'Deemed Exports - Taxable'
GST_SEZ_NATURE_PREFIX = 'Sales to SEZ'
GST_EXPORT_NATURE_PREFIX = 'Exports'
# The natures of the inward supplies, e.g. 'Local Purchase - Taxable', 'Purchase from SEZ - LUT/Bond' or
# 'Imports - Nil Rated', the others are outward supplies, e.g. 'Interstate Sales - Taxable'
GST_PURCHASE_NATURE_RE = re.compile(r'Purchase|Import')

# Tally rounds the GST of a voucher to the rupee
GST_TOLERANCE = 1.0

# The default cost category of Tally
PRIMARY_COST_CATEGORY = 'Primary Cost Category'

# Credit period of a bill, as entered in Tally: a number of days, weeks, months or years, e.g. '30 Days', '45' or '2 m'
CREDIT_PERIOD_RE = re.compile(r'(\d+)\s*([a-zA-Z]*)')
CREDIT_PERIOD_UNITS = {'': 'days', 'd': 'days', 'w': 'weeks', 'm': 'months', 'y': 'years'}
# Due date of a bill, as entered in Tally, e.g. '1-Jun-24' or '1-Jun-2024'
DUE_DATE_RE = re.compile(r'(\d{1,2})-([a-zA-Z]{3})-(\d{2}|\d{4})')
DUE_DATE_MONTHS = {month: number for number, month in enumerate(('jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'), 1)}

CHAR_REF_RE = re.compile(r'&#(x[0-9a-fA-F]+|\d+);')
# Temporary matching number of the journal items of a bill: I<partner id>:<fiscal year>/<bill name>, with A<account id>
# instead of the partner for the bill-wise ledgers that aren't parties, see `_get_bill_holder`
BILL_MATCHING_NUMBER_RE = re.compile(r'^I(\d+|A\d+):(\d{4}(?:-\d{4})?|)/(.*)$', re.DOTALL)
CONTROL_CHARS_RE = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f]')


def _sanitize_xml(text):
    """ Tally writes characters that are invalid in XML: it prefixes its predefined values
    with `&#4;` (e.g. `&#4; Primary`) and separates words with `\x05` in some internal names.
    """
    def replace_char_ref(match):
        ref = match[1]
        code = int(ref[1:], 16) if ref[0] == 'x' else int(ref)
        # The characters allowed in XML 1.0
        is_valid = code in (0x9, 0xA, 0xD) or 0x20 <= code <= 0xD7FF or 0xE000 <= code <= 0xFFFD or 0x10000 <= code <= 0x10FFFF
        return match[0] if is_valid else ''

    return CONTROL_CHARS_RE.sub(' ', CHAR_REF_RE.sub(replace_char_ref, text)).replace('\t', '')


def _text(element, path):
    if element is None:
        return ''
    return (element.findtext(path) or '').strip()


def _name(element):
    """ The name of a master. Like the values of `_text`, without the line breaks that Tally keeps around some names,
    e.g. `<LEDGER NAME="Atithi Travels&#13;&#10;">`, as the vouchers refer to them through `_text`.
    """
    return (element.get('NAME') or '').strip()


def _get_state(country, name):
    """ Return the state of the country named `name` in Tally, None if unknown. """
    name = name.lower()
    state_code = country.code == 'IN' and TALLY_STATE_CODES.get(name)
    return next((
        state for state in country.state_ids
        if (state.l10n_in_tin == state_code if state_code else state.name.lower() == name)
    ), None)


def _get_bill_holder(partner, account):
    """ The key of the bills of a party, or of a bill-wise ledger that isn't a party (e.g. the advances to an employee):
    bills of different ledgers can have the same name.
    """
    return str(partner.id) if partner else f"A{account.id}"


def _is_set(element, path):
    return _text(element, path) == 'Yes'


def _get_latest(element, path, date_path='APPLICABLEFROM'):
    """ Return the latest version of a list of dated details (e.g. the GST registration of a ledger). """
    return max(element.iterfind(path), key=lambda details: _text(details, date_path), default=None)


def _parse_amount(text):
    """ Tally amounts are negative for debits. Amounts in foreign currency are written with their
    rate and value in company currency: `-$100.00 @ ₹ 83/$ = -₹ 8300.00`, or `= -Rs. 8300.00` in old versions.
    """
    value = text.rpartition('=')[2]
    if not (number := re.search(r'\d[\d,]*(?:\.\d+)?', value)):
        return 0.0
    amount = float(number[0].replace(',', ''))
    return -amount if '-' in value[:number.start()] else amount


def _parse_amounts(text):
    """ Return (amount in company currency, amount in its currency, symbol of its currency or None for the company
    currency) of a Tally amount, e.g. (-8300.0, -100.0, '$') for `-$100.00 @ ₹ 83/$ = -₹ 8300.00`.
    """
    amount = _parse_amount(text)
    foreign, at, _rate = text.partition('@')
    if not at or not (number := re.search(r'\d[\d,]*(?:\.\d+)?', foreign)):
        return amount, amount, None
    foreign_amount = float(number[0].replace(',', ''))
    symbol = (foreign[:number.start()] + foreign[number.end():]).replace('-', '').strip()
    return amount, -foreign_amount if '-' in foreign else foreign_amount, symbol


def _parse_quantity(text):
    """ The number of a quantity or of a rate of Tally, e.g. 2.0 for ` 2 Nos` or 900.0 for `900.00/Nos`. """
    match = re.search(r'-?\d[\d,]*(?:\.\d+)?', text)
    return float(match[0].replace(',', '')) if match else 0.0


def _parse_date(text):
    return datetime.strptime(text, '%Y%m%d').date()


def _get_due_date(bill, bill_date):
    """ Return the due date of a bill allocation, None without credit period. Tally exports the credit period as
    entered (P), e.g. `<BILLCREDITPERIOD JD="45391" P="30 Days">` for 30 days from the date of the bill, or
    `<BILLCREDITPERIOD JD="45397" P="1-Jun-24">` for a due date. Its date (JD) is the date of the bill in the vouchers,
    but the due date in the opening bills of the ledgers.
    """
    credit_period = bill.find('BILLCREDITPERIOD')
    period = (credit_period.get('P') or credit_period.text or '').strip() if credit_period is not None else ''
    if not period:
        return None
    if match := CREDIT_PERIOD_RE.fullmatch(period):
        # Tally counts the months and years in calendar months, e.g. 1 month from 31 January is 28 February
        unit = CREDIT_PERIOD_UNITS.get(match[2][:1].lower())
        return bill_date + relativedelta(**{unit: int(match[1])}) if unit else None
    # Tally writes the dates in English, whatever the locale of the server, e.g. '1-Jun-24' or '1-Jun-2024'
    if (match := DUE_DATE_RE.fullmatch(period)) and (month := DUE_DATE_MONTHS.get(match[2].lower())):
        year = int(match[3]) + (2000 if len(match[3]) == 2 else 0)
        try:
            return datetime(year, month, int(match[1])).date()
        except ValueError:
            return None
    return None


def _parents_first(groups):
    """ Return the groups (or stock groups) of Tally with each group after its parent group: the sub-groups inherit the
    values of their parent group (e.g. the predefined group, the HSN/SAC), while Tally exports them in any order.
    """
    groups_by_name = {_name(group): group for group in groups}
    ordered = []
    visited = set()

    def add(name):
        if name in groups_by_name and name not in visited:
            visited.add(name)
            add(_text(groups_by_name[name], 'PARENT'))
            ordered.append(groups_by_name[name])

    for name in groups_by_name:
        add(name)
    return ordered


def _get_gst_rates(element):
    """ Return {duty head: rate} for the GST rates set on a voucher entry or on the GST details of a master. """
    if element is None:
        return {}
    return {
        GST_DUTY_HEADS.get(_text(rate, 'GSTRATEDUTYHEAD')): float(_text(rate, 'GSTRATE'))
        for rate in element.iterfind('RATEDETAILS.LIST')
        if float(_text(rate, 'GSTRATE') or 0.0)
    }


def _get_master_value(values, entry):
    """ Return the value (e.g. HSN/SAC) of the stock item of a voucher entry, else of its ledger. """
    return values.get(f"STOCKITEM/{_text(entry['gst_details'], 'STOCKITEMNAME')}") or values.get(f"LEDGER/{entry['ledger']}")


def _get_einvoice(voucher):
    """ Return the e-invoice of a voucher registered on the Invoice Registration Portal (IRP) in Tally, as the response of
    the IRP stored by l10n_in_edi, None without IRN.
    """
    # Tally cancels the voucher with its IRN: a voucher still valid with a cancelled IRN needs a new e-invoice
    if not (irn := _text(voucher, 'IRN')) or _is_set(voucher, 'IRNCANCELLED'):
        return None
    ack_date = _text(voucher, 'IRNACKDATE')
    return {
        'Irn': irn,
        'AckNo': _text(voucher, 'IRNACKNO'),
        # Tally only keeps the date of the acknowledgement
        'AckDt': fields.Date.to_string(_parse_date(ack_date)) if ack_date else '',
        # Tally only keeps the QR code of the IRNs it generated, the invoice report of l10n_in_edi requires the key
        'SignedQRCode': _text(voucher, 'IRNQRCODE'),
    }


def _get_gst_registration(voucher):
    """ Return the GSTIN and the name of the GST registration of the voucher, empty if it has none.
    Since TallyPrime 3.0, a company can have several GST registrations, e.g. one by state.
    """
    registration = voucher.find('GSTREGISTRATION')
    gstin = (registration.get('TAXREGISTRATION') if registration is not None else None) or _text(voucher, 'CMPGSTIN')
    return gstin.strip().upper(), _text(voucher, 'GSTREGISTRATION')


class TallyInvoiceError(Exception):
    """ The voucher can't be imported as an invoice, with the reason as message. """


class L10nInTallyImportWizard(models.TransientModel):
    _name = 'l10n_in.tally.import.wizard'
    _description = "Tally Import Wizard"
    # An import can take hours
    _transient_max_hours = 12.0

    # The branches of the company get the vouchers of their GST registration, see `_get_registration_companies`
    company_id = fields.Many2one(
        comodel_name='res.company',
        default=lambda self: self.env.company.root_id,
        required=True,
        readonly=True,
    )
    date_from = fields.Date(
        string="Import From",
        help="The vouchers before this date are imported in the opening balances. Leave empty to import all the vouchers.",
    )
    import_summary_id = fields.Many2one(
        comodel_name='account.import.summary',
        default=lambda self: self.env['account.import.summary'].create({}),
    )
    # The masters needed to import the ledgers and vouchers of the next chunks:
    # {'groups': {name: predefined group}, 'group_parents': {name: parent group}, 'voucher_types': {name: predefined type},
    #  'voucher_type_abbreviations': {name: abbreviation}, 'gst_ledgers': {name: duty head},
    #  'stock_ledgers': {name: {'opening': opening stock, 'closing': {'YYYY-MM-DD': closing stock}}} (debit positive),
    #  'hsn_codes': {'<master type>/<name>': HSN/SAC},
    #  'gst_rates': {'<master type>/<name>': {'taxability': taxability, 'rates': {duty head: rate}}},
    #  'currencies': {symbol: id of the currency of Odoo or False}}
    tally_masters = fields.Json(default=lambda self: {
        'groups': {}, 'group_parents': {}, 'voucher_types': {}, 'voucher_type_abbreviations': {}, 'gst_ledgers': {}, 'stock_ledgers': {},
        'hsn_codes': {}, 'gst_rates': {}, 'currencies': {},
    })

    # -------------------------------------------------------------------------
    # Helpers
    # -------------------------------------------------------------------------

    def _get_xmlid_name(self, kind, key):
        # quote() to get a unique xmlid without spaces for any name
        return f"{self.company_id.id}_{kind}_{quote(key, safe='')}"

    def _get_imported_records(self, kind, model, keys):
        """ Return {key: record} for the records already imported for the given keys. """
        keys_by_name = {self._get_xmlid_name(kind, key): key for key in keys}
        imds = self.env['ir.model.data'].sudo().search_fetch(
            [('module', '=', MODULE), ('model', '=', model), ('name', 'in', list(keys_by_name))],
            ['name', 'res_id'],
        )
        # Browsed together, to read their fields together
        records = self.env[model].browse(imds.mapped('res_id'))
        return {keys_by_name[imd.name]: record for imd, record in zip(imds, records)}

    def _get_imported_moves_query(self):
        """ Return the query of the ids of the journal entries imported in the company. """
        return self.env['ir.model.data'].sudo()._search([
            ('module', '=', MODULE),
            ('model', '=', 'account.move'),
            ('name', '=like', f"{self.company_id.id}\\_%"),
        ]).subselect(SQL.identifier('ir_model_data', 'res_id'))

    def _create_imported_records(self, kind, model, values_by_key):
        """ Create the records and their xmlids, return {key: record}. """
        records = model.with_company(self.company_id).with_context(tracking_disable=True)._load_records([
            {'xml_id': f"{MODULE}.{self._get_xmlid_name(kind, key)}", 'values': values, 'noupdate': True}
            for key, values in values_by_key.items()
        ])
        self._add_to_import_summary(records)
        return dict(zip(values_by_key, records))

    def _link_imported_records(self, kind, records_by_key):
        """ Map Tally keys to existing records, e.g. the party ledgers to the receivable account. """
        self.env['ir.model.data']._update_xmlids([
            {'xml_id': f"{MODULE}.{self._get_xmlid_name(kind, key)}", 'record': record, 'noupdate': True}
            for key, record in records_by_key.items()
        ])

    def _add_to_import_summary(self, records):
        field_name = {
            'account.account': 'import_summary_account_ids',
            'account.journal': 'import_summary_journal_ids',
            'account.move': 'import_summary_move_ids',
            'account.tax': 'import_summary_tax_ids',
            'res.partner': 'import_summary_partner_ids',
        }.get(records._name)
        if field_name and records:
            self.import_summary_id.write({field_name: [Command.link(record.id) for record in records]})

    def _with_import_companies(self):
        """ The vouchers are imported in the branches of the company, selected in the company switcher or not. """
        branches = self.env['res.company'].sudo().search([
            ('id', 'child_of', self.company_id.id),
            ('id', '!=', self.company_id.id),
            ('id', 'in', self.env.user._get_company_ids()),
        ])
        return self.with_context(allowed_company_ids=[self.company_id.id, *branches.ids])

    def _get_journal_values(self, name, journal_type, company, used_codes, abbreviation=''):
        """ The code of the journal is the abbreviation of its voucher type in Tally (e.g. 'Rcpt' for Receipt),
        numbered when already used, else the default code of Odoo.

        :param used_codes: the codes of the journals to create in the company, updated with the new code
        """
        code = None
        if abbreviation:
            existing_codes = set(used_codes) | set(self.env['account.journal'].with_context(active_test=False).search_fetch(
                [('company_id', '=', company.id), ('code', '=like', f'{abbreviation}%')],
                ['code'],
            ).mapped('code'))
            code = next((code for code in (abbreviation, *(f'{abbreviation}{number}' for number in range(2, 100))) if code not in existing_codes), None)
        # Without a code, the journals can't get a unique mail alias when their name is already used
        code = code or self.env['account.journal']._get_next_journal_default_code(journal_type, company, used_codes)
        used_codes.append(code)
        return {'name': name, 'type': journal_type, 'code': code, 'company_id': company.id}

    def _get_fiscal_year_label(self, date):
        """ E.g. '2024-2025' for the Indian fiscal year from April 2024 to March 2025. """
        fiscal_year = self.company_id.compute_fiscalyear_dates(date)
        if fiscal_year['date_from'].year == fiscal_year['date_to'].year:
            return str(fiscal_year['date_from'].year)
        return f"{fiscal_year['date_from'].year}-{fiscal_year['date_to'].year}"

    def _get_lines(self, amount, amount_currency, currency, bills, account, partner, label, analytic_distribution=False):
        """ Return the values of the journal items of a Tally amount.
        The amount is split by bill, with a temporary matching number to reconcile the bills when posting.

        :param amount: amount in Tally convention (negative for debits)
        :param amount_currency: the amount in its currency, e.g. in USD for a foreign customer
        :param currency: the currency of the amount
        :param bills: list of (bill reference, amount, amount in currency, due date or None) allocated to bills
        :param analytic_distribution: the distribution of the amount to the cost centres
        """
        company_currency = self.company_id.currency_id
        line_values = {
            'name': label or False,
            'account_id': account.id,
            'partner_id': partner.id,
            'currency_id': currency.id,
            'analytic_distribution': analytic_distribution,
        }
        lines = []
        remaining = amount
        remaining_currency = amount_currency
        for bill_ref, bill_amount, bill_amount_currency, due_date in bills:
            if company_currency.is_zero(bill_amount) and currency.is_zero(bill_amount_currency):
                continue
            remaining -= bill_amount
            remaining_currency -= bill_amount_currency
            lines.append({
                **line_values,
                'balance': -bill_amount,
                'amount_currency': -bill_amount_currency,
                # Like the temporary numbers of Odoo, to find the bills imported in other chunks, see '_get_imported_bills'
                'matching_number': f"I{_get_bill_holder(partner, account)}:{bill_ref}",
                **({'date_maturity': due_date} if due_date else {}),
            })
        if not company_currency.is_zero(remaining) or not currency.is_zero(remaining_currency):
            lines.append({**line_values, 'balance': -company_currency.round(remaining), 'amount_currency': -currency.round(remaining_currency)})
        return lines

    def _get_currency(self, symbol, currencies):
        """ Return the currency of an amount from the symbol of its currency in Tally, None for the company currency.

        :param currencies: {symbol: id of the currency of Odoo or False}, see `tally_masters`
        """
        if symbol is None:
            return self.company_id.currency_id
        if not (currency_id := currencies.get(symbol)):
            raise UserError(self.env._(
                "The currency %s of Tally doesn't match any currency of Odoo. Set its ISO code (e.g. USD) as formal name "
                "in Tally, and import the masters again.",
                symbol,
            ))
        return self.env['res.currency'].browse(currency_id)

    # -------------------------------------------------------------------------
    # Masters
    # -------------------------------------------------------------------------

    def _import_masters(self, root):
        masters = {key: dict(values) for key, values in self.tally_masters.items()}
        groups = masters['groups']
        for group in _parents_first(root.iterfind('TALLYMESSAGE/GROUP')):
            reserved_name = group.get('RESERVEDNAME')
            parent = _text(group, 'PARENT')
            masters['group_parents'][_name(group)] = parent
            if reserved_name in TALLY_GROUP_ACCOUNT_TYPES:
                groups[_name(group)] = reserved_name
            elif parent in groups:
                groups[_name(group)] = groups[parent]
            else:
                groups[_name(group)] = TALLY_GROUP_BY_NATURE[_is_set(group, 'ISREVENUE'), _is_set(group, 'ISDEEMEDPOSITIVE')]

        voucher_types = masters['voucher_types']
        for voucher_type in root.iterfind('TALLYMESSAGE/VOUCHERTYPE'):
            parent = _text(voucher_type, 'PARENT')
            voucher_types[_name(voucher_type)] = voucher_type.get('RESERVEDNAME') or voucher_types.get(parent, parent)
            # The abbreviation of the voucher type, e.g. 'Rcpt' for Receipt
            if abbreviation := _text(voucher_type, 'MAILINGNAME'):
                masters['voucher_type_abbreviations'][_name(voucher_type)] = abbreviation

        # The HSN/SAC and GST rates of the masters, else of their group, used when the vouchers don't have them
        hsn_codes = masters['hsn_codes']
        gst_rates = masters['gst_rates']
        for kind, group_kind in (('GROUP', 'GROUP'), ('LEDGER', 'GROUP'), ('STOCKGROUP', 'STOCKGROUP'), ('STOCKITEM', 'STOCKGROUP')):
            kind_masters = root.iterfind(f'TALLYMESSAGE/{kind}')
            for master in _parents_first(kind_masters) if kind == group_kind else kind_masters:
                key = f"{kind}/{_name(master)}"
                group_key = f"{group_kind}/{_text(master, 'PARENT')}"
                gst_details = _get_latest(master, 'GSTDETAILS.LIST')
                # TallyPrime keeps the HSN/SAC by date, Tally.ERP 9 in the GST details
                if hsn_code := _text(_get_latest(master, 'HSNDETAILS.LIST'), 'HSNCODE') or _text(gst_details, 'HSNCODE') or hsn_codes.get(group_key):
                    hsn_codes[key] = hsn_code
                taxability = _text(gst_details, 'TAXABILITY')
                rates = _get_gst_rates(gst_details.find('STATEWISEDETAILS.LIST') if gst_details is not None else None)
                if rates or taxability in GST_ZERO_TAX_PREFIXES:
                    gst_rates[key] = {'taxability': taxability, 'rates': rates}
                elif group_key in gst_rates and _text(gst_details, 'SRCOFGSTDETAILS') != 'Specify in Voucher':
                    gst_rates[key] = gst_rates[group_key]

        ledgers = root.findall('TALLYMESSAGE/LEDGER')
        for ledger in ledgers:
            if _text(ledger, 'TAXTYPE') == 'GST' and (duty_head := GST_DUTY_HEADS.get(_text(ledger, 'GSTDUTYHEAD'))):
                masters['gst_ledgers'][_name(ledger)] = duty_head
            if groups.get(_text(ledger, 'PARENT')) == 'Stock-in-Hand':
                # The stock entered in the ledger by date in Tally, a blank amount being no stock: see `_import_closing_stock`
                masters['stock_ledgers'][_name(ledger)] = {
                    'opening': -_parse_amount(_text(ledger, 'OPENINGBALANCE')),
                    'closing': {
                        _parse_date(stock_date).isoformat(): -_parse_amount(_text(closing, 'AMOUNT'))
                        for closing in ledger.iterfind('LEDGERCLOSINGVALUES.LIST')
                        if (stock_date := _text(closing, 'DATE'))
                    },
                }

        # The amounts in foreign currency are written with the symbol of their currency (the name of the currency)
        currencies = masters['currencies']
        for tally_currency in root.iterfind('TALLYMESSAGE/CURRENCY'):
            if (symbol := _name(tally_currency)) not in currencies:
                currency = self._match_currency(tally_currency)
                if currency and not currency.active:
                    currency.active = True
                currencies[symbol] = currency.id

        self.tally_masters = masters
        stock_items = root.findall('TALLYMESSAGE/STOCKITEM')
        self._import_ledgers(ledgers, groups)
        self._import_opening_stock(stock_items)
        self._import_units(root.findall('TALLYMESSAGE/UNIT'))
        self._import_stock_groups(root.findall('TALLYMESSAGE/STOCKGROUP'))
        self._import_stock_items(stock_items)
        self._import_cost_centres(root.findall('TALLYMESSAGE/COSTCATEGORY'), root.findall('TALLYMESSAGE/COSTCENTRE'))

    def _match_currency(self, tally_currency):
        """ Return the currency of Odoo of a currency of Tally: the one of its ISO code, else of its formal name, else
        of its symbol. Tally only has an ISO code when enabled in the company, its users often enter it as formal name.
        """
        names = [name for name in (_text(tally_currency, 'ISOCURRENCYCODE'), _text(tally_currency, 'MAILINGNAME'), _text(tally_currency, 'EXPANDEDSYMBOL')) if name]
        # Tally renames a symbol already used, e.g. '$' to 'U$', the original symbol is kept
        symbols = [symbol for symbol in (_text(tally_currency, 'ORIGINALNAME'), _name(tally_currency)) if symbol]
        for domain in (
            Domain('name', 'in', [name.upper() for name in names + symbols]),
            Domain.OR(Domain('full_name', '=ilike', name) for name in names),
            # E.g. '$' is the symbol of several currencies, but often of the only active one
            Domain('symbol', 'in', symbols) & Domain('active', '=', True),
            Domain('symbol', 'in', symbols),
        ):
            currency = self.env['res.currency'].with_context(active_test=False).search(domain, limit=2)
            if len(currency) == 1:
                return currency
        return self.env['res.currency']

    def _import_ledgers(self, ledgers, groups):
        company = self.company_id
        imported = self._get_imported_records('ledger_account', 'account.account', [_name(ledger) for ledger in ledgers])
        ledgers = [ledger for ledger in ledgers if _name(ledger) not in imported]
        if not ledgers:
            return

        countries = None
        mapped_accounts = {}  # ledgers using an existing account
        account_values = {}
        account_groups = {}
        partner_values = {}
        liquidity_ledgers = {}
        for ledger in ledgers:
            name = _name(ledger)
            if ledger.get('RESERVEDNAME') == 'Profit & Loss A/c':
                mapped_accounts[name] = company.get_unaffected_earnings_account()
                continue
            parent = _text(ledger, 'PARENT')
            if parent not in groups:
                raise UserError(self.env._("The group %(group)s of the ledger %(ledger)s is unknown.", group=parent, ledger=name))
            account_type = TALLY_GROUP_ACCOUNT_TYPES[groups[parent]]
            if account_type in ('asset_receivable', 'liability_payable'):
                mapped_accounts[name] = company.receivable_account_id if account_type == 'asset_receivable' else company.payable_account_id
                if countries is None:
                    # Tally exports the names in English
                    countries = {country.name.lower(): country for country in self.env['res.country'].with_context(lang='en_US').search([])}
                    countries_by_code = {country.code: country for country in countries.values()}
                    countries |= {name: countries_by_code[code] for name, code in TALLY_COUNTRY_CODES.items() if code in countries_by_code}
                partner_values[name] = self._get_partner_values(ledger, account_type, countries)
                continue
            account_values[name] = {
                'name': name,
                'account_type': account_type,
                'reconcile': _is_set(ledger, 'ISBILLWISEON'),
                'company_ids': [Command.link(company.id)],
            }
            if groups[parent] == 'Stock-in-Hand':
                # The inventory closing of Odoo books the variation of the stock like the import, see `_import_closing_stock`
                account_values[name]['account_stock_variation_id'] = self._get_stock_accounts()[1].id
            account_groups[name] = parent
            if account_type == 'asset_cash':
                liquidity_ledgers[name] = ledger

        if any(not account for account in mapped_accounts.values()):
            raise UserError(self.env._("Set the default receivable and payable accounts of the company before importing Tally ledgers."))
        group_accounts = self._get_group_accounts(set(account_groups.values()))
        for name, group in account_groups.items():
            account_values[name]['parent_id'] = group_accounts[group].id

        # The journals of the cash and bank ledgers are created below, with their type and bank account
        Account = self.env['account.account'].with_context(skip_auto_account_journal_creation=True)
        accounts = mapped_accounts | self._create_imported_records('ledger_account', Account, account_values)
        self._link_imported_records('ledger_account', mapped_accounts)
        # Tally doesn't validate the GSTIN
        partners = self._create_imported_records('ledger_partner', self.env['res.partner'].with_context(no_vat_validation=True), partner_values)
        journals = {}
        if liquidity_ledgers:
            journal_codes = []
            journal_values = {}
            for name, ledger in liquidity_ledgers.items():
                journal_type = 'cash' if groups[_text(ledger, 'PARENT')] == 'Cash-in-Hand' else 'bank'
                journal_values[name] = {
                    **self._get_journal_values(name, journal_type, company, journal_codes),
                    'default_account_id': accounts[name].id,
                }
                bank_account = self._get_bank_account(ledger) if journal_type == 'bank' else None
                # A bank account can only be the one of a journal
                if bank_account and bank_account.id not in {values.get('bank_account_id') for values in journal_values.values()}:
                    journal_values[name]['bank_account_id'] = bank_account.id
            journals = self._create_imported_records('ledger_journal', self.env['account.journal'], journal_values)

        opening_lines = []
        currencies = self.tally_masters['currencies']
        for ledger in ledgers:
            name = _name(ledger)
            bills = []
            for bill in ledger.iterfind('BILLALLOCATIONS.LIST'):
                if bill_name := _text(bill, 'NAME'):
                    bill_date = _text(bill, 'BILLDATE')
                    # Without date, the bill is found by the vouchers of any fiscal year, see '_import_vouchers'
                    fiscal_year = self._get_fiscal_year_label(_parse_date(bill_date)) if bill_date else ''
                    bills.append((
                        f"{fiscal_year}/{bill_name}",
                        *_parse_amounts(_text(bill, 'OPENINGBALANCE') or _text(bill, 'AMOUNT'))[:2],
                        _get_due_date(bill, _parse_date(bill_date)) if bill_date else None,
                    ))
            # The opening balance of a bank includes the transactions not cleared yet, see '_split_entry_by_clearing'
            opening_balance, opening_balance_currency, symbol = _parse_amounts(_text(ledger, 'OPENINGBALANCE'))
            currency = self._get_currency(symbol, currencies)
            for account, amount, amount_currency in self._split_entry_by_clearing(ledger, opening_balance, opening_balance_currency, accounts[name], journals.get(name)):
                opening_lines += self._get_lines(
                    amount=amount,
                    amount_currency=amount_currency,
                    currency=currency,
                    bills=bills if account == accounts[name] else [],
                    account=account,
                    partner=partners.get(name, self.env['res.partner']),
                    label=self.env._("Opening Balance"),
                )
        self._add_opening_lines(opening_lines)

    def _get_group_accounts(self, group_names):
        """ Return {group: account} for the groups of Tally and their parent groups, creating the missing accounts: the
        groups are the parent accounts of the accounts of their ledgers, e.g. 'Indirect Expenses' > 'Office Expenses'.
        """
        masters = self.tally_masters
        group_parents = masters['group_parents']
        groups = set()
        for name in group_names:
            while name in group_parents and name not in groups:
                groups.add(name)
                name = group_parents[name]
        accounts = self._get_imported_records('group_account', 'account.account', groups)
        missing = groups - accounts.keys()
        # The parents first, by level of the hierarchy. The groups under the predefined 'Primary' have no parent.
        while missing:
            level = {name for name in missing if group_parents[name] not in missing} or missing
            accounts |= self._create_imported_records('group_account', self.env['account.account'], {
                name: {
                    'name': name,
                    # Not a liquidity account with a journal, e.g. for the group of the bank accounts
                    'account_type': account_type if (account_type := TALLY_GROUP_ACCOUNT_TYPES[masters['groups'][name]]) != 'asset_cash' else 'asset_current',
                    'parent_id': accounts[group_parents[name]].id if group_parents[name] in accounts else False,
                    'company_ids': [Command.link(self.company_id.id)],
                }
                for name in level
            })
            missing -= level
        return accounts

    def _get_bank_account(self, ledger):
        """ Return the bank account of the company from the bank details of a ledger of a bank, if any. """
        company = self.company_id
        if not (account_number := _text(ledger, 'BANKDETAILS')):
            return self.env['res.partner.bank']
        bank_account = self.env['res.partner.bank']._find_or_create_bank_account(
            account_number,
            company.partner_id,
            company,
            allow_company_account_creation=True,
            extra_create_vals={
                'holder_name': _text(ledger, 'BANKACCHOLDERNAME') or company.partner_id.name,
                # The IFSC, used for the transfers within India
                'bank_bic': _text(ledger, 'IFSCODE') or _text(ledger, 'SWIFTCODE') or False,
            },
        )
        # E.g. the bank account of a journal created in Odoo
        return bank_account if not bank_account.journal_id else self.env['res.partner.bank']

    def _get_stock_accounts(self):
        """ Return the Opening Stock and Closing Stock accounts of the Indian chart of accounts, used for the stock of the
        ledgers under Stock-in-Hand, see `_import_closing_stock`.
        """
        ChartTemplate = self.env['account.chart.template'].with_company(self.company_id)
        opening_stock, closing_stock = (ChartTemplate.ref(xmlid, raise_if_not_found=False) for xmlid in ('p2121', 'p2123'))
        if not opening_stock or not closing_stock:
            raise UserError(self.env._(
                "The Opening Stock and Closing Stock accounts of the Indian chart of accounts are missing: they carry the "
                "stock of the ledgers under Stock-in-Hand of Tally. Restore them before importing.",
            ))
        return opening_stock, closing_stock

    def _import_opening_stock(self, stock_items):
        """ Add the opening value of the stock items to the opening balances. Tally values the stock of the balance
        sheet from the items when the accounts are integrated with the inventory, the default, else from the ledgers
        under Stock-in-Hand (exported before the items), see `_import_closing_stock`. The export has no flag telling
        them apart: the ledgers under Stock-in-Hand are taken as the sign that the accounts aren't integrated.

        The integrated stock at the end of the fiscal years isn't imported: Tally values it from the inventory when
        showing its reports, and no export has it. Either export the masters with 'Export Closing Balances as Opening'
        at the opening date and import the vouchers after it without import date, or book the variation of the stock
        of Tally's balance sheet at the end of each fiscal year, on the Closing Stock account.
        """
        if not stock_items or self.tally_masters['stock_ledgers']:
            return
        company = self.company_id
        imported = self._get_imported_records('stock_item', 'account.account', [_name(item) for item in stock_items])
        values = {
            _name(item): value
            for item in stock_items
            if _name(item) not in imported and not company.currency_id.is_zero(value := _parse_amount(_text(item, 'OPENINGVALUE')))
        }
        if not values:
            return
        account = company.account_stock_valuation_id or self.env['account.chart.template'].with_company(company).ref('p10031', raise_if_not_found=False)
        if not account:
            raise UserError(self.env._("Set the stock valuation account of the company before importing the opening stock of Tally."))
        self._add_opening_lines([{'account_id': account.id, 'partner_id': False, 'balance': -value} for value in values.values()])
        self._link_imported_records('stock_item', dict.fromkeys(values, account))

    def _import_units(self, units):
        """ Map the units of Tally to the units of measure of Odoo with the same unit quantity code (UQC) of the GST, else
        the same name, or create them. The compound units (e.g. a box of 10 numbers) are imported as simple units.
        """
        imported = self._get_imported_records('unit', 'uom.uom', [_name(unit) for unit in units])
        units = {_name(unit): unit for unit in units if _name(unit) not in imported}
        if not units:
            return
        Uom = self.env['uom.uom'].with_context(lang='en_US')
        uqcs = {name: _text(_get_latest(unit, 'REPORTINGUQCDETAILS.LIST'), 'REPORTINGUQCNAME') for name, unit in units.items()}
        uoms_by_uqc = {}
        # 'OTH-OTHERS' is the code of the units without their own code
        for uom in Uom.search([('l10n_in_code', 'in', list(set(uqcs.values()) - {'', 'OTH-OTHERS'}))]):
            uoms_by_uqc.setdefault(uom.l10n_in_code, uom)
        uoms_by_name = {}
        for uom in Uom.search([]):
            uoms_by_name.setdefault(uom.name.lower(), uom)
        # Tally names the units by their symbol (e.g. 'Kgs'), with a formal name (e.g. 'Kilograms')
        linked_uoms = {
            name: uom
            for name, unit in units.items()
            if (uom := uoms_by_uqc.get(uqcs[name]) or uoms_by_name.get(name.lower()) or uoms_by_name.get(_text(unit, 'ORIGINALNAME').lower()))
        }
        self._link_imported_records('unit', linked_uoms)
        self._create_imported_records('unit', self.env['uom.uom'], {
            name: {'name': name, 'l10n_in_code': uqcs[name] or False}
            for name in units
            if name not in linked_uoms
        })

    def _import_stock_groups(self, stock_groups):
        """ Import the stock groups as product categories, with their hierarchy. """
        parents = {_name(group): _text(group, 'PARENT') for group in stock_groups}
        categories = self._get_imported_records('stock_group', 'product.category', {*parents, *parents.values()})
        missing = {name: parent for name, parent in parents.items() if name not in categories}
        # The parents first, by level of the hierarchy. The groups under the predefined 'Primary' have no parent.
        while missing:
            level = {name: parent for name, parent in missing.items() if parent not in missing} or missing
            categories |= self._create_imported_records('stock_group', self.env['product.category'], {
                name: {'name': name, 'parent_id': categories[parent].id if parent in categories else False}
                for name, parent in level.items()
            })
            missing = {name: parent for name, parent in missing.items() if name not in level}

    def _import_stock_items(self, stock_items):
        """ Import the stock items as products, with their part number, unit, category, HSN/SAC, price, cost and GST
        rates. Without GST rates on the item nor on its stock groups, the products have the default taxes of the company,
        like the rates of the company apply in Tally.
        """
        imported = self._get_imported_records('stock_item_product', 'product.product', [_name(item) for item in stock_items])
        stock_items = [item for item in stock_items if _name(item) not in imported]
        if not stock_items:
            return
        units = self._get_imported_records('unit', 'uom.uom', {_text(item, 'BASEUNITS') for item in stock_items})
        categories = self._get_imported_records('stock_group', 'product.category', {_text(item, 'PARENT') for item in stock_items})
        hsn_codes = self.tally_masters['hsn_codes']
        gst_rates = self.tally_masters['gst_rates']
        product_values = {}
        for item in stock_items:
            name = _name(item)
            is_service = _text(item, 'GSTTYPEOFSUPPLY') == 'Services'
            values = product_values[name] = {
                'name': name,
                # The first part number of the item
                'default_code': _text(item, 'MAILINGNAME.LIST/MAILINGNAME') or False,
                'description_sale': _text(item, 'DESCRIPTION') or False,
                'type': 'service' if is_service else 'consu',
                'is_storable': not is_service,
                'l10n_in_hsn_code': hsn_codes.get(f'STOCKITEM/{name}') or False,
                'company_id': self.company_id.id,
            }
            if unit := units.get(_text(item, 'BASEUNITS')):
                values['uom_id'] = unit.id
            if category := categories.get(_text(item, 'PARENT')):
                values['categ_id'] = category.id
            # The standard selling price of the item, by date
            if price := _parse_quantity(_text(_get_latest(item, 'STANDARDPRICELIST.LIST', 'DATE'), 'RATE')):
                values['list_price'] = price
            # The cost at which Tally values the stock: the standard cost for the items valued at standard cost. Tally
            # values the others from the opening stock and the inwards of the vouchers (e.g. at average cost): the
            # cost of the opening stock, else the standard cost.
            cost = _parse_quantity(_text(_get_latest(item, 'STANDARDCOSTLIST.LIST', 'DATE'), 'RATE'))
            if _text(item, 'COSTINGMETHOD') != 'Std. Cost' and (opening_quantity := _parse_quantity(_text(item, 'OPENINGBALANCE'))) > 0:
                cost = -_parse_amount(_text(item, 'OPENINGVALUE')) / opening_quantity
            if cost:
                values['standard_price'] = cost
            if item_gst_rates := gst_rates.get(f'STOCKITEM/{name}'):
                values['taxes_id'] = [Command.set(self._get_product_taxes(item_gst_rates, 'sale').ids)]
                values['supplier_taxes_id'] = [Command.set(self._get_product_taxes(item_gst_rates, 'purchase').ids)]
        self._create_imported_records('stock_item_product', self.env['product.product'], product_values)

    def _get_product_taxes(self, gst_rates, side):
        """ Return the taxes of a product from the GST rates of its stock item: the taxes within the state, like the
        default taxes of the Indian chart of accounts, the fiscal positions give the taxes between states.

        :param gst_rates: {'taxability': taxability, 'rates': {duty head: rate}}
        """
        if (taxability := gst_rates['taxability']) in GST_ZERO_TAX_PREFIXES:
            ChartTemplate = self.env['account.chart.template'].with_company(self.company_id)
            return ChartTemplate.ref(f"{GST_ZERO_TAX_PREFIXES[taxability]}_{side}", raise_if_not_found=False) or self.env['account.tax']
        rates = gst_rates['rates']
        rate = rates.get('cgst', 0.0) + rates.get('sgst', 0.0) or rates.get('igst', 0.0)
        return self._get_gst_tax('sgst', side, rate, create=True) if rate else self.env['account.tax']

    def _import_cost_centres(self, categories, cost_centres):
        """ Import the cost categories as analytic plans and their cost centres as analytic accounts. The primary cost
        category, the only one unless Tally maintains several, is the default plan of Odoo.
        """
        Plan = self.env['account.analytic.plan']
        category_names = {_name(category) for category in categories}
        category_names |= {_text(cost_centre, 'CATEGORY') or PRIMARY_COST_CATEGORY for cost_centre in cost_centres}
        plans = self._get_imported_records('cost_category', 'account.analytic.plan', category_names)
        if missing_names := category_names - plans.keys():
            # The plans are shared by the companies: the plan of the same name is used, e.g. imported for another company
            project_plan, _other_plans = Plan._get_all_plans()
            existing_plans = {plan.name: plan for plan in Plan.search([('name', 'in', list(missing_names)), ('parent_id', '=', False)])}
            if PRIMARY_COST_CATEGORY in missing_names:
                existing_plans[PRIMARY_COST_CATEGORY] = project_plan
            linked_plans = {name: plan for name, plan in existing_plans.items() if name in missing_names}
            self._link_imported_records('cost_category', linked_plans)
            plans |= linked_plans
            plans |= self._create_imported_records('cost_category', Plan, {name: {'name': name} for name in missing_names - linked_plans.keys()})

        imported = self._get_imported_records('cost_centre', 'account.analytic.account', [_name(cost_centre) for cost_centre in cost_centres])
        self._create_imported_records('cost_centre', self.env['account.analytic.account'], {
            _name(cost_centre): {
                'name': _name(cost_centre),
                'plan_id': plans[_text(cost_centre, 'CATEGORY') or PRIMARY_COST_CATEGORY].id,
                'company_id': self.company_id.id,
            }
            for cost_centre in cost_centres
            if _name(cost_centre) not in imported
        })

    def _get_partner_values(self, ledger, account_type, countries):
        # TallyPrime keeps the address and GST details by date, Tally.ERP 9 on the ledger itself
        mailing = _get_latest(ledger, 'LEDMAILINGDETAILS.LIST')
        gst_registration = _get_latest(ledger, 'LEDGSTREGDETAILS.LIST')
        address_holder = ledger if mailing is None else mailing
        address = [line.text.strip() for line in address_holder.iterfind('ADDRESS.LIST/ADDRESS') if line.text and line.text.strip()]
        country_name = _text(mailing, 'COUNTRY') or _text(ledger, 'COUNTRYNAME') or _text(ledger, 'COUNTRYOFRESIDENCE')
        state_name = _text(mailing, 'STATE') or _text(ledger, 'LEDSTATENAME')
        country = countries.get(country_name.lower())
        state = country and _get_state(country, state_name)
        gstin = _text(gst_registration, 'GSTIN') or _text(ledger, 'PARTYGSTIN')
        if not state and gstin[:2].isdigit() and (not country or country.code == 'IN'):
            # The first 2 digits of a GSTIN are the code of the state, the place of supply of the GST returns
            india = self.env.ref('base.in')
            state = india.state_ids.filtered(lambda state: state.l10n_in_tin == gstin[:2])[:1] or None
            country = country or (state and india)
        registration_type = _text(gst_registration, 'GSTREGISTRATIONTYPE') or _text(ledger, 'GSTREGISTRATIONTYPE')
        # A country unknown to Odoo isn't India either
        if (country and country.code != 'IN') or (country_name and not country):
            gst_treatment = 'overseas'
        else:
            gst_treatment = TALLY_GST_TREATMENTS.get(registration_type) or (gstin and 'regular')
            if gst_treatment in GST_REGISTERED_TREATMENTS and not gstin:
                gst_treatment = 'unregistered'
        # With a GSTIN, l10n_in sets the PAN of the GSTIN
        pan_number = _text(ledger, 'INCOMETAXNUMBER').upper()
        pan_entity = self.env['l10n_in.pan.entity']
        if pan_number and not gstin and pan.is_valid(pan_number):
            pan_entity = pan_entity.search([('name', '=', pan_number)], limit=1) or pan_entity.create({'name': pan_number})
        return {
            'name': _name(ledger),
            'company_id': self.company_id.id,
            'customer_rank' if account_type == 'asset_receivable' else 'supplier_rank': 1,
            'street': address[0] if address else False,
            'street2': ', '.join(address[1:]) or False,
            'zip': _text(mailing, 'PINCODE') or _text(ledger, 'PINCODE') or False,
            'state_id': state.id if state else False,
            'country_id': country.id if country else False,
            'vat': gstin or False,
            'l10n_in_gst_treatment': gst_treatment or False,
            'l10n_in_pan_entity_id': pan_entity.id,
            'email': _text(ledger, 'EMAIL') or False,
            'phone': _text(ledger, 'LEDGERPHONE') or _text(ledger, 'LEDGERMOBILE') or False,
        }

    def _get_opening_move(self):
        return self._get_imported_records('opening', 'account.move', ['move']).get('move')

    def _set_opening_date(self, move, date):
        move.date = date
        if self.company_id.account_opening_move_id == move:
            self.company_id.account_opening_date = date + timedelta(days=1)

    def _add_opening_lines(self, lines):
        """ Add balances to the opening move, by account, partner, bill and currency. The move is balanced on the
        unaffected earnings account, like Tally's "Difference in opening balances".
        """
        company = self.company_id
        currency = company.currency_id
        balances = defaultdict(float)
        amounts_currency = defaultdict(float)
        due_dates = {}
        for line in lines:
            key = (line['account_id'], line['partner_id'], line.get('matching_number') or False, line.get('currency_id') or currency.id)
            balances[key] += line['balance']
            amounts_currency[key] += line.get('amount_currency', line['balance'])
            if line.get('date_maturity'):
                due_dates[key] = line['date_maturity']
        if not balances:
            return
        total = sum(balances.values())
        label = self.env._("Opening Balance")
        line_currencies = {currency_id: self.env['res.currency'].browse(currency_id) for *_key, currency_id in balances}

        def is_zero(key, balance, amount_currency):
            return currency.is_zero(balance) and line_currencies[key[3]].is_zero(amount_currency)

        def get_line_values(key):
            account_id, partner_id, matching_number, currency_id = key
            return {
                'name': label,
                'account_id': account_id,
                'partner_id': partner_id,
                'matching_number': matching_number,
                'currency_id': currency_id,
                'balance': balances[key],
                'amount_currency': amounts_currency[key],
                'date_maturity': due_dates.get(key, False),
            }

        move = self._get_opening_move()
        if move and move.state == 'posted':
            # E.g. the opening balances of new ledgers, after the ones of an earlier import were posted
            if move.line_ids.matched_debit_ids or move.line_ids.matched_credit_ids:
                raise UserError(self.env._(
                    "The opening balances were posted by an earlier import (%s), and their bills are reconciled: the opening "
                    "balances of this import can't be added to them.",
                    move.name,
                ))
            move.button_draft()
        if not move:
            balancing_label = self.env._("Automatic Balancing Line")
            move = self._create_imported_records('opening', self.env['account.move'], {'move': {
                **company._get_default_opening_move_values(),
                # Before the first voucher when importing all the vouchers, see '_import_vouchers'
                'date': self.date_from - timedelta(days=1) if self.date_from else fields.Date.context_today(self),
                'line_ids': [
                    *(Command.create(get_line_values(key)) for key, balance in balances.items() if not is_zero(key, balance, amounts_currency[key])),
                    Command.create({
                        'name': balancing_label,
                        'account_id': company.get_unaffected_earnings_account().id,
                        'balance': -total,
                    }),
                ],
            }})['move']
            balancing_line = move.line_ids.filtered(lambda line: line.name == balancing_label)
            self._link_imported_records('opening', {'balancing_line': balancing_line})
            if not company.account_opening_move_id:
                company.account_opening_move_id = move
                self._set_opening_date(move, move.date)
            return

        balancing_line = self._get_imported_records('opening', 'account.move.line', ['balancing_line'])['balancing_line']
        existing_lines = {
            (line.account_id.id, line.partner_id.id, line.matching_number or False, line.currency_id.id): line
            for line in move.line_ids - balancing_line
        }
        commands = []
        for key, balance in balances.items():
            if line := existing_lines.get(key):
                new_balance = currency.round(line.balance + balance)
                new_amount_currency = line_currencies[key[3]].round(line.amount_currency + amounts_currency[key])
                if is_zero(key, new_balance, new_amount_currency):
                    commands.append(Command.delete(line.id))
                else:
                    commands.append(Command.update(line.id, {
                        'balance': new_balance,
                        'amount_currency': new_amount_currency,
                        **({'date_maturity': due_dates[key]} if key in due_dates else {}),
                    }))
            elif not is_zero(key, balance, amounts_currency[key]):
                commands.append(Command.create(get_line_values(key)))
        if not currency.is_zero(total):
            new_balance = currency.round(balancing_line.balance - total)
            commands.append(Command.update(balancing_line.id, {'balance': new_balance, 'amount_currency': new_balance}))
        move.write({'line_ids': commands})

    # -------------------------------------------------------------------------
    # Vouchers
    # -------------------------------------------------------------------------

    def _import_vouchers(self, vouchers):
        # Reading the masters copies them
        masters = self.tally_masters
        voucher_types = masters['voucher_types']
        india = self.env.ref('base.in')
        vouchers_by_guid = {}
        for voucher in vouchers:
            if _is_set(voucher, 'ISCANCELLED') or _is_set(voucher, 'ISOPTIONAL') or _is_set(voucher, 'ISDELETED'):
                continue
            voucher_type = _text(voucher, 'VOUCHERTYPENAME') or (voucher.get('VCHTYPE') or '').strip()
            if voucher_type not in voucher_types:
                # The masters are only read in the import that sends them
                raise UserError(self.env._(
                    "The voucher type %s is not in the masters. Select the export of the masters with the transactions, "
                    "even if the masters were already imported: the import reads their voucher types, groups and GST rates.",
                    voucher_type,
                ))
            # Without amounts (e.g. a payment saved empty in Tally), a voucher has no journal items: Odoo can't post it
            if voucher_types[voucher_type] in TALLY_VOUCHER_JOURNAL_TYPES and any(
                _parse_amount(_text(entry, 'AMOUNT')) for entry in self._get_voucher_entries(voucher)
            ):
                vouchers_by_guid[_text(voucher, 'GUID') or voucher.get('REMOTEID')] = (voucher, voucher_type)
        for guid in self._get_imported_records('voucher', 'account.move', vouchers_by_guid):
            del vouchers_by_guid[guid]
        if not vouchers_by_guid:
            return

        xml_entries_by_guid = {guid: self._get_voucher_entries(voucher) for guid, (voucher, _voucher_type) in vouchers_by_guid.items()}
        ledger_names = {_text(entry, 'LEDGERNAME') for entries in xml_entries_by_guid.values() for entry in entries}
        accounts = self._get_imported_records('ledger_account', 'account.account', ledger_names)
        if unknown_ledgers := ledger_names - accounts.keys():
            raise UserError(self.env._(
                "The following ledgers are unknown, import the masters before the transactions:\n%s",
                "\n".join(sorted(unknown_ledgers)),
            ))
        partners = self._get_imported_records('ledger_partner', 'res.partner', ledger_names)
        bank_journals = {
            name: journal
            for name, journal in self._get_imported_records('ledger_journal', 'account.journal', ledger_names).items()
            if journal.type == 'bank'
        }
        cost_centre_names = {
            name
            for entries in xml_entries_by_guid.values()
            for entry in entries
            for allocation in entry.iterfind('CATEGORYALLOCATIONS.LIST/COSTCENTREALLOCATIONS.LIST')
            if (name := _text(allocation, 'NAME'))
        }
        analytic_accounts = self._get_imported_records('cost_centre', 'account.analytic.account', cost_centre_names)
        if unknown_cost_centres := cost_centre_names - analytic_accounts.keys():
            raise UserError(self.env._(
                "The following cost centres are unknown, import the masters before the transactions:\n%s",
                "\n".join(sorted(unknown_cost_centres)),
            ))
        item_names = {
            name
            for voucher, _voucher_type in vouchers_by_guid.values()
            for item_name in voucher.iter('STOCKITEMNAME')
            if (name := (item_name.text or '').strip())
        }
        products = self._get_imported_records('stock_item_product', 'product.product', item_names)
        if unknown_items := item_names - products.keys():
            raise UserError(self.env._(
                "The following stock items are unknown, import the masters before the transactions:\n%s",
                "\n".join(sorted(unknown_items)),
            ))
        currency = self.company_id.currency_id
        dates = {guid: _parse_date(_text(voucher, 'DATE')) for guid, (voucher, _voucher_type) in vouchers_by_guid.items()}
        fiscal_years = {guid: self._get_fiscal_year_label(date) for guid, date in dates.items()}

        # The vouchers are in the company or the branch of their GST registration, the ones before the import date in
        # the opening balances of the company
        registrations = {
            guid: _get_gst_registration(voucher)
            for guid, (voucher, _voucher_type) in vouchers_by_guid.items()
            if not self.date_from or dates[guid] >= self.date_from
        }
        registration_companies = self._get_registration_companies({gstin: name for gstin, name in registrations.values() if gstin})
        # The new branches aren't selected in the company switcher
        self = self._with_import_companies()  # noqa: PLW0642
        companies = {guid: registration_companies.get(gstin, self.company_id) for guid, (gstin, _name) in registrations.items()}
        entries_by_guid = {
            guid: [
                {
                    'ledger': ledger_name,
                    'gst_details': gst_details,
                    'product': products.get(_text(gst_details, 'STOCKITEMNAME'), self.env['product.product']),
                    'amount': amount,
                    'amount_currency': amount_currency,
                    'currency': entry_currency,
                    'bills': [
                        (
                            _text(bill, 'NAME'),
                            _text(bill, 'BILLTYPE'),
                            *_parse_amounts(_text(bill, 'AMOUNT'))[:2],
                            # The credit period of a bill is set when creating it
                            _get_due_date(bill, dates[guid]) if _text(bill, 'BILLTYPE') == 'New Ref' else None,
                        )
                        for bill in entry.iterfind('BILLALLOCATIONS.LIST')
                        if _text(bill, 'BILLTYPE') in MATCHED_BILL_TYPES and _text(bill, 'NAME')
                    ] if account == accounts[ledger_name] else [],  # Not on the outstanding account of a bank
                    'account': account,
                    'partner': partners.get(ledger_name, self.env['res.partner']),
                    'analytic_distribution': self._get_analytic_distribution(entry, analytic_accounts),
                }
                for entry in entries
                for ledger_name, entry_currency in [(_text(entry, 'LEDGERNAME'), self._get_currency(_parse_amounts(_text(entry, 'AMOUNT'))[2], masters['currencies']))]
                for gst_details, item_amount, item_amount_currency in self._split_entry_by_item(entry)
                for account, amount, amount_currency in self._split_entry_by_clearing(
                    entry, item_amount, item_amount_currency, accounts[ledger_name], bank_journals.get(ledger_name),
                )
            ]
            for guid, entries in xml_entries_by_guid.items()
        }

        # A 'New Ref' or an 'Advance' creates a bill in the fiscal year of the voucher, an 'Agst Ref' settles the
        # latest bill with this name: Tally doesn't export the date of the settled bill.
        bill_fiscal_years = self._get_imported_bills(entries_by_guid)
        for guid, entries in entries_by_guid.items():
            for entry in entries:
                entry['bill_refs'] = []
                for bill_name, bill_type, bill_amount, bill_amount_currency, due_date in entry['bills']:
                    fiscal_year = fiscal_years[guid]
                    known_fiscal_years = bill_fiscal_years[_get_bill_holder(entry['partner'], entry['account']), bill_name]
                    if bill_type == 'Agst Ref':
                        fiscal_year = max((year for year in known_fiscal_years if year <= fiscal_year), default=fiscal_year)
                    known_fiscal_years.add(fiscal_year)
                    entry['bill_refs'].append((f"{fiscal_year}/{bill_name}", bill_amount, bill_amount_currency, due_date))

        # Tally restarts the voucher numbers every fiscal year, and allows duplicated numbers
        def get_guid_suffix(guid):
            return guid.rpartition('-')[2].lstrip('0')

        names = {
            guid: f"{fiscal_years[guid]}/{_text(voucher, 'VOUCHERNUMBER') or f'({get_guid_suffix(guid)})'}"
            for guid, (voucher, _voucher_type) in vouchers_by_guid.items()
        }
        journals = self._get_voucher_type_journals({(company, vouchers_by_guid[guid][1]) for guid, company in companies.items()})
        used_names = {
            (move.journal_id.id, move.name)
            for move in self.env['account.move'].search_fetch(
                [('journal_id', 'in', [journal.id for journal in journals.values()]), ('name', 'in', list(names.values()))],
                ['journal_id', 'name'],
            )
        }

        # The entries are on the accounts of their ledgers, e.g. a receipt from a ledger of Sundry Creditors is on the
        # payable account, even for a sale on the receivable account: see '_transfer_bills_between_accounts'
        def get_entry_lines(entries, label):
            return [
                line
                for entry in entries
                for line in self._get_lines(
                    entry['amount'], entry['amount_currency'], entry['currency'], entry['bill_refs'], entry['account'], entry['partner'], label, entry['analytic_distribution'],
                )
            ]

        move_values = {}
        einvoices = {}
        review_reasons = defaultdict(list)
        opening_lines = []
        opening_guids = []
        if self.date_from:
            opening_fiscal_year_start = self.company_id.compute_fiscalyear_dates(self.date_from - timedelta(days=1))['date_from']
            unaffected_earnings_account = self.company_id.get_unaffected_earnings_account()
        for guid, (voucher, voucher_type) in vouchers_by_guid.items():
            entries = entries_by_guid[guid]
            if not currency.is_zero(sum(entry['amount'] for entry in entries)):
                raise UserError(self.env._("The %(voucher_type)s voucher %(name)s is not balanced.", voucher_type=voucher_type, name=names[guid]))
            if self.date_from and dates[guid] < self.date_from:
                if dates[guid] < opening_fiscal_year_start:
                    # Tally starts the income and expense ledgers at zero every fiscal year: the ones of the previous
                    # fiscal years are in the earnings
                    entries = [
                        {**entry, 'account': unaffected_earnings_account}
                        if not entry['account'].include_initial_balance and not entry['bill_refs'] else entry
                        for entry in entries
                    ]
                opening_lines += get_entry_lines(entries, self.env._("Opening Balance"))
                opening_guids.append(guid)
                continue

            journal = journals[companies[guid], voucher_type]
            name = names[guid]
            if (journal.id, name) in used_names:
                name = f"{name} ({get_guid_suffix(guid)})"
            used_names.add((journal.id, name))
            narration = _text(voucher, 'NARRATION')
            values = move_values[guid] = {
                'journal_id': journal.id,
                'date': dates[guid],
                'name': name,
                'ref': _text(voucher, 'REFERENCE') or False,
                'narration': plaintext2html(narration) if narration else False,
                'partner_id': partners.get(_text(voucher, 'PARTYLEDGERNAME'), self.env['res.partner']).id,
            }
            if _is_set(voucher, 'VCHGSTSTATUSISUNCERTAIN'):
                review_reasons[guid].append(self.env._(
                    "Tally marks the GST of this voucher as uncertain: its GST details are incomplete or don't match, so "
                    "Tally leaves it out of the GST returns until they are corrected.",
                ))
                values['review_state'] = 'todo'
            side = TALLY_INVOICE_SIDES.get(voucher_types[voucher_type])
            if side and any(entry['partner'] for entry in entries):
                # The date of a bill is the date of the invoice of the supplier, used to match the GST returns
                reference_date = _text(voucher, 'REFERENCEDATE')
                invoice_date = _parse_date(reference_date) if side == 'purchase' and reference_date else dates[guid]
                try:
                    invoice_reasons, invoice_values = self._get_invoice_values(entries, side, invoice_date, masters)
                except TallyInvoiceError as error:
                    review_reasons[guid].append(self.env._("Imported as a journal entry instead of an invoice: %s", error.args[0]))
                    values['review_state'] = 'todo'
                else:
                    values.update(invoice_values)
                    if einvoice := _get_einvoice(voucher):
                        if 'l10n_in_irn_number' in self.env['account.move']._fields:
                            values['l10n_in_irn_number'] = einvoice['Irn'].lower()
                        if side == 'sale' and 'l10n_in_edi_status' in self.env['account.move']._fields:
                            values['l10n_in_edi_status'] = 'sent'
                            einvoices[guid] = einvoice
                    # Without it, l10n_in takes the state of the party for a sale, the one of the company for a
                    # purchase. Not for a foreign party: the returns need the foreign country of l10n_in.
                    place_of_supply = _get_state(india, _text(voucher, 'PLACEOFSUPPLY'))
                    if place_of_supply and self.env['res.partner'].browse(invoice_values['partner_id']).country_id in (india, self.env['res.country']):
                        values['l10n_in_state_id'] = place_of_supply.id
                    if invoice_reasons:
                        review_reasons[guid] += invoice_reasons
                        values['review_state'] = 'todo'
                    continue
            values['move_type'] = 'entry'
            values['line_ids'] = [Command.create(line) for line in get_entry_lines(entries, narration)]

        # The vouchers before the import date are in the opening balances, with the bills still open
        if opening_guids:
            self._add_opening_lines(opening_lines)
            opening_move = self._get_opening_move()
            self._link_imported_records('voucher', dict.fromkeys(opening_guids, opening_move))

        # The invoices are created with all their lines, as in Tally: one receivable/payable line by bill
        moves = self._create_imported_records('voucher', self.env['account.move'].with_context(skip_invoice_sync=True, skip_invoice_line_sync=True), move_values)
        for guid, reasons in review_reasons.items():
            for reason in reasons:
                moves[guid].message_post(body=reason)
        # As l10n_in_edi stores the response of the Invoice Registration Portal
        self.env['ir.attachment'].create([
            {
                'name': f"{moves[guid].name.replace('/', '_')}_einvoice.json",
                'raw': json.dumps(einvoice).encode(),
                'res_model': 'account.move',
                'res_field': 'l10n_in_edi_attachment_file',
                'res_id': moves[guid].id,
                'mimetype': 'application/json',
                'company_id': moves[guid].company_id.id,
            }
            for guid, einvoice in einvoices.items()
        ])
        # Done by the synchronization of the invoices otherwise
        invoices = self.env['account.move'].concat(move for move in moves.values() if move.is_invoice())
        invoices.line_ids.with_context(
            skip_invoice_sync=True,
            skip_invoice_line_sync=True,
            tracking_disable=True,
        )._set_l10n_in_gstr_section(self.env['account.move.line']._get_l10n_in_tax_tag_ids())

        # The opening balances are the day before the import date, else before the first voucher, e.g. after importing
        # the masters alone. Once posted, they keep their date (and their name).
        opening_move = self._get_opening_move()
        first_date = min((values['date'] for values in move_values.values()), default=None)
        if opening_move and not opening_move.posted_before:
            if self.date_from:
                opening_date = self.date_from - timedelta(days=1)
            elif first_date and first_date <= opening_move.date:
                opening_date = first_date - timedelta(days=1)
            else:
                opening_date = opening_move.date
            if opening_move.date != opening_date:
                self._set_opening_date(opening_move, opening_date)
        elif opening_move and first_date and first_date <= opening_move.date:
            raise UserError(self.env._(
                "The opening balances were posted on %(date)s by an earlier import (%(move)s), but this import has vouchers "
                "until that date: import them with %(next_date)s as import date, to add them to the opening balances.",
                date=format_date(self.env, opening_move.date),
                move=opening_move.name,
                next_date=format_date(self.env, opening_move.date + timedelta(days=1)),
            ))

    def _get_imported_bills(self, entries_by_guid):
        """ Return the bills already imported for the parties (or bill-wise ledgers) of the entries:
        {(bill holder, bill name): {fiscal years}}, see `_get_bill_holder`.
        """
        bill_entries = [entry for entries in entries_by_guid.values() for entry in entries if entry['bills']]
        bill_fiscal_years = defaultdict(set)
        if not bill_entries:
            return bill_fiscal_years
        lines = self.env['account.move.line'].search_fetch(
            [
                ('company_id', 'child_of', self.company_id.id),
                ('matching_number', '=like', 'I%'),
                '|',
                ('partner_id', 'in', list({entry['partner'].id for entry in bill_entries if entry['partner']})),
                '&',
                ('partner_id', '=', False),
                ('account_id', 'in', list({entry['account'].id for entry in bill_entries if not entry['partner']})),
            ],
            ['matching_number'],
        )
        for line in lines:
            if match := BILL_MATCHING_NUMBER_RE.match(line.matching_number):
                bill_fiscal_years[match[1], match[3]].add(match[2])
        return bill_fiscal_years

    def _get_invoice_values(self, entries, side, date, masters):
        """ Return the values of the invoice of a Sales, Purchase, Credit Note or Debit Note voucher.
        The lines get the GST taxes of Odoo matching the GST rates of Tally, while keeping the amounts of Tally.

        :param entries: the entries of the voucher (see '_import_vouchers')
        :param side: 'sale' or 'purchase'
        :param masters: the masters of the import, see `tally_masters`
        :return: (reasons to review the invoice, values of the invoice)
        :raise TallyInvoiceError: if the voucher can't be imported as an invoice
        """
        AccountTax = self.env['account.tax']
        ChartTemplate = self.env['account.chart.template'].with_company(self.company_id)
        company = self.company_id
        currency = company.currency_id
        gst_ledgers = masters['gst_ledgers']
        hsn_codes = masters['hsn_codes']
        gst_rates = masters['gst_rates']

        party_entries = [entry for entry in entries if entry['partner']]
        tax_entries = [entry for entry in entries if entry['ledger'] in gst_ledgers and not currency.is_zero(entry['amount'])]
        base_entries = [entry for entry in entries if not entry['partner'] and entry['ledger'] not in gst_ledgers]
        if len({entry['partner'] for entry in party_entries}) > 1:
            raise TallyInvoiceError(self.env._("The voucher has several parties."))
        # Tally can use a debit note for a sale, e.g. a price increase, or a credit note for a purchase, while their
        # journal is of the side of their voucher type
        natures = {nature for entry in base_entries if (nature := _text(entry['gst_details'], 'GSTOVRDNSTOREDNATURE'))}
        if natures and all(bool(GST_PURCHASE_NATURE_RE.search(nature)) == (side == 'sale') for nature in natures):
            raise TallyInvoiceError(self.env._(
                "Its GST nature (%(natures)s) is the one of a %(side)s, unlike its voucher type, e.g. a debit note for a "
                "price increase of a sale.",
                natures=", ".join(sorted(natures)),
                side=self.env._("purchase") if side == 'sale' else self.env._("sale"),
            ))
        # The invoice is in the currency of the party, e.g. in USD for an export, its other amounts are converted at the
        # rate of the party when they are in company currency (e.g. the GST)
        invoice_currency = party_entries[0]['currency']
        if any(entry['currency'] not in (invoice_currency, currency) for entry in entries):
            raise TallyInvoiceError(self.env._("The voucher has amounts in a foreign currency other than the one of its party."))
        party_amount = sum(entry['amount'] for entry in party_entries)
        # The amount in the currency of the invoice for 1 in company currency
        currency_rate = sum(entry['amount_currency'] for entry in party_entries) / party_amount if invoice_currency != currency and party_amount else 1.0

        def get_amount_currency(entry):
            return entry['amount_currency'] if entry['currency'] == invoice_currency else invoice_currency.round(entry['amount'] * currency_rate)

        partner = party_entries[0]['partner'].with_company(company)
        # Tally allows e.g. a sale to a ledger of Sundry Creditors, but an invoice needs a receivable account
        if side == 'sale':
            party_account_type, party_account = 'asset_receivable', partner.property_account_receivable_id
        else:
            party_account_type, party_account = 'liability_payable', partner.property_account_payable_id
        party_entries = [
            entry if entry['account'].account_type == party_account_type else {**entry, 'account': party_account}
            for entry in party_entries
        ]
        party_balance = -sum(entry['amount'] for entry in party_entries)
        if side == 'sale':
            move_type = 'out_invoice' if party_balance >= 0 else 'out_refund'
        else:
            move_type = 'in_invoice' if party_balance <= 0 else 'in_refund'
        # The sign of the balance of the base lines
        sign = -1 if move_type in ('out_invoice', 'in_refund') else 1

        # GST regime of the voucher: IGST between states, CGST + SGST within a state
        duty_heads = {gst_ledgers[entry['ledger']] for entry in tax_entries}
        if 'cess' in duty_heads:
            raise TallyInvoiceError(self.env._("The cess on GST is not supported."))
        if 'igst' in duty_heads and duty_heads & {'cgst', 'sgst'}:
            raise TallyInvoiceError(self.env._("The voucher has both IGST and CGST/SGST."))
        regime = 'igst' if 'igst' in duty_heads else 'sgst' if duty_heads else None

        # Odoo tax of each base line, from the taxability and the GST rates of Tally
        taxes = [self.env['account.tax']] * len(base_entries)
        rates = {}
        for index, entry in enumerate(base_entries):
            gst_details = entry['gst_details']
            # Without GST details on the voucher, Tally uses the ones of the masters
            master_rates = _get_master_value(gst_rates, entry) or {}
            taxability = _text(gst_details, 'GSTOVRDNTAXABILITY') or master_rates.get('taxability')
            rate_by_duty_head = _get_gst_rates(gst_details) or master_rates.get('rates', {})
            if side == 'sale' and (suffix := GST_LUT_TAX_SUFFIXES.get(_text(gst_details, 'GSTOVRDNSTOREDNATURE'))):
                # Tally marks these supplies exempt, Odoo reports them with the rate of their IGST, 0% if unknown
                taxes[index] = self._get_gst_tax('igst', side, rate_by_duty_head.get('igst', 0.0), create=True, suffix=suffix)
            elif taxability in GST_ZERO_TAX_PREFIXES:
                tax_xmlid = f"{GST_ZERO_TAX_PREFIXES[taxability]}_{side}"
                taxes[index] = ChartTemplate.ref(tax_xmlid, raise_if_not_found=False)
                if not taxes[index]:
                    raise TallyInvoiceError(self.env._("There is no tax %s in Odoo.", tax_xmlid))
            # Tally exports empty rate details on every entry, e.g. on the round off: they don't set a rate of 0
            elif regime and (rate_by_duty_head or any(_text(rate, 'GSTRATEDUTYHEAD') for rate in gst_details.iterfind('RATEDETAILS.LIST'))):
                rates[index] = rate_by_duty_head.get('igst', 0.0) if regime == 'igst' else rate_by_duty_head.get('cgst', 0.0) + rate_by_duty_head.get('sgst', 0.0)
        # The taxes of the rates set in Tally are created if missing, not the ones of rates deduced from the amounts
        create_taxes = any(rates.values())
        if create_taxes:
            # The lines without rate along lines with a rate (e.g. a round off) aren't taxed: if Tally has GST on them,
            # the GST of the voucher doesn't match the one of its lines, see below
            rates = {index: rate for index, rate in rates.items() if rate}
        else:
            # Without rate on the voucher nor on the masters (e.g. on the company, not exported), the rate is deduced
            # from the amounts
            base_amount = sum(base_entries[index]['amount'] for index in rates)
            tax_amount = sum(entry['amount'] for entry in tax_entries)
            rate = round(tax_amount / base_amount * 100.0, 2) if base_amount else 0.0
            if rates and not self._get_gst_tax(regime, side, rate, create=False):
                raise TallyInvoiceError(self.env._(
                    "The lines of the voucher don't have a GST rate in Tally, and its GST (%(tax_amount)s) is %(rate)s%% of "
                    "their amount (%(base_amount)s): there is no such tax in Odoo.",
                    tax_amount=currency.format(abs(tax_amount)),
                    rate=f"{rate:g}",
                    base_amount=currency.format(abs(base_amount)),
                ))
            rates = dict.fromkeys(rates, rate)
        for index, rate in rates.items():
            taxes[index] = self._get_gst_tax(regime, side, rate, create_taxes)

        base_lines = []
        base_amounts_currency = [get_amount_currency(entry) for entry in base_entries]
        for entry, amount_currency, tax in zip(base_entries, base_amounts_currency, taxes):
            quantity, price_unit, discount = self._get_quantity_price(entry, -sign * amount_currency, invoice_currency)
            base_lines.append(AccountTax._prepare_base_line_for_taxes_computation(
                None,
                tax_ids=tax,
                price_unit=price_unit,
                quantity=quantity,
                discount=discount,
                currency_id=invoice_currency,
                rate=currency_rate,
                sign=sign,
                is_refund=move_type in ('out_refund', 'in_refund'),
                account_id=entry['account'],
                partner_id=partner,
            ))
        AccountTax._add_tax_details_in_base_lines(base_lines, company)
        AccountTax._round_base_lines_tax_details(base_lines, company)
        AccountTax._add_accounting_data_in_base_lines_tax_details(base_lines, company)
        tax_results = AccountTax._prepare_tax_lines(base_lines, company)

        # Keep the tax amounts and accounts of Tally, the rounding of Tally may differ from the one of Odoo
        duty_head_by_tax_group = {ChartTemplate.ref(f'{duty_head}_group', raise_if_not_found=False): duty_head for duty_head in ('igst', 'cgst', 'sgst')}
        computed_tax_lines = defaultdict(list)
        tax_line_values = []
        for tax_line in tax_results['tax_lines_to_add']:
            tax = self.env['account.tax.repartition.line'].browse(tax_line['tax_repartition_line_id']).tax_id
            if tax.l10n_in_is_lut:
                # Without payment of the IGST, the tax lines cancel each other out: Tally has no GST entry for them
                tax_line_values.append({**tax_line, 'display_type': 'tax'})
            else:
                computed_tax_lines[duty_head_by_tax_group.get(tax.tax_group_id)].append(tax_line)
        tally_tax_entries = defaultdict(list)
        for entry in tax_entries:
            tally_tax_entries[gst_ledgers[entry['ledger']]].append(entry)

        def get_gst_mismatch():
            return self.env._(
                "The GST of the voucher (%(voucher_gst)s) doesn't match the GST rates of its lines (%(computed_gst)s).",
                voucher_gst=", ".join(f"{entry['ledger']}: {currency.format(abs(entry['amount']))}" for entry in tax_entries),
                computed_gst=", ".join(
                    f"{self.env['account.tax.repartition.line'].browse(tax_line['tax_repartition_line_id']).tax_id.name}: "
                    f"{currency.format(abs(tax_line['balance']))}"
                    for tax_line in tax_results['tax_lines_to_add']
                ) or self.env._("no GST"),
            )

        if computed_tax_lines.keys() != tally_tax_entries.keys():
            raise TallyInvoiceError(get_gst_mismatch())
        review_reasons = []
        for duty_head, head_entries in tally_tax_entries.items():
            head_tax_lines = computed_tax_lines[duty_head]
            if len(head_entries) == 1:
                pairs = [(head_entries[0], head_tax_lines)]
            elif len(head_entries) == len(head_tax_lines):
                # One ledger by rate
                pairs = zip(
                    sorted(head_entries, key=lambda entry: -entry['amount']),
                    [[tax_line] for tax_line in sorted(head_tax_lines, key=lambda tax_line: tax_line['balance'])],
                )
            else:
                raise TallyInvoiceError(get_gst_mismatch())
            for entry, tax_lines in pairs:
                delta = -entry['amount'] - sum(tax_line['balance'] for tax_line in tax_lines)
                if abs(delta) > GST_TOLERANCE and not review_reasons:
                    # The GST amounts of Tally are kept anyway, to review
                    review_reasons.append(get_gst_mismatch())
                deltas = AccountTax._distribute_delta_amount_smoothly(
                    currency.decimal_places,
                    delta,
                    [{'factor': tax_line['balance']} for tax_line in tax_lines],
                )
                # Without computed amount to spread it on (e.g. a tax of 0%), the amount is on the first tax line
                deltas[0] += delta - sum(deltas)
                for tax_line, tax_line_delta in zip(tax_lines, deltas):
                    balance = currency.round(tax_line['balance'] + tax_line_delta)
                    tax_line_values.append({
                        **tax_line,
                        'display_type': 'tax',
                        'account_id': entry['account'].id,
                        'balance': balance,
                        'amount_currency': invoice_currency.round(balance * currency_rate),
                        'analytic_distribution': entry['analytic_distribution'],
                    })

        # One receivable/payable line by bill, due at the end of its credit period
        payment_term_lines = [
            {**line, 'display_type': 'payment_term', 'date_maturity': line.get('date_maturity') or date}
            for entry in party_entries
            for line in self._get_lines(
                entry['amount'], entry['amount_currency'], entry['currency'], entry['bill_refs'], entry['account'], entry['partner'], '', entry['analytic_distribution'],
            )
        ]
        gst_treatment = None
        if any(nature.startswith(GST_SEZ_NATURE_PREFIX) for nature in natures):
            if partner.vat:
                gst_treatment = 'special_economic_zone'
            else:
                # The returns require the GSTIN of the SEZ
                review_reasons.append(self.env._("Tally reports this sale as a supply to a Special Economic Zone, but its party has no GSTIN."))
        elif any(nature.startswith(GST_EXPORT_NATURE_PREFIX) for nature in natures):
            gst_treatment = 'overseas'
        return review_reasons, {
            'move_type': move_type,
            'partner_id': partner.id,
            **({'l10n_in_gst_treatment': gst_treatment} if gst_treatment else {}),
            'currency_id': invoice_currency.id,
            **({'invoice_currency_rate': currency_rate} if invoice_currency != currency else {}),
            'invoice_date': date,
            'invoice_date_due': max((line['date_maturity'] for line in payment_term_lines), default=date),
            'line_ids': [
                *(
                    Command.create({
                        'display_type': 'product',
                        'name': _text(entry['gst_details'], 'STOCKITEMNAME') or entry['ledger'],
                        'product_id': entry['product'].id,
                        'account_id': entry['account'].id,
                        'quantity': base_line['quantity'],
                        'price_unit': base_line['price_unit'],
                        'discount': base_line['discount'],
                        'tax_ids': [Command.set(base_line['tax_ids'].ids)],
                        'tax_tag_ids': base_line_values['tax_tag_ids'],
                        'balance': -entry['amount'],
                        'amount_currency': -amount_currency,
                        'analytic_distribution': entry['analytic_distribution'],
                        # Without HSN/SAC on the voucher, Tally uses the one of the masters
                        'l10n_in_hsn_code': _text(entry['gst_details'], 'GSTHSNNAME') or _get_master_value(hsn_codes, entry) or False,
                    })
                    for entry, amount_currency, (base_line, base_line_values) in zip(base_entries, base_amounts_currency, tax_results['base_lines_to_update'])
                ),
                *(Command.create(values) for values in tax_line_values),
                *(Command.create(values) for values in payment_term_lines),
            ],
        }

    def _get_quantity_price(self, entry, amount, currency):
        """ Return (quantity, price unit, discount) of an invoice line: the ones of its item in Tally when they give
        its amount, else 1 at the amount (e.g. a ledger without item, or an item allocated to several ledgers).

        :param amount: amount of the line in the currency of the invoice, negative when it reduces the invoice
        """
        gst_details = entry['gst_details']
        DecimalPrecision = self.env['decimal.precision']
        quantity = float_round(_parse_quantity(_text(gst_details, 'BILLEDQTY') or _text(gst_details, 'ACTUALQTY')), precision_digits=DecimalPrecision.precision_get('Product Unit'))
        # In foreign currency, the rate is followed by its value in company currency, e.g. `$50.00 = ₹ 4150.00/Nos`
        price_unit = _parse_quantity(_text(gst_details, 'RATE'))
        discount = float_round(_parse_quantity(_text(gst_details, 'DISCOUNT')), precision_digits=DecimalPrecision.precision_get('Discount'))
        if quantity and price_unit and currency.compare_amounts(quantity * price_unit * (1.0 - discount / 100.0), abs(amount)) == 0:
            return copysign(quantity, amount), price_unit, discount
        return 1.0, amount, 0.0

    def _get_gst_tax(self, regime, side, rate, create, suffix=''):
        """ Return the GST tax of a rate in the Indian chart of accounts, e.g. 'igst_sale_18' for IGST 18% on sales.

        :param regime: 'igst' between states, 'sgst' within a state (SGST and CGST)
        :param create: create the tax if missing, like the tax of 18%, else return an empty recordset
        :param suffix: the variant of the tax, e.g. '_sez_lut' for 'igst_sale_18_sez_lut'
        """
        tax_xmlid = f"{regime}_{side}_{rate:g}".replace('.', '_') + suffix
        ChartTemplate = self.env['account.chart.template'].with_company(self.company_id)
        if tax := ChartTemplate.ref(tax_xmlid, raise_if_not_found=False) or self._get_imported_records('gst_tax', 'account.tax', [tax_xmlid]).get(tax_xmlid):
            return tax
        if not create:
            return self.env['account.tax']

        def copy_tax(tax, tax_rate, **values):
            # E.g. "18% IGST S" becomes "24% IGST S"
            def replace_rate(text):
                return text and text.replace(f'{tax.amount:g}%', f'{tax_rate:g}%')
            return tax.copy({'name': replace_rate(tax.name), 'invoice_label': replace_rate(tax.invoice_label), 'amount': tax_rate, **values})

        model_tax = ChartTemplate.ref(f'{regime}_{side}_18{suffix}')
        if model_tax.amount_type == 'group':
            # The group of SGST and CGST, half of the rate each
            children = self.env['account.tax'].concat(copy_tax(child, rate / 2) for child in model_tax.children_tax_ids)
            tax = copy_tax(model_tax, rate, children_tax_ids=[Command.set(children.ids)])
        else:
            tax = copy_tax(model_tax, rate)
        self._link_imported_records('gst_tax', {tax_xmlid: tax})
        self._add_to_import_summary(tax)
        return tax

    def _get_voucher_entries(self, voucher):
        """ Accounting vouchers list their entries in ALLLEDGERENTRIES.LIST, while invoices list them in
        LEDGERENTRIES.LIST and in the accounting allocations of their inventory entries.
        """
        def get_entries(path):
            return [entry for entry in voucher.iterfind(path) if _text(entry, 'LEDGERNAME')]

        return (
            (get_entries('ALLLEDGERENTRIES.LIST') or get_entries('LEDGERENTRIES.LIST'))
            + get_entries('ALLINVENTORYENTRIES.LIST/ACCOUNTINGALLOCATIONS.LIST')
            + get_entries('INVENTORYENTRIES.LIST/ACCOUNTINGALLOCATIONS.LIST')
        )

    def _get_analytic_distribution(self, entry, analytic_accounts):
        """ Return the analytic distribution of a voucher entry from its allocations to cost centres. Like the
        distributions of Odoo, the allocations of the cost categories (the analytic plans) are combined: e.g. 60% to
        Marketing and 40% to Operations, and 100% to Mumbai in another category, is 60% to Marketing and Mumbai and 40%
        to Operations and Mumbai.

        :param analytic_accounts: {cost centre name: analytic account}
        """
        amount = _parse_amount(_text(entry, 'AMOUNT'))
        plan_distributions = defaultdict(lambda: defaultdict(float))
        for allocation in entry.iterfind('CATEGORYALLOCATIONS.LIST/COSTCENTREALLOCATIONS.LIST'):
            if (name := _text(allocation, 'NAME')) and amount:
                account = analytic_accounts[name]
                plan_distributions[account.root_plan_id][str(account.id)] += _parse_amount(_text(allocation, 'AMOUNT')) * 100.0 / amount
        distribution = {}
        for plan, plan_distribution in plan_distributions.items():
            distribution = self.env['analytic.mixin']._merge_distribution(distribution, {**plan_distribution, '__update__': [plan._column_name()]})
        return distribution or False

    def _split_entry_by_item(self, entry):
        """ Return [(element with the GST details, amount, amount in currency)] for an entry of a voucher. The GST
        details of the items are on the inventory entries of an invoice, and on the inventory allocations of the ledger
        entries of an accounting voucher: these ledger entries are split by item.
        """
        amount, amount_currency, _symbol = _parse_amounts(_text(entry, 'AMOUNT'))
        if entry.tag == 'ACCOUNTINGALLOCATIONS.LIST':
            return [(entry.getparent(), amount, amount_currency)]
        # Tally exports empty lists. The bills and the bank allocations (see '_split_entry_by_clearing') are of the whole
        # entry, they can't be split by item.
        items = [item for item in entry.iterfind('INVENTORYALLOCATIONS.LIST') if _text(item, 'STOCKITEMNAME')]
        if (
            not items
            or any(_text(bill, 'NAME') for bill in entry.iterfind('BILLALLOCATIONS.LIST'))
            or any(_text(allocation, 'AMOUNT') for allocation in entry.iterfind('BANKALLOCATIONS.LIST'))
        ):
            return [(entry, amount, amount_currency)]
        parts = [(item, *_parse_amounts(_text(item, 'AMOUNT'))[:2]) for item in items]
        currency = self.company_id.currency_id
        remaining = currency.round(amount - sum(item_amount for _item, item_amount, _item_amount_currency in parts))
        if not currency.is_zero(remaining):
            parts.append((entry, remaining, amount_currency - sum(item_amount_currency for _item, _item_amount, item_amount_currency in parts)))
        return parts

    def _split_entry_by_clearing(self, element, amount, amount_currency, account, journal):
        """ Return [(account, amount, amount in currency)] for an amount of a ledger. The bank reconciliation of Tally
        sets the date of the bank (bankers' date) on the transactions of a bank: the transactions without it, e.g. a
        cheque not cleared yet, are on the outstanding receipts or payments account of the bank journal, to be
        reconciled with the bank statements in Odoo.

        :param element: a voucher entry or a ledger (for its opening balance), with the bank allocations
        :param amount: the amount of the element, in Tally convention (negative for debits)
        :param amount_currency: the amount in its currency, e.g. for a bank account in foreign currency
        :param journal: the bank journal of the ledger, if any
        """
        if not journal:
            return [(account, amount, amount_currency)]
        currency = self.company_id.currency_id
        parts = defaultdict(lambda: [0.0, 0.0])
        for allocation in element.iterfind('BANKALLOCATIONS.LIST'):
            allocation_amount, allocation_amount_currency, _symbol = _parse_amounts(_text(allocation, 'AMOUNT'))
            if _text(allocation, 'BANKERSDATE') or not allocation_amount:
                continue
            if allocation_amount < 0:
                outstanding_account = journal._get_journal_inbound_outstanding_payment_accounts()[:1]
            else:
                outstanding_account = journal._get_journal_outbound_outstanding_payment_accounts()[:1]
            if outstanding_account:
                parts[outstanding_account][0] += allocation_amount
                parts[outstanding_account][1] += allocation_amount_currency
        remaining = currency.round(amount - sum(part_amount for part_amount, _part_amount_currency in parts.values()))
        remaining_currency = amount_currency - sum(part_amount_currency for _part_amount, part_amount_currency in parts.values())
        cleared_parts = [] if currency.is_zero(remaining) else [(account, remaining, remaining_currency)]
        return cleared_parts + [(outstanding_account, *part) for outstanding_account, part in parts.items()]

    def _transfer_bills_between_accounts(self):
        """ A bill of Tally is on the ledger of its party, while Odoo keeps the sales on the receivable account and the
        purchases on the payable account, the other vouchers on the account of the ledger: e.g. a sale can settle a
        purchase bill, a party of Sundry Creditors can pay a sale. The amounts of such a bill on other accounts are
        transferred to the account of its first invoice by an entry of the import journal explaining it: they are
        reconciled there with the bill, as in Tally.
        """
        AccountMoveLine = self.env['account.move.line']
        domain = [
            ('company_id', 'child_of', self.company_id.id),
            ('matching_number', '=like', 'I%'),
            ('parent_state', 'in', ('draft', 'posted')),
            # Other imports can use temporary matching numbers too
            ('move_id', 'in', self._get_imported_moves_query()),
        ]
        matching_numbers = [
            matching_number
            for [matching_number] in AccountMoveLine._read_group(domain, ['matching_number'], having=[('account_id:count_distinct', '>', 1)])
            if BILL_MATCHING_NUMBER_RE.match(matching_number)
        ]
        if not matching_numbers:
            return
        currency = self.company_id.currency_id
        move_values = {}
        bill_lines = AccountMoveLine.search(Domain.AND([domain, [('matching_number', 'in', matching_numbers)]]), order='date, id')
        for matching_number, lines in bill_lines.grouped('matching_number').items():
            account = (lines.filtered(lambda line: line.move_id.is_invoice()) or lines)[0].account_id
            bill = BILL_MATCHING_NUMBER_RE.match(matching_number)[3]
            label = self.env._("Bill %s", bill)
            moved_lines = AccountMoveLine
            line_ids = []
            for other_account, account_lines in lines.grouped('account_id').items():
                balance = currency.round(sum(account_lines.mapped('balance')))
                line_currency = account_lines.currency_id if len(account_lines.currency_id) == 1 else currency
                amount_currency = line_currency.round(sum(account_lines.mapped('amount_currency'))) if line_currency != currency else balance
                if other_account == account or (currency.is_zero(balance) and line_currency.is_zero(amount_currency)):
                    continue
                moved_lines |= account_lines
                line_values = {'name': label, 'partner_id': lines.partner_id.id, 'currency_id': line_currency.id, 'matching_number': matching_number}
                line_ids += [
                    Command.create({**line_values, 'account_id': other_account.id, 'balance': -balance, 'amount_currency': -amount_currency}),
                    Command.create({**line_values, 'account_id': account.id, 'balance': balance, 'amount_currency': amount_currency}),
                ]
            if not line_ids:
                continue
            # By lines of the bill: a later import can add lines to transfer
            move_values[f"{matching_number}/{max(lines.ids)}"] = {
                'date': max(moved_lines.mapped('date')),
                'ref': label,
                'narration': plaintext2html(self.env._(
                    "In Tally, the bill %(bill)s of %(party)s groups %(vouchers)s. In Odoo, the sales are on the "
                    "receivable account and the purchases on the payable account, the other vouchers on the account of "
                    "the party's group in Tally: this entry transfers the amounts of the bill on %(accounts)s to "
                    "%(account)s, the account of its first invoice, so that the bill is on one account as in Tally.",
                    bill=bill,
                    party=lines.partner_id.name or lines.account_id[:1].name,
                    vouchers=format_list(self.env, [f"{move.journal_id.name} {move.name}" for move in lines.move_id]),
                    accounts=format_list(self.env, moved_lines.account_id.mapped('display_name')),
                    account=account.display_name,
                )),
                'line_ids': line_ids,
            }
        if move_values:
            journal = self._get_import_journal()
            self._create_imported_records('bill_transfer', self.env['account.move'], {
                key: {**values, 'journal_id': journal.id} for key, values in move_values.items()
            })

    def _import_closing_stock(self):
        """ Book the stock of the ledgers under Stock-in-Hand, Tally's stock when its accounts aren't integrated with the
        inventory. Tally refuses these ledgers in the vouchers: their stock on a date is the closing stock entered in the
        ledger on the latest date until then, else their opening balance (on the first day of the books). Tally's
        balance sheet shows the stock on its date, its profit and loss the stock on the day before the period and on its
        last day as opening and closing stock.

        The Indian profit and loss of Odoo shows the balance of the Closing Stock account from the beginning as closing
        stock, and until the day before the period as opening stock: its balance follows the stock of Tally from the
        day before the first fiscal year with income and expenses in Odoo. By ledger, entries of the import journal:
        - before that fiscal year, the stock of Tally on the Closing Stock account, against the Opening Stock account;
        - on the date of the opening balances, the stock of Tally on the account of the ledger, its variation in the
          fiscal year on the Closing Stock account, the one of the earlier fiscal years in the earnings, like the
          income and expenses of their vouchers;
        - on each later date with a closing stock, its difference with the balance of the account of the ledger, on the
          Closing Stock account. Like the inventory closing of Odoo, a closing stock changed in Tally after its import,
          or entered before the latest one imported, is in the difference of the next one.
        """
        if not (stock_ledgers := self.tally_masters['stock_ledgers']):
            return

        # From the date of the opening balances, once final
        company = self.company_id
        opening_move = self._get_opening_move()
        voucher_domain = Domain([
            ('module', '=', MODULE),
            ('model', '=', 'account.move'),
            ('name', '=like', f"{company.id}\\_voucher\\_%"),
        ])
        IrModelData = self.env['ir.model.data'].sudo()
        if opening_move:
            if not opening_move.posted_before:
                return
            opening_date = opening_move.date
            # The vouchers added to the opening balances keep their income and expenses of its fiscal year
            has_vouchers = bool(IrModelData.search_count(voucher_domain & Domain('res_id', '=', opening_move.id), limit=1))
        else:
            # E.g. without stock on the first day of the books
            first_voucher = self.env['account.move'].search_fetch(
                [('id', 'in', IrModelData._search(voucher_domain).subselect(SQL.identifier('ir_model_data', 'res_id')))],
                ['date'],
                order='date, id',
                limit=1,
            )
            if not first_voucher:
                return
            opening_date = first_voucher.date - timedelta(days=1)
            has_vouchers = False
        fiscal_year_start = company.compute_fiscalyear_dates(opening_date if has_vouchers else opening_date + timedelta(days=1))['date_from']
        start_date = fiscal_year_start - timedelta(days=1)

        imported = self._get_imported_records('closing_stock', 'account.move', [
            key
            for ledger, stock in stock_ledgers.items()
            for key in (f'{ledger}/opening_stock', f'{ledger}/opening', *(f'{ledger}/{stock_date}' for stock_date in stock['closing']))
        ])
        accounts = self._get_imported_records('ledger_account', 'account.account', stock_ledgers)
        opening_stock_account, closing_stock_account = self._get_stock_accounts()
        earnings_account = company.get_unaffected_earnings_account()
        currency = company.currency_id
        # The balance of the accounts of the ledgers by date, with the entries created below
        balances = defaultdict(list)
        for account, day, balance in self.env['account.move.line']._read_group(
            [
                ('account_id', 'in', [account.id for account in accounts.values()]),
                ('parent_state', 'in', ('draft', 'posted')),
                ('move_id', 'in', self._get_imported_moves_query()),
            ],
            ['account_id', 'date:day'],
            ['balance:sum'],
        ):
            balances[account].append((day, balance))

        def get_balance(account, day):
            return currency.round(sum(balance for balance_date, balance in balances[account] if balance_date <= day))

        def get_stock(stock, day):
            return max(
                ((stock_date, value) for stock_date, value in stock['closing'].items() if stock_date <= day.isoformat()),
                default=(None, stock['opening']),
            )[1]

        move_values = {}

        def add_move(key, ledger, move_date, ref, narration, lines):
            if lock_dates := company._get_violated_lock_dates(move_date, False, self.env['account.journal']):
                raise UserError(self.env._(
                    "The stock of the ledger %(ledger)s in Tally can't be booked on %(date)s, in a locked period "
                    "(%(lock_dates)s): unlock it to import the stock.",
                    ledger=ledger,
                    date=format_date(self.env, move_date),
                    lock_dates=company._format_lock_dates(lock_dates),
                ))
            move_values[key] = {
                'date': move_date,
                'ref': ref,
                'narration': plaintext2html(narration),
                'line_ids': [
                    Command.create({'name': ref, 'account_id': account.id, 'balance': currency.round(balance)})
                    for account, balance in lines
                    if not currency.is_zero(balance)
                ],
            }
            for account, balance in lines:
                balances[account].append((move_date, balance))

        for ledger, stock in sorted(stock_ledgers.items()):
            account = accounts[ledger]
            if f'{ledger}/opening_stock' not in imported and f'{ledger}/opening' not in imported:
                start_stock = get_stock(stock, start_date)
                if not currency.is_zero(start_stock):
                    add_move(
                        f'{ledger}/opening_stock',
                        ledger,
                        start_date,
                        self.env._("Opening Stock: %s", ledger),
                        self.env._(
                            "In Tally, the stock of %(ledger)s is %(stock)s on %(date)s, the opening stock of the fiscal "
                            "year %(fiscal_year)s. The Indian profit and loss shows the balance of the Closing Stock account "
                            "as closing stock, and its balance until the day before the period as opening stock: this entry "
                            "starts it at the stock of Tally, against the Opening Stock account.",
                            ledger=ledger,
                            stock=currency.format(start_stock),
                            date=format_date(self.env, start_date),
                            fiscal_year=self._get_fiscal_year_label(fiscal_year_start),
                        ),
                        [(opening_stock_account, start_stock), (closing_stock_account, -start_stock)],
                    )
                opening_stock = get_stock(stock, opening_date)
                opening_balance = get_balance(account, opening_date)
                variation = currency.round(opening_stock - start_stock)
                if not currency.is_zero(opening_stock - opening_balance) or not currency.is_zero(variation):
                    add_move(
                        f'{ledger}/opening',
                        ledger,
                        opening_date,
                        self.env._("Stock: %s", ledger),
                        self.env._(
                            "In Tally, the stock of %(ledger)s is %(stock)s on %(date)s, the date of the opening balances, "
                            "and %(balance)s in Odoo: the opening balance of the ledger is its stock on the first day of the "
                            "books. This entry books the difference, with the variation of the stock in the fiscal year "
                            "%(fiscal_year)s (%(variation)s) on the Closing Stock account, and the one of the earlier "
                            "fiscal years in the earnings, like the income and expenses of their vouchers.",
                            ledger=ledger,
                            stock=currency.format(opening_stock),
                            date=format_date(self.env, opening_date),
                            balance=currency.format(opening_balance),
                            fiscal_year=self._get_fiscal_year_label(fiscal_year_start),
                            variation=currency.format(variation),
                        ),
                        [
                            (account, opening_stock - opening_balance),
                            (closing_stock_account, -variation),
                            (earnings_account, opening_balance - start_stock),
                        ],
                    )

            # The closing stock until the opening balances is in their stock, the one dated before the latest closing
            # stock imported in the difference of the next one
            done_date = max([opening_date, *(fields.Date.to_date(stock_date) for stock_date in stock['closing'] if f'{ledger}/{stock_date}' in imported)])
            for stock_date, value in sorted(stock['closing'].items()):
                key = f'{ledger}/{stock_date}'
                stock_date = fields.Date.to_date(stock_date)
                balance = get_balance(account, stock_date)
                if stock_date <= done_date or currency.is_zero(value - balance):
                    continue
                add_move(
                    key,
                    ledger,
                    stock_date,
                    self.env._("Closing Stock: %s", ledger),
                    self.env._(
                        "In Tally, the closing stock of %(ledger)s is %(stock)s on %(date)s, and %(balance)s in Odoo: this "
                        "entry books the difference on the Closing Stock account, shown as closing stock by the Indian "
                        "profit and loss.",
                        ledger=ledger,
                        stock=currency.format(value),
                        date=format_date(self.env, stock_date),
                        balance=currency.format(balance),
                    ),
                    [(account, value - balance), (closing_stock_account, balance - value)],
                )

        if move_values:
            journal = self._get_import_journal()
            moves = self._create_imported_records('closing_stock', self.env['account.move'], {
                key: {**values, 'journal_id': journal.id} for key, values in move_values.items()
            })
            self.env['account.move'].concat(moves.values())._post(soft=False)

    def _get_import_journal(self):
        """ The journal of the entries created by the import to match Tally, e.g. to transfer bills between accounts. """
        if not (journal := self._get_imported_records('import', 'account.journal', ['journal']).get('journal')):
            journal = self._create_imported_records('import', self.env['account.journal'], {
                'journal': self._get_journal_values(self.env._("Tally Import"), 'general', self.company_id, [], 'TALLY'),
            })['journal']
        return journal

    def _get_voucher_type_journals(self, voucher_types):
        """ Return {(company, voucher type): journal}, creating one journal by voucher type in each company.

        :param voucher_types: set of (company, voucher type)
        """
        voucher_types_by_key = {f"{company.id}/{voucher_type}": (company, voucher_type) for company, voucher_type in voucher_types}
        journals = self._get_imported_records('voucher_type_journal', 'account.journal', voucher_types_by_key)
        if missing_keys := voucher_types_by_key.keys() - journals.keys():
            predefined_voucher_types = self.tally_masters['voucher_types']
            abbreviations = self.tally_masters['voucher_type_abbreviations']
            journal_codes = defaultdict(list)
            journal_values = {}
            # The voucher types often have the abbreviation of their predefined type: it goes to the predefined type
            for key in sorted(missing_keys, key=lambda key: (voucher_types_by_key[key][1] not in TALLY_VOUCHER_JOURNAL_TYPES, key)):
                company, voucher_type = voucher_types_by_key[key]
                journal_type = TALLY_VOUCHER_JOURNAL_TYPES[predefined_voucher_types[voucher_type]]
                journal_values[key] = self._get_journal_values(voucher_type, journal_type, company, journal_codes[company], abbreviations.get(voucher_type))
            journals |= self._create_imported_records('voucher_type_journal', self.env['account.journal'], journal_values)
        return {voucher_types_by_key[key]: journal for key, journal in journals.items()}

    def _get_registration_companies(self, registrations):
        """ Return {GSTIN: company} for the GST registrations of Tally: the company or its branch with the GSTIN.
        The GST returns are by GSTIN: the company without GSTIN gets the registration of its state, a branch is
        created for each other registration.

        :param registrations: {GSTIN: name of the registration in Tally}
        """
        companies = self._get_imported_records('gst_registration', 'res.company', registrations)
        if not (missing_gstins := registrations.keys() - companies.keys()):
            return companies
        company = self.company_id
        # Including the branches not accessible to the user, rather than creating another branch with the GSTIN
        existing_companies = {
            existing_company.vat: existing_company.sudo(False)
            for existing_company in self.env['res.company'].sudo().search([('id', 'child_of', company.id), ('vat', 'in', list(missing_gstins))])
        }
        # The first 2 digits of a GSTIN are the code of the state
        states = {
            state.l10n_in_tin: state
            for state in self.env['res.country.state'].search([('country_id.code', '=', 'IN'), ('l10n_in_tin', 'in', [gstin[:2] for gstin in missing_gstins])])
        }
        branch_values = {}
        for gstin, name in registrations.items():
            if gstin not in missing_gstins:
                continue
            state = states.get(gstin[:2], self.env['res.country.state'])
            if gstin in existing_companies:
                if existing_companies[gstin].id not in self.env.user._get_company_ids():
                    raise UserError(self.env._(
                        "The vouchers of the GST registration %(gstin)s go to the company %(company)s, which you can't access.",
                        gstin=gstin,
                        company=existing_companies[gstin].sudo().name,
                    ))
                companies[gstin] = existing_companies[gstin]
            elif not company.vat and state and company.state_id in (state, self.env['res.country.state']):
                company.with_context(no_vat_validation=True).write({'vat': gstin, 'state_id': state.id})
                companies[gstin] = company
            elif not state:
                # The invoices of a company without state can't be posted
                raise UserError(self.env._(
                    "The GSTIN %(gstin)s of the GST registration %(name)s doesn't start with the code of a state. Create the "
                    "branch of this registration, with its state and GSTIN, before importing.",
                    gstin=gstin,
                    name=name or gstin,
                ))
            else:
                branch_values[gstin] = {
                    'name': f"{company.name} ({name or gstin})",
                    'parent_id': company.id,
                    'vat': gstin,
                    'country_id': self.env.ref('base.in').id,
                    'state_id': state.id,
                }
        self._link_imported_records('gst_registration', {gstin: companies[gstin] for gstin in missing_gstins - branch_values.keys()})
        # Tally doesn't validate the GSTIN
        companies |= self._create_imported_records('gst_registration', self.env['res.company'].with_context(no_vat_validation=True), branch_values)
        return companies

    # -------------------------------------------------------------------------
    # Public methods, called by the import button for each chunk of the files
    # -------------------------------------------------------------------------

    def process_chunk(self, messages):
        """ Import a chunk of a Tally XML export.

        :param messages: list of TALLYMESSAGE elements of the export, as strings. The client sends all the
            masters before the vouchers.
        """
        self.ensure_one()
        self = self._with_import_companies()  # noqa: PLW0642
        # The GST of Tally is matched with the taxes of the Indian chart of accounts
        chart_template = self.env['account.chart.template']._get_chart_template_mapping(get_all=True).get(self.company_id.chart_template)
        if not chart_template or chart_template['country_id'] != self.env.ref('base.in').id:
            action = self.env.ref('account.action_account_config')
            raise RedirectWarning(self.env._("Install the Indian fiscal localization on the company before importing from Tally."), action.id, self.env._("Accounting Settings"))
        try:
            root = etree.fromstring(_sanitize_xml(f"<ENVELOPE>{''.join(messages)}</ENVELOPE>").encode())
        except etree.XMLSyntaxError as error:
            raise UserError(self.env._("The file is not a valid XML export of Tally: %s", error)) from error
        self._import_masters(root)
        self._import_vouchers(root.findall('TALLYMESSAGE/VOUCHER'))

    def post_chunk(self, limit=500):
        """ Post the imported journal entries, by date. The bills are reconciled when all their entries are
        posted, so the entries are only posted when all of them are imported.

        :return: the number of entries left to post
        """
        self.ensure_one()
        self = self._with_import_companies()  # noqa: PLW0642
        # Posting reconciles the bills by account: the ones on several accounts are transferred first
        self._transfer_bills_between_accounts()
        domain = [('company_id', 'child_of', self.company_id.id), ('state', '=', 'draft'), ('id', 'in', self._get_imported_moves_query())]
        # Without import date nor vouchers, e.g. when importing the masters alone, the opening balances are dated
        # today: they're posted with the vouchers, once dated before them
        imported_vouchers = self.env['ir.model.data'].sudo().search_count([
            ('module', '=', MODULE),
            ('model', '=', 'account.move'),
            ('name', '=like', f"{self.company_id.id}\\_voucher\\_%"),
        ], limit=1)
        if not self.date_from and not imported_vouchers and (opening_move := self._get_opening_move()) and not opening_move.posted_before:
            domain.append(('id', '!=', opening_move.id))
        moves = self.env['account.move'].search(domain, order='date, id', limit=limit)
        if moves:
            # Tally voucher numbers don't always follow the date rules of Odoo sequences, e.g. 'CN/24-25/102' dated in
            # 2025-26: the rules apply after the latest of these entries, like after the entries edited in the past
            mismatch_dates = [move.date for move in moves if move.name and move.name != '/' and not move._sequence_matches_date()]
            ICP = self.env['ir.config_parameter'].sudo()
            constraint_date = fields.Date.to_date(ICP.get_str('sequence.mixin.constraint_start_date') or '1970-01-01')
            if mismatch_dates and max(mismatch_dates) > constraint_date:
                ICP.set_str('sequence.mixin.constraint_start_date', fields.Date.to_string(max(mismatch_dates)))
            to_review = moves.filtered(lambda move: move.review_state == 'todo')
            # Posting marks the e-invoices to send, see `_get_einvoice`
            einvoices_sent = 'l10n_in_edi_status' in moves._fields and moves.filtered(lambda move: move.l10n_in_edi_status == 'sent')
            # Without synchronization, it would merge the receivable/payable lines of the bills of an invoice
            moves.with_context(skip_invoice_sync=True, tracking_disable=True)._post(soft=False)
            # Posting marks the entries as reviewed, but the vouchers that couldn't be invoices still need a review
            to_review.review_state = 'todo'
            if einvoices_sent:
                einvoices_sent.with_context(tracking_disable=True).l10n_in_edi_status = 'sent'
        return self.env['account.move'].search_count(domain)

    def finish_import(self):
        """ Book what depends on the whole import, once all its entries are posted: the stock of Tally, from the final
        date of the opening balances.
        """
        self.ensure_one()
        self._with_import_companies()._import_closing_stock()

    def import_summary_action(self):
        return clean_action(self.import_summary_id.action_open_summary_view(), self.env)
