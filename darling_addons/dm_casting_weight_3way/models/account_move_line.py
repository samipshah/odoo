from odoo import api, fields, models


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    om_po_uom_id = fields.Many2one("uom.uom", related=None, compute="_compute_dm_match_uom")

    @api.depends("purchase_line_id.uom_id", "purchase_line_id.dm_by_weight", "product_uom_id")
    def _compute_dm_match_uom(self):
        kg = self.env.ref("uom.product_uom_kgm")
        for line in self:
            line.om_po_uom_id = kg if line._dm_match_in_kg() else line.purchase_line_id.uom_id

    def _dm_match_in_kg(self):
        self.ensure_one()
        return self.purchase_line_id.dm_by_weight and self.product_uom_id == self.env.ref("uom.product_uom_kgm")

    def _om_match_values(self):
        """Weight-priced lines are ordered in pieces but billed in kg: compare kg with kg, rate with rate."""
        self.ensure_one()
        move = self.move_id
        if not self._dm_match_in_kg() or move.move_type != "in_invoice" or self.display_type != "product":
            return super()._om_match_values()
        pol = self.purchase_line_id
        company = move.company_id or self.env.company
        currency = move.currency_id or company.currency_id
        date = move.invoice_date or move.date or fields.Date.context_today(self)
        others = pol.invoice_lines.filtered(
            lambda l: l.move_id._origin != move._origin and l.move_id.state == "posted")
        here = move.invoice_line_ids.filtered(
            lambda l: l.purchase_line_id == pol and l.display_type == "product" and l._dm_match_in_kg())
        po_rate = pol.dm_rate_per_kg * (1 - (pol.discount or 0.0) / 100.0)
        if pol.currency_id and pol.currency_id != currency:
            po_rate = pol.currency_id._convert(po_rate, currency, company, date)
        return {
            "ordered": pol.dm_est_weight,
            "received": pol.dm_received_weight,
            "billed": pol._dm_billed_kg(others) + sum(here.mapped("quantity")),
            "po_price": po_rate,
            "bill_price": self.price_unit * (1 - (self.discount or 0.0) / 100.0),
            "two_way": False,
            "currency": currency,
            "company": company,
            "date": date,
            "uom": self.env.ref("uom.product_uom_kgm"),
        }

    @api.depends("purchase_line_id.dm_by_weight", "purchase_line_id.dm_received_weight",
                 "purchase_line_id.dm_est_weight", "purchase_line_id.dm_rate_per_kg")
    def _compute_om_match_state(self):
        super()._compute_om_match_state()

    def _om_match_state_from_values(self, values):
        if self._dm_match_in_kg():
            # The ordered kg is an estimate and the GRN tolerance already limits the received
            # kg, so goods received above the estimate are not an "over ordered" exception.
            values = dict(values, ordered=max(values["ordered"], values["received"]))
        return super()._om_match_state_from_values(values)
