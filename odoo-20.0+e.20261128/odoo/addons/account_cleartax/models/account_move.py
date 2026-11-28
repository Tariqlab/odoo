import base64
import json
import logging

from dateutil.relativedelta import relativedelta
from lxml import etree
from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import RedirectWarning, UserError
from odoo.tools import format_list, str2bool
from odoo.tools.binary import BinaryBytes

from odoo.addons.account_cleartax.lib.cleartax_client import ClearTaxClient

_logger = logging.getLogger(__name__)


class AccountMove(models.Model):
    _inherit = 'account.move'

    cleartax_send_state = fields.Selection(
        selection=[
            ('not_sent', "To Send"),
            ('pending', "Pending"),
            ('failed', "Failed"),
            ('submitted', "Submitted to Exchange Network"),
            ('sent', "Delivered to Buyer Network"),
            ('delivered', "Delivered to Buyer"),
        ],
        copy=False,
        readonly=True,
    )
    cleartax_authority_state = fields.Selection(
        string="Authority Reporting Status",
        selection=[
            ('not_submitted', "Authority Not Submitted"),
            ('processing', "Authority Processing"),
            ('accepted', "Authority Accepted"),
            ('rejected', "Authority Rejected"),
            ('withdrawn', "Authority Withdrawn"),
            ('failed', "Authority Failed"),
        ],
        copy=False,
        readonly=True,
        help="The reporting of the document to the tax authority (5C model), as ClearTax reports it.",
    )
    cleartax_setting_account_cleartax = fields.Boolean(related='company_id.setting_account_cleartax')
    cleartax_is_settled = fields.Boolean(compute='_compute_cleartax_is_settled')
    cleartax_predefined_endpoint = fields.Char(
        copy=False,
        readonly=True,
        help="The predefined endpoint the document was sent to instead of the buyer's, as it was when sending.",
    )
    cleartax_is_test_invoice = fields.Boolean(
        string="ClearTax Test Invoice",
        copy=False,
        help="Sent while the company's ClearTax mode was Test or Demo: not a real e-invoice.",
    )
    cleartax_document_id = fields.Char(
        copy=False,
        help="ClearTax's document ID: of a sent document, to fetch its status, or of a received one.",
    )
    cleartax_json_file = fields.Binary(
        string="ClearTax JSON",
        attachment=True,
        copy=False,
        help="The JSON last sent to ClearTax, without its PDF.",
    )

    # Two concurrent fetches (cron and manual) would otherwise both import the same document.
    _uniq_cleartax_document_id = models.Constraint(
        'unique (company_id, cleartax_document_id)',
        "A ClearTax document can only be imported once per company.",
    )

    def _cleartax_is_locked(self):
        """ Whether ClearTax holds the document, so it can't be reset to draft.
        Only a failed document, or one sent in test or demo, can be.
        """
        self.ensure_one()
        return (
            self.cleartax_send_state in {'pending', 'submitted', 'sent', 'delivered'}
            and not self.cleartax_is_test_invoice
        )

    def _compute_show_reset_to_draft_button(self):
        # EXTENDS 'account'
        super()._compute_show_reset_to_draft_button()
        self.filtered(lambda move: move._cleartax_is_locked()).show_reset_to_draft_button = False

    def button_draft(self):
        # EXTENDS 'account'
        if locked_moves := self.filtered(lambda move: move._cleartax_is_locked()):
            raise UserError(
                self.env._(
                    "To preserve accounting integrity, invoices sent to ClearTax cannot be reset to draft: %(moves)s. "
                    "Please create new invoices instead.",
                    moves=format_list(self.env, locked_moves.mapped('display_name')),
                )
            )
        res = super().button_draft()
        # Sent again as a new document: forget the previous submission.
        self.filtered('cleartax_send_state').write({
            'cleartax_send_state': False,
            'cleartax_authority_state': False,
            'cleartax_is_test_invoice': False,
            'cleartax_document_id': False,
            'cleartax_predefined_endpoint': False,
        })
        return res

    def _cleartax_log_error(self, title, messages):
        """ Log a ClearTax error in the chatter. """
        self.ensure_one()
        self._message_log(body=Markup('%s<br/>%s') % (title, messages))

    def _cleartax_raise_error(self, message):
        """ Raise a ClearTax error, with the JSON last sent to download in debug mode.
        Commits first, so that what was written (the chatter note included) is kept.
        """
        self.ensure_one()
        # The raise rolls the transaction back: commit first, or the chatter note and the state
        # ClearTax answered with would be lost.
        if self._can_commit():
            self.env.cr.commit()
        if self.cleartax_json_file and self.env.user.has_group('base.group_no_one'):
            raise RedirectWarning(
                message,
                {
                    'type': 'ir.actions.act_url',
                    'url': f"/web/content/account.move/{self.id}/cleartax_json_file/{self.name.replace('/', '_')}_cleartax.json?download=true",
                    'target': 'download',
                },
                self.env._("Download JSON"),
            )
        raise UserError(message)

    def _cleartax_get_document_name(self, is_test):
        """ The document's name in the chatter messages. """
        if self.is_purchase_document():
            return self.env._("Test self-billed invoice") if is_test else self.env._("Self-billed invoice")
        return self.env._("Test Invoice") if is_test else self.env._("Invoice")

    def _cleartax_get_send_error_title(self, is_test):
        """ Chatter title of a document that failed to be sent. """
        return self.env._("ClearTax Error: %(document)s failed to be sent", document=self._cleartax_get_document_name(is_test))

    def _cleartax_get_sent_message(self, is_test):
        """ Chatter message of a document delivered to its recipient. """
        document = self._cleartax_get_document_name(is_test)
        if self.is_purchase_document():
            message = self.env._("ClearTax Success: %(document)s received by the seller successfully.", document=document)
        else:
            message = self.env._("ClearTax Success: %(document)s received by the buyer successfully.", document=document)
        return f"{message} {self.env._('This is not a legal document.')}" if is_test else message

    def _cleartax_get_predefined_endpoint(self):
        """ The predefined endpoint the document goes to instead of the buyer's, False if none.
        To override per country.
        """
        return False

    @api.depends('cleartax_send_state', 'cleartax_authority_state', 'cleartax_predefined_endpoint')
    def _compute_cleartax_is_settled(self):
        """ Delivered and accepted by the authority. A document sent to a predefined endpoint is
        never delivered: submitted is its end.
        """
        for move in self:
            move.cleartax_is_settled = move.cleartax_authority_state == 'accepted' and (
                move.cleartax_send_state == 'delivered'
                or (move.cleartax_send_state in {'submitted', 'sent'} and bool(move.cleartax_predefined_endpoint))
            )

    def _cleartax_get_document_vals(self):
        """ The document sent to ClearTax. To override per country. """
        return {}

    def _cleartax_get_einvoice_type(self):
        """ SALES for an invoice, PURCHASE for a self-billed invoice. """
        self.ensure_one()
        return 'PURCHASE' if self.is_purchase_document() else 'SALES'

    def _cleartax_send_document(self, pdf=None):
        """ Send the document to ClearTax.

        :param pdf: the document's PDF, embedded in what is sent: its attachment, or its values.
        :returns: None on success, else an error dict {'code', 'message'}.
        """
        self.ensure_one()
        company = self.company_id
        if not company._cleartax_get_node_headers():
            return {
                'code': 'MISSING_TAX_ID',
                'message': self.env._(
                    "Please set the tax ID of %(company)s before sending to ClearTax.",
                    company=company.display_name,
                ),
            }

        document_vals = self._cleartax_get_document_vals()
        mode = company._get_cleartax_edi_mode()
        self.cleartax_is_test_invoice = mode in {'test', 'demo'}
        if mode == 'demo':
            self._cleartax_send_demo_document(document_vals)
            return None

        try:
            with ClearTaxClient(company) as client:
                status_code, response = client.send_documents(
                    documents=[self._cleartax_get_send_vals(document_vals, pdf)],
                    einvoice_type=self._cleartax_get_einvoice_type(),
                )
        except UserError as e:
            return {'code': 'AUTH_ERROR', 'message': str(e)}

        document_responses = (response or {}).get('DocumentResponses') or []
        doc_response = document_responses[0] if document_responses else {}
        # Documented as a boolean, but ClearTax answers "true" or "false".
        is_success = str2bool(doc_response.get('Success', 'false'), default=False)
        # No answer (timeout, gateway page, server error), or no document ID to follow it with:
        # ClearTax may have received the document, so it isn't marked as failed. Sent again, ClearTax
        # answers with the earlier submission if it did (DUP-202).
        if (
            response is None
            or status_code >= 500
            or (is_success and not doc_response.get('DocumentId'))
        ):
            return {
                'code': 'UNREACHABLE',
                'message': self.env._("ClearTax did not answer, the document may not have been received. Please try again later."),
            }

        if not is_success:
            return self._cleartax_handle_rejected_document(
                document_vals, status_code, doc_response.get('ErrorDetails') or response.get('ErrorDetails') or [],
            )
        # DUP-202: ClearTax already has a document of this number (its UniqueId: TIN, number, type and
        # year), whatever the uniqueIdentifier, and answers with it. It carries that document's UUID
        # (BTAE-07): ours when this one was sent before without an answer, else another document's.
        if any(warning.get('Code') == 'DUP-202' for warning in doc_response.get('WarningDetails') or []):
            if doc_response.get('Uuid') != document_vals.get('uuid'):
                self.cleartax_send_state = 'failed'
                return {
                    'code': 'DUPLICATE',
                    'message': self.env._(
                        "ClearTax already has an invoice numbered %(number)s: this one was not sent. "
                        "Please send this invoice under another sequence number.",
                        number=self.name,
                    ),
                }
            self._message_log(body=self.env._("ClearTax already had this invoice: it returned the earlier submission."))
        self._cleartax_handle_accepted_document(document_vals, doc_response)
        return None

    def _cleartax_get_send_vals(self, document_vals, pdf=None):
        """ The document as ClearTax's Send Document API takes it, its PDF embedded as in the UBL export
        (IBG-24). The JSON kept on the document is without it.
        """
        self.ensure_one()
        company = self.company_id
        if pdf:
            document_vals = {
                **document_vals,
                'additionalDocumentReference': [
                    *document_vals.get('additionalDocumentReference', []),
                    {
                        'id': pdf['name'],
                        'attachment': {'embeddedDocumentBinaryObject': {
                            'value': base64.b64encode(pdf['raw']).decode(),
                            'mimeCode': 'application/pdf',
                            'filename': pdf['name'],
                        }},
                    },
                ],
            }
        return {
            'documentData': base64.b64encode(json.dumps(document_vals).encode()).decode(),
            'documentFormat': 'JSON',
            # Mandatory, unique per document.
            'uniqueIdentifier': f"{company.vat or company.id}_{self.name}_{self.id}".replace('/', '-').replace(' ', ''),
            'customFields': {'Internal Number': self.name},
        }

    def _cleartax_send_demo_document(self, document_vals):
        """ Nothing reaches ClearTax in demo: the document is delivered and accepted. """
        self.ensure_one()
        self.write({
            'cleartax_send_state': 'delivered',
            'cleartax_authority_state': 'accepted',
            'cleartax_predefined_endpoint': self._cleartax_get_predefined_endpoint(),
        })
        self._cleartax_attach_document_json(document_vals)
        self.message_post(body=self._cleartax_get_sent_message(is_test=True))

    def _cleartax_handle_rejected_document(self, document_vals, status_code, errors):
        """ Mark the document ClearTax rejected as failed, the JSON sent attached.

        :returns: the error dict.
        """
        self.ensure_one()
        messages = '\n'.join(error.get('ErrorMessage', '') for error in errors) or self.env._(
            "ClearTax rejected the document without a specific error message.",
        )
        # 403: the company's TRN/TIN is not one of the client secret's ClearTax account.
        if status_code == 403 or 'forbidden' in messages.lower():
            messages = self.env._(
                "Please check that the company's VAT (TRN) and the ClearTax Client Secret belong "
                "to the same ClearTax account.",
            )
        self.cleartax_send_state = 'failed'
        self._cleartax_attach_document_json(document_vals)
        return {'code': 'REJECTED', 'message': messages}

    def _cleartax_handle_accepted_document(self, document_vals, doc_response):
        """ Mark the document ClearTax accepted as pending: the status cron follows it from here.
        Its status is also fetched right away.
        """
        self.ensure_one()
        self.write({
            'cleartax_send_state': 'pending',
            'cleartax_document_id': doc_response['DocumentId'],
            'cleartax_predefined_endpoint': self._cleartax_get_predefined_endpoint(),
        })
        self._cleartax_attach_document_json(document_vals)
        # In a savepoint: a failing status check must not roll back the send, or it would be sent twice.
        try:
            with self.env.cr.savepoint():
                self._cleartax_get_document_status()
        except Exception:
            _logger.exception("Failed to fetch the ClearTax status of %s right after sending it", self.display_name)

    def _cleartax_attach_document_json(self, document_vals):
        """ Attach the JSON sent to ClearTax, without its PDF, replacing the previous attempt's. """
        self.ensure_one()
        self.cleartax_json_file = BinaryBytes(json.dumps(document_vals, indent=2, ensure_ascii=False).encode())

    def cleartax_get_document_status(self):
        """ Fetch the document's status from ClearTax, raising on failure. """
        if error := self._cleartax_get_document_status():
            self._cleartax_raise_error(self.env._(
                "Odoo could not fetch %(document)s's status from ClearTax:\n%(message)s",
                document=self.display_name,
                message=error['message'],
            ))
        return True

    def _cleartax_is_in_current_mode(self):
        """ Whether ClearTax is still in the mode the document was sent in, to fetch its status: a
        test document only exists in ClearTax's sandbox, a production one only in production.
        """
        self.ensure_one()
        return self.company_id._get_cleartax_edi_mode() == ('test' if self.cleartax_is_test_invoice else 'prod')

    def _cleartax_get_document_status(self):
        """ Fetch the document's status from ClearTax and apply it.

        :returns: False on success, else an error dict {'code', 'message'}.
        """
        self.ensure_one()
        if not self.cleartax_document_id:
            return {
                'code': 'NO_DOCUMENT_ID',
                'message': self.env._("This document has not been sent to ClearTax yet."),
            }
        if not self._cleartax_is_in_current_mode():
            return {
                'code': 'OTHER_MODE',
                'message': self.env._(
                    "This document was sent in test mode: switch ClearTax back to test mode to fetch its status.",
                ) if self.cleartax_is_test_invoice else self.env._(
                    "This document was sent in production: switch ClearTax back to production to fetch its status.",
                ),
            }

        try:
            with ClearTaxClient(self.company_id) as client:
                status_code, response = client.get_document_status(
                    document_id=self.cleartax_document_id,
                    einvoice_type=self._cleartax_get_einvoice_type(),
                )
        except UserError as e:
            return {'code': 'AUTH_ERROR', 'message': str(e)}

        # No answer: the state is kept for the next poll. Not logged, the cron would log it on every move.
        if response is None:
            return {
                'code': 'UNREACHABLE',
                'message': self.env._("ClearTax could not be reached. Please try again later."),
            }

        if status_code != 200:
            messages = '\n'.join(
                error.get('ErrorMessage', '') for error in response.get('ErrorDetails') or []
            ) or self.env._("ClearTax could not return a status for this document.")
            self._cleartax_log_error(self.env._("ClearTax Error: Unable to Retrieve Status from ClearTax\n"), messages)
            return {'code': 'STATUS_CHECK_FAILED', 'message': messages}

        was_settled = self.cleartax_is_settled
        self._cleartax_apply_authority_status(response)
        self._cleartax_apply_send_status(response)
        if not was_settled and self.cleartax_is_settled and (endpoint := self.cleartax_predefined_endpoint):
            self.message_post(body=self.env._(
                "ClearTax Success: Test Invoice delivered to the pre-defined endpoint, %(endpoint)s successfully. "
                "This is not a legal document.",
                endpoint=endpoint,
            ) if self.cleartax_is_test_invoice else self.env._(
                "ClearTax Success: Invoice delivered to the pre-defined endpoint, %(endpoint)s successfully.",
                endpoint=endpoint,
            ))
        return False

    def _cleartax_apply_authority_status(self, response):
        """ Apply the tax authority's status of a Status Check answer, logging a rejection. """
        self.ensure_one()
        reporting = next(
            (details for details in response.get('ReportingDetails') or [] if details.get('ActionType') == 'TAX_REPORTING'),
            {},
        )
        # ClearTax's Government Reporting Status, lowercased, is the state:
        # https://cleartax-unified-api.netlify.app/statuses/government-reporting-status-values
        authority_state = (reporting.get('Status') or '').lower()
        if (
            authority_state not in dict(self._fields['cleartax_authority_state'].selection)
            or authority_state == self.cleartax_authority_state
        ):
            return
        self.cleartax_authority_state = authority_state
        if authority_state in {'rejected', 'failed'}:
            self._cleartax_log_error(
                self.env._("Authority Reporting Error: Test Invoice reporting failed") if self.cleartax_is_test_invoice
                else self.env._("Authority Reporting Error: Invoice reporting failed"),
                # Their format isn't documented.
                '\n'.join(
                    f"{reason.get('Code')}: {', '.join(reason.get('Messages') or [])}" if isinstance(reason, dict) else str(reason)
                    for reason in reporting.get('StatusReasons') or []
                ) or dict(self._fields['cleartax_authority_state'].selection)[authority_state],
            )

    def _cleartax_apply_send_status(self, response):
        """ Apply the delivery status of a Status Check answer, logging a failure or the delivery. """
        self.ensure_one()
        status = response.get('Status') or ''
        # ClearTax's Document Status, lowercased -> cleartax_send_state:
        # https://cleartax-unified-api.netlify.app/statuses/document-status-values
        new_state = {
            'pending': 'pending',
            'failed': 'failed',
            'submitted to exchange network': 'submitted',
            'delivered to buyer network': 'sent',
            'delivered to seller network': 'sent',
            'delivered to buyer': 'delivered',
            'delivered to seller': 'delivered',
        }.get(status.lower())
        if not new_state:
            _logger.warning("Unknown ClearTax status %r for %s", status, self.display_name)
            return
        if new_state == self.cleartax_send_state:
            return
        was_delivered = self.cleartax_send_state in {'sent', 'delivered'}
        self.cleartax_send_state = new_state
        if new_state == 'failed':
            self._cleartax_log_error(
                self._cleartax_get_send_error_title(self.cleartax_is_test_invoice),
                '\n'.join(error.get('ErrorMessage', '') for error in response.get('ErrorDetails') or []),
            )
        elif new_state in {'sent', 'delivered'} and not was_delivered and not self.cleartax_predefined_endpoint:
            self.message_post(body=self._cleartax_get_sent_message(self.cleartax_is_test_invoice))

    @api.model
    def _cleartax_get_in_flight_domain(self):
        """ Documents not settled yet by ClearTax or the tax authority. """
        return [
            ('cleartax_document_id', '!=', False),
            '|', '|',
            ('cleartax_send_state', 'in', ['pending', 'submitted', 'sent']),
            ('cleartax_authority_state', 'in', ['not_submitted', 'processing']),
            '&',
            ('cleartax_send_state', '=', 'delivered'),
            ('cleartax_authority_state', '=', False),
            # Settled at a predefined endpoint: never delivered, submitted or sent is its end.
            '!', '&', '&',
            ('cleartax_predefined_endpoint', '!=', False),
            ('cleartax_send_state', 'in', ['submitted', 'sent']),
            ('cleartax_authority_state', '=', 'accepted'),
        ]

    def _cleartax_refresh_documents_status(self):
        """ Fetch the status of these documents, each in its company.
        One document's failure is logged and does not stop the others, unless ClearTax can't be reached:
        the next documents would wait for it too.
        """
        for company, moves in self.filtered(lambda move: not move.cleartax_is_settled and move._cleartax_is_in_current_mode()).grouped('company_id').items():
            for move in moves.with_company(company):
                error = False
                try:
                    with self.env.cr.savepoint():
                        if error := move._cleartax_get_document_status():
                            _logger.warning("Failed to fetch ClearTax status for %s: %s", move.display_name, error['message'])
                except Exception:
                    _logger.exception("Failed to fetch ClearTax status for %s", move.display_name)
                # Keep each status: the invoices aren't locked for the whole run, and a cron out of
                # time picks up where it stopped.
                if self._can_commit() and not self.env['ir.cron']._commit_progress(1):
                    return
                if error and error['code'] == 'UNREACHABLE':
                    raise UserError(error['message'])
                # Only this company can't log in: the others are still fetched.
                if error and error['code'] == 'AUTH_ERROR':
                    break

    def _cron_cleartax_get_document_status(self):
        """ Fetch the status of every document not settled yet. """
        self.search([
            *self._cleartax_get_in_flight_domain(),
            ('company_id.setting_account_cleartax', '=', True),
        ])._cleartax_refresh_documents_status()

    # -------------------------------------------------------------------------
    # IMPORT
    # -------------------------------------------------------------------------

    def _cleartax_get_documents(self):
        """ Import the purchase documents received since the last fetch, by 7-day windows. A window
        is read again on the next run until all its documents are imported.
        """
        company = self.env.company
        if (
            not company.setting_account_cleartax
            or not company._cleartax_get_node_headers()
            or company._get_cleartax_edi_mode() == 'demo'
            or not company.sudo().cleartax_client_secret
        ):
            return
        today = fields.Date.today()
        # From the date the documents were last fetched up to, a month ago the first time.
        window_start = company.cleartax_last_fetched_date or today - relativedelta(months=1)
        # Once a document failed, the date stays before its window, for the next run to read it
        # again; the later windows are still imported.
        failed = False
        with ClearTaxClient(company) as client:
            while window_start <= today:
                # ClearTax queries 7 days at most.
                window_end = min(window_start + relativedelta(days=6), today)
                all_imported = self._cleartax_import_window(client, window_start, window_end)
                if all_imported is None:
                    # This window is read again on the next run.
                    return
                failed = failed or not all_imported
                if not failed:
                    # Up to today at most: the next run reads today again.
                    company.sudo().cleartax_last_fetched_date = window_end
                window_start = window_end + relativedelta(days=1)

    @api.model
    def _cleartax_import_window(self, client, start_date, end_date):
        """ Import the documents received in a date range, page by page.

        :returns: True once all are imported, False if one failed or there are more than 200 pages,
            None if ClearTax didn't list them or the cron is out of time.
        """
        page_size = 1000  # ClearTax's maximum.
        all_imported = True
        # ClearTax's answer has no total count: bounds the pages read, in case it never ends.
        for page_number in range(200):
            response = self._cleartax_import_call(
                client.query_purchase_documents,
                start_date=str(start_date), end_date=str(end_date), page_number=page_number, page_size=page_size,
            )
            if response is None:
                return None
            documents = response.get('Documents') or []
            for document in self._cleartax_filter_new_documents(documents):
                content = self._cleartax_import_call(client.get_purchase_document_xml, document_id=document['DocumentId'])
                if content is None:
                    all_imported = False
                    continue
                self._cleartax_create_bill(document['DocumentId'], content)
                # Keep each imported bill: a later failure rolls back to here, and the bills
                # already imported aren't created again.
                if self._can_commit() and not self.env['ir.cron']._commit_progress(1):
                    return None
            if len(documents) < page_size:
                return all_imported
        _logger.warning("ClearTax listed more than 200 pages of documents from %s to %s.", start_date, end_date)
        return False

    @api.model
    def _cleartax_import_call(self, call, **kwargs):
        """ The answer of a ClearTax call of the import, None when ClearTax gave none: the client
        doesn't raise, and a failure must not read as "no documents".
        """
        try:
            status_code, response = call(**kwargs)
        except UserError as error:  # No access token.
            _logger.warning("ClearTax %s failed for %s: %s", call.__name__, self.env.company.display_name, error)
            return None
        if response is None or status_code >= 400:
            _logger.warning("ClearTax %s failed for %s: HTTP %s %s", call.__name__, self.env.company.display_name, status_code, response)
            return None
        return response

    @api.model
    def _cleartax_filter_new_documents(self, documents):
        """ The listed documents not imported yet, once each, by document ID: the listing can repeat a
        document, holds the self-billed documents the company sent, and several senders can use the
        same document number.
        """
        documents_by_id = {doc['DocumentId']: doc for doc in documents if doc.get('DocumentId')}
        existing_document_ids = self.search_fetch([
            *self._check_company_domain(self.env.company),
            ('cleartax_document_id', 'in', list(documents_by_id)),
        ], ['cleartax_document_id']).mapped('cleartax_document_id')
        return [doc for document_id, doc in documents_by_id.items() if document_id not in existing_document_ids]

    @api.model
    def _cleartax_create_bill(self, document_id, content):
        """ A draft bill from a received document's Peppol XML, like an uploaded file: a document that
        can't be decoded is still imported, the error logged on it.
        """
        # The invoice comes in its Peppol envelope (SBDH), as its last element. Content that isn't XML
        # is imported as it is: the import logs the error on the bill.
        try:
            envelope = etree.fromstring(content)
        except etree.XMLSyntaxError:
            envelope = None
        if envelope is not None and etree.QName(envelope).localname == 'StandardBusinessDocument':
            content = etree.tostring(envelope[-1])
        attachment = self.env['ir.attachment'].create({
            'name': 'attachment.xml',
            'raw': content,
            'type': 'binary',
            'mimetype': 'application/xml',
        })
        bill = self.env.company.cleartax_purchase_journal_id.with_context(
            default_move_type='in_invoice',
            default_cleartax_document_id=document_id,
            default_message_main_attachment_id=attachment.id,
        )._create_document_from_attachment(attachment.ids)
        if bill.ref:
            attachment.name = f'{bill.ref}.xml'
        bill._message_log(body=self.env._("ClearTax document has been received successfully"))

    def _cron_cleartax_get_new_purchase_documents(self):
        """ Import the documents received by every ClearTax company.
        One company's failure does not stop the others.
        """
        for company in self.env['res.company'].sudo().search([('setting_account_cleartax', '=', True)]):
            try:
                self.with_company(company)._cleartax_get_documents()
            except Exception:
                if self._can_commit():
                    self.env['ir.cron']._rollback_progress()
                _logger.exception("Failed to fetch ClearTax purchase documents for %s", company.display_name)
            # Keep the company's last fetched date, then stop if the cron is out of time.
            if self._can_commit() and not self.env['ir.cron']._commit_progress():
                break
