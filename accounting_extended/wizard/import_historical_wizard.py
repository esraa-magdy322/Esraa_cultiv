from odoo import fields, models, Command
import pandas as pd
import base64
from io import BytesIO
import numpy as np
from .transaction_type_mapper import TransactionTypeMapper
import logging

_logger = logging.getLogger(__name__)

accounting_fields = [
    'Date',
    'Account Code',
    'Account Type',
    'Account',
    'Source',
    'Description',
    'Invoice Number',
    'Reference',
    'Journal ID',
    'Debit',
    'Credit',
    'Gross',
    'Tax',
    'Net',
    'Tax Rate',
    'Tax Rate Name',
    'Branch',
    'Unit/Project',
    'Related account'
]
JOURNAL_ENTRY_DROP_COLUMNS = [
    'Account Code',
    'Account Type',
    'Account',
    'Debit',
    'Credit',
    'Gross',
    'Tax',
    'Net',
    'Tax Rate',
    'Tax Rate Name',
    'Branch',
    'Unit/Project',
    'Related account'
]


class ImportHistoricalEntriesWizard(models.TransientModel):
    _name = 'historical.import.wizard'
    _description = 'Import Historical Entries Wizard'

    file_name = fields.Char()
    file_content = fields.Binary('File Name')
    start_batch_size = fields.Integer(string="Offset", default=0, )
    end_batch_size = fields.Integer(string="Batch Size", default=2000)

    def read_file(self):
        if not self.file_content:
            return False
        mapper = TransactionTypeMapper()
        # Read excel file content using pandas
        excel_file = BytesIO(base64.b64decode(self.file_content))
        df = pd.read_excel(excel_file)
        journal_entries = df.drop_duplicates(subset=['Journal ID'])
        journal_entries = journal_entries.drop(columns=JOURNAL_ENTRY_DROP_COLUMNS, errors='ignore')
        journal_entries = journal_entries.fillna(False)
        print("DataFrame columns:", list(journal_entries.columns))
        # print(journal_entries)
        for entry in journal_entries.to_dict('records'):
            journal_type = mapper.get_odoo_move_type(entry['Source'])
            journal_id = self._get_journal_id(journal_type)

            #     if journal_id.type in ('bank', 'cash'):
            #         continue
            account_move = self.env['account.move'].create({
                'journal_id': 3,
                'move_type': 'entry',
                'date': entry.get('Date').date(),
                'ref': entry.get('Invoice Number'),
                'invoice_date': entry.get('Date').date() if entry.get(
                    'Date') else False,
                'name': entry.get('Journal ID'),
                'xero_journal_entry': entry.get('Journal ID'),
                'partner_id': self._get_partner_id(entry.get('Description')) if entry['Source'] in (
                    'Receivable Invoice', 'Payable Invoice') else False,
            })
            print(account_move)

        return {
            'type': 'ir.actions.client',
            'tag': "display_notification",
            'params': {
                'title': 'Success',
                'message': 'Success',
                'sticky': False,
                'type': 'success',
            }}

    def _get_journal_id(self, move_type):
        journal_type = None
        if move_type == 'out_invoice':
            journal_type = 'sale'
        if move_type == 'in_invoice':
            journal_type = 'purchase'
        else:
            journal_type = 'general'
        journal_id = self.env['account.journal'].search([('type', '=', journal_type)], limit=1)
        return journal_id

    def _get_currency_id(self, currency_name):
        currency_id = self.env['res.currency'].search([('name', '=', currency_name)], limit=1)
        return currency_id.id

    @staticmethod
    def _infer_move_type(journal: 'odoo.model.account_journal', entry_name: str) -> str:
        if journal.type == 'sale':
            if entry_name.startswith('R'):
                return 'out_refund'
            else:
                return 'out_invoice'
        elif journal.type == 'purchase':
            if entry_name.startswith('R'):
                return 'in_refund'
            else:
                return 'in_invoice'
        else:
            return 'entry'

    def _get_partner_id(self, partner_name):
        if not partner_name:
            return False
        partner_id = self.env['res.partner'].search([('name', '=', partner_name)], limit=1) or self.env[
            'res.partner'].create({'name': partner_name})
        return partner_id.id

    def create_bank_entries(self):
        if not self.file_content:
            return False

        # Read Excel file content using pandas
        excel_file = BytesIO(base64.b64decode(self.file_content))
        df = pd.read_excel(excel_file)
        bank_cash_journals = self.env['account.journal'].search([('type', 'in', ('bank', 'cash'))])
        journal_names = bank_cash_journals.mapped('name')
        bank_accounts = bank_cash_journals.mapped('default_account_id.code')
        print(bank_accounts)
        filtered_entries = df[df['Journal'].isin(journal_names)]
        # Split the Account column to get only the account code
        filtered_entries['Account'] = filtered_entries['Account'].str.split().str[0]
        filtered_entries = filtered_entries[filtered_entries['Account'].isin(bank_accounts)]
        # filtered_entries = filtered_entries.drop(
        #     columns=['Company',  'Journal Entry/Sales Team', 'Journal Entry/Sales Team'])
        for payment in filtered_entries.to_dict('records'):
            journal_id = self._get_journal_id(payment)
            account_payment = self.env['account.payment'].create({
                'name': payment.get('Journal Entry'),
                'payment_type': 'inbound' if payment.get('Debit') > 0 else 'outbound',
                'partner_id': self._get_partner_id(payment.get('Partner')),
                'journal_id': journal_id.id,
                'date': payment.get('Date').date(),
                'memo': payment.get('Journal Entry/Reference'),
                'amount': abs(payment.get('Amount in Currency')),
                'currency_id': self._get_currency_id(payment.get('Journal Entry/Currency')),

            })
            account_payment.move_id.name = payment.get('Journal Entry')
            print(account_payment)

        return {
            'type': 'ir.actions.client',
            'tag': "display_notification",
            'params': {
                'title': 'Success',
                'message': 'Success',
                'sticky': False,
                'type': 'success',
            }}

    def create_journal_items(self):
        if not self.file_content:
            return False

        # Read Excel file content using pandas
        excel_file = BytesIO(base64.b64decode(self.file_content))
        df = pd.read_excel(excel_file)
        filtered_entries = df.fillna(False)
        grouped_entries = filtered_entries.groupby('Journal ID')
        error_entries = []
        for move in self.env['account.move'].search([('xero_journal_entry', '!=', False)], limit=500,
                                                    offset=self.start_batch_size):
            group_items = grouped_entries.get_group(move.xero_journal_entry)
            print(group_items['Account'])
            print(group_items['Debit'])
            print(group_items['Credit'])
            items = group_items.to_dict('records')
            try:
                move.write({
                    'line_ids': [Command.create({
                        'name': item.get('Reference'),
                        'account_id': self._get_account_id(item.get('Account Code')).id,
                        'debit': item.get('Debit', False),
                        'credit': item.get('Credit', False),
                        'partner_id': self._get_partner_id(item.get('Description')) if item['Source'] not in (
                            'Manual Journal', 'Bank Transfer') else False,
                    }) for item in items]
                })
            except Exception as e:
                _logger.warning(f"Could not add journal items for {move.xero_journal_entry}. Reason:{e}")
                error_entries.append(move.xero_journal_entry)

        return {
            'type': 'ir.actions.client',
            'tag': "display_notification",
            'params': {
                'title': 'Success',
                'message': 'Success',
                'sticky': False,
                'type': 'success',
            }}

    def _get_account_id(self, code):
        return self.env['account.account'].search([('code', '=', code)], limit=1)
