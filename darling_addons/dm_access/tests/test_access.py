import json
from unittest.mock import patch

from odoo.exceptions import AccessDenied, AccessError, UserError, ValidationError
from odoo.fields import Command
from odoo.tests import Form, HttpCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestAccess(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.boss = new_test_user(cls.env, "dm_super", "base.group_system,base.group_user_regular", email="boss@example.com")
        cls.admin = new_test_user(cls.env, "dm_admin", "dm_access.group_admin", email="admin@example.com")
        cls.sales = new_test_user(cls.env, "dm_sales", "sales_team.group_sale_salesman", email="sales@example.com")
        cls.partner = cls.env["res.partner"].create({"name": "Secret Customer", "email": "secret@example.com"})
        cls.job = cls.env.ref("dm_access.job_sales")

    # ---------------- export ----------------

    def payload(self, model="res.partner", fields=("name", "email"), ids=None):
        return json.dumps({
            "model": model, "fields": [{"name": f, "label": f.title(), "type": "char"} for f in fields],
            "ids": ids or self.partner.ids, "domain": [], "import_compat": False, "context": {}, "groupby": []})

    def export(self, user, data=None, path="/web/export/csv", **form):
        self.authenticate(user.login, user.login)
        form = form or {"data": data or self.payload()}
        return self.url_open(path, data={**form, "csrf_token": self.csrf_token()})

    def request(self, user, data=None, path="/web/export/csv", reason="Audit"):
        Request = self.env["dm.export.request"].with_user(user)
        record = Request.browse(Request.ask(path, {"data": data or self.payload()})["res_id"])
        record.reason = reason
        record.action_send()
        return record

    def test_no_export_without_approval(self):
        pivot = json.dumps({"title": "Sales", "measure_count": 1, "col_group_headers": [], "measure_headers": [], "origin_headers": [], "rows": []})
        for user in (self.admin, self.sales):
            self.assertNotIn("Secret", self.export(user).text)
            self.assertNotIn("Secret", self.export(user, path="/web/export/csv/").text)
            self.assertNotEqual(self.export(user, pivot, "/web/pivot/export_xlsx").headers.get("Content-Type", "")[:20], "application/vnd.open")
            with self.assertRaises(UserError):
                self.partner.with_user(user).with_context(dm_export_approved=True).export_data(["name"])
        self.assertFalse(self.env["dm.export.request"].search([("user_id", "in", (self.admin + self.sales).ids)]))

    def test_one_download_for_one_approval(self):
        record = self.request(self.admin)
        self.assertEqual((record.row_count, record.is_sensitive, record.columns), (1, True, "Name, Email"))
        self.assertIn(self.boss, record.sudo().activity_ids.user_id)
        self.assertNotIn("Secret", self.export(self.admin).text)
        record.with_user(self.boss).action_approve()
        action = record.with_user(self.admin).action_download()
        self.assertEqual(action["params"]["data"], {"data": self.payload()})
        # Another person, other columns or another format do not fit the approval.
        self.assertNotIn("Secret", self.export(self.sales).text)
        self.assertNotIn("Secret", self.export(self.admin, self.payload(fields=("name", "phone"))).text)
        self.assertNotIn("Secret", self.export(self.admin, path="/web/export/xlsx").text)
        self.assertIn("Secret Customer", self.export(self.admin).text)
        self.assertEqual(record.state, "done")
        self.assertNotIn("Secret", self.export(self.admin).text)

    def test_who_decides(self):
        record = self.request(self.sales)
        for user in (self.sales, self.admin):
            with self.assertRaises(AccessError):
                record.with_user(user).action_approve()
        for vals in ({"state": "approved"}, {"reason": "Other"}, {"user_id": self.admin.id}):
            with self.assertRaises(AccessError):
                record.with_user(self.sales).write(vals)
        with self.assertRaises(AccessError):
            record.with_user(self.admin).read(["name"])
        with self.assertRaises(AccessError):
            record.with_user(self.sales).read(["payload"])
        own = self.request(self.boss)
        with self.assertRaises(UserError):
            own.with_user(self.boss).action_approve()
        record.with_user(self.boss).action_refuse()
        with self.assertRaises(UserError):
            record.with_user(self.boss).action_approve()
        self.assertNotIn("Secret", self.export(self.sales).text)

    def test_approval_ends_after_a_day(self):
        record = self.request(self.admin)
        record.with_user(self.boss).action_approve()
        record.sudo().valid_until = "2020-01-01 00:00:00"
        self.assertTrue(record.is_expired)
        self.assertNotIn("Secret", self.export(self.admin).text)

    def test_reason_is_necessary(self):
        with self.assertRaises(UserError):
            self.request(self.admin, reason=" ")

    def test_super_admin_exports_and_the_other_one_knows(self):
        other = new_test_user(self.env, "dm_super2", "base.group_system,base.group_user_regular", email="other@example.com")
        self.assertIn("Secret Customer", self.export(self.boss).text)
        record = self.env["dm.export.request"].search([("user_id", "=", self.boss.id)])
        self.assertEqual((record.state, record.row_count), ("direct", 1))
        message = self.env["mail.message"].search([("partner_ids", "in", other.partner_id.ids)], limit=1)
        self.assertIn("1 rows", message.body)

    def test_accounting_reports_without_approval(self):
        right = self.env.ref("dm_access.group_accounting_reports")
        with self.assertRaises(AccessError):
            self.admin.with_user(self.admin).sudo().group_ids += right
        if "om.report.export" not in self.env:
            self.skipTest("The accounting reports are not installed")
        answer = (b"Report", "report.pdf", "application/pdf")
        with patch.object(type(self.env["om.report.export"]), "_om_render_file", lambda *args: answer):
            path = "/om_report_engine/export"
            self.assertNotEqual(self.export(self.admin, "{}", path).content, b"Report")
            self.admin.group_ids += right
            self.assertEqual(self.export(self.admin, "{}", path).content, b"Report")
        record = self.env["dm.export.request"].search([("user_id", "=", self.admin.id)])
        self.assertEqual((record.state, len(record)), ("direct", 1))
        # The right is for the reports only, and it stays when a Super Admin becomes an Admin.
        self.assertNotIn("Secret", self.export(self.admin).text)
        self.boss.group_ids += right
        with Form(self.boss, "base.view_users_form") as form:
            form.role = "dm_admin"
        self.assertTrue(self.boss.has_group("dm_access.group_accounting_reports"))

    def test_no_scripts_below_super_admin(self):
        for user, works in ((self.boss, True), (self.admin, False), (self.sales, False)):
            if works:
                self.env["res.users"]._check_uid_passwd(user.id, user.login)
            else:
                with self.assertRaises(AccessDenied):
                    self.env["res.users"]._check_uid_passwd(user.id, user.login)
                with self.assertRaises(AccessError):
                    self.env["res.users.apikeys.description"].with_user(user).check_access_make_key()

    # ---------------- roles ----------------

    def test_admin_is_not_the_system(self):
        self.assertEqual((self.admin.role, self.boss.role, self.sales.role), ("dm_admin", "group_system", "regular_user"))
        self.assertFalse(self.admin.all_group_ids & (
            self.env.ref("base.group_system") + self.env.ref("base.group_erp_manager") + self.env.ref("base.group_allow_export")))
        for model in ("ir.access", "ir.actions.server", "ir.cron", "ir.config_parameter", "ir.model.fields", "ir.module.module", "ir.mail_server", "res.groups"):
            self.assertFalse(self.env[model].with_user(self.admin).has_access("write"), model)
        for model in ("sale.order", "purchase.order", "mrp.bom", "account.move", "product.template", "stock.picking", "hr.employee"):
            self.assertTrue(self.env[model].with_user(self.admin).has_access("write"), model)

    def test_super_admin_becomes_admin(self):
        self.boss.group_ids += self.env.ref("base.group_allow_export") + self.env.ref("sales_team.group_sale_manager")
        with Form(self.boss, "base.view_users_form") as form:
            form.role = "dm_admin"
        self.assertEqual(self.boss.role, "dm_admin")
        self.assertFalse(self.boss.has_group("base.group_allow_export"))
        self.assertFalse(self.boss.has_group("base.group_erp_manager"))
        with Form(self.boss, "base.view_users_form") as form:
            form.role = "group_system"
        self.assertTrue(self.boss.has_group("base.group_allow_export"))
        with Form(self.boss, "base.view_users_form") as form:
            form.role = "regular_user"
        self.assertEqual(self.boss.role, "regular_user")

    def test_admin_cannot_take_more(self):
        system = Command.link(self.env.ref("base.group_system").id)
        # sudo: many methods of Odoo use it, and they must not become a way around.
        for user in (self.admin, self.sales, self.boss):
            with self.assertRaises(AccessError):
                user.with_user(self.admin).sudo().group_ids = [system]
        with self.assertRaises(AccessError):
            self.boss.with_user(self.admin).sudo().password = "taken"
        with self.assertRaises(AccessError):
            self.boss.partner_id.with_user(self.admin).email = "admin@example.com"
        employee = self.env["hr.employee"].create({"name": "Boss", "user_id": self.boss.id})
        with self.assertRaises(AccessError):
            employee.with_user(self.admin).work_email = "admin@example.com"
        for method in ("action_dm_send_link", "action_dm_close_account"):
            with self.assertRaises(AccessError):
                getattr(employee.with_user(self.admin), method)()
        with self.assertRaises(ValidationError):
            self.job.group_ids += self.env.ref("base.group_system")
        with self.assertRaises(AccessError):
            self.job.with_user(self.admin).name = "Other"

    # ---------------- accounts ----------------

    def test_account_from_jobs(self):
        employee = self.env["hr.employee"].with_user(self.admin).create({"name": "Asha", "work_email": "Asha@Example.com", "dm_job_ids": self.job.ids})
        employee.action_dm_create_account()
        user = employee.sudo().user_id
        self.assertEqual((user.login, user.role, user.name), ("asha@example.com", "regular_user", "Asha"))
        self.assertTrue(user.has_group("sales_team.group_sale_salesman"))
        self.assertFalse(user.has_group("sales_team.group_sale_manager") or user.has_group("stock.group_stock_user"))
        employee.dm_job_ids = self.env.ref("dm_access.job_store")
        self.assertTrue(user.has_group("stock.group_stock_user"))
        self.assertFalse(user.has_group("sales_team.group_sale_salesman"))
        employee.action_dm_close_account()
        self.assertFalse(user.active)
        employee.action_dm_open_account()
        self.assertTrue(user.active)
        second = self.env["hr.employee"].with_user(self.admin).create({"name": "Ravi", "work_email": "asha@example.com", "dm_job_ids": self.job.ids})
        with self.assertRaises(UserError):
            second.action_dm_create_account()

    def test_hr_cannot_give_rights(self):
        hr = new_test_user(self.env, "dm_hr", "hr.group_hr_user")
        employee = self.env["hr.employee"].create({"name": "Asha", "work_email": "asha@example.com", "dm_job_ids": self.job.ids})
        with self.assertRaises(AccessError):
            employee.with_user(hr).dm_job_ids = self.env.ref("dm_access.job_accounts_manager")
        with self.assertRaises(AccessError):
            employee.with_user(hr).action_dm_create_account()
        with Form(employee.with_user(hr)) as form:
            form.name = "Asha Mehta"

    def test_visitor_sets_the_password(self):
        self.boss.partner_id.signup_prepare()
        self.boss.with_user(self.env.ref("base.public_user")).sudo().password = "NewPassword1!"
