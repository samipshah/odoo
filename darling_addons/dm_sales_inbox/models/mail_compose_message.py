from odoo import models


class MailComposeMessage(models.TransientModel):
    _inherit = "mail.compose.message"

    def _quotation(self):
        """The quotation of this email, only for emails made from a template."""
        self.ensure_one()
        if self.model == "sale.order" and self.template_id and self.composition_mode == "comment" and not self.composition_batch:
            return self.env["sale.order"].browse(self._evaluate_res_ids())
        return self.env["sale.order"]

    def _compute_subject(self):
        super()._compute_subject()
        for composer in self:
            if rfq := composer._quotation()._get_reply_rfq():
                composer.subject = rfq._reply_subject()

    def _compute_body(self):
        super()._compute_body()
        for composer in self:
            if rfq := composer._quotation()._get_reply_rfq():
                composer.body = (composer.body or "") + rfq._quoted_body()

    def _compute_recipient_partners(self):
        super()._compute_recipient_partners()
        for composer in self:
            order = composer._quotation()
            if rfq := order._get_reply_rfq():
                composer.partner_ids, composer.partner_cc_ids = rfq._reply_partners(order.partner_id)
            elif order.rfq_id:
                # Another customer now: the people of the RFQ must not see it.
                composer.partner_ids, composer.partner_cc_ids = order.partner_id, False
