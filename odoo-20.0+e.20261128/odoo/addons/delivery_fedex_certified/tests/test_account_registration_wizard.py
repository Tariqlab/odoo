# Part of Odoo. See LICENSE file for full copyright and licensing details.
import json
from unittest.mock import patch

import requests

from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger


@tagged('post_install', '-at_install')
class TestFedexAccountRegistrationWizard(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        cls.carrier = cls.env['delivery.carrier'].create({
            'name': "FedEx",
            'delivery_type': 'fedex_certified',
            'product_id': cls.env['product.product'].create({
                'name': "FedEx",
                'type': 'service',
            }).id,
        })
        cls.wizard = cls.env['fedex.certified.account.registration.wizard'].create({
            'fedex_carrier_id': cls.carrier.id,
            'state': 'address',
            'eula_read': True,
            'eula_accepted': True,
            'account_number': '654321',
            'customer_name': "My Company",
            'street_line_1': "51 Federal Street",
            'city': "San Francisco",
            'postal_code': '94107',
            'state_or_province_code': 'CA',
            'country_id': cls.env.ref('base.us').id,
        })

    @mute_logger('odoo.tools.translate')
    def test_validate_address_proxy_error(self):
        '''
        Ensure error codes returned by the IAP proxy are mapped to an explicit message for the user.
        '''
        def _mock_proxy_request(session, method, url, **kwargs):
            response = requests.Response()
            response._content = json.dumps({'error': 'not_enterprise'}).encode()
            response.status_code = 401
            return response

        with patch.object(requests.Session, 'request', _mock_proxy_request):
            self.wizard.action_validate_address()

        self.assertEqual(self.wizard.error_message, "The Odoo Enterprise subscription could not be validated.")
