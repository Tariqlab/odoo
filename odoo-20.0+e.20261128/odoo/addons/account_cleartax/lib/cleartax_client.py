import logging
import uuid

import requests

_logger = logging.getLogger(__name__)


class ClearTaxClient:
    """ ClearTax's API for a company, used as a context manager: its calls share an HTTP session.

    Each call returns its HTTP status and its answer: JSON, or the bytes of an XML artefact. No
    status when ClearTax didn't answer, no answer when it is neither (e.g. a gateway page).
    """

    def __init__(self, company):
        self.company = company
        self.base_url = (
            'https://api-sandbox.mea.cleartax.com'
            if company._get_cleartax_edi_mode() != 'prod'
            else 'https://api.mea.cleartax.com'
        )
        self.session = requests.Session()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.session.close()

    def _request(self, method, endpoint, headers=None, params=None, json=None):
        url = f'{self.base_url}/{endpoint}'
        try:
            response = self.session.request(method, url, headers=headers, params=params, json=json, timeout=60)
        except requests.RequestException as e:
            _logger.warning("ClearTax %s %s failed: %s", method, url, e)
            return None, None
        _logger.debug("ClearTax %s %s: HTTP %s", method, url, response.status_code)
        # Get XML Artefacts answers the document's XML, but its errors in JSON like every other API.
        # Anything else, like a gateway's HTML page, has no answer.
        if 'xml' in response.headers.get('Content-Type', ''):
            return response.status_code, response.content
        try:
            return response.status_code, response.json()
        except ValueError:
            return response.status_code, None

    def _document_request(self, method, endpoint, params=None, json=None):
        """ A call to the document APIs, with the company's access token. The token is renewed once
        it expires, but ClearTax can also revoke it before: then the call is sent again with a new one.
        """
        headers = {
            **self.company._cleartax_get_node_headers(),
            'x-clear-branch': '',  # No branch: the TRN's own entity.
            'x-clear-country-code': self.company._cleartax_get_supported_country_code(),
            'x-request-id': str(uuid.uuid4()),
        }
        status_code, data = self._request(method, endpoint, params=params, json=json, headers={
            **headers, 'x-cleartax-auth-token': self.company._cleartax_get_access_token(),
        })
        if status_code == 401:
            self.company._cleartax_invalidate_token()
            status_code, data = self._request(method, endpoint, params=params, json=json, headers={
                **headers, 'x-cleartax-auth-token': self.company._cleartax_get_access_token(),
            })
        return status_code, data

    def get_token(self, client_secret):
        """ Generate Access Token API. """
        return self._request('GET', 'integration/v1/authz/token', headers={'x-clear-client-secret': client_secret})

    def send_documents(self, documents, einvoice_type):
        """ Send Document API. """
        return self._document_request(
            'POST', 'einvoice/v1/documents/send',
            params={'einvoice-type': einvoice_type},
            json={'documents': documents, 'schema': 'CLEAR_UNIFIED_SCHEMA'},
        )

    def get_document_status(self, document_id, einvoice_type):
        """ Status Check API. """
        return self._document_request(
            'GET', f'einvoice/v1/documents/{document_id}/status',
            params={'einvoice-type': einvoice_type},
        )

    def query_purchase_documents(self, start_date, end_date, page_number, page_size):
        """ Get Document Nos API: the purchase documents received in a date range. """
        return self._document_request('GET', 'einvoice/v1/documents/query', params={
            'start-date': start_date,
            'end-date': end_date,
            'filter-type': 'RECEIVED_DATE',
            'einvoice-type': 'PURCHASE',
            'page-number': page_number,
            'page-size': page_size,
        })

    def get_purchase_document_xml(self, document_id):
        """ Get XML Artefacts API: a received purchase document's Peppol XML, in its envelope. """
        return self._document_request('GET', 'einvoice/v1/documents/artefacts/download', params={
            'einvoice-type': 'PURCHASE',
            'document-id': document_id,
            'artefact-type': 'DOCUMENT_EXCHANGE',
        })
