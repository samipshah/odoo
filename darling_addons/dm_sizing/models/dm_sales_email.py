from odoo import api, fields, models


class DmSalesEmail(models.Model):
    _inherit = "dm.sales.email"

    # The two steps between the RFQ and the quotation. A quotation can skip them.
    state = fields.Selection(
        selection_add=[("rfq",), ("sizing", "Sizing"), ("datasheet", "Datasheet"), ("quoted",)],
        ondelete={"sizing": "set default", "datasheet": "set default"})
    sizing_ids = fields.One2many("dm.sizing", "rfq_id", "Sizings")
    sizing_count = fields.Integer(compute="_compute_sizing_count")

    @api.depends("sizing_ids")
    def _compute_sizing_count(self):
        for rfq in self:
            rfq.sizing_count = len(rfq.sizing_ids)

    def _update_sizing_state(self):
        """Sizing until every valve has its datasheet."""
        for rfq in self.filtered(lambda r: r.state in ("rfq", "sizing", "datasheet")):
            states = set(rfq.sizing_ids.mapped("state"))
            state = "rfq" if not states else "sizing" if "sizing" in states else "datasheet"
            if rfq.state != state:
                rfq.state = state

    def action_size_valve(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Size a Valve"),
            "res_model": "dm.sizing",
            "views": [(False, "form")],
            "context": {
                "default_rfq_id": self.id,
                "default_partner_id": self.partner_id.id,
                "default_order_id": self.order_ids.filtered(lambda o: o.state in ("draft", "sent"))[:1].id,
            },
        }

    def action_view_sizings(self):
        return self.sizing_ids._list_action()

    def action_create_quotation(self):
        first = self.state != "quoted"
        action = super().action_create_quotation()
        ready = self.sizing_ids.filtered(lambda s: s.state == "ready" and not s.order_line_id)
        if first and ready:
            ready._add_to_order(self.env["sale.order"].browse(action["res_id"]))
        return action
