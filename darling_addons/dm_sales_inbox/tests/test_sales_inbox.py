import ast
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import Form, TransactionCase, new_test_user, tagged

RFQ = """\
Message-ID: <{mid}@buyer.example.com>
Date: Wed, 30 Dec 2026 10:00:00 +0530
From: {sender}
To: {to}
Cc: {cc}
Subject: {subject}
{extra}MIME-Version: 1.0
Content-Type: multipart/mixed; boundary="B"

--B
Content-Type: text/html; charset=utf-8

<p>Please quote 5 gate valves.</p>
--B
Content-Type: application/pdf
Content-Disposition: attachment; filename="drawing.pdf"
Content-Transfer-Encoding: base64

JVBERi0xLjQK
--B--
"""


@tagged("post_install", "-at_install")
class TestSalesInbox(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].set_str("dm_sales_inbox.addresses", "sales@own.example.com")
        cls.engineer = new_test_user(cls.env, "rfq_engineer", "sales_team.group_sale_salesman_all_leads,base.group_partner_manager")
        cls.other = new_test_user(cls.env, "rfq_other", "sales_team.group_sale_salesman_all_leads")
        cls.wrong = cls.env["res.partner"].create({"name": "Wrong Customer", "email": "sales@own.example.com"})
        cls.product = cls.env["product.product"].create({"name": "Gate valve", "list_price": 100})

    def receive(self, mid="rfq1", sender="Asha <asha@buyer.example.com>", to="sales@own.example.com, sales@rival.example.com",
                cc="boss@buyer.example.com, friend@third.example.com", subject="RFQ for valves", extra=""):
        self.env["mail.thread"].message_process(
            None, RFQ.format(mid=mid, sender=sender, to=to, cc=cc, subject=subject, extra=extra))
        return self.env["dm.sales.email"].search([("mail_message_id.message_id", "=", f"<{mid}@buyer.example.com>")])

    def quote(self, rfq):
        rfq = rfq.with_user(self.engineer)
        if rfq.state == "new":
            rfq.action_take()
        if not rfq.partner_id:
            rfq.partner_id = self.env["res.partner"].create({"name": "Buyer Ltd", "is_company": True})
        action = rfq.action_create_quotation()
        order = self.env["sale.order"].with_user(self.engineer).browse(action["res_id"])
        order.order_line = [(0, 0, {"product_id": self.product.id})]
        return order

    def composer(self, order):
        action = order.action_quotation_send()
        return Form(self.env["mail.compose.message"].with_user(self.engineer).with_context(**action["context"]))

    def test_new_email_shows_and_is_not_duplicated(self):
        rfq = self.receive()
        self.assertEqual((rfq.state, rfq.hidden_reason, rfq.has_attachment), ("new", False, True))
        self.assertNotIn(self.wrong, rfq.mail_message_id.partner_ids)
        self.receive()
        self.assertEqual(self.env["dm.sales.email"].search_count([("name", "=", "RFQ for valves")]), 1)

    def test_hidden(self):
        self.assertEqual(self.receive("s", sender="x@own.example.com").hidden_reason, "staff")
        self.assertEqual(self.receive("a", extra="List-Unsubscribe: <http://x.example.com>\n").hidden_reason, "automatic")
        old = "References: <old@x.example.com>\n"
        self.assertEqual(self.receive("r", subject="Re: old", extra=old).hidden_reason, "reply")
        self.assertFalse(self.receive("f", subject="Fwd: RFQ", extra=old).hidden_reason)

    def test_bcc_copy(self):
        rfq = self.receive("bcc", to="undisclosed@buyer.example.com", extra="X-Gm-Original-To: sales@own.example.com\n")
        self.assertTrue(rfq)

    def test_many_rfqs_send_no_error_to_the_customer(self):
        mails = self.env["mail.mail"].search_count([])
        for index in range(23):
            self.assertTrue(self.receive(f"many{index}"))
        self.assertEqual(self.env["mail.mail"].search_count([]), mails)

    def test_one_engineer_only(self):
        rfq = self.receive()
        rfq.with_user(self.engineer).action_take()
        with self.assertRaises(UserError):
            rfq.with_user(self.other).action_take()

    def test_quotation_is_a_reply(self):
        rfq = self.receive()
        order = self.quote(rfq)
        self.assertEqual(rfq.state, "quoted")
        self.assertEqual(rfq.mail_message_id.res_id, order.id)
        self.assertEqual(rfq.mail_message_id.attachment_ids.mapped("res_model"), ["sale.order"])
        form = self.composer(order)
        self.assertEqual(form.subject, "Re: RFQ for valves")
        self.assertIn("5 gate valves", form.body)
        composer = form.save()
        self.assertEqual(composer.partner_ids.mapped("email"), ["asha@buyer.example.com"])
        self.assertEqual(composer.partner_ids.name, "Asha")
        self.assertEqual(set(composer.partner_cc_ids.mapped("email")), {"boss@buyer.example.com", "sales@own.example.com"})
        self.assertNotIn(self.wrong, composer.partner_cc_ids)
        composer.action_send_mail()
        message = order.message_ids.filtered(lambda m: m.subject == "Re: RFQ for valves")
        mails = self.env["mail.mail"].sudo().search([("mail_message_id", "=", message.id)])
        self.assertTrue(mails)
        for mail in mails:
            self.assertEqual(mail.references.split()[0], "<rfq1@buyer.example.com>")
            self.assertEqual(ast.literal_eval(mail.headers)["In-Reply-To"], "<rfq1@buyer.example.com>")
        self.assertEqual(order.state, "sent")
        # The next answer, also when it only knows the RFQ, reaches the quotation.
        self.receive("next", subject="Re: RFQ for valves", extra="References: <rfq1@buyer.example.com>\n")
        self.assertIn("<next@buyer.example.com>", order.message_ids.mapped("message_id"))

    def test_competitor_is_never_suggested(self):
        rfq = self.receive()
        self.env["res.partner"].create({"name": "Rival", "email": "sales@rival.example.com"})
        order = self.quote(rfq)
        self.receive("again", subject="Re: RFQ for valves", extra="References: <rfq1@buyer.example.com>\n")
        self.assertIn("<again@buyer.example.com>", order.message_ids.mapped("message_id"))
        emails = {r["email"] for r in order._message_get_suggested_recipients(reply_discussion=True)}
        self.assertIn("asha@buyer.example.com", emails)
        self.assertFalse(emails & {"sales@rival.example.com", "friend@third.example.com", "sales@own.example.com"})
        self.assertIn("rival", rfq.email_to)

    def test_free_mail_domain_gets_no_cc(self):
        rfq = self.receive("g", sender="a@gmail.com", cc="b@gmail.com")
        composer = self.composer(self.quote(rfq)).save()
        self.assertEqual(composer.partner_cc_ids.mapped("email"), ["sales@own.example.com"])

    def test_changed_customer_is_not_a_reply(self):
        order = self.quote(self.receive())
        order.partner_id = self.env["res.partner"].create({"name": "Different", "email": "d@different.example.com"})
        composer = self.composer(order).save()
        self.assertEqual(composer.partner_ids, order.partner_id)
        self.assertFalse(composer.partner_cc_ids)
        self.assertFalse((composer.subject or "").startswith("Re:"))

    def test_normal_quotation_unchanged(self):
        partner = self.env["res.partner"].create({"name": "Plain", "email": "plain@plain.example.com"})
        order = self.env["sale.order"].create({"partner_id": partner.id, "order_line": [(0, 0, {"product_id": self.product.id})]})
        composer = self.composer(order).save()
        self.assertEqual(composer.partner_ids, partner)
        self.assertIn(order.name, composer.subject)

    def test_deleted_quotation_keeps_the_rfq(self):
        rfq = self.receive()
        message = rfq.mail_message_id
        self.quote(rfq).sudo().unlink()
        self.assertEqual((rfq.state, message.exists().res_id, message.model), ("rfq", rfq.id, "dm.sales.email"))

    def test_cleanup(self):
        old, taken, fresh = self.receive("old"), self.receive("taken"), self.receive("fresh")
        taken.with_user(self.engineer).action_take()
        attachment = old.mail_message_id.attachment_ids
        self.env.flush_all()
        self.env.cr.execute("UPDATE dm_sales_email SET create_date=%s WHERE id IN %s",
                            (fields.Datetime.now() - timedelta(days=31), (old.id, taken.id)))
        self.env.invalidate_all()
        self.env["dm.sales.email"]._gc_unused_emails()
        self.assertFalse(old.exists())
        self.assertFalse(attachment.exists())
        self.assertTrue(taken.exists() and fresh.exists())
