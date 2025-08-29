from odoo import models, fields, api
from odoo.exceptions import UserError
from datetime import datetime, timedelta
from odoo.exceptions import UserError

import logging
_logger = logging.getLogger(__name__)

class RoomBookingMassWizard(models.Model):
    _name = 'room.booking.mass.wizard'
    _description = 'Room Booking Mass Wizard'
    _inherit = ['mail.thread', 'mail.activity.mixin']  # هنا إضافة الميراث

    start_datetime = fields.Datetime(string="Start Datetime", required=True, tracking=2)
    stop_datetime = fields.Datetime(string="End Datetime", tracking=3)
    duration_type = fields.Selection(
        [
            ('day', 'Day'),
            ('hour', 'Hour'),
        ],
        string="Duration Type",
        required=True,
        default='day',
        tracking=3,
    )
    duration_hours = fields.Float(
        string="Duration (Hours)",
        tracking=3,
    )
    duration_days = fields.Integer(
        string="Duration (Days)",
        tracking=3,
    )
    room_id = fields.Many2one("room.room", string="Room", required=True, ondelete="cascade", group_expand="_read_group_room_id", tracking=4)
    partner_id = fields.Many2one("res.partner", string="Client", default=lambda
        self: self.env.user.partner_id.id if not self.env.user._is_public() else False, tracking=5)
    duration_hours = fields.Float(default=2.0)
    line_ids = fields.One2many('booking.wizard.line', 'wizard_id', string="Generated Bookings")

    name = fields.Char(string="Name")


    def action_confirm(self):
        for wizard in self:
            _logger.info("=== Starting action_confirm for Wizard ID: %s ===", wizard.id)

            if not wizard.line_ids:
                raise UserError("No booking lines found. Please generate lines first.")

            bookings = []

            for line in wizard.line_ids:
                if not line.start_datetime or not line.stop_datetime:
                    raise UserError("Each line must have a start and stop datetime.")

                # هنا ممكن تستفيدي من check_availability
                if not line.check_availability:
                    raise UserError(
                        f"Room '{line.room_id.display_name}' is not available "
                        f"from {line.start_datetime} to {line.stop_datetime}."
                    )

                booking = self.env['room.booking'].create({
                    'name': wizard.name,
                    'start_datetime': line.start_datetime,
                    'stop_datetime': line.stop_datetime,
                    'room_id': line.room_id.id,
                      'organizer_id': self.env.user.id,
                })
                bookings.append(booking.id)

                _logger.info(">>> Created booking [ID: %s]: start=%s | stop=%s",
                             booking.id, booking.start_datetime, booking.stop_datetime)

            _logger.info("=== Finished action_confirm for Wizard ID: %s. Created bookings: %s ===",
                         wizard.id, bookings)

    def action_generate(self):
        lines = []

        _logger.info("Start generating lines for wizard ID %s", self.id)

        start_dt = self.start_datetime

        if self.duration_type == 'day':
            if not self.duration_days or self.duration_days <= 0:
                raise UserError("يجب إدخال عدد الأيام.")

            current_date = start_dt
            for i in range(int(self.duration_days)):
                stop_dt = current_date + timedelta(days=1)

                line_data = {
                    'start_datetime': current_date,
                    'stop_datetime': stop_dt,
                    'room_id': self.room_id.id,
                    'partner_id': self.partner_id.id,
                }
                _logger.info("Generated line (Day %s): %s", i + 1, line_data)
                lines.append((0, 0, line_data))

                current_date = stop_dt

        elif self.duration_type == 'hour':
            if not self.duration_hours or self.duration_hours <= 0:
                raise UserError("يجب إدخال عدد الساعات إذا اخترت 'Hour'.")

            hours = int(self.duration_hours)
            minutes = round((self.duration_hours - hours) * 100)  # ناخد الجزء العشري كدقايق
            stop_dt = start_dt + timedelta(hours=hours, minutes=minutes)

            line_data = {
                'start_datetime': start_dt,
                'stop_datetime': stop_dt,
                'room_id': self.room_id.id,
                'partner_id': self.partner_id.id,
            }
            _logger.info("Generated line (Hours): %s", line_data)
            lines.append((0, 0, line_data))

        self.write({'line_ids': lines})

        _logger.info("Lines replaced for record ID %s", self.id)

        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'view_mode': 'form',
            'res_id': self.id,
            'target': 'new',
        }

    @api.model
    def _read_group_room_id(self, rooms, domain):
        # Display all the rooms in the gantt view even if they have no booking,
        # and order them by office first, then by usual order (because the
        # office name is shown in the display name)
        if self.env.context.get("room_booking_gantt_show_all_rooms"):
            return rooms.search([], order=f"office_id, {rooms._order}")
        return rooms

    @api.model_create_multi
    def create(self, vals_list):
        records = super(RoomBookingMassWizard, self).create(vals_list)
        # logic بتاعك هنا
        return records

    def write(self, vals):
        res = super(RoomBookingMassWizard, self).write(vals)
        # ممكن تضيفي لوجيك هنا لو محتاجة
        return res

    def unlink(self):
        bookings_by_room = self.grouped("room_id")
        for room, bookings in bookings_by_room.items():
            room._notify_booking_view("delete", bookings)
        return super(RoomBookingMassWizard, self).unlink()
