from odoo import models, fields, api
import logging

_logger = logging.getLogger(__name__)

class Dashboard(models.Model):
    _name = 'dasboard.dasboard'
    _description = 'Dashboard'

    name = fields.Char()
    description = fields.Text()

    event_id = fields.Many2one(
        'room.booking',
        string="Event",
        domain="[('organizer_id.partner_id', '=', partner_id)]",
    )
    start_datetime = fields.Datetime(related='event_id.start_datetime', string="Start Date", store=True)
    stop_datetime = fields.Datetime(related='event_id.stop_datetime', string="End Date", store=True)
    room_id = fields.Many2one(
        "room.room",
        related="event_id.room_id",
        store=True,
        string="Room"
    )

    duration_time = fields.Float(string="Duration (Hours)", compute="_compute_duration", store=True)

    partner_id = fields.Many2one('res.partner', string="Client", store=True)

    # ✅ إضافة الفواتير الخاصة بالعميل
    invoice_id = fields.Many2one(
        'account.move',
        string="Invoice",
        domain="[('partner_id', '=', partner_id), ('move_type', '=', 'out_invoice'), ('state', '=', 'posted')]"
    )

    invoice_total = fields.Monetary(
        related="invoice_id.amount_total",
        string="Invoice Total",
        store=True,
        currency_field="currency_id"
    )
    amount_due = fields.Monetary(
        related="invoice_id.amount_residual",
        string="Outstanding",
        store=True,
        currency_field="currency_id"
    )
    amount_paid = fields.Monetary(
        string="Paid",
        compute="_compute_paid",
        store=True,
        currency_field="currency_id"
    )

    currency_id = fields.Many2one('res.currency', default=lambda self: self.env.company.currency_id)

    @api.depends('start_datetime', 'stop_datetime', 'event_id.organizer_id')
    def _compute_duration(self):
        for rec in self:
            if rec.start_datetime and rec.stop_datetime:
                start_time = rec.start_datetime.time()
                stop_time = rec.stop_datetime.time()

                start_seconds = start_time.hour * 3600 + start_time.minute * 60 + start_time.second
                stop_seconds = stop_time.hour * 3600 + stop_time.minute * 60 + stop_time.second

                diff_seconds = stop_seconds - start_seconds

                if diff_seconds < 0:
                    diff_seconds += 24 * 3600  # نزود يوم

                rec.duration_time = diff_seconds / 3600.0  # الناتج بالساعات
            else:
                rec.duration_time = 0.0

    @api.depends('invoice_total', 'amount_due')
    def _compute_paid(self):
        for rec in self:
            rec.amount_paid = rec.invoice_total - rec.amount_due
