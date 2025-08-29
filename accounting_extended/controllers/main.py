from odoo import http
from odoo.http import request
import logging

_logger = logging.getLogger(__name__)


class XeroAuthController(http.Controller):
    @http.route('/xero/auth', type='http', auth='user', website=True)
    def xero_auth_callback(self, **kw):
        """
        Controller to handle the OAuth2 callback from Xero
        Expected parameters: code, state
        """
        code = kw.get('code')
        state = kw.get('state')

        # if not code or not state:
        #     return request.render('website.404_plausible')

        # Get the active Xero integration record
        xero_integration = request.env['xero.integration'].sudo().search([], limit=1)
        xero_integration.write({
            'access_token': code,
            'state': state,
        })
        #
        # if not xero_integration:
        #     return request.render('website.404_plausible')

        # Exchange the code for tokens
        result = xero_integration.handle_oauth_callback(code, state)

        if result:
            return request.redirect('/odoo')
        # else:
        #     return request.render('website.404_plausible', {
        #         'status_code': 400,
        #         'status_message': 'OAuth Authentication Failed'
        #     })
