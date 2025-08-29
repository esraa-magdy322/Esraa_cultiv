from odoo import fields, models, api


class RoomBookingPrices(models.Model):
    _name = 'room.booking.prices'
    _description = 'Room Booking Prices'
    _order = 'from_minutes'

    name = fields.Char(string='Name')
    from_minutes = fields.Float(string='From Minutes')
    to_minutes = fields.Float(string='To Minutes')
    price = fields.Float(string='Price')


