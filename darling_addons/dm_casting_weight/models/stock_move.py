from odoo import _, api, fields, models
from odoo.exceptions import UserError


class StockMove(models.Model):
    _inherit = "stock.move"

    dm_by_weight = fields.Boolean(related="purchase_line_id.dm_by_weight")
    dm_weight = fields.Float(
        string="Weight (kg)", digits="Stock Weight", copy=False,
        help="Total weight of the pieces received (or returned) on this line, in kg.",
    )

    dm_expected_weight = fields.Float(
        string="Expected kg", digits="Stock Weight", compute="_compute_dm_expected_weight",
        help="Pieces on this line x the purchase order's estimated kg per piece.",
    )

    @api.depends("quantity", "uom_id", "purchase_line_id.dm_est_weight", "purchase_line_id.product_uom_qty",
                 "product_id.weight", "dm_by_weight")
    def _compute_dm_expected_weight(self):
        for move in self:
            move.dm_expected_weight = move._dm_expected_kg()

    def _dm_expected_kg(self):
        self.ensure_one()
        line = self.purchase_line_id
        if not self.dm_by_weight or self._is_purchase_return():
            return 0.0
        if line.dm_est_weight and line.product_uom_qty:
            per_piece = line.dm_est_weight / line.product_uom_qty
        else:
            per_piece = self.product_id.weight
        pieces = self.uom_id._compute_quantity(self.quantity, self.product_id.uom_id)
        return pieces * per_piece

    def _dm_weight_bounds(self):
        """(min kg, max kg) allowed on the GRN, or None when there is no expected weight."""
        self.ensure_one()
        expected = self._dm_expected_kg()
        if expected <= 0:
            return None
        tmpl = self.product_id.product_tmpl_id
        return (expected * (1 - tmpl.dm_weight_tol_minus / 100.0),
                expected * (1 + tmpl.dm_weight_tol_plus / 100.0))

    def _dm_out_of_tolerance(self, assume_picked=False):
        bad = []
        for move in self.filtered(lambda m: m.dm_by_weight and m.state not in ("done", "cancel")
                                  and (m.picked or assume_picked) and m.quantity > 0 and m.dm_weight > 0):
            bounds = move._dm_weight_bounds()
            if not bounds:
                continue
            kg = self.env.ref("uom.product_uom_kgm")
            if kg.compare(move.dm_weight, bounds[0]) < 0 or kg.compare(move.dm_weight, bounds[1]) > 0:
                bad.append((move, bounds))
        return bad

    def _dm_missing_weight(self):
        return self.filtered(lambda m: m.dm_by_weight and m.state not in ("done", "cancel")
                             and m.picked and m.quantity > 0 and m.dm_weight <= 0)

    def _dm_raise_missing_weight(self):
        if missing := self._dm_missing_weight():
            raise UserError(_(
                "Enter the weight (kg) for these items before validating:\n%s",
                "\n".join(f"- {m.reference or ''}: {m.product_id.display_name}" for m in missing),
            ))

    def _dm_raise_out_of_tolerance(self, assume_picked=False):
        if bad := self._dm_out_of_tolerance(assume_picked=assume_picked):
            lines = []
            for move, (low, high) in bad:
                tmpl = move.product_id.product_tmpl_id
                lines.append(_(
                    "- %(product)s: %(weight).2f kg entered for %(qty)s pcs; expected %(expected).2f kg, "
                    "allowed %(low).2f to %(high).2f kg (−%(minus)s%% / +%(plus)s%%)",
                    product=move.product_id.display_name, weight=move.dm_weight, qty=move.quantity,
                    expected=move._dm_expected_kg(), low=low, high=high,
                    minus=f"{tmpl.dm_weight_tol_minus:g}", plus=f"{tmpl.dm_weight_tol_plus:g}",
                ))
            raise UserError(_(
                "The weight is outside the allowed tolerance. Check the weighing, or change the "
                "product's weight tolerance on its Purchase tab:\n%s", "\n".join(lines)))

    def _dm_check_weights(self):
        self._dm_raise_missing_weight()
        self._dm_raise_out_of_tolerance()

    def _action_done(self, cancel_backorder=False):
        self._dm_check_weights()
        return super()._action_done(cancel_backorder=cancel_backorder)
