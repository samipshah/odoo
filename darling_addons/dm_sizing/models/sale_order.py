from odoo import api, fields, models


class SaleOrder(models.Model):
    _inherit = "sale.order"

    dm_sizing_ids = fields.One2many("dm.sizing", "order_id", "Sizings")
    dm_sizing_count = fields.Integer(compute="_compute_dm_sizing_count")

    @api.depends("dm_sizing_ids")
    def _compute_dm_sizing_count(self):
        for order in self:
            order.dm_sizing_count = len(order.dm_sizing_ids)

    def action_dm_size_valve(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Size a Valve"),
            "res_model": "dm.sizing",
            "views": [(False, "form")],
            "context": {"default_order_id": self.id, "default_partner_id": self.partner_id.id, "default_rfq_id": self.rfq_id.id},
        }

    def action_dm_view_sizings(self):
        return self.dm_sizing_ids._list_action()

    def _process_attachments_for_template_post(self, mail_template):
        """The datasheets go to the customer with the quotation."""
        result = super()._process_attachments_for_template_post(mail_template)
        for order in self.filtered(lambda o: o.state in ("draft", "sent")):
            sheets = [
                (sizing._datasheet_name(), sizing._datasheet_pdf())
                for sizing in order.dm_sizing_ids.filtered(lambda s: s.order_line_id and s.state == "quoted").sorted("id")]
            if sheets:
                values = result.setdefault(order.id, {})
                values["attachments"] = list(values.get("attachments") or []) + sheets
        return result


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    dm_sizing_ids = fields.One2many("dm.sizing", "order_line_id", "Sizing")
    dm_image = fields.Image("Picture", related="product_id.image_128")

    @api.depends("dm_sizing_ids.valve_model")
    def _compute_name(self):
        return super()._compute_name()

    def _get_sale_order_line_multiline_description_sale(self):
        """The customer finds the same model number on the quotation and on the datasheet."""
        text = super()._get_sale_order_line_multiline_description_sale()
        models = [model for model in self.sudo().dm_sizing_ids.mapped("valve_model") if model]
        return "\n".join(filter(None, [text, models and self.env._("Model: %s", ", ".join(models))]))

    def unlink(self):
        # The sizing stays, and somebody can add it to the quotation again.
        self.dm_sizing_ids.filtered(lambda s: s.state == "quoted").sudo().write({"state": "ready", "order_line_id": False})
        return super().unlink()
