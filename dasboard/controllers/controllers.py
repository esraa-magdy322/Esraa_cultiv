# -*- coding: utf-8 -*-
# from odoo import http


# class Dasboard(http.Controller):
#     @http.route('/dasboard/dasboard', auth='public')
#     def index(self, **kw):
#         return "Hello, world"

#     @http.route('/dasboard/dasboard/objects', auth='public')
#     def list(self, **kw):
#         return http.request.render('dasboard.listing', {
#             'root': '/dasboard/dasboard',
#             'objects': http.request.env['dasboard.dasboard'].search([]),
#         })

#     @http.route('/dasboard/dasboard/objects/<model("dasboard.dasboard"):obj>', auth='public')
#     def object(self, obj, **kw):
#         return http.request.render('dasboard.object', {
#             'object': obj
#         })

