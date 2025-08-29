import logging
from datetime import datetime
import json


class XeroOdooInvoiceMapper:
    """
    A standalone Python class that maps Xero invoices to Odoo format.
    This class doesn't depend on Odoo's ORM and can be used in any Python environment.
    """

    def __init__(self, odoo_currencies=None, odoo_taxes=None, odoo_partners=None, odoo_products=None):
        """
        Initialize the mapper with optional reference data from Odoo.

        Args:
            odoo_currencies (dict): Dict of currency codes to Odoo currency IDs
            odoo_taxes (dict): Dict of tax codes to Odoo tax IDs
            odoo_partners (dict): Dict of partner names/ids to Odoo partner IDs
            odoo_products (dict): Dict of product codes to Odoo product IDs
        """
        self.logger = logging.getLogger(__name__)
        self.odoo_currencies = odoo_currencies or {}
        self.odoo_taxes = odoo_taxes or {}
        self.odoo_partners = odoo_partners or {}
        self.odoo_products = odoo_products or {}

    def map_invoices(self, xero_invoices):
        """
        Map a list of Xero invoices to Odoo format

        Args:
            xero_invoices (list): List of Xero invoice dictionaries

        Returns:
            list: List of Odoo invoice dictionaries
        """
        odoo_invoices = []

        for xero_invoice in xero_invoices:
            odoo_invoice = self.map_invoice(xero_invoice)
            if odoo_invoice:
                odoo_invoices.append(odoo_invoice)

        return odoo_invoices

    def map_invoice(self, xero_invoice):
        """
        Map a single Xero invoice to Odoo format

        Args:
            xero_invoice (dict): The Xero invoice data

        Returns:
            dict: Odoo invoice values
        """
        try:
            # Extract values from Xero invoice
            invoice_date = self._parse_date(xero_invoice.get('Date'))
            due_date = self._parse_date(xero_invoice.get('DueDate'))

            # Determine invoice type
            invoice_type = 'out_invoice'  # Customer Invoice by default
            if xero_invoice.get('Type') == 'ACCPAY':
                invoice_type = 'in_invoice'  # Vendor Bill

            # Prepare invoice header data
            invoice_vals = {
                'name': xero_invoice.get('InvoiceNumber', ''),
                'invoice_date': invoice_date,
                'invoice_date_due': due_date,
                'ref': xero_invoice.get('Reference', ''),
                'narration': xero_invoice.get('LineAmountTypes', '') + ' - ' + xero_invoice.get('Status', ''),
                'xero_invoice_id': xero_invoice.get('InvoiceID'),
                'currency_id': self._get_currency_id(xero_invoice.get('CurrencyCode')),
                'invoice_origin': f"Xero: {xero_invoice.get('InvoiceNumber', '')}",
                'move_type': invoice_type,
                'state': self._map_invoice_status(xero_invoice.get('Status')),
            }

            # Handle partner (customer or vendor)
            contact = xero_invoice.get('Contact', {})
            partner_id = self._find_partner_id(contact)
            if partner_id:
                invoice_vals['partner_id'] = partner_id
            else:
                # Store partner data for potential creation in Odoo
                invoice_vals['partner_data'] = self._prepare_partner_data(contact)

            # Map line items
            invoice_vals['invoice_line_ids'] = self._map_invoice_lines(xero_invoice.get('LineItems', []))

            return invoice_vals
        except Exception as e:
            self.logger.error(f"Error mapping Xero invoice: {str(e)}")
            return None

    def _parse_date(self, date_str):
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
            self.logger.error(f"Error parsing date {date_str}: {str(e)}")
            return False

    def _get_currency_id(self, currency_code):
        """Get Odoo currency ID from Xero currency code"""
        if not currency_code:
            return False

        return self.odoo_currencies.get(currency_code, False)

    def _map_invoice_status(self, xero_status):
        """Map Xero invoice status to Odoo status"""
        status_map = {
            'DRAFT': 'draft',
            'SUBMITTED': 'draft',
            'AUTHORISED': 'posted',
            'PAID': 'posted',
            'VOIDED': 'cancel',
            'DELETED': 'cancel'
        }
        return status_map.get(xero_status, 'draft')

    def _find_partner_id(self, xero_contact):
        """Find Odoo partner ID from Xero contact"""
        if not xero_contact:
            return False

        # Try to find by Xero Contact ID
        contact_id = xero_contact.get('ContactID')
        if contact_id and contact_id in self.odoo_partners:
            return self.odoo_partners[contact_id]

        # Try to find by name
        name = xero_contact.get('Name')
        if name and name in self.odoo_partners:
            return self.odoo_partners[name]

        return False

    def _prepare_partner_data(self, xero_contact):
        """Prepare partner data for creation in Odoo"""
        if not xero_contact:
            return {}

        partner_data = {
            'name': xero_contact.get('Name', ''),
            'xero_contact_id': xero_contact.get('ContactID'),
        }

        # Email
        if xero_contact.get('EmailAddresses'):
            for email in xero_contact['EmailAddresses']:
                if email.get('EmailAddress'):
                    partner_data['email'] = email.get('EmailAddress')
                    break

        # Phone numbers
        if xero_contact.get('Phones'):
            for phone in xero_contact['Phones']:
                phone_type = phone.get('PhoneType')
                phone_number = phone.get('PhoneNumber')

                if phone_type == 'DEFAULT' and phone_number:
                    partner_data['phone'] = phone_number
                elif phone_type == 'MOBILE' and phone_number:
                    partner_data['mobile'] = phone_number

        # Addresses
        if xero_contact.get('Addresses'):
            for address in xero_contact['Addresses']:
                address_type = address.get('AddressType')

                if address_type == 'STREET' or address_type == 'POBOX':
                    partner_data.update({
                        'street': address.get('AddressLine1', ''),
                        'street2': address.get('AddressLine2', ''),
                        'city': address.get('City', ''),
                        'zip': address.get('PostalCode', ''),
                        'state': address.get('Region', ''),
                        'country': address.get('Country', '')
                    })
                    # Use first address found
                    break

        return partner_data

    def _map_invoice_lines(self, xero_lines):
        """Map Xero invoice lines to Odoo invoice lines"""
        odoo_lines = []

        for line in xero_lines:
            product_id = self._find_product_id(line)

            tax_ids = self._get_tax_ids(line.get('TaxType'))

            line_data = {
                'product_id': product_id,
                'name': line.get('Description', ''),
                'quantity': float(line.get('Quantity', 0)),
                'price_unit': float(line.get('UnitAmount', 0)),
                'tax_ids': tax_ids,
                'discount': self._calculate_discount(line),
                'xero_line_item_id': line.get('LineItemID'),
            }

            # Add product data if not found in Odoo
            if not product_id and line.get('ItemCode'):
                line_data['product_data'] = self._prepare_product_data(line)

            odoo_lines.append(line_data)

        return odoo_lines

    def _find_product_id(self, line_item):
        """Find Odoo product ID from Xero line item"""
        if not line_item.get('ItemCode'):
            return False

        # Try to find by ItemCode (Xero) which often maps to default_code in Odoo
        return self.odoo_products.get(line_item.get('ItemCode'), False)

    def _prepare_product_data(self, line_item):
        """Prepare product data for creation in Odoo"""
        return {
            'name': line_item.get('Description', line_item.get('ItemCode', '')),
            'default_code': line_item.get('ItemCode', ''),
            'type': 'service',  # Default type
            'standard_price': float(line_item.get('UnitAmount', 0)),
            'list_price': float(line_item.get('UnitAmount', 0)),
            'xero_item_id': line_item.get('ItemID', ''),
        }

    def _get_tax_ids(self, tax_type):
        """Get Odoo tax IDs from Xero tax type"""
        if not tax_type:
            return []

        return self.odoo_taxes.get(tax_type, [])

    def _calculate_discount(self, line_item):
        """Calculate discount percentage from Xero line item"""
        unit_amount = float(line_item.get('UnitAmount', 0))
        quantity = float(line_item.get('Quantity', 0))
        line_amount = float(line_item.get('LineAmount', 0))

        if unit_amount and quantity and unit_amount * quantity > line_amount:
            discount_amount = unit_amount * quantity - line_amount
            discount_percent = (discount_amount / (unit_amount * quantity)) * 100
            return discount_percent

        return 0

    def convert_xero_invoices_from_file(self, file_path):
        """
        Convert Xero invoices from a JSON file to Odoo format

        Args:
            file_path (str): Path to JSON file containing Xero invoices

        Returns:
            list: List of Odoo invoice dictionaries
        """
        try:
            with open(file_path, 'r') as f:
                xero_data = json.load(f)

            if 'Invoices' in xero_data:
                return self.map_invoices(xero_data['Invoices'])
            else:
                self.logger.error("No 'Invoices' key found in JSON file")
                return []
        except Exception as e:
            self.logger.error(f"Error loading Xero invoices from file: {str(e)}")
            return []

    def save_odoo_invoices_to_file(self, odoo_invoices, file_path):
        """
        Save converted Odoo invoices to a JSON file

        Args:
            odoo_invoices (list): List of Odoo invoice dictionaries
            file_path (str): Path to save the JSON file

        Returns:
            bool: True if successful, False otherwise
        """
        try:
            with open(file_path, 'w') as f:
                json.dump(odoo_invoices, f, indent=4)
            return True
        except Exception as e:
            self.logger.error(f"Error saving Odoo invoices to file: {str(e)}")
            return False


