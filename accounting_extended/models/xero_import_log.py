from odoo import fields, models, api


class XeroImportLog(models.Model):
    _name = 'xero.import.log'
    _description = 'Xero Import Log'
    _order = 'id desc'

    name = fields.Char(string="Xero-ID")
    model = fields.Char(string="Model")
    state = fields.Selection([('imported', 'Imported'), ('failed', 'Failed')], string="Status")
    message = fields.Html(string="Message")
    xero_import_id = fields.Many2one('xero.integration')
    res_id = fields.Integer(string="Res ID")

    def open_xero_import(self):
        self.ensure_one()
        return {
            'name': self.name,
            'view_mode': 'form',
            'res_model': self.model,
            'type': 'ir.actions.act_window',
            'res_id': self.res_id,
        }
