from odoo import api, models
from odoo.tools.mail import email_normalize, email_normalize_all, email_split_and_format


class MailThread(models.AbstractModel):
    _inherit = "mail.thread"

    @api.model
    def message_route(self, message, message_dict, model=None, thread_id=None, custom_values=None):
        """Put an email for a watched address in the Sales Inbox.

        It is only the fallback: an answer to a quotation still goes to that
        quotation, and an Odoo alias still wins.
        """
        if not model and not message_dict.get("is_bounce"):
            Inbox = self.env["dm.sales.email"]
            headers = [message_dict.get("recipients"), message_dict.get("recipients_cc")]
            # A Bcc shows only in the headers that Google adds to the copy.
            headers += [
                str(value)
                for name in ("X-Gm-Original-To", "X-Original-To", "X-Forwarded-To", "X-Forwarded-For")
                for value in message.get_all(name, [])
            ]
            addresses = email_normalize_all(",".join(h.replace(" ", ",") if "<" not in h else h for h in headers if h))
            if set(addresses) & set(Inbox._inbox_addresses()):
                model = Inbox._name
                custom_values = {
                    "hidden_reason": Inbox._hidden_reason(message, message_dict),
                    "reply_address": email_normalize(str(message.get("Reply-To") or ""), strict=False),
                }
        return super().message_route(message, message_dict, model, thread_id, custom_values)

    def _message_parse_post_process(self, message, message_dict, routes):
        """Forget the other addresses of an RFQ.

        Odoo proposes every address of the last email as recipient of the next
        one. On an RFQ those can be competitors, and our own address can belong
        to a customer's contact by mistake. The Sales Inbox shows the full To
        and Cc, so nothing is hidden from the engineer.
        """
        values = super()._message_parse_post_process(message, message_dict, routes)
        Inbox = self.env["dm.sales.email"]
        sender = email_normalize(message_dict.get("email_from") or "") or ""
        for model, thread_id, *_rest in routes or ():
            from_rfq = model == Inbox._name or (
                model == "sale.order" and self.env[model].sudo().browse(thread_id).rfq_id
            )
            if not from_rfq or sender.rpartition("@")[2] in Inbox._own_domains():
                continue
            for key in ("partner_ids", "partner_cc_ids"):
                partners = self.env["res.partner"].browse(values.get(key) or [])
                values[key] = partners.filtered(
                    lambda p: Inbox._is_same_company(p.email_normalized, sender)
                ).ids
            for key in ("to_filtered", "cc_filtered"):
                values[key] = ",".join(
                    address
                    for address in email_split_and_format(message_dict.get(key) or "")
                    if Inbox._is_same_company(email_normalize(address), sender)
                )
        return values
