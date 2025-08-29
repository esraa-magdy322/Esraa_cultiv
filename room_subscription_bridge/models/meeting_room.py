from odoo import fields, models, api, Command


class MeetingRoom(models.Model):
    _inherit = 'room.booking'

    partner_id = fields.Many2one('res.partner', string='Partner', required=True)
    subscription_id = fields.Many2one('sale.order', string='Subscription',
                                      domain="[('is_subscription','=',True),('partner_id','=',partner_id)]")
    booking_request_by = fields.Many2one('res.partner', string="Requested By?")
    instructor_id = fields.Many2one('res.partner', string="Instructor")
    specific_requirements = fields.Char(string="Specific Requirements")
    room_capacity = fields.Integer(related="room_id.meeting_room_capacity", string="Capacity",store=True)
    setup = fields.Char("Setup")

    def checkout_room(self):
        self.ensure_one()
        self.stop_datetime = fields.Datetime.now()

    def create_invoice(self):
        self.ensure_one()
        if not self.subscription_id:
            invoice = self.env['account.move'].create({
                'ref': f'{self.name}',
                'partner_id': self.partner_id.id,
                'date': fields.Date.today(),
                'move_type': 'out_invoice',
                'journal_id': self.env['account.journal'].search([('type', '=', 'sale')], limit=1).id,
                'invoice_line_ids': [Command.create({
                    'name': f'Invoice for {self.name}',
                    'price_unit': self._get_booking_value(),
                    'quantity': 1,

                })]
            })
            partner_invoices = self.env['account.move'].search(
                [('partner_id', '=', self.partner_id.id), ('move_type', '=', 'out_invoice'),
                 ('payment_state', 'in', ('not_paid', 'partial'))])
            if len(partner_invoices) > 1:
                return {
                    'type': 'ir.actions.act_window',
                    'res_model': 'account.move',
                    'view_mode': 'list,form',
                    'domain': [('id', 'in', partner_invoices.ids)],
                    'name': f'{self.partner_id.name} Invoices',
                    'target': 'current',
                }
            else:
                return {
                    'type': 'ir.actions.act_window',
                    'res_model': 'account.move',
                    'res_id': invoice.id,
                    'view_mode': 'form',
                    'name': f'{self.partner_id.name} Invoice',
                    'target': 'current',
                }
        return None

    def _get_booking_value(self):
        self.ensure_one()
        duration = (self.stop_datetime - self.start_datetime).total_seconds() / 60
        price_record = self.env['room.booking.prices'].search([
            ('from_minutes', '<=', duration),
            ('to_minutes', '>=', duration),
        ], limit=1)
        return price_record.price if price_record else 0.0


class MeetingRoomType(models.Model):
    _inherit = 'room.room'

    meeting_room_capacity = fields.Integer(string='Capacity')
