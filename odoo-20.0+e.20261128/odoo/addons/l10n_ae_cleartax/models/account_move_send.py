from markupsafe import Markup

from odoo import api, models
from odoo.exceptions import UserError


class AccountMoveSend(models.AbstractModel):
    _inherit = 'account.move.send'

    @api.model
    def _is_cleartax_ae_applicable(self, move):
        """ Whether ClearTax sends the document: e-invoiced as PINT AE, and not accepted by ClearTax yet. """
        return (
            move.cleartax_send_state not in {'pending', 'submitted', 'sent', 'delivered'}
            and move._l10n_ae_is_sent_by_peppol()
            and (move.is_sale_document() or move._is_exportable_as_self_invoice())
            and move.company_id._cleartax_get_supported_country_code() == 'AE'
            and move.company_id.setting_account_cleartax
        )

    def _get_all_extra_edis(self) -> dict:
        # EXTENDS 'account'
        res = super()._get_all_extra_edis()
        label = {
            'test': self.env._("by ClearTax (Test)"),
            'demo': self.env._("by ClearTax (Demo)"),
        }.get(self.env.company._get_cleartax_edi_mode(), self.env._("by ClearTax"))
        res['cleartax_ae'] = {'label': label, 'is_applicable': self._is_cleartax_ae_applicable}
        return res

    def _is_applicable_to_company(self, method, company):
        # EXTENDS 'account_peppol'
        # ClearTax delivers on Peppol: Odoo's own Peppol would send the invoice a second time.
        if method == 'peppol' and company.setting_account_cleartax:
            return False
        return super()._is_applicable_to_company(method, company)

    # -------------------------------------------------------------------------
    # ALERTS
    # -------------------------------------------------------------------------

    def _get_alerts(self, moves, moves_data):
        # EXTENDS 'account'
        alerts = super()._get_alerts(moves, moves_data)

        # ClearTax sends on Peppol: don't suggest Odoo's own.
        if moves.company_id.filtered('setting_account_cleartax'):
            alerts.pop('account_peppol_partner_want_peppol', None)

        cleartax_moves = moves.filtered(lambda m: 'cleartax_ae' in moves_data[m]['extra_edis'])
        if not cleartax_moves:
            return alerts

        alerts.update(cleartax_moves.company_id._cleartax_export_check())
        alerts.update(cleartax_moves.filtered(lambda m: not m.is_sale_document() or not (
            m._l10n_ae_has_transaction_type('00000001')
            or m.commercial_partner_id.with_company(m.company_id).peppol_verification_state == 'valid'
        )).commercial_partner_id._cleartax_export_check())
        alerts.update(self._l10n_ae_pint_get_moves_alerts(cleartax_moves))
        # IBR-027: no negative price. A global discount line is a document allowance, as in the PINT export.
        if negative_lines := cleartax_moves.invoice_line_ids.filtered(
            lambda line: line.display_type == 'product' and line.price_unit < 0
            and not (line.extra_tax_data or {}).get('computation_key', '').startswith('global_discount'),
        ):
            alerts['l10n_ae_cleartax_negative_price'] = {
                'message': self.env._("Please set a positive price on the invoice line(s) (IBR-027)."),
                'level': 'danger',
                'action': negative_lines.move_id._get_records_action(),
                'action_text': self.env._("View Invoice(s)"),
            }
        if unregistered_vendors := cleartax_moves.filtered(
            lambda m: m._is_exportable_as_self_invoice()
            and m.commercial_partner_id.with_company(m.company_id).peppol_verification_state != 'valid',
        ).commercial_partner_id:
            alerts['l10n_ae_cleartax_vendor_not_on_peppol'] = {
                'message': self.env._(
                    "A self-billed invoice is delivered to the vendor, who must be on Peppol to receive it. "
                    "Please check the Peppol registration of the vendor(s).",
                ),
                'level': 'danger',
                'action': unregistered_vendors._get_records_action(),
                'action_text': self.env._("View Partner(s)"),
            }
        return alerts

    # -------------------------------------------------------------------------
    # BUSINESS ACTIONS
    # -------------------------------------------------------------------------

    @api.model
    def _call_web_service_after_invoice_pdf_render(self, invoices_data):
        """ Send to ClearTax once the PDF is rendered: it's embedded in the document, as in the UBL export. """
        # EXTENDS 'account'
        super()._call_web_service_after_invoice_pdf_render(invoices_data)
        for invoice, invoice_data in invoices_data.items():
            if 'cleartax_ae' not in invoice_data['extra_edis']:
                continue
            vendor = invoice.commercial_partner_id
            if (
                invoice._is_exportable_as_self_invoice()
                and vendor.with_company(invoice.company_id).peppol_verification_state != 'valid'
            ):
                # MoF guidelines 10.3: no predefined endpoint for a vendor.
                error = {'message': self.env._(
                    "%(vendor)s is not registered on Peppol: a self-billed invoice is delivered to the vendor, "
                    "who must be on Peppol to receive it.",
                    vendor=vendor.display_name,
                )}
            else:
                # A user error is shown like ClearTax's own, without rolling back the invoices it
                # already accepted. Anything else is a bug: it propagates with its traceback.
                try:
                    with self.env.cr.savepoint():
                        error = invoice._cleartax_send_document(invoice.invoice_pdf_report_id or invoice_data.get('pdf_attachment_values'))
                except UserError as e:
                    error = {'message': str(e)}
                # Keep what ClearTax accepted: a later invoice's failure would roll it back, and it would be sent again.
                if not error and self._can_commit():
                    self.env.cr.commit()
            if error:
                invoice_data['error'] = {
                    'error_title': self.env._("Error while sending e-invoice to ClearTax:"),
                    'errors': [line for line in error['message'].split('\n') if line.strip()],
                    'is_cleartax_error': True,
                    'is_cleartax_unreachable': error.get('code') == 'UNREACHABLE',
                }

    @api.model
    def _hook_if_errors(self, moves_data, allow_raising=True):
        """ Log the error of a document ClearTax refused, and show it with the JSON sent. """
        # EXTENDS 'account'
        if not allow_raising:
            return super()._hook_if_errors(moves_data, allow_raising=allow_raising)
        for move, move_data in moves_data.items():
            error = move_data['error']
            # Another service's error can be a plain string.
            if not isinstance(error, dict) or not error.get('is_cleartax_error'):
                continue
            move._cleartax_log_error(
                # The document stays to send: it didn't fail, ClearTax didn't answer.
                self.env._("ClearTax Error: Could not reach ClearTax") if error.get('is_cleartax_unreachable')
                else move._cleartax_get_send_error_title(move.company_id._get_cleartax_edi_mode() != 'prod'),
                Markup('<br/>').join(error['errors']),
            )
            move._cleartax_raise_error(self._format_error_text(error))
        return super()._hook_if_errors(moves_data, allow_raising=allow_raising)

    def _link_invoice_documents(self, invoices_data):
        # EXTENDS 'account'
        super()._link_invoice_documents(invoices_data)
        for invoice, invoice_data in invoices_data.items():
            if 'cleartax_ae' in invoice_data.get('extra_edis', {}):
                # Sent once handed to ClearTax, not once delivered.
                invoice.is_move_sent = invoice.cleartax_send_state in {'pending', 'submitted', 'sent', 'delivered'}
