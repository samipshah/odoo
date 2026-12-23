from odoo import _, fields, models
from odoo.exceptions import UserError


class StockMove(models.Model):
    _inherit = "stock.move"

    dm_by_weight = fields.Boolean(related="purchase_line_id.dm_by_weight")
    dm_weight = fields.Float(
        string="Weight (kg)", digits="Stock Weight", copy=False,
        help="Total weight of the pieces received (or returned) on this line, in kg.",
    )

    def _dm_missing_weight(self):
        return self.filtered(lambda m: m.dm_by_weight and m.state not in ("done", "cancel")
                             and m.picked and m.quantity > 0 and m.dm_weight <= 0)

    def _dm_raise_missing_weight(self):
        if missing := self._dm_missing_weight():
            raise UserError(_(
                "Enter the weight (kg) for these items before validating:\n%s",
                "\n".join(f"- {m.reference or ''}: {m.product_id.display_name}" for m in missing),
            ))

    def _action_done(self, cancel_backorder=False):
        self._dm_raise_missing_weight()
        return super()._action_done(cancel_backorder=cancel_backorder)
