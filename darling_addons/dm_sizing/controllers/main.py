from odoo import http
from odoo.exceptions import UserError
from odoo.http import request
from odoo.http.stream import content_disposition


class DmSizingController(http.Controller):
    @http.route("/dm_sizing/<int:sizing_id>/datasheet", type="http", auth="user")
    def datasheet(self, sizing_id):
        """Show the datasheet. Nothing is saved: a preview is a print, and a saved sheet comes from the sizing software."""
        sizing = request.env["dm.sizing"].browse(sizing_id).exists()
        if not sizing:
            return request.not_found()
        sizing.check_access("read")
        try:
            pdf = sizing._datasheet_pdf()
        except UserError as error:
            return request.make_response(str(error), headers=[("Content-Type", "text/plain; charset=utf-8")], status=400)
        return request.make_response(pdf, headers=[
            ("Content-Type", "application/pdf"), ("Content-Length", str(len(pdf))), ("Cache-Control", "no-store"),
            ("Content-Disposition", content_disposition(sizing._datasheet_name(), "inline"))])