class BookingWizardLine(models.Model):
    _name = 'booking.wizard.line'
    _description = 'Booking Wizard Line'
    _inherit = ['mail.thread', 'mail.activity.mixin']   # <-- ضيف ده

    wizard_id = fields.Many2one('room.booking.mass.wizard')

    start_datetime = fields.Datetime(string="Start Datetime",store="True")
    stop_datetime = fields.Datetime(string="End Datetime", tracking=3)
    room_id = fields.Many2one("room.room", string="Room",store="True")
    partner_id = fields.Many2one("res.partner", string="Client", default=lambda
        self: self.env.user.partner_id.id if not self.env.user._is_public() else False, tracking=5,store="True")
    check_availability = fields.Boolean(
        string="Available",
        compute="_compute_check_availability",
        store=False
    )
    # date_field_line = fields.One2many('room.booking.date', 'wizard_mass_line', string="Generated Bookings")

    def _compute_check_availability(self):
        for wizard in self:
            if not wizard.start_datetime or not wizard.stop_datetime or not wizard.room_id:
                wizard.check_availability = False
                continue

            _logger.info("🔎 Checking availability for Wizard ID: %s | Room: %s | Start: %s | Stop: %s",
                         wizard.id, wizard.room_id.name, wizard.start_datetime, wizard.stop_datetime)

            overlapping = self.env['room.booking'].search_count([
                ('room_id', '=', wizard.room_id.id),
                ('start_datetime', '<', wizard.stop_datetime),
                ('stop_datetime', '>', wizard.start_datetime),
            ])

            wizard.check_availability = (overlapping == 0)
    duration_hours = fields.Float(
        string="Duration (Hours)",
        tracking=3,
    )
    duration_days = fields.Integer(
        string="Duration (Days)",
        tracking=3,
    )
    duration_type = fields.Selection(
        [
            ('day', 'Day'),
            ('hour', 'Hour'),
        ],
        string="Duration Type",
        required=True,
        default='day',
        tracking=3,
    )

    # @api.onchange('wizard_id')
    # def _onchange_wizard_duration(self):
    #     """Copy values from wizard to line (editable)"""
    #     for line in self:
    #         if line.wizard_id:
    #             line.duration_days = line.wizard_id.duration_days
    #             line.duration_hours = line.wizard_id.duration_hours
    #             line.duration_type = line.wizard_id.duration_type
    # def action_generate_line(self):
    #     lines = []
    #
    #     _logger.info("Start generating lines for wizard ID %s", self.id)
    #
    #     start_dt = self.start_datetime
    #
    #     if self.duration_type == 'day':
    #         if not self.duration_days or self.duration_days <= 0:
    #             raise UserError("يجب إدخال عدد الأيام.")
    #
    #         current_date = start_dt
    #         for i in range(int(self.duration_days)):
    #             stop_dt = current_date + timedelta(days=1)
    #
    #             line_data = {
    #                 'start_datetime': current_date,
    #                 'stop_datetime': stop_dt,
    #                 'room_id': self.room_id.id,
    #                 'partner_id': self.partner_id.id,
    #             }
    #             _logger.info("Generated line (Day %s): %s", i + 1, line_data)
    #             lines.append((0, 0, line_data))
    #
    #             current_date = stop_dt
    #
    #     elif self.duration_type == 'hour':
    #         if not self.duration_hours or self.duration_hours <= 0:
    #             raise UserError("يجب إدخال عدد الساعات إذا اخترت 'Hour'.")
    #
    #         hours = int(self.duration_hours)
    #         minutes = round((self.duration_hours - hours) * 100)  # ناخد الجزء العشري كدقايق
    #         stop_dt = start_dt + timedelta(hours=hours, minutes=minutes)
    #
    #         line_data = {
    #             'start_datetime': start_dt,
    #             'stop_datetime': stop_dt,
    #             'room_id': self.room_id.id,
    #             'partner_id': self.partner_id.id,
    #         }
    #         _logger.info("Generated line (Hours): %s", line_data)
    #         lines.append((0, 0, line_data))
    #
    #     self.write({'line_ids': lines})
    #
    #     _logger.info("Lines replaced for record ID %s", self.id)
    #
    #     return {
    #         'type': 'ir.actions.act_window',
    #         'res_model': self._name,
    #         'view_mode': 'form',
    #         'res_id': self.id,
    #         'target': 'new',
    #     }
