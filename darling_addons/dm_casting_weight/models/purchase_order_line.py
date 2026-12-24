from collections import defaultdict

from odoo import api, fields, models


class PurchaseOrderLine(models.Model):
    _inherit = "purchase.order.line"

    dm_by_weight = fields.Boolean(
        string="By Weight", compute="_compute_dm_by_weight", store=True,
        readonly=False, precompute=True,
        help="Priced per kg; billed on the weight recorded at the GRN.",
    )
    dm_rate_per_kg = fields.Float(
        string="Rate / kg", digits="Product Price",
        compute="_compute_dm_rate_per_kg", store=True, readonly=False, precompute=True,
        help="Defaults to the vendor's Price / kg from the product's Purchase tab.",
    )
    dm_est_weight = fields.Float(
        string="Est. kg", digits="Stock Weight",
        compute="_compute_dm_est_weight", store=True, readonly=False, precompute=True,
        help="Expected total weight for this line. Defaults to quantity x the product's weight per piece.",
    )
    dm_weight_per_unit = fields.Float(
        string="Kg / unit", digits="Stock Weight", compute="_compute_dm_weight_per_unit",
        help="Estimated kg per piece: Est. kg / quantity.",
    )
    dm_received_weight = fields.Float(
        string="Received kg", digits="Stock Weight",
        compute="_compute_dm_received_weight", store=True,
    )
    dm_billed_weight = fields.Float(
        string="Billed kg", digits="Stock Weight",
        compute="_compute_dm_billed_weight", store=True,
    )

    @api.depends("product_id")
    def _compute_dm_by_weight(self):
        for line in self:
            line.dm_by_weight = bool(line.product_id.dm_priced_by_weight)

    def _dm_vendor_rate(self):
        """The vendor's Price / kg for this line, in the PO currency (0.0 if none)."""
        self.ensure_one()
        if not (self.dm_by_weight and self.product_id):
            return 0.0
        seller = self._get_seller_info().get("supplierinfo")
        if not (seller and seller.dm_price_per_kg):
            return 0.0
        return seller.currency_id._convert(
            seller.dm_price_per_kg, self.currency_id or seller.currency_id,
            self.company_id or self.env.company,
            self.order_id.date_order or fields.Date.context_today(self), round=False,
        )

    @api.depends("dm_est_weight", "product_qty")
    def _compute_dm_weight_per_unit(self):
        for line in self:
            line.dm_weight_per_unit = line.dm_est_weight / line.product_qty if line.dm_by_weight and line.product_qty else 0.0

    @api.depends("product_id", "partner_id", "product_qty", "uom_id", "dm_by_weight")
    def _compute_dm_rate_per_kg(self):
        for line in self:
            if line.invoice_lines:
                line.dm_rate_per_kg = line.dm_rate_per_kg
            else:
                line.dm_rate_per_kg = line._dm_vendor_rate()

    @api.depends("product_id", "product_qty", "uom_id", "dm_by_weight")
    def _compute_dm_est_weight(self):
        for line in self:
            if line.dm_by_weight and line.product_id.weight:
                line.dm_est_weight = line.product_uom_qty * line.product_id.weight
            elif not line.dm_by_weight:
                line.dm_est_weight = 0.0

    @api.depends("product_qty", "uom_id", "company_id", "order_id.partner_id",
                 "dm_by_weight", "dm_rate_per_kg", "dm_est_weight")
    def _compute_price_unit_and_date_planned_and_name(self):
        super()._compute_price_unit_and_date_planned_and_name()
        for line in self:
            if line.dm_by_weight and line.dm_rate_per_kg and line.product_qty and not line.invoice_lines:
                # estimated price per piece, so the PO total = estimated kg x rate
                price = line.dm_rate_per_kg * line.dm_est_weight / line.product_qty
                line.price_unit = line.technical_price_unit = price

    def _dm_weight_moves(self):
        self.ensure_one()
        return self._get_po_line_moves().filtered(lambda m: m.state == "done")

    @api.depends("move_ids.state", "move_ids.dm_weight", "dm_by_weight")
    def _compute_dm_received_weight(self):
        for line in self:
            total = 0.0
            if line.dm_by_weight:
                for move in line._dm_weight_moves():
                    total += -move.dm_weight if move._is_purchase_return() else move.dm_weight
            line.dm_received_weight = total

    def _dm_kg(self):
        return self.env.ref("uom.product_uom_kgm")

    def _dm_billed_kg(self, invoice_lines):
        kg = self._dm_kg()
        total = 0.0
        for inv_line in invoice_lines:
            if inv_line.move_id.state == "cancel" or inv_line.product_uom_id != kg:
                continue
            if inv_line.move_id.move_type == "in_invoice":
                total += inv_line.quantity
            elif inv_line.move_id.move_type == "in_refund":
                total -= inv_line.quantity
        return total

    @api.depends("invoice_lines.move_id.state", "invoice_lines.quantity", "invoice_lines.product_uom_id", "dm_by_weight")
    def _compute_dm_billed_weight(self):
        for line in self:
            line.dm_billed_weight = line._dm_billed_kg(line.invoice_lines) if line.dm_by_weight else 0.0

    def _prepare_qty_invoiced(self):
        """Weight lines: billed pieces = received pieces x share of received kg already billed."""
        weight_lines = self.filtered("dm_by_weight")
        result = defaultdict(float)
        result.update(super(PurchaseOrderLine, self - weight_lines)._prepare_qty_invoiced())
        for line in weight_lines:
            billed = line._dm_billed_kg(line._get_invoice_lines())
            received = line.dm_received_weight
            if received > 0:
                result[line] = line.qty_received * min(billed / received, 1.0)
            else:
                result[line] = 0.0
        return result

    def _prepare_account_move_line(self, move=False):
        res = super()._prepare_account_move_line(move=move)
        if self.dm_by_weight and not self.display_type:
            kg_to_bill = self.dm_received_weight - self.dm_billed_weight
            aml_currency = move and move.currency_id or self.currency_id
            date = move and move.date or fields.Date.context_today(self)
            res.update({
                "product_uom_id": self._dm_kg().id,
                "quantity": -kg_to_bill if move and move.move_type == "in_refund" else kg_to_bill,
                "price_unit": self.currency_id._convert(self.dm_rate_per_kg, aml_currency, self.company_id, date, round=False),
            })
        return res
