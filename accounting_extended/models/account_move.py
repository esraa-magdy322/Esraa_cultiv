from odoo import fields, models, api
from collections import defaultdict
import logging
_logger = logging.getLogger(__name__)

class AccountMove(models.Model):
    _inherit = 'account.move'
    _sql_constraints = [('account_move_xero_id_uniq', 'unique(xero_journal_id)', 'Xero ID must be unique')]

    xero_journal_entry = fields.Integer(string='Xero Journal Entry', readonly=True)
    xero_journal_id = fields.Char(string="Xero Journal ID", readonly=True)




class AccountJournal(models.Model):
    _inherit = 'account.journal'

    @api.model
    def create_xero_bank_journal(self):
        accounts = self.env['account.account'].search([('account_type', '=', 'asset_cash')])
        for account in accounts:
            existing_journal = self.search([('default_account_id', '=', account.id) ])
            if existing_journal:
                _logger.info("Journal already exists for account %s", account.name)
                continue
            cache = defaultdict(list)
            str_code = str(account.code)
            journal = self.create({
                'name': account.name,
                'default_account_id': account.id,
                'type': 'bank',
                'code': self.get_next_bank_cash_default_code('bank',self.env.company,cache.get(self.env.company)),
            })
            journal.inbound_payment_method_line_ids[0].write({
                'payment_account_id': account.id,
            })
            journal.outbound_payment_method_line_ids[0].write({
                'payment_account_id': account.id,
            })
            _logger.info("Created Xero Bank Journal %s for account %s", journal.name, account.name)



class ResPartner(models.Model):
    _inherit = 'res.partner'

    _sql_constraints = [('res_partner_xero_id_uniq', 'unique(xero_id)', 'Xero ID must be unique')]

    xero_id = fields.Char(string="Xero ID", readonly=True)


class AccountAnalyticPlan(models.Model):
    _inherit = 'account.analytic.plan'

    _sql_constraints = [('account_analytic_plan_xero_id_uniq', 'unique(xero_id)', 'Xero ID must be unique')]

    xero_id = fields.Char(string="Xero ID", readonly=True)


class AccountAnalyticAccount(models.Model):
    _inherit = 'account.analytic.account'
    _sql_constraints = [('account_analytic_account_xero_id_uniq', 'unique(xero_id)', 'Xero ID must be unique')]

    xero_id = fields.Char(string="Xero ID", readonly=True)


class AccountPayment(models.Model):
    _inherit = 'account.payment'
    _sql_constraints = [('account_payment_xero_id_uniq', 'unique(xero_id)', 'Xero ID must be unique')]

    xero_id = fields.Char(string="Xero ID", readonly=True)


class BankTransactions(models.Model):
    _inherit = 'account.bank.statement.line'
    _sql_constraints = [('bank_transactions_xero_id_uniq', 'unique(xero_id)', 'Xero ID must be unique')]

    xero_id = fields.Char(string="Xero ID", readonly=True)