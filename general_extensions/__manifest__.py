# -*- coding: utf-8 -*-
{
    'name': "General Extensions",

    'summary': "This module is a general extensions for sale / purchase / contacts",

    'description': """
This module is a general extensions for sale / purchase / contacts
    """,

    'author': "Mohamed Shalash",
    'website': "https://mohamed-shalash.odoo.com",
    'category': 'Uncategorized',
    'version': '0.1',

    # any module necessary for this one to work correctly
    'depends': ['base', 'sale', 'sale_management', 'purchase'],

    # always loaded
    'data': ['views/partner_sales_purchase_inherited_views.xml',

             ],

}
