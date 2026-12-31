import re
from datetime import timedelta

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_datetime, html2plaintext
from odoo.tools.mail import email_normalize, email_normalize_all

from odoo.addons.iap.tools.iap_tools import _MAIL_PROVIDERS

COPY_REF = "SALES-INBOX-COPY"


class DmSalesEmail(models.Model):
    _name = "dm.sales.email"
    _description = "Sales Inbox Email"
    _inherit = ["mail.thread"]
    _order = "date desc, id desc"
    _mail_post_access = "read"

    name = fields.Char("Subject", readonly=True)
    email_from = fields.Char("From", readonly=True)
    reply_address = fields.Char(readonly=True, help="Where the sender wants the reply.")
    email_to = fields.Char("To", readonly=True)
    email_cc = fields.Char("Cc", readonly=True)
    date = fields.Datetime("Received", readonly=True, default=fields.Datetime.now)
    preview = fields.Char(readonly=True)
    mail_message_id = fields.Many2one("mail.message", "Email", readonly=True, index=True)
    body = fields.Html(related="mail_message_id.body")
    has_attachment = fields.Boolean("Attachment", readonly=True)
    hidden_reason = fields.Selection(
        [
            ("staff", "From our staff"),
            ("automatic", "Automatic email"),
            ("reply", "Part of an older conversation"),
        ],
        "Hidden because",
        readonly=True,
        help="Hidden emails show only under All Sales Emails.",
    )
    state = fields.Selection(
        [("new", "New"), ("rfq", "RFQ"), ("quoted", "Quoted"), ("dismissed", "Not an RFQ")],
        "Status",
        default="new",
        required=True,
        readonly=True,
        index=True,
        tracking=True,
    )
    user_id = fields.Many2one("res.users", "Engineer", readonly=True, tracking=True)
    partner_id = fields.Many2one("res.partner", "Customer")
    order_ids = fields.One2many("sale.order", "rfq_id", "Quotations")
    order_count = fields.Integer(compute="_compute_order_count")

    @api.depends("order_ids")
    def _compute_order_count(self):
        for rfq in self:
            rfq.order_count = len(rfq.order_ids)

    # ------------------------------------------------------------
    # Incoming email
    # ------------------------------------------------------------

    @api.model
    def _inbox_addresses(self):
        return email_normalize_all(
            self.env["ir.config_parameter"].sudo().get_str("dm_sales_inbox.addresses")
        )

    @api.model
    def _own_domains(self):
        return {address.rpartition("@")[2] for address in self._inbox_addresses()}

    @api.model
    def _is_same_company(self, address, sender):
        """Free mail domains prove nothing, so there only the sender counts."""
        if not address or not sender:
            return False
        domain = sender.rpartition("@")[2]
        free = domain in _MAIL_PROVIDERS or re.match(r"(gmail|yahoo|hotmail|outlook|rediffmail)\.", domain)
        return address == sender or (not free and address.rpartition("@")[2] == domain)

    @api.model
    def _hidden_reason(self, message, msg_dict):
        """Say why an email is probably not a new RFQ. Nothing is thrown away:
        a wrong guess is still under All Sales Emails."""
        sender = email_normalize(msg_dict.get("email_from") or "") or ""
        if sender.rpartition("@")[2] in self._own_domains():
            return "staff"
        if (
            message.get("List-Unsubscribe")
            or (message.get("Auto-Submitted") or "no").strip().lower() != "no"
            or (message.get("Precedence") or "").strip().lower() in ("bulk", "junk")
            or re.match(r"(mailer-daemon|postmaster|no-?reply|do-?not-?reply)@", sender)
        ):
            return "automatic"
        # A forwarded RFQ also refers to older emails, so look at the subject too.
        if (msg_dict.get("references") or msg_dict.get("in_reply_to")) and re.match(
            r"\s*(re|aw)\s*:", msg_dict.get("subject") or "", re.IGNORECASE
        ):
            return "reply"
        return False

    def _detect_loop_sender_domain(self, email_from_normalized):
        """This inbox never answers by itself, so it cannot cause a mail loop.
        The default limit would send an error to a customer with many RFQs."""
        return None

    @api.model
    def message_new(self, msg_dict, custom_values=None):
        values = dict(custom_values or {})
        text = " ".join(html2plaintext(msg_dict.get("body") or "").split())
        values.update(
            name=msg_dict.get("subject") or self.env._("(no subject)"),
            email_from=msg_dict.get("email_from"),
            email_to=msg_dict.get("to"),
            email_cc=msg_dict.get("cc"),
            date=msg_dict.get("date") or fields.Datetime.now(),
            preview=text[:200],
            has_attachment=bool(msg_dict.get("attachments")),
        )
        values["reply_address"] = values.get("reply_address") or email_normalize(
            msg_dict.get("email_from") or ""
        )
        if values.get("hidden_reason") != "staff":
            values["partner_id"] = msg_dict.get("author_id") or False
        return super().message_new(msg_dict, custom_values=values)

    def _message_post_after_hook(self, message):
        if not self.mail_message_id and message.message_type == "email":
            self.sudo().mail_message_id = message
        return super()._message_post_after_hook(message)

    @api.autovacuum
    def _gc_unused_emails(self):
        """Delete the copies nobody used. The originals are in Google."""
        days = self.env["ir.config_parameter"].sudo().get_int("dm_sales_inbox.keep_days")
        if days <= 0:
            return
        unused = self.search(
            [
                ("state", "in", ("new", "dismissed")),
                ("create_date", "<", fields.Datetime.now() - timedelta(days=days)),
                ("order_ids", "=", False),
                # Somebody answered from here: keep the conversation.
                ("message_ids", "not any", [("message_type", "=", "comment")]),
            ],
            limit=1000,
        )
        unused.unlink()

    # ------------------------------------------------------------
    # Buttons
    # ------------------------------------------------------------

    def action_take(self):
        self.ensure_one()
        if self.state not in ("new", "dismissed"):
            raise UserError(
                self.env._("%s already took this RFQ.", self.user_id.name or self.env._("Somebody"))
            )
        self.write({"state": "rfq", "user_id": self.env.uid})
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "views": [(False, "form")],
        }

    def action_dismiss(self):
        if any(rfq.state not in ("new", "dismissed") for rfq in self):
            raise UserError(self.env._("An engineer already took one of these. Put it back first."))
        self.write({"state": "dismissed"})

    def action_put_back(self):
        if self.order_ids:
            raise UserError(self.env._("This RFQ already has a quotation."))
        self.write({"state": "new", "user_id": False, "hidden_reason": False})

    def action_create_quotation(self):
        self.ensure_one()
        if self.state in ("new", "dismissed"):
            raise UserError(self.env._("Take this RFQ first."))
        if not self.partner_id:
            raise UserError(
                self.env._("Select the customer first. For a new customer, type the name and create it.")
            )
        # Saved at once, so that the engineer sees the RFQ beside the order lines.
        order = self.env["sale.order"].create({
            "rfq_id": self.id,
            "partner_id": self.partner_id.id,
            "user_id": self.user_id.id or self.env.uid,
        })
        return {
            "type": "ir.actions.act_window",
            "res_model": "sale.order",
            "res_id": order.id,
            "views": [(False, "form")],
        }

    def action_view_quotations(self):
        self.ensure_one()
        action = {
            "type": "ir.actions.act_window",
            "name": self.env._("Quotations"),
            "res_model": "sale.order",
            "views": [(False, "list"), (False, "form")],
            "domain": [("rfq_id", "=", self.id)],
        }
        if len(self.order_ids) == 1:
            action.update(views=[(False, "form")], res_id=self.order_ids.id)
        return action

    # ------------------------------------------------------------
    # Conversation and reply
    # ------------------------------------------------------------

    def _move_conversation(self, source, target):
        """Move the emails, so that the customer's next answer reaches ``target``."""
        messages = self.env["mail.message"].sudo().search([
            ("model", "=", source._name),
            ("res_id", "=", source.id),
            ("message_type", "in", ("email", "comment")),
        ])
        messages.write({"model": target._name, "res_id": target.id})
        messages.attachment_ids.filtered(
            lambda a: a.res_model == source._name and a.res_id == source.id
        ).write({"res_model": target._name, "res_id": target.id})

    def _reply_partners(self, customer):
        """Return (to, cc) for the quotation.

        People often send one RFQ to several suppliers. A reply to everybody
        would give our price to competitors, so only the sender and people at
        the sender's company receive it.
        """
        self.ensure_one()
        sender = self.reply_address
        others = [
            address
            for address in dict.fromkeys(email_normalize_all(f"{self.email_to or ''},{self.email_cc or ''}"))
            if address != sender and self._is_same_company(address, sender)
        ]
        to = self._find_contact(sender, customer)
        cc = self.env["res.partner"]
        for address in others:
            cc |= self._find_contact(address, customer)
        return to, (cc | self._copy_partners()) - to

    def _find_contact(self, address, customer):
        Partner = self.env["res.partner"]
        if customer.email_normalized == address:
            return customer
        found = Partner.search([("email_normalized", "=", address)])
        company = customer.commercial_partner_id
        if found:
            return found.filtered(lambda p: p.commercial_partner_id == company)[:1] or found[0]
        name = address
        if address == self.reply_address and self.email_from:
            name = Partner._parse_partner_name(self.email_from)[0] or address
        return Partner.create({
            "name": name,
            "email": address,
            "parent_id": company.id,
            "type": "contact",
        })

    def _copy_partners(self):
        """Contacts for the copy to our own inbox.

        Some customers carry sales@ as their address by mistake, so a search by
        address alone would print a customer's name on another one's email.
        """
        received = set(email_normalize_all(f"{self.email_to or ''},{self.email_cc or ''}"))
        inboxes = self._inbox_addresses()
        partners = self.env["res.partner"]
        for address in [a for a in inboxes if a in received] or inboxes[:1]:
            partner = partners.sudo().search(
                [("ref", "=", COPY_REF), ("email_normalized", "=", address)], limit=1
            )
            partners |= partner or partners.sudo().create(
                {"name": "Darling Muesco Sales", "email": address, "ref": COPY_REF}
            )
        return partners.sudo(False)

    def _reply_subject(self):
        subject = " ".join((self.name or "").split())
        return subject if re.match(r"re\s*:", subject, re.IGNORECASE) else f"Re: {subject}"

    def _quoted_body(self):
        return Markup(
            '<div data-o-mail-quote="1"><p><br/>On %s, %s wrote:</p><blockquote>%s</blockquote></div>'
        ) % (
            format_datetime(self.env, self.date, tz=self.env.user.tz or "Asia/Kolkata"),
            self.email_from or "",
            self.sudo().body or "",
        )