# Example usage:
if __name__ == "__main__":
    # Configure logging
    logging.basicConfig(level=logging.INFO)

    # Sample reference data
    currencies = {
        'USD': 2,
        'EUR': 1,
        'AUD': 3
    }

    taxes = {
        'TAX001': [1],  # 10% tax
        'TAX002': [2, 3],  # Multiple taxes
        'OUTPUT': [4]  # VAT
    }

    # Initialize the mapper
    mapper = XeroOdooInvoiceMapper(
        odoo_currencies=currencies,
        odoo_taxes=taxes
    )

    # Example: Convert invoices from file
    # odoo_invoices = mapper.convert_xero_invoices_from_file('invoices.json')
    # mapper.save_odoo_invoices_to_file(odoo_invoices, 'odoo_invoices.json')

    # Example: Convert a single invoice
    xero_invoice = {
        'InvoiceID': '12345',
        'InvoiceNumber': 'INV-001',
        'Type': 'ACCREC',
        'Status': 'AUTHORISED',
        'Date': '/Date(1636675200000+0000)/',
        'DueDate': '/Date(1638489600000+0000)/',
        'CurrencyCode': 'USD',
        'LineAmountTypes': 'Exclusive',
        'Reference': 'Customer PO-123',
        'Contact': {
            'ContactID': 'c1',
            'Name': 'ACME Corporation',
            'EmailAddresses': [
                {'EmailAddress': 'billing@acme.com'}
            ],
            'Phones': [
                {'PhoneType': 'DEFAULT', 'PhoneNumber': '555-1234'},
                {'PhoneType': 'MOBILE', 'PhoneNumber': '555-5678'}
            ],
            'Addresses': [
                {
                    'AddressType': 'STREET',
                    'AddressLine1': '123 Main St',
                    'City': 'Springfield',
                    'PostalCode': '12345',
                    'Country': 'USA'
                }
            ]
        },
        'LineItems': [
            {
                'LineItemID': 'L1',
                'ItemCode': 'PROD-001',
                'Description': 'Product One',
                'Quantity': 2,
                'UnitAmount': 100.00,
                'LineAmount': 200.00,
                'TaxType': 'TAX001'
            },
            {
                'LineItemID': 'L2',
                'ItemCode': 'SERV-001',
                'Description': 'Service One',
                'Quantity': 1,
                'UnitAmount': 50.00,
                'LineAmount': 40.00,  # Discounted
                'TaxType': 'TAX002'
            }
        ]
    }

    odoo_invoice = mapper.map_invoice(xero_invoice)
    print(json.dumps(odoo_invoice, indent=2))