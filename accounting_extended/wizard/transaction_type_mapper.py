class TransactionTypeMapper:
    """Maps external transaction types to Odoo move types"""

    def __init__(self):
        # Default mapping of external transaction types to Odoo move types
        self.mapping = {
            'Receive Money': 'entry',
            'Payable Invoice': 'in_invoice',
            'Payable Payment': 'entry',
            'Spend Money': 'entry',
            'Manual Journal': 'entry',
            'Bank Transfer': 'entry',
            'Receivable Payment': 'entry',
            'Receivable Invoice': 'out_invoice'
        }

        # Description for each mapping
        self.descriptions = {
            'Receive Money': 'Money received from customers or other sources',
            'Payable Invoice': 'Invoice received from vendor',
            'Payable Payment': 'Payment made to vendor',
            'Spend Money': 'Money spent for expenses',
            'Manual Journal': 'Manual journal entry',
            'Bank Transfer': 'Transfer between bank accounts',
            'Receivable Payment': 'Payment received from customer',
            'Receivable Invoice': 'Invoice issued to customer'
        }

    def get_odoo_move_type(self, external_type):
        """
        Get the corresponding Odoo move type for an external transaction type

        Args:
            external_type (str): The external transaction type

        Returns:
            str: The corresponding Odoo move type, defaults to 'entry' if no mapping found
        """
        return self.mapping.get(external_type, 'entry')

    def get_description(self, external_type):
        """
        Get the description for an external transaction type

        Args:
            external_type (str): The external transaction type

        Returns:
            str: The description, or empty string if not found
        """
        return self.descriptions.get(external_type, '')

    def add_mapping(self, external_type, odoo_move_type, description=''):
        """
        Add or update a mapping

        Args:
            external_type (str): The external transaction type
            odoo_move_type (str): The Odoo move type
            description (str, optional): Description of the mapping
        """
        self.mapping[external_type] = odoo_move_type
        if description:
            self.descriptions[external_type] = description

    def get_all_mappings(self):
        """
        Get all mappings

        Returns:
            list: List of tuples (external_type, odoo_move_type, description)
        """
        return [(ext, odoo, self.descriptions.get(ext, ''))
                for ext, odoo in self.mapping.items()]

    def get_external_types(self):
        """
        Get all external transaction types

        Returns:
            list: List of external transaction types
        """
        return list(self.mapping.keys())

    def get_odoo_types(self):
        """
        Get all distinct Odoo move types used in mappings

        Returns:
            list: List of distinct Odoo move types
        """
        return list(set(self.mapping.values()))