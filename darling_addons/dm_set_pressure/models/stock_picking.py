from odoo import models


class StockPicking(models.Model):
    _inherit = "stock.picking"

    def _pre_action_done_hook(self):
        self.om_quality_check_ids.filtered(lambda check: check.state in ("todo", "passed"))._dm_sync_lines()
        return super()._pre_action_done_hook()
