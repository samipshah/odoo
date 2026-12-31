from lxml import html

from odoo.tests import HttpCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestBrand(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.write({"dm_catalog_url": "https://example.com/catalog", "dm_products_url": "https://example.com/products",
                           "dm_powered_by": "Asturisk", "dm_powered_by_url": False})
        cls.sender = new_test_user(cls.env, "dm_sender", "sales_team.group_sale_manager", email="sender@example.com")
        partner = cls.env["res.partner"].create({"name": "Customer", "email": "customer@example.com"})
        cls.order = cls.env["sale.order"].create({"partner_id": partner.id, "user_id": cls.sender.id})

    def email(self):
        # The same steps as the Send button: the footer depends on its context, on the sender and on the customer's button.
        context = self.order.with_user(self.sender).action_quotation_send()["context"]
        composer = self.env["mail.compose.message"].with_user(self.sender).with_context(
            **context, mail_notify_force_send=False, mail_auto_delete=False).create({})
        composer._action_send_mail()
        return self.env["mail.mail"].search([("recipient_ids", "in", self.order.partner_id.ids)], order="id desc", limit=1).body_html

    def test_quotation_has_the_links(self):
        report = self.env["ir.actions.report"]._render_qweb_html("sale.report_saleorder", self.order.ids)[0].decode()
        page = self.url_open(self.order.get_portal_url()).text
        for text in (self.email(), report, page):
            self.assertIn("https://example.com/catalog", text)
            self.assertIn("https://example.com/products", text)
        self.company.write({"dm_catalog_url": False, "dm_products_url": False})
        self.assertNotIn("See also", self.email())

    def test_powered_by_is_the_last_line(self):
        self.assertEqual(html.fromstring(self.email()).text_content().split()[-3:], ["Powered", "by", "Asturisk"])
        for text in (self.email(), self.url_open("/web/login").text, self.url_open(self.order.get_portal_url()).text):
            self.assertNotIn("utm_source=db", text)
            self.assertIn("Asturisk", text)
            self.assertNotIn("https://example.com/contact", text)
        self.company.dm_powered_by_url = "https://example.com/contact"
        for text in (self.email(), self.url_open("/web/login").text, self.url_open(self.order.get_portal_url()).text):
            self.assertIn("https://example.com/contact", text)
