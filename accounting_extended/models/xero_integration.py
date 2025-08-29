from odoo import models, fields, api, Command
import requests
import logging
import base64
import json
from datetime import datetime
from pprint import pprint
_logger = logging.getLogger(__name__)

TAX_MAPS = {
    'TAX001': '14',
    'TAX002': '10',
    'TAX003': '7',
    'NONE': False
}

XERO_API_URL = "https://api.xero.com/api.xro/2.0"
DEFAULT_DEBUG_FILE = "customer_invoices_{}.json"


class XeroIntegration(models.Model):
    _name = 'xero.integration'
    _description = 'Xero Integration Settings'

    #####################################################################
    # Authorization Fields
    #####################################################################
    name = fields.Char("Name")
    client_id = fields.Char("Client ID")
    client_secret = fields.Char("Client Secret")
    scopes = fields.Char("Scopes")
    redirect_uri = fields.Char("Redirect URI")
    auth_url = fields.Char("Authorization URL")
    state = fields.Char("State")
    access_token_url = fields.Char("Access Token URL")
    refresh_token = fields.Char("Refresh Token")
    access_token = fields.Char("Access Token")
    tenant_id = fields.Char("Tenant ID")
    page_size = fields.Integer("Page Size", default=100)
    current_page = fields.Integer("Current Page", default=1)
    last_sync_date = fields.Datetime("Last Sync Date")
    invoices_type = fields.Selection([('ACCPAY', 'ACCPAY'), ('ACCREC', 'ACCREC')], "Invoices Type", default='ACCREC')
    import_log_ids = fields.One2many('xero.import.log', 'xero_import_id', string="Import Logs")
    import_log_count = fields.Integer("Log Count", compute="_compute_total_logs")

    def _compute_total_logs(self):
        for rec in self:
            rec.import_log_count = len(rec.import_log_ids)

    def open_logs(self):
        self.ensure_one()
        return {
            'name': "Import Logs",
            'type': 'ir.actions.act_window',
            'res_model': 'xero.import.log',
            'view_mode': 'list',
            'domain': [('xero_import_id', '=', self.id)],
            'context': {
                'default_xero_import_id': self.id
            }
        }

    #####################################################################
    # Authorization Methods
    #####################################################################

    def create_bank_and_cash_journals(self):
        return self.env['account.journal'].create_xero_bank_journal()

    def get_authorization_url(self):
        """Generate the authorization URL for OAuth2 flow"""
        params = {
            'response_type': 'code',
            'client_id': self.client_id,
            'redirect_uri': self.redirect_uri,
            'scope': self.scopes,
            'state': self.state or self._generate_state()
        }
        auth_url = 'https://login.xero.com/identity/connect/authorize?' + requests.compat.urlencode(params)
        self.auth_url = auth_url
        return auth_url

    def _generate_state(self):
        """Generate a random state parameter to prevent CSRF"""
        import random
        import string
        state = ''.join(random.choice(string.ascii_letters + string.digits) for _ in range(40))
        self.state = state
        return state

    def exchange_code_for_token(self, code):
        """Exchange authorization code for access and refresh tokens"""
        url = "https://identity.xero.com/connect/token"
        headers = {
            'Authorization': "Basic " + base64.b64encode(f"{self.client_id}:{self.client_secret}".encode()).decode(),
            "Content-Type": "application/x-www-form-urlencoded"
        }
        data = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self.redirect_uri
        }
        response = requests.post(url, data=data, headers=headers)
        if response.ok:
            result = response.json()
            self.access_token = result["access_token"]
            self.refresh_token = result["refresh_token"]
            self.tenant_id = self._get_tenant_id()
            return result
        else:
            _logger.error("Failed to exchange code for token: %s", response.text)
            return None

    def _get_tenant_id(self):
        """Get the tenant ID (Xero organization) associated with the access token"""
        url = "https://api.xero.com/connections"
        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json"
        }
        response = requests.get(url, headers=headers)
        if response.ok:
            connections = response.json()
            if connections:
                # Return the first tenant ID (you may want to let the user choose)
                return connections[0]["tenantId"]
        else:
            _logger.error("Failed to get tenant ID: %s", response.text)
        return None

    def get_access_token(self):
        """Generate authorization URL and prepare for redirect"""
        self.ensure_one()
        try:
            # Generate the authorization URL
            auth_url = self.get_authorization_url()
            return {
                'type': 'ir.actions.act_url',
                'url': auth_url,
                'target': 'self',
            }
        except Exception as e:
            _logger.error("Failed to generate authorization URL: %s", str(e))
            return None

    def handle_oauth_callback(self, code, state):
        """Handle OAuth callback and retrieve authorization code"""
        self.ensure_one()
        if state != self.state:
            _logger.error("State mismatch in OAuth callback")
            return False
        return self.exchange_code_for_token(code)

    def refresh_access_token(self):
        """Refresh the access token using the refresh token"""
        if not self.refresh_token:
            _logger.error("No refresh token available")
            return False

        url = "https://identity.xero.com/connect/token"
        auth_string = f"{self.client_id}:{self.client_secret}"
        encoded_auth = base64.b64encode(auth_string.encode()).decode()

        headers = {
            'Authorization': f"Basic {encoded_auth}",
            "Content-Type": "application/x-www-form-urlencoded"
        }
        data = {
            "grant_type": "refresh_token",
            "refresh_token": self.refresh_token
        }

        try:
            response = requests.post(url, data=data, headers=headers)
            if response.ok:
                result = response.json()
                if "access_token" in result and "refresh_token" in result:
                    self.write({
                        'access_token': result["access_token"],
                        'refresh_token': result["refresh_token"]
                    })
                    _logger.info("Access token refreshed")
                    return True
                else:
                    _logger.error("Missing tokens in refresh response")
                    return False
            else:
                _logger.error("Failed to refresh access token: %s", response.text)
                return False
        except Exception as e:
            _logger.error("Failed to refresh access token: %s", str(e))
            return False

    #####################################################################
    # Customer Invoices Methods
    #####################################################################

    def get_invoices(self):
        """Get invoices from Xero and map them to Odoo format for creation"""
        if not self._validate_credentials():
            return None

        try:
            response = self._fetch_invoices_from_xero()
            if not response:
                return None

            if response.ok:
                return self._process_successful_response(response)
            else:
                _logger.error("Failed to get invoices from Xero: %s", response.text)
                return None
        except Exception as e:
            _logger.exception("Exception while fetching invoices from Xero: %s", str(e))
            return None

    def _validate_credentials(self):
        """Validate that required credentials are present"""
        if not self.access_token or not self.tenant_id:
            _logger.error("Missing Xero credentials - access token or tenant ID not set")
            return False
        return True

    def _fetch_invoices_from_xero(self):
        """Make API request to fetch invoices from Xero"""
        url = f"{XERO_API_URL}/Invoices/"
        headers = self._prepare_xero_headers()
        params = self._prepare_invoice_params()

        response = requests.get(url, headers=headers, params=params)

        # Handle token expiration
        if response.status_code == 401:
            _logger.info("Xero access token expired, attempting to refresh")
            if self.refresh_access_token():
                headers["Authorization"] = f"Bearer {self.access_token}"
                response = requests.get(url, headers=headers, params=params)
            else:
                _logger.error("Failed to refresh Xero access token")
                return None

        return response

    def _prepare_xero_headers(self):
        """Prepare headers for Xero API request"""
        return {
            "Authorization": f"Bearer {self.access_token}",
            "Accept": "application/json",
            "Xero-tenant-id": self.tenant_id
        }

    def _prepare_invoice_params(self):
        """Prepare query parameters for Xero invoice request"""
        return {
            'page': self.current_page,
            'where': f'Type=="{self.invoices_type}"'
        }

    def _process_successful_response(self, response):
        """Process successful API response from Xero"""
        data = response.json()

        # Save debug data if needed
        self._save_debug_data(data)

        # Update integration state
        self._update_sync_state()

        self._create_currency_rates(data)

        # Process invoices and return result
        return self._create_odoo_invoices(data)

    def _save_debug_data(self, data, file_path=None):
        """Save raw API response data for debugging purposes"""
        if not file_path:
            file_path = DEFAULT_DEBUG_FILE.format(self.current_page)

        with open(file_path, 'w') as f:
            json.dump(data, f, indent=4)
        _logger.debug("Saved Xero invoice data to %s", file_path)

    def _update_sync_state(self):
        """Update pagination and sync timestamp after successful fetch"""
        self.current_page += 1
        self.last_sync_date = fields.Datetime.now()
        _logger.info("Updated Xero sync state to page %s, timestamp %s",
                     self.current_page, self.last_sync_date)

    def _create_odoo_invoices(self, xero_data):
        """
        Create Odoo invoices from Xero data

        Args:
            xero_data (dict): JSON response from Xero API containing invoices

        Returns:
            list: IDs of created Odoo invoices
        """

        # Get reference data from Odoo
        xero_invoices = xero_data.get('Invoices')
        vals = {}
        domain = []
        if self.invoices_type == 'ACCPAY':
            domain += [('type', '=', 'purchase')]
            vals['move_type'] = 'in_invoice'
        if self.invoices_type == 'ACCREC':
            domain += [('type', '=', 'sale')]
            vals['move_type'] = 'out_invoice'
        journal_id = self.env['account.journal'].search(domain, limit=1)
        AccountMove = self.env['account.move']
        for xero_invoice in xero_invoices:
            try:
                with self.env.cr.savepoint():
                    # payment_info = None
                    # if xero_invoice.get('Payments'):
                    #     payment_info = self._get_payment_info(xero_invoice['Payments'][0]['PaymentID'])

                    partner_id = self._find_partner_id(xero_invoice.get('Contact', {}))
                    vals: 'odoo.values.account_move' = {
                        'journal_id': journal_id.id,
                        'date': self._parse_date(xero_invoice.get('Date')),
                        'invoice_date': self._parse_date(xero_invoice.get('Date')),
                        'move_type': 'in_invoice' if self.invoices_type == 'ACCPAY' else 'out_invoice',
                        'name': xero_invoice.get('InvoiceNumber'),
                        'ref': xero_invoice.get('Reference'),
                        'xero_journal_id': xero_invoice.get('InvoiceID'),
                        'partner_id': partner_id.id,
                        'invoice_date_due': self._parse_date(xero_invoice.get('DueDate')),
                        'invoice_line_ids': [
                            Command.create(self._map_invoice_lines(line, xero_invoice.get('CurrencyRate')))
                            for line in
                            xero_invoice.get('LineItems')],
                        'currency_id': self.env['res.currency'].search(
                            [('name', '=', xero_invoice.get('CurrencyCode'))],
                            limit=1).id,
                    }
                    move_id = AccountMove.create(vals)
                    self._create_log_message(xero_invoice.get('InvoiceID'), f'account.move',
                                             'imported', f'Successfully created Invoice {move_id.name}', move_id.id)

            except Exception as e:
                _logger.error("Failed to create Odoo invoices: %s", str(e))
                self._create_log_message(xero_invoice.get('InvoiceID'), f'account.move',
                                         'failed', f'Failed to create Invoice {e}', False)
                continue

        return None

    #####################################################################
    # Manual Entries Methods
    #####################################################################

    def get_journals(self):
        """Get all journals from Xero with pagination"""
        if not self.access_token or not self.tenant_id:
            _logger.error("Missing access token or tenant ID")
            return None

        url = "https://api.xero.com/api.xro/2.0/Journals"
        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Accept": "application/json",
            "Xero-tenant-id": self.tenant_id
        }

        params = {
            'page': self.current_page,
            'pageSize': self.page_size
        }

        try:
            response = requests.get(url, headers=headers, params=params)
            if response.status_code == 401:  # Token expired
                self.refresh_access_token()
                # Retry with new token
                headers["Authorization"] = f"Bearer {self.access_token}"
                response = requests.get(url, headers=headers, params=params)

            if response.ok:
                data = response.json()
                with open('journals.json', 'w') as f:
                    json.dump(data, f, indent=4)
                self.current_page += 1
                self.last_sync_date = fields.Datetime.now()
                return data
            else:
                _logger.error("Failed to get journals: %s", response.text)
                return None
        except Exception as e:
            _logger.error("Failed to get journals: %s", str(e))
            return None

    def _get_payment_info(self, payment_id):
        """Get payment information from Xero API"""
        if not self.access_token or not self.tenant_id:
            _logger.error("Missing access token or tenant ID")
            return None

        url = f"https://api.xero.com/api.xro/2.0/Payments/{payment_id}"
        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Accept": "application/json",
            "Xero-tenant-id": self.tenant_id
        }

        try:
            response = requests.get(url, headers=headers)
            if response.status_code == 401:  # Token expired
                if self.refresh_access_token():
                    headers["Authorization"] = f"Bearer {self.access_token}"
                    response = requests.get(url, headers=headers)
                else:
                    _logger.error("Failed to refresh access token")
                    return None

            if response.ok:
                return response.json()
            else:
                _logger.error("Failed to get payment info: %s", response.text)
                return None
        except Exception as e:
            _logger.error("Failed to get payment info: %s", str(e))
            return None

    #####################################################################
    # Utils
    #####################################################################
    @staticmethod
    def _parse_date(date_str):
        """Convert Xero date string to standard date format"""
        if not date_str:
            return False
        try:
            # Handle Xero's date format (e.g., /Date(1636675200000+0000)/)
            if isinstance(date_str, str) and '/Date(' in date_str:
                # Extract the timestamp
                timestamp = int(date_str.split('(')[1].split('+')[0].split('-')[0])
                # Convert milliseconds to seconds
                date_obj = datetime.fromtimestamp(timestamp / 1000)
                return date_obj.strftime('%Y-%m-%d')
            # Try to parse normal ISO format
            elif isinstance(date_str, str):
                return datetime.strptime(date_str.split('T')[0], '%Y-%m-%d').strftime('%Y-%m-%d')
            return date_str
        except Exception as e:
            _logger.error(f"Error parsing date {date_str}: {str(e)}")
            return False

    def _map_invoice_lines(self, line, conversion_rate):
        """Map Xero line items to Odoo invoice lines format"""
        try:

            vals: 'odoo.values.account_move_line' = {
                'name': line.get('Description'),
                'quantity': float(line.get('Quantity')),
                'price_unit': float(line.get('UnitAmount')),
                # 'tax_ids': self.env['account.tax'].search(
                #     [('amount', '=', TAX_MAPS[line.get('TaxType', False)])]) if line.get('TaxType') not in ('NONE',
                #                                                                                             'OUTPUT') else False,
                'discount': float(line.get('Discount', 0.0)),

                'account_id': self._get_account_id(line.get('AccountCode')).id,
                'analytic_distribution': self._map_analytic_distribution(line.get('Tracking', [])),
            }
            _logger.info(f"Mapping invoice line: {vals}")
            self._create_log_message(line.get('Description'), 'account.move.line', 'imported',
                                     'Successfully Updated Invoice Line', False)
            return vals
        except Exception as e:
            _logger.error(f"Failed to map invoice line: {e}:")
            self._create_log_message(line.get('Description'), 'account.move.line', 'failed',
                                     f'Failed to Update Invoice Line {e}', False)
        return None

    def _map_analytic_distribution(self, tracking_items):
        """Map Xero tracking categories to Odoo analytic distribution

        Args:
            tracking_items (list): List of tracking category/option pairs from Xero

        Returns:
            dict: Analytic account distribution percentages
        """
        distribution = {}
        if not tracking_items:
            return False

        for tracking in tracking_items:
            # Find analytic account by Xero ID
            analytic_account = self.env['account.analytic.account'].search([
                ('name', '=', tracking.get('Option'))
            ], limit=1)

            if analytic_account:
                # Set 100% distribution for this analytic account
                distribution[str(analytic_account.id)] = 100

        return distribution

    def _find_partner_id(self, contact):
        """Find the partner ID for a given contact"""
        if contact.get('ContactID'):
            partner = self.env['res.partner'].search([('xero_id', '=', contact.get('ContactID'))], limit=1)
            if partner:
                return partner
            if not partner:
                return self.env['res.partner'].create({
                    'name': contact.get('Name'),
                    'xero_id': contact.get('ContactID'),
                })
        return None

    def create_analytic_accounts(self):
        """Get tracking categories from Xero and create corresponding analytic accounts"""
        if not self.access_token or not self.tenant_id:
            _logger.error("Missing access token or tenant ID")
            return None

        url = "https://api.xero.com/api.xro/2.0/TrackingCategories"
        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Accept": "application/json",
            "Xero-tenant-id": self.tenant_id
        }

        try:
            response = requests.get(url, headers=headers)
            if response.status_code == 401:  # Token expired
                if self.refresh_access_token():
                    headers["Authorization"] = f"Bearer {self.access_token}"
                    response = requests.get(url, headers=headers)
                else:
                    _logger.error("Failed to refresh access token")
                    return None

            if response.ok:
                data = response.json()
                tracking_categories = data.get('TrackingCategories', [])

                # Create analytic plan for each tracking category
                for category in tracking_categories:
                    plan_vals: 'odoo.values.account_analytic_plan' = {
                        'name': category.get('Name'),
                        'description': category.get('Status'),
                        'xero_id': category.get('TrackingCategoryID'),
                    }

                    analytic_plan = self.env['account.analytic.plan'].create(plan_vals)

                    # Create analytic accounts for each option
                    for option in category.get('Options', []):
                        account_vals: 'odoo.values.account_analytic_account' = {
                            'name': option.get('Name'),
                            'plan_id': analytic_plan.id,
                            'xero_id': option.get('TrackingOptionID'),
                        }
                        self.env['account.analytic.account'].create(account_vals)

                return True
            else:
                _logger.error("Failed to get tracking categories: %s", response.text)
                return None
        except Exception as e:
            _logger.error("Failed to create analytic accounts: %s", str(e))
            return None

    def _get_account_id(self, account_code):
        """Get Odoo account ID for a given account code"""
        return self.env['account.account'].search([('code', '=', str(account_code))], limit=1)

    def _create_currency_rates(self, data):
        currency_rates = data.get('Invoices')
        for currency_rate in currency_rates:
            try:
                currency_code = currency_rate.get('CurrencyCode')
                currency_rate_value = currency_rate.get('CurrencyRate')
                currency_rate_date = self._parse_date(currency_rate.get('Date'))
                currency_rate_obj = self.env['res.currency.rate'].search(
                    [('currency_id.name', '=', currency_code), ('name', '=', currency_rate_date)], limit=1)
                if currency_rate_obj:
                    currency_rate_obj.write({'rate': currency_rate_value})
                else:

                    currency_rate_obj = self.env['res.currency'].search([('name', '=', currency_code)], limit=1)

                    currency_rate_obj.write({
                        'rate_ids': [Command.create({
                            'company_rate': currency_rate_value,
                            'name': currency_rate_date
                        })]
                    })
                self._create_log_message(currency_rate.get('CurrencyCode'), 'res.currency', 'imported',
                                         'Successfully Updated Currency Rate ', currency_rate_obj.id)
            except Exception as e:
                _logger.error(f"Failed to create currency rate: {e}")
                self._create_log_message(currency_rate.get('CurrencyCode'), 'res.currency', 'failed',
                                         f'Failed to Update Currency Rate {e}', False)
                continue

    #####################################################################
    # Payments
    #####################################################################

    def get_payments(self):
        """Get payments from Xero API with pagination"""
        if not self._validate_credentials():
            return None

        try:
            response = self._fetch_payments_from_xero()
            if not response:
                return None

            if response.ok:
                return self._process_payments_response(response)
            else:
                _logger.error("Failed to get payments from Xero: %s", response.text)
                return None
        except Exception as e:
            _logger.exception("Exception while fetching payments from Xero: %s", str(e))
            return None

    def _fetch_payments_from_xero(self):
        """Make API request to fetch payments from Xero"""
        url = f"{XERO_API_URL}/Payments"
        headers = self._prepare_xero_headers()
        params = self._prepare_payment_params()

        response = requests.get(url, headers=headers, params=params)

        if response.status_code == 401:
            _logger.info("Xero access token expired, attempting to refresh")
            if self.refresh_access_token():
                headers["Authorization"] = f"Bearer {self.access_token}"
                response = requests.get(url, headers=headers, params=params)
            else:
                _logger.error("Failed to refresh Xero access token")
                return None

        return response

    def _prepare_payment_params(self):
        """Prepare query parameters for Xero payment request"""
        return {
            'page': self.current_page,
            'pageSize': self.page_size,
            'where': 'Status=="AUTHORISED"'
        }

    def _process_payments_response(self, response):
        """Process successful payments API response from Xero"""
        data = response.json()

        # Save debug data
        with open('payments.json', 'w') as f:
            json.dump(data, f, indent=4)

        # Update sync state
        self._update_sync_state()

        self._create_odoo_payments(data)

        return data

    def _create_odoo_payments(self, payments):
        xero_payments = payments.get('Payments')

        for payment in xero_payments:
            try:
                with self.env.cr.savepoint():
                    _logger.warning(f"Payment: {payment.get('Account').get('Code')}")
                    account_code = str(payment.get('Account').get('Code'))
                    partner_id = self._find_partner_id(payment.get('Invoice').get('Contact', {}))

                    journal = self.env['account.journal'].search([('default_account_id.code', '=', account_code)],
                                                                 limit=1)
                    _logger.warning(f"Partner: {partner_id.name}")
                    print(f"Journal: {journal.name}")
                    print(f"Account Code {account_code}")
                    vals: 'odoo.values.account_payment' = {
                        'journal_id': journal.id,
                        'date': self._parse_date(payment.get('Date')),
                        'name': payment.get('Reference'),
                        'memo': payment.get('Reference'),
                        'partner_id': partner_id.id,
                        'xero_id': payment.get('PaymentID'),
                        'amount': float(payment.get('Amount')),
                        'currency_id': self.env['res.currency'].search(
                            [('name', '=', payment.get('Invoice').get('CurrencyCode'))], limit=1).id,
                        'payment_type': 'outbound' if payment.get('PaymentType') == 'ACCPAYPAYMENT' else 'inbound',
                        'invoice_ids': self.env['account.move'].search(
                            [('xero_journal_entry', '=', payment.get('InvoiceID'))]).ids or []

                    }
                    account_payment = self.env['account.payment'].create(vals)
                    _logger.info(f"Created odoo payment: {account_payment.name}")
                    self._create_log_message(payment.get('PaymentID'), 'account.payment', 'imported',
                                             f'Created Odoo payment with ID: {account_payment.id}', account_payment.id)

            except Exception as e:
                _logger.error(f"Failed to create odoo payment: {e}")
                self._create_log_message(payment.get('PaymentID'), 'account.payment', 'failed',
                                         f'Failed to create odoo payment: {e}', False)
                continue

    def _create_log_message(self, name, model, state, message, res_id):
        return self.env['xero.import.log'].create({
            'name': name,
            'model': model,
            'state': state,
            'message': message,
            'xero_import_id': self.id,
            'res_id': res_id
        })

    def clear_logs(self):
        for rec in self:
            for log in rec.import_log_ids:
                log.sudo().unlink()

    def import_manual_journals(self):
        """
        Fetch manual journal entries from Xero and create them in Odoo
        
        Returns:
            bool: Success status of the import
        """
        if not self._validate_credentials():
            return False

        try:
            # First fetch the journal data from Xero
            url = f"{XERO_API_URL}/ManualJournals"
            headers = self._prepare_xero_headers()
            params = {
                'page': self.current_page,
                'pageSize': self.page_size,
                'where': 'Status=="POSTED"'  # Only get posted/approved journals
            }

            response = requests.get(url, headers=headers, params=params)

            # Handle token expiration
            if response.status_code == 401:
                _logger.info("Xero access token expired, attempting to refresh")
                if self.refresh_access_token():
                    headers["Authorization"] = f"Bearer {self.access_token}"
                    response = requests.get(url, headers=headers, params=params)
                else:
                    _logger.error("Failed to refresh Xero access token")
                    return False

            if not response.ok:
                _logger.error("Failed to get manual journals from Xero: %s", response.text)
                return False

            # Process the response
            data = response.json()

            # Save debug data
            with open('manual_journals.json', 'w') as f:
                json.dump(data, f, indent=4)

            # Update sync state
            self._update_sync_state()

            # Create Odoo journal entries
            self._create_odoo_manual_journals(data)

            return True

        except Exception as e:
            _logger.exception("Exception while importing manual journals from Xero: %s", str(e))
            return False

    def _create_odoo_manual_journals(self, xero_data):
        """
        Create Odoo journal entries from Xero manual journal data
        
        Args:
            xero_data (dict): JSON response from Xero API containing manual journals
        """
        manual_journals = xero_data.get('ManualJournals', [])

        # Get the misc journal to use for manual entries
        misc_journal = self.env['account.journal'].search([('type', '=', 'general')], limit=1)

        for journal in manual_journals:
            try:
                with self.env.cr.savepoint():
                    journal_date = self._parse_date(journal.get('Date'))
                    narration = journal.get('Narration', '')
                    journal_lines = journal.get('JournalLines', [])
                    reference = journal.get('Reference', '')
                    currency_code = journal.get('Currency', self.env.company.currency_id.name)
                    xero_journal_id = journal.get('ManualJournalID')

                    # Prepare the move values
                    vals = {
                        'journal_id': misc_journal.id,
                        'date': journal_date,
                        'ref': reference,
                        'narration': narration,
                        'move_type': 'entry',
                        'xero_journal_id': xero_journal_id,
                        'currency_id': self.env['res.currency'].search([('name', '=', currency_code)], limit=1).id,
                        'line_ids': []
                    }

                    # Add journal lines
                    for line in journal_lines:
                        account_code = line.get('AccountCode')
                        description = line.get('Description', '')
                        amount = float(line.get('LineAmount', 0.0))
                        tracking = line.get('Tracking', [])

                        # Determine if it's a debit or credit
                        debit = 0.0
                        credit = 0.0

                        if amount < 0.0:
                            credit = abs(amount)
                        if amount > 0.0:
                            debit = amount

                        # Get account
                        account = self._get_account_id(account_code)
                        if not account:
                            raise ValueError(f"Account with code {account_code} not found")

                        # Create line dict
                        line_vals = {
                            'name': description,
                            'account_id': account.id,
                            'debit': debit if debit else False,
                            'credit': credit if credit else False,
                            'analytic_distribution': self._map_analytic_distribution(tracking),
                        }

                        # Add tax if applicable

                        # Add line to move
                        vals['line_ids'].append(Command.create(line_vals))
                    _logger.info(f"This is the vals object from journal items {vals}")
                    # Create the journal entry
                    move = self.env['account.move'].create(vals)

                    # Post the journal entry if needed (commented out as may need extra validation)
                    # move.action_post()

                    self._create_log_message(
                        xero_journal_id, 'account.move', 'imported',
                        f'Successfully created journal entry: {move.name}',
                        move.id
                    )

            except Exception as e:
                _logger.error(f"Failed to create journal entry: {str(e)}")
                self._create_log_message(
                    journal.get('ManualJournalID', 'Unknown'), 'account.move', 'failed',
                    f'Failed to create journal entry: {str(e)}',
                    False
                )
                continue

    def import_bank_transactions(self):
        """
        Fetch bank transactions from Xero and create them in Odoo

        Returns:
            bool: Success status of the import
        """
        if not self._validate_credentials():
            return False

        try:
            # Fetch bank transactions from Xero
            url = f"{XERO_API_URL}/BankTransactions"
            headers = self._prepare_xero_headers()
            params = {
                'page': self.current_page,
                'pageSize': self.page_size,
                'where': 'Status=="AUTHORISED"'  # Only get authorized transactions
            }

            response = requests.get(url, headers=headers, params=params)

            # Handle token expiration
            if response.status_code == 401:
                _logger.info("Xero access token expired, attempting to refresh")
                if self.refresh_access_token():
                    headers["Authorization"] = f"Bearer {self.access_token}"
                    response = requests.get(url, headers=headers, params=params)
                else:
                    _logger.error("Failed to refresh Xero access token")
                    return False

            if not response.ok:
                _logger.error("Failed to get bank transactions from Xero: %s", response.text)
                return False

            # Process the response
            data = response.json()

            # Save debug data
            with open('bank_transactions.json', 'w') as f:
                json.dump(data, f, indent=4)

            # Update sync state
            self._update_sync_state()

            # Create Odoo bank transactions
            self._create_odoo_bank_transactions(data)

            return True

        except Exception as e:
            _logger.exception("Exception while importing bank transactions from Xero: %s", str(e))
            return False

    # def _create_odoo_bank_transactions(self, xero_data):
    #     """
    # Create Odoo bank statement lines from Xero data
    #
    # Args:
    #     xero_data (dict): JSON response from Xero API containing bank transactions
    # """
    #
    #     bank_transactions = xero_data.get('BankTransactions', [])
    #
    #     for transaction in bank_transactions:
    #         try:
    #             with self.env.cr.savepoint():
    #                 # Extract transaction details
    #                 transaction_id = transaction.get('BankTransactionID')
    #                 transaction_type = transaction.get('Type')  # RECEIVE, SPEND, TRANSFER
    #                 date = self._parse_date(transaction.get('Date'))
    #                 reference = transaction.get('Reference')
    #                 currency_code = transaction.get('CurrencyCode')
    #                 bank_account = transaction.get('BankAccount', {})
    #                 line_items = transaction.get('LineItems', [])
    #                 contact = transaction.get('Contact', {})
    #                 exchange_rate = transaction.get('CurrencyRate')
    #                 total_amount = float(transaction.get('Total', 0.0))
    #
    #                 # Check if already imported
    #                 existing_statement_line = self.env['account.bank.statement.line'].search([
    #                     ('xero_id', '=', transaction_id)
    #                 ], limit=1)
    #
    #                 if existing_statement_line:
    #                     self._create_log_message(
    #                         transaction_id, 'account.bank.statement.line', 'failed',
    #                         f'Bank transaction already exists with ID: {existing_statement_line.id}',
    #                         existing_statement_line.id
    #                     )
    #                     continue
    #
    #                 # Find bank journal
    #                 bank_code = bank_account.get('Code')
    #                 bank_journal = None
    #
    #                 if bank_code:
    #                     # Try to find by account code
    #                     account = self._get_account_id(bank_code)
    #                     if account:
    #                         bank_journal = self.env['account.journal'].search([
    #                             ('default_account_id', '=', account.id),
    #                         ], limit=1)
    #
    #                 if not bank_journal:
    #                     # Fallback to first bank journal
    #                     bank_journal = self.env['account.journal'].search([('type', '=', 'bank')], limit=1)
    #                     if not bank_journal:
    #                         raise ValueError(f"No bank journal found for bank account code: {bank_code}")
    #
    #                 # Determine amount sign based on transaction type
    #                 is_inbound = transaction_type in ('RECEIVE', 'RECEIVE-TRANSFER')
    #                 amount = total_amount if is_inbound else -total_amount
    #
    #                 # Find partner
    #                 partner_id = self._find_partner_id(contact) if contact else None
    #
    #                 # Find currency
    #                 currency_id = self.env['res.currency'].search([('name', '=', currency_code)], limit=1)
    #                 if not currency_id:
    #                     currency_id = self.env.company.currency_id
    #
    #                 # Create statement line values
    #                 statement_line_vals:'odoo.values.account_bank_statement_line' = {
    #                     'date': date,
    #                     'payment_ref': reference or transaction_type,
    #                     'narration': transaction.get('Description', ''),
    #                     'amount': amount,
    #                     'partner_id': partner_id.id if partner_id else False,
    #                     'journal_id': bank_journal.id,
    #                     'currency_id': currency_id.id,
    #                     'foreign_currency_id':currency_id.id,
    #                     'xero_id': transaction_id,  # Store Xero ID for future reference
    #                 }
    #
    #                 # Handle foreign currency
    #                 if currency_id != self.env.company.currency_id:
    #                     statement_line_vals['amount_currency'] = amount
    #                     statement_line_vals['foreign_currency_id'] = currency_id.id
    #                     # Convert to company currency
    #                     statement_line_vals['amount'] = currency_id._convert(
    #                         amount,
    #                         self.env.company.currency_id,
    #                         self.env.company,
    #                         date
    #                     )
    #
    #                 # Create the statement line
    #                 statement_line = self.env['account.bank.statement.line'].create(statement_line_vals)
    #
    #                 # Prepare line items for future reconciliation if needed
    #                 line_vals_list = []
    #                 for line in line_items:
    #                     description = line.get('Description', '')
    #                     account_code = line.get('AccountCode')
    #                     line_amount = float(line.get('LineAmount', 0.0))
    #                     tracking = line.get('Tracking', [])
    #
    #                     # Skip if no account code or zero amounts
    #                     if not account_code or line_amount == 0:
    #                         continue
    #
    #                     # Get Account
    #                     account = self._get_account_id(account_code)
    #                     if not account:
    #                         continue
    #
    #                     # Store the line data for future reconciliation
    #                     line_vals = {
    #                         'name': description or reference,
    #                         'account_id': account.id,
    #                         'partner_id': partner_id.id if partner_id else False,
    #                         'amount': line_amount if is_inbound else -line_amount,
    #                     }
    #
    #                     # Add analytic distribution if available
    #                     analytic_distribution = self._map_analytic_distribution(tracking)
    #                     if analytic_distribution:
    #                         line_vals['analytic_distribution'] = analytic_distribution
    #
    #                     line_vals_list.append(line_vals)
    #
    #                 # If we have line items and want to auto-reconcile
    #                 if line_vals_list:
    #                     # The line_vals_list can be used with statement_line.reconcile()
    #                     # if you want to automatically create the counterpart entries
    #                     # statement_line.reconcile(line_vals_list)
    #                     # For now, we'll just store it in the narration for reference
    #                     statement_line.write({
    #                         'narration': f"{statement_line.narration or ''}\n\nXero line items available for reconciliation"
    #                     })
    #
    #                 self._create_log_message(
    #                     transaction_id, 'account.bank.statement.line', 'imported',
    #                     f'Successfully created bank statement line: {statement_line.id}',
    #                     statement_line.id
    #                 )
    #
    #         except Exception as e:
    #             _logger.error(f"Failed to create bank statement line: {str(e)}")
    #             self._create_log_message(
    #                 transaction.get('BankTransactionID', 'Unknown'), 'account.bank.statement.line', 'failed',
    #                 f'Failed to create bank statement line: {str(e)}',
    #                 False
    #             )
    #             continue
    # def _create_odoo_bank_transactions(self, xero_data):
    #     """
    #     Create Odoo bank statement lines from Xero data and directly set the counterpart
    #     accounts without using the reconcile method.
    #
    #     Args:
    #         xero_data (dict): JSON response from Xero API containing bank transactions
    #     """
    #     bank_transactions = xero_data.get('BankTransactions', [])
    #
    #     for transaction in bank_transactions:
    #         try:
    #             with self.env.cr.savepoint():
    #                 # Extract transaction details
    #                 transaction_id = transaction.get('BankTransactionID')
    #                 transaction_type = transaction.get('Type')  # RECEIVE, SPEND, TRANSFER
    #                 date = self._parse_date(transaction.get('Date'))
    #                 reference = transaction.get('Reference')
    #                 currency_code = transaction.get('CurrencyCode')
    #                 bank_account = transaction.get('BankAccount', {})
    #                 line_items = transaction.get('LineItems', [])
    #                 contact = transaction.get('Contact', {})
    #                 exchange_rate = transaction.get('CurrencyRate')
    #                 total_amount = float(transaction.get('Total', 0.0))
    #
    #                 # Check if already imported
    #                 existing_statement_line = self.env['account.bank.statement.line'].search([
    #                     ('xero_id', '=', transaction_id)
    #                 ], limit=1)
    #
    #                 if existing_statement_line:
    #                     self._create_log_message(
    #                         transaction_id, 'account.bank.statement.line', 'failed',
    #                         f'Bank transaction already exists with ID: {existing_statement_line.id}',
    #                         existing_statement_line.id
    #                     )
    #                     continue
    #
    #                 # Find bank journal
    #                 bank_code = bank_account.get('Code')
    #                 bank_journal = None
    #
    #                 if bank_code:
    #                     # Try to find by account code
    #                     account = self._get_account_id(bank_code)
    #                     if account:
    #                         bank_journal = self.env['account.journal'].search([
    #                             ('default_account_id', '=', account.id),
    #                         ], limit=1)
    #
    #                 if not bank_journal:
    #                     # Fallback to first bank journal
    #                     bank_journal = self.env['account.journal'].search([('type', '=', 'bank')], limit=1)
    #                     if not bank_journal:
    #                         raise ValueError(f"No bank journal found for bank account code: {bank_code}")
    #
    #                 # Determine amount sign based on transaction type
    #                 is_inbound = transaction_type in ('RECEIVE', 'RECEIVE-TRANSFER')
    #                 amount = total_amount if is_inbound else -total_amount
    #
    #                 # Find partner
    #                 partner_id = self._find_partner_id(contact) if contact else None
    #
    #                 # Find currency
    #                 currency_id = self.env['res.currency'].search([('name', '=', currency_code)], limit=1)
    #                 if not currency_id:
    #                     currency_id = self.env.company.currency_id
    #
    #                 # Prepare counterpart lines directly based on Xero line items
    #                 counterpart_vals = []
    #
    #                 for line in line_items:
    #                     description = line.get('Description', '')
    #                     account_code = line.get('AccountCode')
    #                     line_amount = float(line.get('LineAmount', 0.0))
    #                     tracking = line.get('Tracking', [])
    #
    #                     # Skip if no account code or zero amounts
    #                     if not account_code or line_amount == 0:
    #                         continue
    #
    #                     # Get Account
    #                     account = self._get_account_id(account_code)
    #                     if not account:
    #                         _logger.warning(f"Account with code {account_code} not found, skipping line")
    #                         continue
    #
    #                     # Line amount needs to have the correct sign based on transaction type
    #                     # For SPEND transactions, we need to invert the sign
    #                     adjusted_amount = line_amount if is_inbound else -line_amount
    #
    #                     # Prepare counterpart line
    #                     counterpart_line = {
    #                         'name': description or reference,
    #                         'account_id': account.id,
    #                         'partner_id': partner_id.id if partner_id else False,
    #                     }
    #
    #                     # Add analytic distribution if available
    #                     analytic_distribution = self._map_analytic_distribution(tracking)
    #                     if analytic_distribution:
    #                         counterpart_line['analytic_distribution'] = analytic_distribution
    #
    #                     # Calculate currency values
    #                     if currency_id != self.env.company.currency_id:
    #                         # For foreign currency
    #                         counterpart_line['currency_id'] = currency_id.id
    #                         counterpart_line['amount_currency'] = adjusted_amount
    #
    #                         # Convert to company currency
    #                         company_amount = currency_id._convert(
    #                             abs(adjusted_amount),
    #                             self.env.company.currency_id,
    #                             self.env.company,
    #                             date
    #                         )
    #
    #                         # Set debit/credit based on sign
    #                         if adjusted_amount > 0:
    #                             counterpart_line['debit'] = company_amount
    #                             counterpart_line['credit'] = 0.0
    #                         else:
    #                             counterpart_line['debit'] = 0.0
    #                             counterpart_line['credit'] = company_amount
    #                     else:
    #                         # For company currency
    #                         if adjusted_amount > 0:
    #                             counterpart_line['debit'] = abs(adjusted_amount)
    #                             counterpart_line['credit'] = 0.0
    #                         else:
    #                             counterpart_line['debit'] = 0.0
    #                             counterpart_line['credit'] = abs(adjusted_amount)
    #
    #                     counterpart_vals.append((0, 0, counterpart_line))
    #                 pprint(counterpart_vals)
    #                 # Create statement line with the counterpart lines
    #                 if counterpart_vals:
    #                     # Create statement line with directly specifying counterpart lines
    #                     statement_line_vals:'odoo.values.account_bank_statement_line' = {
    #                         'date': date,
    #                         'payment_ref': reference or transaction_type,
    #                         'narration': transaction.get('Description', ''),
    #                         'amount': amount,
    #                         'partner_id': partner_id.id if partner_id else False,
    #                         'journal_id': bank_journal.id,
    #                         'foreign_currency_id': currency_id.id,
    #                         'xero_id': transaction_id,
    #                         # Directly specify the counterpart lines
    #
    #                     }
    #
    #                     # Handle foreign currency for the bank statement line
    #                     if currency_id != self.env.company.currency_id:
    #                         statement_line_vals['amount_currency'] = amount
    #                         statement_line_vals['foreign_currency_id'] = currency_id.id
    #                         # Convert to company currency
    #                         statement_line_vals['amount'] = currency_id._convert(
    #                             amount,
    #                             self.env.company.currency_id,
    #                             self.env.company,
    #                             date
    #                         )
    #
    #                     # Create the statement line
    #                     statement_line = self.env['account.bank.statement.line'].with_context(
    #                         skip_account_move_synchronization=True
    #                     ).create(statement_line_vals)
    #
    #                     # After creating the statement line, get its move
    #                     move = statement_line.move_id
    #
    #                     # Find and remove the suspense account line
    #                     suspense_line = move.line_ids.filtered(
    #                         lambda l: l.account_id == bank_journal.suspense_account_id
    #                     )
    #
    #
    #                     self._create_log_message(
    #                         transaction_id, 'account.bank.statement.line', 'imported',
    #                         f'Successfully created bank statement line: {statement_line.id}',
    #                         statement_line.id
    #                     )
    #                 else:
    #                     # If no valid line items, create a simple statement line
    #                     statement_line_vals:'odoo.values.account_bank_statement_line' = {
    #                         'date': date,
    #                         'payment_ref': reference or transaction_type,
    #                         'narration': transaction.get('Description', ''),
    #                         'amount': amount,
    #                         'partner_id': partner_id.id if partner_id else False,
    #                         'journal_id': bank_journal.id,
    #                         'currency_id': currency_id.id,
    #                         'xero_id': transaction_id,
    #                     }
    #
    #                     # Handle foreign currency
    #                     if currency_id != self.env.company.currency_id:
    #                         statement_line_vals['amount_currency'] = amount
    #                         statement_line_vals['foreign_currency_id'] = currency_id.id
    #                         # Convert to company currency
    #                         statement_line_vals['amount'] = currency_id._convert(
    #                             amount,
    #                             self.env.company.currency_id,
    #                             self.env.company,
    #                             date
    #                         )
    #
    #                     # Create the statement line
    #                     statement_line = self.env['account.bank.statement.line'].create(statement_line_vals)
    #
    #                     self._create_log_message(
    #                         transaction_id, 'account.bank.statement.line', 'imported',
    #                         f'Created bank statement line with no counterpart: {statement_line.id}',
    #                         statement_line.id
    #                     )
    #
    #         except Exception as e:
    #             _logger.error(f"Failed to create bank statement line: {str(e)}")
    #             self._create_log_message(
    #                 transaction.get('BankTransactionID', 'Unknown'), 'account.bank.statement.line', 'failed',
    #                 f'Failed to create bank statement line: {str(e)}',
    #                 False
    #             )
    #             continue
    def _create_odoo_bank_transactions(self, xero_data):
        """
        Create Odoo bank statement lines from Xero data and update the suspense account
        with proper account from Xero.

        Args:
            xero_data (dict): JSON response from Xero API containing bank transactions
        """
        bank_transactions = xero_data.get('BankTransactions', [])

        for transaction in bank_transactions:
            try:
                with self.env.cr.savepoint():
                    # Extract transaction details
                    transaction_id = transaction.get('BankTransactionID')
                    transaction_type = transaction.get('Type')  # RECEIVE, SPEND, TRANSFER
                    date = self._parse_date(transaction.get('Date'))
                    reference = transaction.get('Reference')
                    currency_code = transaction.get('CurrencyCode')
                    bank_account = transaction.get('BankAccount', {})
                    line_items = transaction.get('LineItems', [])
                    contact = transaction.get('Contact', {})
                    exchange_rate = transaction.get('CurrencyRate')
                    total_amount = float(transaction.get('Total', 0.0))

                    # Check if already imported
                    existing_statement_line = self.env['account.bank.statement.line'].search([
                        ('xero_id', '=', transaction_id)
                    ], limit=1)

                    if existing_statement_line:
                        self._create_log_message(
                            transaction_id, 'account.bank.statement.line', 'failed',
                            f'Bank transaction already exists with ID: {existing_statement_line.id}',
                            existing_statement_line.id
                        )
                        continue

                    # Find bank journal
                    bank_code = bank_account.get('Code')
                    bank_journal = None

                    if bank_code:
                        # Try to find by account code
                        account = self._get_account_id(bank_code)
                        if account:
                            bank_journal = self.env['account.journal'].search([
                                ('default_account_id', '=', account.id),
                            ], limit=1)

                    if not bank_journal:
                        # Fallback to first bank journal
                        bank_journal = self.env['account.journal'].search([('type', '=', 'bank')], limit=1)
                        if not bank_journal:
                            raise ValueError(f"No bank journal found for bank account code: {bank_code}")

                    # Determine amount sign based on transaction type
                    is_inbound = transaction_type in ('RECEIVE', 'RECEIVE-TRANSFER')
                    amount = total_amount if is_inbound else -total_amount

                    # Find partner
                    partner_id = self._find_partner_id(contact) if contact else None

                    # Find currency
                    currency_id = self.env['res.currency'].search([('name', '=', currency_code)], limit=1)
                    if not currency_id:
                        currency_id = self.env.company.currency_id

                    # Create statement line first
                    statement_line_vals = {
                        'date': date,
                        'payment_ref': reference or transaction_type,
                        'narration': transaction.get('Description', ''),
                        'amount': amount,
                        'partner_id': partner_id.id if partner_id else False,
                        'journal_id': bank_journal.id,
                        'xero_id': transaction_id,  # Store Xero ID for future reference
                    }

                    # Handle foreign currency
                    if currency_id != self.env.company.currency_id:
                        statement_line_vals['amount_currency'] = amount
                        statement_line_vals['foreign_currency_id'] = currency_id.id
                        # Convert to company currency
                        statement_line_vals['amount'] = currency_id._convert(
                            amount,
                            self.env.company.currency_id,
                            self.env.company,
                            date
                        )

                    # Create the statement line which will automatically create a move
                    statement_line = self.env['account.bank.statement.line'].create(statement_line_vals)

                    # Get the move that was automatically created
                    move = statement_line.move_id
                    if not move:
                        _logger.error(f"No move was created for statement line: {statement_line.id}")
                        continue

                    # Find the suspense account line
                    suspense_line = move.line_ids.filtered(
                        lambda l: l.account_id == bank_journal.suspense_account_id
                    )

                    if not suspense_line:
                        _logger.error(f"No suspense account line found in move: {move.id}")
                        continue

                    # Get the first Xero line item and update the suspense line with it
                    for idx,line in enumerate(line_items):
                        description = line.get('Description', '')
                        account_code = line.get('AccountCode')
                        line_amount = float(line.get('LineAmount', 0.0))
                        tracking = line.get('Tracking', [])

                        # Skip if no account code or zero amounts
                        if not account_code or line_amount == 0:
                            continue

                        # Get Account
                        account = self._get_account_id(account_code)
                        if not account:
                            _logger.warning(f"Account with code {account_code} not found, skipping line")
                            continue

                        # We found our first valid line item
                        first_line_item = {
                            'description': description,
                            'account': account,
                            'amount': line_amount,
                            'tracking': tracking
                        }
                        break

                    if first_line_item:
                        # Update the suspense line with data from the first line item
                        analytic_distribution = self._map_analytic_distribution(first_line_item['tracking'])
                        suspense_line.write({
                            'name': first_line_item['description'] or reference,
                            'account_id': first_line_item['account'].id,
                            'partner_id': partner_id.id if partner_id else False,
                        })

                        if analytic_distribution:
                            suspense_line.write({
                                'analytic_distribution': analytic_distribution
                            })

                        # Now create additional lines for remaining line items
                        remaining_line_items = line_items[1:] if len(line_items) > 1 else []
                        for line in remaining_line_items:
                            description = line.get('Description', '')
                            account_code = line.get('AccountCode')
                            line_amount = float(line.get('LineAmount', 0.0))
                            tracking = line.get('Tracking', [])

                            # Skip if no account code or zero amounts
                            if not account_code or line_amount == 0:
                                continue

                            # Get Account
                            account = self._get_account_id(account_code)
                            if not account:
                                _logger.warning(f"Account with code {account_code} not found, skipping line")
                                continue

                            # Line amount needs to have the correct sign based on transaction type
                            # For SPEND transactions, we need to invert the sign
                            adjusted_amount = line_amount if is_inbound else -line_amount

                            # Prepare additional counterpart line
                            counterpart_line = {
                                'name': description or reference,
                                'account_id': account.id,
                                'partner_id': partner_id.id if partner_id else False,
                                'move_id': move.id,
                            }

                            # Add analytic distribution if available
                            analytic_distribution = self._map_analytic_distribution(tracking)
                            if analytic_distribution:
                                counterpart_line['analytic_distribution'] = analytic_distribution

                            # Calculate currency values
                            if currency_id != self.env.company.currency_id:
                                # For foreign currency
                                counterpart_line['currency_id'] = currency_id.id
                                counterpart_line['amount_currency'] = adjusted_amount

                                # Convert to company currency
                                company_amount = currency_id._convert(
                                    abs(adjusted_amount),
                                    self.env.company.currency_id,
                                    self.env.company,
                                    date
                                )

                                # Set debit/credit based on sign
                                if adjusted_amount > 0:
                                    counterpart_line['debit'] = company_amount
                                    counterpart_line['credit'] = 0.0
                                else:
                                    counterpart_line['debit'] = 0.0
                                    counterpart_line['credit'] = company_amount
                            else:
                                # For company currency
                                if adjusted_amount > 0:
                                    counterpart_line['debit'] = abs(adjusted_amount)
                                    counterpart_line['credit'] = 0.0
                                else:
                                    counterpart_line['debit'] = 0.0
                                    counterpart_line['credit'] = abs(adjusted_amount)

                            # Create additional counterpart line
                            self.env['account.move.line'].create(counterpart_line)

                        # Post the move
                        # move.action_post()

                        self._create_log_message(
                            transaction_id, 'account.bank.statement.line', 'imported',
                            f'Successfully created bank statement line: {statement_line.id}',
                            statement_line.id
                        )
                    else:
                        # If no line items, just use a default account
                        default_account = self.env.company.account_journal_payment_debit_account_id if is_inbound else self.env.company.account_journal_payment_credit_account_id
                        if default_account:
                            suspense_line.write({
                                'account_id': default_account.id,
                                'name': reference or transaction_type,
                                'partner_id': partner_id.id if partner_id else False,
                            })
                            # Post the move
                            move.action_post()

                            self._create_log_message(
                                transaction_id, 'account.bank.statement.line', 'imported',
                                f'Created bank statement line with default account: {statement_line.id}',
                                statement_line.id
                            )
                        else:
                            _logger.error(
                                f"No default account found and no line items provided for transaction: {transaction_id}")

            except Exception as e:
                _logger.error(f"Failed to create bank statement line: {str(e)}")
                self._create_log_message(
                    transaction.get('BankTransactionID', 'Unknown'), 'account.bank.statement.line', 'failed',
                    f'Failed to create bank statement line: {str(e)}',
                    False
                )
                continue
    @staticmethod
    def _amount_in_currency(exchange_rate: float, total_amount: float):
        if not exchange_rate:
            return total_amount
        else:
            return total_amount * (1 / exchange_rate)
