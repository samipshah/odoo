from odoo import models
from odoo.exceptions import AccessError
from odoo.http import request

# Every address that gives a file with a list of records. Odoo checks the export right on the first two only.
REPORTS = "/om_report_engine/export"
EXPORTS = (
    "/web/export/xlsx", "/web/export/csv", "/web/pivot/export_xlsx", "/product/export/pricelist", REPORTS)


class IrHttp(models.AbstractModel):
    _inherit = "ir.http"

    @classmethod
    def _dispatch(cls, endpoint):
        path = request.httprequest.path.rstrip("/")
        if path not in EXPORTS:
            return super()._dispatch(endpoint)
        Request = request.env["dm.export.request"]
        params = {}
        for key, value in request.params.items():
            if hasattr(value, "read"):
                text = value.read()
                value.seek(0)
                value = text.decode() if isinstance(text, bytes) else text
            if key not in ("token", "csrf_token"):
                params[key] = value
        approval = Request
        user = request.env.user
        free = user.has_group("base.group_allow_export") or (
            path == REPORTS and user.has_group("dm_access.group_accounting_reports"))
        if not free:
            approval = Request._find_approval(path, params)
            if not approval:
                raise AccessError(request.env._("A Super Admin must approve this export. Click Export and send a request."))
            request.dm_export_approved = True
        response = super()._dispatch(endpoint)
        # A report that fails answers with a page and not with a file.
        if response.status_code == 200 and not (response.mimetype or "").startswith("text/html"):
            approval._mark_used() if approval else Request._log_direct(path, params)
        return response
