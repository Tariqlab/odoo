# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.

import hmac
import ipaddress
import json
import logging
import requests
import socket
import uuid
from datetime import datetime, timedelta
from hashlib import sha256
from werkzeug import urls
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from odoo import api, models
from odoo.exceptions import UserError
from odoo.http import request
from odoo.release import version

_logger = logging.getLogger(__name__)

SANDBOX_API_URL = 'https://test-api.service.hmrc.gov.uk'
PRODUCTION_API_URL = 'https://api.service.hmrc.gov.uk'
TIMEOUT = 10


class HmrcService(models.AbstractModel):
    """
    Service in order to pass through our authentication proxy
    """
    _name = 'hmrc.service'
    _description = 'HMRC service'

    @api.model
    def _login(self):
        """
        Checks if there is a userlogin (proxy) or a refresh of the tokens needed and ask for new ones
        If needed, it returns the url action to log in with HMRC
        Raise when something unexpected happens (enterprise contract not valid e.g.)
        :return: False when no login through hmrc needed by the user, otherwise the url action
        """
        def proxy_request(method, endpoint, **params):
            params['dbuuid'] = self.env['ir.config_parameter'].sudo().get_str('database.uuid')
            resp = requests.request(method, self._get_proxy_server() + endpoint, json={'params': params}, timeout=TIMEOUT)
            resp.raise_for_status()
            return resp.json().get('result', {})

        company_sudo = self._get_hmrc_company().sudo()

        if company_sudo.l10n_uk_user_token and (
            not company_sudo.l10n_uk_hmrc_vat_token
            or company_sudo.l10n_uk_hmrc_vat_token_expiration_time < datetime.now() + timedelta(minutes=1)
        ):
            response = proxy_request('GET', '/onlinesync/l10n_uk/get_tokens', user_token=company_sudo.l10n_uk_user_token)
            if response.get('error'):
                # The user token is no longer valid, start a new login below
                self._clean_tokens(company_sudo)
            else:
                self._write_tokens(company_sudo, response)
                self.env.user._bus_send('simple_notification', {
                    'type': 'success',
                    'message': self.env._("You are successfully connected to HMRC. You can now submit the VAT return."),
                })

        if not company_sudo.l10n_uk_user_token:
            # if no user_token, ask for one
            response = proxy_request('POST', '/onlinesync/l10n_uk/get_user')
            if response.get('error'):
                raise UserError(response.get('message'))
            company_sudo.write({'l10n_uk_user_token': response.get('user_token')})
            return {
                'type': 'ir.actions.act_url',
                'url': self._get_oauth_url(company_sudo.l10n_uk_user_token),
                'target': 'self',
            }

        return False

    @api.model
    def _get_fraud_prevention_info(self, client_data=None):
        """
        https://developer.service.hmrc.gov.uk/api-documentation/docs/fraud-prevention
        """
        gov_dict = {}
        try:
            environ = request.httprequest.environ
            headers = request.httprequest.headers
            remote_address = request.httprequest.remote_addr
            is_private_network = ipaddress.ip_address(remote_address).is_private
            # If it is a private network both server and client are in the same network
            if is_private_network:
                try:
                    response = requests.get('https://ipinfo.io/ip', timeout=TIMEOUT)
                    response.raise_for_status()
                except requests.exceptions.RequestException as e:
                    raise UserError(self.env._("Sorry, something went wrong: %s", e))
                ip = response.content.decode('utf8')
                remote_address = ip
                server_ip = ip
            else:
                hostname = request.httprequest.host.split(":")[0]
                server_ip = socket.gethostbyname(hostname)

            tz = self.env.context.get('tz')
            if tz:
                tz_hour = datetime.now(ZoneInfo(tz)).strftime('%z')
                utc_offset = 'UTC' + tz_hour[:3] + ':' + tz_hour[-2:]
            else:
                utc_offset = 'UTC+00:00'

            ICP = self.env['ir.config_parameter'].sudo()
            enterprise_code = ICP.get_str('database.enterprise_code')
            db_secret = ICP.get_str('database.secret')
            if enterprise_code:
                hashed_license = hmac.new(enterprise_code.encode(),
                                          db_secret.encode(),
                                          sha256).hexdigest()
            else:
                hashed_license = ''

            # installed_version corresponds to the version in the manifest
            module_version = self.sudo().env.ref('base.module_l10n_uk_reports').installed_version

            gov_dict['Gov-Client-Connection-Method'] = 'WEB_APP_VIA_SERVER'

            gov_dict['Gov-Client-Public-IP'] = urls.url_quote(remote_address)
            gov_dict['Gov-Client-Public-Port'] = urls.url_quote(str(environ.get('REMOTE_PORT')))
            if 'totp_enabled' in self.env.user._fields and self.env.user.totp_enabled:
                # We can not percent encode the separator, so we have to split the string as such to percent encode each key and value
                gov_dict['Gov-Client-Multi-Factor'] = "{}={type}&{}={time}&{}={unique}".format(
                    urls.url_quote('type'),
                    urls.url_quote('timestamp'),
                    urls.url_quote('unique-reference'),
                    type=urls.url_quote('TOTP'),
                    time=urls.url_quote(datetime.utcnow().isoformat(timespec='milliseconds')+'Z', unsafe=':'),  # We need to specify to percent encode ':'
                    unique=urls.url_quote(self.env.user._l10n_uk_hmrc_unique_reference()))
            gov_dict['Gov-Client-Timezone'] = utc_offset
            gov_dict['Gov-Client-Browser-JS-User-Agent'] = (environ.get('HTTP_USER_AGENT'))
            gov_dict['Gov-Vendor-Version'] = f'{urls.url_quote("Odoo-hmrc")}={urls.url_quote(module_version)}'

            gov_client_user_ids = urlencode({
                "Odoo": self.env.user.login,
                "DbUuid": ICP.get_param('database.uuid'),
            })
            gov_dict['Gov-Client-User-IDs'] = gov_client_user_ids
            gov_dict['Gov-Client-Browser-Do-Not-Track'] = 'true' if headers.get('DNT') == '1' else 'false'
            gov_dict['Gov-Client-Screens'] = f"width={client_data['screen_width']}&height={client_data['screen_height']}&scaling-factor={client_data['screen_scaling_factor']}&colour-depth={client_data['screen_color_depth']}" if client_data else ''
            gov_dict['Gov-Client-Window-Size'] = f"width={client_data['window_width']}&height={client_data['window_height']}" if client_data else ''
            gov_dict['Gov-Client-Public-Ip-Timestamp'] = datetime.utcnow().isoformat(timespec='milliseconds')+'Z'
            gov_dict['Gov-Vendor-Product-Name'] = urls.url_quote(f"Odoo {version}")
            gov_dict['Gov-Client-Device-Id'] = (client_data or {}).get('hmrc_gov_client_device_id') or str(uuid.uuid4())
            gov_dict['Gov-Vendor-Forwarded'] = f"by={server_ip}&for={remote_address}"
            gov_dict['Gov-Vendor-Public-IP'] = server_ip
            if hashed_license:
                gov_dict['Gov-Vendor-License-IDs'] = urls.url_quote("Odoo") + "=" + urls.url_quote(hashed_license)
        except Exception:
            _logger.warning("Could not construct fraud prevention headers", exc_info=True)
        return gov_dict

    def _validate_fraud_prevention_headers(self, headers):
        """
        Test the fraud prevention headers during requests. Only valid in test mode, does nothing when in production.
        """
        if (self.env['ir.config_parameter'].sudo().get_str('l10n_uk_reports.hmrc_mode') or 'production') == 'production':
            return

        url = self._get_endpoint_url('/test/fraud-prevention-headers/validate')
        response = requests.request('GET', url, headers=headers, timeout=TIMEOUT)
        response.raise_for_status()
        response_dict = response.json()
        if response_dict.get('errors'):
            raise UserError(self.env._("Invalid HMRC fraud prevention headers"))

    @api.model
    def _write_tokens(self, record, tokens):
        record.sudo().write({
            'l10n_uk_hmrc_vat_token_expiration_time': tokens.get('expiration_time'),
            'l10n_uk_hmrc_vat_token': tokens.get('access_token'),
        })

    @api.model
    def _clean_tokens(self, record):
        record.sudo().write({
            'l10n_uk_user_token': '',
            'l10n_uk_hmrc_vat_token_expiration_time': False,
            'l10n_uk_hmrc_vat_token': '',
        })

    def _get_local_hmrc_oauth_url(self):
        """ The user will be redirected to this url after accepting (or not) permission grant.
        """
        return self._get_proxy_server() + '/onlinesync/l10n_uk/hmrc'

    @api.model
    def _get_state(self, userlogin):
        # Search your own host
        url = request.httprequest.scheme + '://' + request.httprequest.host
        if self.env.context.get('hmrc_redirect_to_settings'):
            action = self.env.ref('l10n_uk_reports.action_hmrc_settings_redirect')
        else:
            action = self.env.ref('l10n_uk_reports.action_hmrc_redirect')

        return json.dumps({
            'url': url,
            'user': userlogin,
            'action': action.id,
            'return_id': self.env.context.get('return_id'),
        })

    @api.model
    def _get_oauth_url(self, login):
        """ Generates the url to hmrc oauth endpoint.
        """
        oauth_url = self._get_endpoint_url('/oauth/authorize')
        url_params = {
            'response_type': 'code',
            'client_id': self._get_hmrc_client_id(),
            'scope': 'read:vat write:vat',
            'state': self._get_state(login),
            'redirect_uri': self._get_local_hmrc_oauth_url(),
        }
        return oauth_url + '?' + urls.url_encode(url_params)

    @api.model
    def _get_endpoint_url(self, endpoint):
        mode = self.env['ir.config_parameter'].sudo().get_str('l10n_uk_reports.hmrc_mode') or 'production'
        base_url = PRODUCTION_API_URL if mode == 'production' else SANDBOX_API_URL
        return base_url + endpoint

    @api.model
    def _get_proxy_server(self):
        mode = self.env['ir.config_parameter'].sudo().get_str('l10n_uk_reports.hmrc_mode') or 'production'
        proxy_server = 'https://l10n-uk-hmrc.api.odoo.com' if mode == 'production' else 'https://l10n-uk-hmrc.test.odoo.com'
        return proxy_server

    @api.model
    def _get_hmrc_client_id(self):
        mode = self.env['ir.config_parameter'].sudo().get_str('l10n_uk_reports.hmrc_mode') or 'production'
        hmrc_client_id = 'GqJgi8Hal1hsEwbG6rY6i9Ag1qUa' if mode == 'production' else 'dTdANDSeX4fiw63DicmUaAVQDSMa'
        return hmrc_client_id

    @api.model
    def _get_hmrc_company(self):
        if return_id := self.env.context.get('return_id'):
            return self.env['account.return'].browse(return_id).company_id
        return self.env.company
