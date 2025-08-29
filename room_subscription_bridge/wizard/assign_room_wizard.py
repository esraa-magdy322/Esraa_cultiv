from odoo import fields, models, api
from datetime import datetime, time


class AssignRoomWizard(models.TransientModel):
    _name = 'room.booking.subscription.wizard'
    _description = 'Room Booking Subscription Wizard'

    subscription_id = fields.Many2one('sale.order', string='Subscription')
    room_id = fields.Many2one('room.room', string='Room')
    partner_id = fields.Many2one('res.partner', string='Partner')
    date_start = fields.Date(string='Start Date')
    date_end = fields.Date(string='End Date')

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        order = self.env['sale.order'].browse(self._context.get('active_id'))
        res['subscription_id'] = order.id
        res['partner_id'] = order.partner_id.id
        res['date_start'] = order.start_date
        res['date_end'] = order.end_date
        return res

    def assign_room(self):
        self.ensure_one()
        booking_id = self.env['room.booking'].create({
            'name': f'Booking for {self.partner_id.name} for SO#:{self.subscription_id.name}',
            'room_id': self.room_id.id,
            'partner_id': self.partner_id.id,
            'subscription_id': self.subscription_id.id,
            'start_datetime': datetime.combine(self.date_start, time.min),
            'stop_datetime': datetime.combine(self.date_end, time.max),
        })
        return {
            'type': 'ir.actions.act_window',
            'name': 'Booking',
            'res_model': 'room.booking',
            'res_id': booking_id.id,
            'view_mode': 'gantt,form,list',
            'target': 'current'
        }
