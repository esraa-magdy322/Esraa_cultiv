{
    'name': 'Meeting Room Subscription Bride',
    'summary': 'Bridge Meeting Room and Sale Subscription',
    'description': 'Bridge Meeting Room with Sale Subscription',
    'author': 'Mohamed Shalash',
    'website': 'https://mohamed-shalash.odoo.com',
    'license': 'LGPL-3',
    'depends': ['room', 'sale_subscription'],
    'data': [
        'security/ir.model.access.csv',
        'wizard/assign_room_wizard_views.xml',
        'views/sale_subscription_inherited_views.xml',
        'views/meeting_room_inherited_views.xml',
        'views/room_booking_prices_views.xml',
    ]
}
