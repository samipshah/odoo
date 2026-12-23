from odoo import models
from odoo.tools.mail import email_normalize, formataddr

REPLY_NAMES = {
    "sale.order": "Sales Reply",
    "crm.lead": "Sales Reply",
    "purchase.order": "Purchase Reply",
    "account.move": "Accounts Reply",
}
DEFAULT_REPLY_NAME = "Email Reply"


class MailMail(models.Model):
    _inherit = "mail.mail"

    def _prepare_outgoing_list(self, *args, **kwargs):
        """Use a generic sender name when relaying mail written by an outsider.

        Only the name changes here. Odoo then swaps the outside address for the
        domain's default "from" address. The message stored on the document
        keeps the real sender.
        """
        results = super()._prepare_outgoing_list(*args, **kwargs)
        own_domains = {
            name.lower()
            for name in self.env["mail.alias.domain"].sudo().search([]).mapped("name")
        }
        for values in results:
            sender = email_normalize(values.get("email_from") or "")
            if sender and own_domains and sender.rpartition("@")[2] not in own_domains:
                name = REPLY_NAMES.get(self.model, DEFAULT_REPLY_NAME)
                values["email_from"] = formataddr((name, sender))
        return results
