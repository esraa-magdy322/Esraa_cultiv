# -*- coding: utf-8 -*-

from odoo import fields, models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    partner_type = fields.Selection(
        [
            ('customer', 'Customer'),
            ('vendor', 'Vendor'),
            ('both', 'Both')
        ],
        string="Customer/Vendor Type",

    )
