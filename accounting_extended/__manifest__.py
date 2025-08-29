
{
    'name': 'Accounting Extended',
    # 'version': '17.0.1.0.0',
    'summary': 'Accounting Extended Module',
    'description': 'This module is used for extending accounting functionalities ',
    'author': 'Mohamed Shalash',
    'website': 'mohamed-shalash.odoo.com',
    'category': 'Accounting',
    'sequence': 10,
    'depends': ['account_accountant','account','account_payment','website','analytic_enterprise'],
    'data': [
        'security/ir.model.access.csv',
        'wizard/import_historical_records_views.xml',
        'views/xero_integration_views.xml',

    ]
}
