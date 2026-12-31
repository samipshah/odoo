import ast

from odoo import api, fields, models


class SaleOrder(models.Model):
    _inherit = "sale.order"

    # Not copied: a duplicate for another customer must not answer this RFQ.
    rfq_id = fields.Many2one("dm.sales.email", "RFQ Email", copy=False, index="btree_not_null", readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        orders = super().create(vals_list)
        for order in orders.filtered("rfq_id"):
            rfq = order.rfq_id
            if rfq.state != "quoted":
                rfq._move_conversation(rfq, order)
                rfq.state = "quoted"
        return orders

    def unlink(self):
        """Keep the RFQ email when somebody deletes the quotation."""
        for order in self.filtered("rfq_id"):
            rfq = order.rfq_id
            others = rfq.sudo().order_ids - self
            message = rfq.sudo().mail_message_id
            if message.model == "sale.order" and message.res_id == order.id:
                rfq._move_conversation(order, others[:1] or rfq)
            if not others:
                rfq.state = "rfq"
        return super().unlink()

    def _get_reply_rfq(self):
        """The RFQ to answer. Empty when the customer changed or is our staff."""
        rfq = self.rfq_id if len(self) == 1 else self.env["dm.sales.email"]
        if (
            rfq.reply_address
            and rfq.reply_address.rpartition("@")[2] not in rfq._own_domains()
            and rfq.partner_id.commercial_partner_id == self.partner_id.commercial_partner_id
        ):
            return rfq
        return self.env["dm.sales.email"]

    def _message_compute_subject(self):
        rfq = self._get_reply_rfq()
        return rfq._reply_subject() if rfq else super()._message_compute_subject()

    def _notify_by_email_get_base_mail_values(self, message, recipients_data, additional_values=None):
        """Refer to the RFQ, so that mail programs show one conversation.

        Odoo refers to the newest messages, which can be internal ones that the
        customer never received, and it can miss the RFQ.
        """
        values = super()._notify_by_email_get_base_mail_values(
            message, recipients_data, additional_values=additional_values
        )
        rfq_id = self._get_reply_rfq().sudo().mail_message_id.message_id
        if rfq_id:
            older = self.env["mail.message"].sudo().search([
                ("model", "=", self._name),
                ("res_id", "=", self.id),
                ("id", "<", message.id),
                ("message_type", "in", ("email", "comment")),
                ("subtype_id.internal", "=", False),
                ("subtype_id", "!=", False),
                ("message_id", "not in", (rfq_id, False)),
            ], order="id desc", limit=5).sorted("id").mapped("message_id")
            values["references"] = " ".join([rfq_id, *older, message.message_id])
            headers = ast.literal_eval(values.get("headers") or "{}")
            headers["In-Reply-To"] = older[-1] if older else rfq_id
            values["headers"] = repr(headers)
        return values
