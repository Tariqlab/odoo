from odoo import models
from odoo.tools import html2plaintext

from odoo.addons.l10n_ae_ubl_pint.models.account_edi_xml_pint_ae import AE_COUNTRY_SUBENTITY_CODES


class AccountMove(models.Model):
    _inherit = 'account.move'

    def _cleartax_get_predefined_endpoint(self):
        """ Deemed Supply, Exports to a buyer not on Peppol, buyer not on e-invoicing. """
        # EXTENDS 'account_cleartax'
        self.ensure_one()
        return self._l10n_ae_get_predefined_buyer_endpoint() or False

    def _post(self, soft=True):
        """ A posted document to send through ClearTax is "To Send". """
        # EXTENDS 'account'
        posted = super()._post(soft=soft)
        posted.filtered(
            lambda move: not move.cleartax_send_state and self.env['account.move.send']._is_cleartax_ae_applicable(move),
        ).cleartax_send_state = 'not_sent'
        return posted

    def button_draft(self):
        """ A document reset to draft gets a new UUID: sent again, ClearTax would take it for the earlier
        submission (DUP-202) and keep that one's content.
        """
        # EXTENDS 'account_cleartax'
        cleartax_moves = self.filtered('cleartax_send_state')
        res = super().button_draft()
        cleartax_moves.l10n_ae_uuid = False
        return res

    # -------------------------------------------------------------------------
    # EXPORT
    # -------------------------------------------------------------------------
    # ClearTax's JSON is the PINT AE document, built from the same fields as the PINT AE export.

    def _cleartax_ae_amount(self, value, currency_name):
        """ An amount node. """
        return {'value': value, 'currencyID': currency_name}

    def _cleartax_ae_quantity(self, qty, unit_code):
        """ A quantity node. """
        return {'quantity': qty, 'unitCode': unit_code}

    def _cleartax_ae_get_tax_category_vals(self, tax, per_unit_amount=None):
        """ The tax category of the PINT AE export, without percent on 'O' and 'E' (ibr-121-ae,
        aligned-ibrp-e-05). A margin scheme line also has its per unit amount.
        """
        customer, supplier = self.commercial_partner_id, self.company_id.partner_id
        # A self-billed invoice is the vendor's, as in the PINT export.
        if self.is_purchase_document():
            customer, supplier = supplier, customer
        category = self.env['account.edi.xml.pint_ae']._get_tax_category_code(customer, supplier, tax or self.env['account.tax'])
        vals = {
            'id': category,
            'taxScheme': {'id': {'value': 'VAT'}},
        }
        if category and category not in {'O', 'E'}:
            # A reverse charge tax (+100/-100%) is reported from the seller's side, at 0%, as in the PINT export.
            vals['percent'] = 0.0 if tax.has_negative_factor else tax.amount
        if tax and tax.ubl_cii_tax_exemption_reason_code:
            vals['taxExemptionReasonCode'] = tax.ubl_cii_tax_exemption_reason_code
            vals['taxExemptionReason'] = dict(tax._fields['ubl_cii_tax_exemption_reason_code'].selection).get(tax.ubl_cii_tax_exemption_reason_code)
        if per_unit_amount is not None:
            vals['perUnitAmount'] = per_unit_amount
        return vals

    def _cleartax_ae_get_address_vals(self, partner):
        """ The postal address, without its empty values. Its subentity is the emirate code (ibr-128-ae). """
        return {
            **{key: value for key, value in {
                'streetName': partner.street,
                'additionalStreetName': partner.street2,
                'cityName': partner.city,
                'postalZone': partner.zip,
                'countrySubentity': partner.state_id and (
                    AE_COUNTRY_SUBENTITY_CODES.get(partner.state_id.code, partner.state_id.name)
                    if partner.country_id.code == 'AE' else partner.state_id.code
                ),
            }.items() if value},
            'country': {'identificationCode': {'countryCode': partner.country_id.code}},
        }

    def _cleartax_ae_get_party_vals(self, partner, is_customer=False):
        """ The party. The buyer of a document only reported to the FTA has the predefined endpoint. """
        commercial_partner = partner.commercial_partner_id
        endpoint_id, endpoint_scheme = commercial_partner.routing_endpoint, commercial_partner.routing_scheme
        if is_customer and (predefined_endpoint := self._l10n_ae_get_predefined_buyer_endpoint()):
            endpoint_id, endpoint_scheme = predefined_endpoint, '0235'
        party_vals = {
            'endPointID': {'schemeID': endpoint_scheme, 'value': endpoint_id},
            'postalAddress': self._cleartax_ae_get_address_vals(partner),
            'partyLegalEntity': {'registrationName': commercial_partner.name},
        }
        # As the PINT AE export, ibr-cl-10: the scheme is an ISO/IEC 6523 ICD code (0xxx), unlike Peppol's
        # own 99xx and letter schemes.
        if (
            is_customer
            and commercial_partner.routing_endpoint
            and commercial_partner.routing_scheme
            and commercial_partner.routing_scheme.startswith('0')
            and (commercial_partner.country_code != 'AE' or not commercial_partner.vat)
        ):
            party_vals['partyIdentification'] = [{
                'id': {'value': commercial_partner.routing_endpoint, 'schemeID': commercial_partner.routing_scheme},
            }]
        if commercial_partner.vat:
            party_vals['partyTaxScheme'] = [{
                'companyID': commercial_partner.vat,
                'taxScheme': {'id': {'value': 'VAT'}},
            }]
        elif not is_customer and commercial_partner.routing_scheme == '0235' and commercial_partner.routing_endpoint:
            party_vals['partyTaxScheme'] = [{
                'companyID': commercial_partner.routing_endpoint,
                'taxScheme': {'id': {'value': 'TIN'}},
            }]
        if registration_identifier := commercial_partner.l10n_ae_registration_identifier:
            registration_type = commercial_partner.l10n_ae_registration_identifier_type
            party_vals['partyLegalEntity']['companyID'] = {key: value for key, value in {
                'value': registration_identifier,
                'schemeAgencyID': registration_type,
                'schemeAgencyName': {
                    'EID': 'Federal Authority for Identity',
                    'TL': commercial_partner.l10n_ae_authority_name,
                    'PAS': commercial_partner.l10n_ae_passport_issuing_country_id.code,
                }.get(registration_type),
            }.items() if value}
        return party_vals

    def _cleartax_get_document_vals(self):
        """ The PINT AE document of a UAE company. """
        # EXTENDS 'account_cleartax'
        self.ensure_one()
        if self.company_id._cleartax_get_supported_country_code() != 'AE':
            return super()._cleartax_get_document_vals()

        base_lines = self._cleartax_ae_get_base_lines()
        lines = self.invoice_line_ids.filtered(lambda line: line.display_type == 'product')
        # As in the PINT export, a global discount line is a document allowance, or a charge when positive.
        # Any other line at a negative price is blocked by the send wizard (IBR-027).
        global_discount_lines = lines.filtered(lambda line: self.env['account.edi.xml.pint_ae']._ubl_is_global_discount_base_line(base_lines[line]))
        invoice_lines = lines - global_discount_lines
        down_payment_lines = invoice_lines.filtered(lambda line: line.quantity < 0 and (
            (line.extra_tax_data or {}).get('computation_key', '').startswith('down_payment')
            or ('is_downpayment' in line._fields and line.is_downpayment)
        ))
        lines -= down_payment_lines
        invoice_lines -= down_payment_lines
        # The down payment deductions of a final invoice (negative).
        down_payment_details = [base_lines[line]['tax_details'] for line in down_payment_lines]

        is_self_billing = self._is_exportable_as_self_invoice()
        process_type = 'selfbilling' if is_self_billing else 'billing'
        is_credit_note = self._l10n_ae_is_credit_note()
        vals = {
            'customizationID': self.env['account.edi.xml.pint_ae']._get_customization_id(process_type=process_type),
            'profileID': f'urn:peppol:bis:{process_type}',
            'profileExecutionID': self.l10n_ae_transaction_type_ids._get_flags_code() or '00000000',
            'id': self.name,
            'uuid': self._l10n_ae_get_uuid(),
            'issueDate': self.invoice_date and self.invoice_date.isoformat(),
            # 380/381, 480/81 if commercial, 389/261 if self-billed: the type code of the PINT AE export.
            'invoiceTypeCode': {'value': str(self.env['account.edi.xml.pint_ae']._get_document_type_code_node(self, {})['_text'])},
            'documentCurrencyCode': self.currency_id.name,
            'accountingSupplierParty': {
                'party': self._cleartax_ae_get_party_vals(self.partner_id if is_self_billing else self.company_id.partner_id),
            },
            'accountingCustomerParty': {
                'party': self._cleartax_ae_get_party_vals(self.company_id.partner_id if is_self_billing else self.partner_id, is_customer=True),
            },
            'taxTotal': [self._cleartax_ae_get_tax_total_vals(lines, base_lines)],
            'legalMonetaryTotal': self._cleartax_ae_get_monetary_total_vals(invoice_lines, base_lines, down_payment_details),
            'invoiceLine': [self._cleartax_ae_get_line_vals(line, base_lines[line]['tax_details']) for line in invoice_lines],
        }
        self._cleartax_ae_add_allowance_charge_vals(vals, global_discount_lines)
        # A UBL CreditNote has no DueDate.
        if not is_credit_note:
            vals['dueDate'] = self.invoice_date_due and self.invoice_date_due.isoformat()
        # ibr-191-ae: no payment means on a credit note or a Deemed Supply.
        if not is_credit_note and not self._l10n_ae_has_transaction_type('01000000'):
            vals['paymentMeans'] = self._cleartax_ae_get_payment_means_vals()
        # IBT-013: the buyer's order reference.
        if self.ref:
            vals['orderReference'] = {'id': self.ref}
        if delivery := self._cleartax_ae_get_delivery_vals():
            vals['delivery'] = delivery
        if self.currency_id != self.company_id.currency_id:
            self._cleartax_ae_add_tax_currency_vals(vals, down_payment_details)
        if is_credit_note:
            vals['discrepancyResponse'] = {'responseCode': self.l10n_ae_credit_note_reason}
        if preceding_invoices := self._cleartax_ae_get_preceding_invoices(down_payment_lines):
            # ClearTax reads IBG-03 from additionalDocumentReference, not invoiceDocumentReference as documented.
            vals['billingReference'] = [{
                'additionalDocumentReference': {
                    'id': invoice.name,
                    'issueDate': invoice.invoice_date and invoice.invoice_date.isoformat(),
                },
            } for invoice in preceding_invoices]
        if self.l10n_ae_beneficiary_id:
            vals['buyerCustomerParty'] = {'party': {'partyIdentification': [{'id': {'value': self.l10n_ae_beneficiary_id}}]}}
        if self.l10n_ae_principal_id:
            vals['sellerSupplierParty'] = {'party': {'partyIdentification': [{'id': {'value': self.l10n_ae_principal_id}}]}}
        if invoice_period := self._cleartax_ae_get_invoice_period_vals(lines):
            vals['invoicePeriod'] = invoice_period

        # IBT-022 on one line: ClearTax makes each line a cbc:Note, PINT allows one (ibr-sr-51).
        notes = [' '.join(html2plaintext(self.narration).split())] if self.narration else []
        if down_payment_lines and preceding_invoices:
            notes.append(self.env._(
                "Final invoice, advance payment(s) %(invoices)s deducted as paid amount.",
                invoices=', '.join(preceding_invoices.mapped('name')),
            ))
        if notes:
            vals['note'] = {'value': ' '.join(notes)}
        return vals

    def _cleartax_ae_get_base_lines(self):
        """ The lines' rounded tax details, with the gross amount and discount, by line. """
        self.ensure_one()
        AccountTax = self.env['account.tax']
        rounded_base_lines, _tax_lines = self._get_rounded_base_and_tax_lines()
        # Global rounding of tax_details using 6 digits, as the PINT export (account.edi.xml.ubl_pint).
        AccountTax._round_raw_total_excluded(rounded_base_lines, self.company_id)
        AccountTax._round_raw_total_excluded(rounded_base_lines, self.company_id, in_foreign_currency=False)
        AccountTax._add_and_round_raw_gross_total_excluded_and_discount(rounded_base_lines, self.company_id)
        AccountTax._add_and_round_raw_gross_total_excluded_and_discount(rounded_base_lines, self.company_id, in_foreign_currency=False)
        AccountTax._round_raw_gross_total_excluded_and_discount(rounded_base_lines, self.company_id)
        AccountTax._round_raw_gross_total_excluded_and_discount(rounded_base_lines, self.company_id, in_foreign_currency=False)
        return {base_line['record']: base_line for base_line in rounded_base_lines}

    def _cleartax_ae_get_tax_total_vals(self, lines, base_lines):
        """ The VAT breakdown by tax of the product lines, from their rounded tax details, so that it
        matches the booked VAT. A margin scheme discloses no VAT.
        """
        self.ensure_one()
        currency = self.currency_id.name
        is_margin_scheme = self._l10n_ae_has_transaction_type('00100000')
        tax_subtotals = []
        total_tax_amount = 0.0
        for tax, tax_lines in lines.grouped(lambda line: line.tax_ids[:1]).items():
            group_details = [base_lines[line]['tax_details'] for line in tax_lines]
            tax_amount = 0 if is_margin_scheme else sum(tax_data['tax_amount_currency'] for details in group_details for tax_data in details['taxes_data'])
            total_tax_amount += tax_amount
            tax_subtotals.append({
                'taxableAmount': self._cleartax_ae_amount(self.currency_id.round(sum(details['total_excluded_currency'] for details in group_details)), currency),
                'taxAmount': self._cleartax_ae_amount(self.currency_id.round(tax_amount), currency),
                'taxCategory': self._cleartax_ae_get_tax_category_vals(tax),
            })
        return {
            'taxAmount': self._cleartax_ae_amount(self.currency_id.round(total_tax_amount), currency),
            'taxSubtotal': tax_subtotals,
        }

    def _cleartax_ae_get_monetary_total_vals(self, invoice_lines, base_lines, down_payment_details):
        """ The document totals. A final invoice is at its full value: its down payments, VAT included,
        are its paid amount (MoF guidelines 12.2), the payable amount its own total.
        """
        self.ensure_one()
        currency = self.currency_id.name
        is_margin_scheme = self._l10n_ae_has_transaction_type('00100000')
        down_payment_excluded = sum(details['total_excluded_currency'] for details in down_payment_details)
        down_payment_tax = 0.0 if is_margin_scheme else sum(tax_data['tax_amount_currency'] for details in down_payment_details for tax_data in details['taxes_data'])
        payable = self.amount_untaxed if is_margin_scheme else self.amount_total
        # IBT-114: cash rounding, booked as untaxed or, on the biggest tax, as tax.
        rounding_lines = self.line_ids.filtered(lambda line: line.display_type == 'rounding')
        untaxed_rounding = self.direction_sign * sum(rounding_lines.filtered(lambda line: not line.tax_repartition_line_id).mapped('amount_currency'))
        tax_rounding = 0.0 if is_margin_scheme else self.direction_sign * sum(rounding_lines.filtered('tax_repartition_line_id').mapped('amount_currency'))
        totals = {
            'lineExtensionAmount': self._cleartax_ae_amount(self.currency_id.round(sum(base_lines[line]['tax_details']['total_excluded_currency'] for line in invoice_lines)), currency),
            'taxExclusiveAmount': self._cleartax_ae_amount(self.currency_id.round(self.amount_untaxed - untaxed_rounding - down_payment_excluded), currency),
            'taxInclusiveAmount': self._cleartax_ae_amount(self.currency_id.round(payable - untaxed_rounding - tax_rounding - down_payment_excluded - down_payment_tax), currency),
            'payableAmount': self._cleartax_ae_amount(payable, currency),
        }
        if not self.currency_id.is_zero(untaxed_rounding + tax_rounding):
            totals['payableRoundingAmount'] = self._cleartax_ae_amount(self.currency_id.round(untaxed_rounding + tax_rounding), currency)
        if not self.currency_id.is_zero(down_payment_excluded + down_payment_tax):
            totals['prepaidAmount'] = self._cleartax_ae_amount(self.currency_id.round(-(down_payment_excluded + down_payment_tax)), currency)
        return totals

    def _cleartax_ae_get_line_vals(self, line, tax_details):
        """ An invoice line, from its rounded tax details:
        - The price is the gross unit price, the discount a line allowance (IBG-27).
        - ibr-126-ae: the gross price is the base amount of a zero allowance.
        - BTAE-08 and BTAE-10 are in AED, no BTAE-08 on an exempt line (ibr-163-ae).
        """
        self.ensure_one()
        currency = self.currency_id.name
        company_currency = self.company_id.currency_id.name
        is_margin_scheme = self._l10n_ae_has_transaction_type('00100000')
        unece_code = line.product_uom_id._get_unece_code()
        gross_price = round(tax_details['gross_total_excluded_currency'] / line.quantity, 6) if line.quantity else 0.0
        tax_amount_aed = 0 if is_margin_scheme else self.company_id.currency_id.round(sum(tax_data['tax_amount'] for tax_data in tax_details['taxes_data']))
        tax_category_vals = self._cleartax_ae_get_tax_category_vals(line.tax_ids[:1], per_unit_amount=self._cleartax_ae_amount(gross_price, currency) if is_margin_scheme else None)
        line_vals = {
            'id': str(line.id),
            'invoicedQuantity': self._cleartax_ae_quantity(line.quantity, unece_code),
            'lineExtensionAmount': self._cleartax_ae_amount(tax_details['total_excluded_currency'], currency),
            'item': {
                'description': line.name or line.product_id.display_name,
                'name': line.product_id.display_name or line.name,
                'classifiedTaxCategory': [tax_category_vals],
            },
            'price': {
                'priceAmount': self._cleartax_ae_amount(gross_price, currency),
                'baseQuantity': self._cleartax_ae_quantity(1, unece_code),
                'allowanceCharge': {
                    'chargeIndicator': False,
                    'amount': self._cleartax_ae_amount(0, currency),
                    'baseAmount': self._cleartax_ae_amount(gross_price, currency),
                },
            },
            'itemPriceExtension': {
                'amount': self._cleartax_ae_amount(self.company_id.currency_id.round(tax_details['total_excluded'] + tax_amount_aed), company_currency),
            },
        }
        # GTIN, mandatory on a reverse charge ('AE') line.
        if line.product_id.barcode:
            line_vals['item']['standardItemIdentification'] = {'id': {'schemeID': '0160', 'value': line.product_id.barcode}}
        # Classified by its item type: the HS code for Goods, the service accounting code for
        # Services, both for Both (ibr-184-ae, ibr-185-ae, ibr-186-ae).
        if item_type := line.l10n_ae_item_type:
            line_vals['item']['commodityClassification'] = [{'commodityCode': {'value': item_type}}]
            if goods_type := line.l10n_ae_goods_service_type:
                line_vals['item']['commodityClassification'].append({'natureCode': {'value': goods_type}})
            if item_type in {'G', 'B'} and line.l10n_ae_hs_code:
                line_vals['item']['commodityClassification'].append({'itemClassificationCode': {'listID': 'HS', 'value': line.l10n_ae_hs_code}})
            if item_type in {'S', 'B'} and line.l10n_ae_service_accounting_code:
                line_vals['item']['additionalItemIdentification'] = {'id': {'schemeID': 'SAC', 'value': line.l10n_ae_service_accounting_code}}
        if line.discount:
            # 95: Discount, https://docs.peppol.eu/poac/ae/pint-ae/trn-invoice/codelist/UNCL5189/
            line_vals['allowanceCharge'] = [{
                'chargeIndicator': False,
                'allowanceChargeReasonCode': '95',
                'allowanceChargeReason': self.env._("Discount"),
                'multiplierFactorNumeric': line.discount,
                'amount': self._cleartax_ae_amount(tax_details['discount_amount_currency'], currency),
                'baseAmount': self._cleartax_ae_amount(tax_details['gross_total_excluded_currency'], currency),
            }]
        if tax_category_vals['id'] != 'E':
            line_vals['taxTotal'] = {
                'taxAmount': self._cleartax_ae_amount(0 if is_margin_scheme else self.currency_id.round(sum(
                    tax_data['tax_amount_currency'] for tax_data in tax_details['taxes_data'])), currency),
            }
            line_vals['itemPriceExtension']['taxTotal'] = {
                'taxAmount': self._cleartax_ae_amount(tax_amount_aed, company_currency),
            }
        return line_vals

    def _cleartax_ae_add_allowance_charge_vals(self, vals, global_discount_lines):
        """ The document allowances (IBG-20) and charges (IBG-21), one of each per tax category as in the PINT
        export: ClearTax shows a single one of several alike. A positive global discount line is a general
        upsell (ADK), a negative one a discount (95), as the UBL export.
        """
        self.ensure_one()
        currency = self.currency_id.name
        # https://docs.peppol.eu/poac/ae/pint-ae/trn-invoice/codelist/UNCL7161/ (charges)
        # https://docs.peppol.eu/poac/ae/pint-ae/trn-invoice/codelist/UNCL5189/ (allowances)
        allowance_charges = [{
            'chargeIndicator': is_charge,
            'allowanceChargeReasonCode': 'ADK' if is_charge else '95',
            'allowanceChargeReason': self.env._("General upsell") if is_charge else self.env._("Discount"),
            'amount': self._cleartax_ae_amount(self.currency_id.round(sum(abs(line.price_subtotal) for line in group_lines)), currency),
            'taxCategory': self._cleartax_ae_get_tax_category_vals(tax),
        } for (is_charge, tax), group_lines in global_discount_lines.grouped(
            lambda line: (line.price_subtotal > 0, line.tax_ids[:1]),
        ).items()]
        if allowance_charges:
            vals['allowanceCharge'] = allowance_charges
        if allowance_total := self.currency_id.round(
            sum(node['amount']['value'] for node in allowance_charges if not node['chargeIndicator'])
        ):
            vals['legalMonetaryTotal']['allowanceTotalAmount'] = self._cleartax_ae_amount(allowance_total, currency)
        if charge_total := self.currency_id.round(
            sum(node['amount']['value'] for node in allowance_charges if node['chargeIndicator'])
        ):
            vals['legalMonetaryTotal']['chargeTotalAmount'] = self._cleartax_ae_amount(charge_total, currency)

    def _cleartax_ae_get_payment_means_vals(self):
        """ The payment means, with the bank account of a credit transfer (30). """
        self.ensure_one()
        code, name = self.l10n_ae_get_payment_means_details()
        payment_means = {'paymentMeansCode': {'value': str(code), 'name': name}}
        # 30: Credit transfer, https://docs.peppol.eu/poac/ae/pint-ae/trn-invoice/codelist/UNCL4461/
        if code == 30 and self.partner_bank_id:
            # Without spaces, as the UBL export: base_iban formats the number with some.
            payment_means['payeeFinancialAccount'] = {'id': self.partner_bank_id.sanitized_account_number}
        return payment_means

    def _cleartax_ae_get_delivery_vals(self):
        """ The delivery address, None without one. ibr-152-ae: an export always has one, the customer's by
        default. The address is on the location too: ibr-152-ae checks that one.
        """
        self.ensure_one()
        if self.partner_shipping_id and self.partner_shipping_id != self.partner_id:
            delivery_partner = self.partner_shipping_id
        elif self._l10n_ae_has_transaction_type('00000001'):
            delivery_partner = self.partner_id
        elif self._is_exportable_as_self_invoice():
            buyer = self.company_id.partner_id
            delivery_partner = buyer.child_ids.filtered(lambda p: p.type == 'delivery')[:1] or buyer
        else:
            return None
        address = self._cleartax_ae_get_address_vals(delivery_partner)
        return {
            'deliveryLocation': {'address': address},
            'deliveryParty': {'postalAddress': address},
        }

    def _cleartax_ae_add_tax_currency_vals(self, vals, down_payment_details):
        """ A document in a foreign currency: the exchange rate, the VAT (IBT-111) and the total with VAT
        (BTAE-20) in AED, down payments added back.
        """
        self.ensure_one()
        company_currency = self.company_id.currency_id.name
        is_margin_scheme = self._l10n_ae_has_transaction_type('00100000')
        vals['taxCurrencyCode'] = company_currency
        vals['taxExchangeRate'] = {
            'sourceCurrencyCode': self.currency_id.name,
            'targetCurrencyCode': company_currency,
            # ibr-002-ae: at most 6 decimals.
            'calculationRate': self.invoice_currency_rate and round(1 / self.invoice_currency_rate, 6),
            'date': self.invoice_date and self.invoice_date.isoformat(),
        }
        down_payment_tax = 0.0 if is_margin_scheme else sum(tax_data['tax_amount'] for details in down_payment_details for tax_data in details['taxes_data'])
        vals['taxTotal'].append({
            'taxAmount': self._cleartax_ae_amount(0 if is_margin_scheme else self.company_id.currency_id.round(abs(self.amount_tax_signed) - down_payment_tax), company_currency),
        })
        vals['additionalDocumentReference'] = [{
            'id': 'aedtotal-incl-vat',
            'documentTypeCode': 'aedtotal-incl-vat',
            'documentDescription': format(
                abs(self.amount_untaxed_signed if is_margin_scheme else self.amount_total_signed)
                - sum(details['total_excluded'] for details in down_payment_details) - down_payment_tax,
                '.2f',
            ),
        }]

    def _cleartax_ae_get_preceding_invoices(self, down_payment_lines):
        """ The invoices a credit note credits (ibr-055-ae), none on a Volume Discount credit note; or the
        down payment invoices a final invoice deducts (MoF guidelines 17.1).
        https://mof.gov.ae/wp-content/uploads/2026/10/UAE-Electronic-Invoicing-Guidelines_En.pdf
        """
        self.ensure_one()
        if self._l10n_ae_is_credit_note():
            return self._l10n_ae_get_preceding_invoices() if self.l10n_ae_credit_note_reason != 'VD' else self.env['account.move']
        if 'sale_line_ids' in down_payment_lines._fields:
            return down_payment_lines.sale_line_ids.invoice_lines.move_id.filtered(lambda move: move != self and move.state == 'posted' and move.move_type == self.move_type and move._is_downpayment())
        return self.env['account.move']

    def _cleartax_ae_get_invoice_period_vals(self, lines):
        """ The invoicing period of a Summary invoice (ibr-138-ae) or with a billing frequency (BTAE-06):
        the lines' deferred dates, else the invoice date to its due date (ibr-co-19). None otherwise.
        """
        self.ensure_one()
        billing_frequency = self.invoice_payment_term_id.l10n_ae_billing_frequency
        if not self._l10n_ae_has_transaction_type('00010000') and not billing_frequency:
            return None
        lines_with_period = lines.filtered(lambda line: 'deferred_start_date' in line._fields and line.deferred_start_date and line.deferred_end_date)
        if lines_with_period:
            start_date = min(lines_with_period.mapped('deferred_start_date'))
            end_date = max(lines_with_period.mapped('deferred_end_date'))
        else:
            start_date = self.invoice_date
            end_date = self.invoice_date_due or self.invoice_date
        invoice_period = {
            'startDate': start_date and start_date.isoformat(),
            'endDate': end_date and end_date.isoformat(),
        }
        if billing_frequency:
            invoice_period['descriptionCode'] = billing_frequency
        return invoice_period
