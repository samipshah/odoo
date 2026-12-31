from odoo import models
from odoo.http import request
from odoo.orm.models import fix_import_export_id_paths


class Base(models.AbstractModel):
    _inherit = "base"

    def export_data(self, fields_to_export):
        # The mark is on the HTTP request and not in the context, because a browser can send any context.
        if request and getattr(request, "dm_export_approved", False):
            return {"datas": self._export_rows([fix_import_export_id_paths(name) for name in fields_to_export])}
        return super().export_data(fields_to_export)
