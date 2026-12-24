from odoo import api, fields, models


class StockPicking(models.Model):
    _inherit = "stock.picking"

    dm_has_weight_lines = fields.Boolean(compute="_compute_dm_has_weight_lines")

    @api.depends("move_ids.purchase_line_id.dm_by_weight")
    def _compute_dm_has_weight_lines(self):
        for picking in self:
            picking.dm_has_weight_lines = any(picking.move_ids.mapped("dm_by_weight"))

    def button_validate(self):
        # check before any backorder wizard opens; quantities not yet picked count as received
        for picking in self.filtered(lambda p: p.state != "done"):
            moves = picking.move_ids
            if not any(moves.mapped("picked")):
                moves = moves.filtered(lambda m: m.quantity > 0)
                missing = moves.filtered(lambda m: m.dm_by_weight and m.dm_weight <= 0 and m.state != "cancel")
                if missing:
                    missing.picked = True  # same as Odoo does on validate, so the message lists them
                    missing._dm_raise_missing_weight()
                moves._dm_raise_out_of_tolerance(assume_picked=True)
            else:
                moves._dm_check_weights()
        return super().button_validate()
