import hashlib
import json
from datetime import timedelta

from markupsafe import Markup

from odoo import SUPERUSER_ID, api, fields, models
from odoo.exceptions import AccessError, UserError

from .ir_http import EXPORTS

SENSITIVE_MODELS = (
    "mrp.bom", "dm.bom", "product.", "res.partner", "hr.employee", "dm.sizing.option", "stock.quant", "ir.", "res.users")
SENSITIVE_FIELDS = ("email", "phone", "mobile", "street", "vat", "seller_ids", "bom_", "standard_price")
VALID = timedelta(hours=24)


class DmExportRequest(models.Model):
    """One export: asked, approved and downloaded. The list is the record of what left Odoo."""

    _name = "dm.export.request"
    _description = "Export Request"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "id desc"

    name = fields.Char("Data", readonly=True)
    user_id = fields.Many2one("res.users", "Requested By", readonly=True, required=True, index=True)
    reason = fields.Text()
    row_count = fields.Integer("Rows", readonly=True)
    columns = fields.Text(readonly=True)
    is_sensitive = fields.Boolean("Sensitive", readonly=True)
    path = fields.Char(readonly=True, groups="base.group_system")
    payload = fields.Json(readonly=True, groups="base.group_system")
    fingerprint = fields.Char(readonly=True, index=True, groups="base.group_system")
    state = fields.Selection(
        [("draft", "New"), ("sent", "Waiting for Approval"), ("approved", "Approved"), ("done", "Downloaded"),
         ("refused", "Refused"), ("direct", "Direct Export")],
        default="draft", readonly=True, tracking=True)
    approver_id = fields.Many2one("res.users", "Decided By", readonly=True, tracking=True)
    valid_until = fields.Datetime(readonly=True)
    downloaded_at = fields.Datetime(readonly=True)
    is_expired = fields.Boolean(compute="_compute_is_mine")
    is_mine = fields.Boolean(compute="_compute_is_mine")

    @api.depends_context("uid")
    @api.depends("user_id", "valid_until", "state")
    def _compute_is_mine(self):
        now = fields.Datetime.now()
        for record in self:
            record.is_mine = record.user_id == self.env.user
            record.is_expired = record.state == "approved" and record.valid_until < now

    def write(self, vals):
        # The person may write the reason, and nothing that decides about the export.
        if not self.env.su and (vals.keys() - {"reason"} or any(record.state != "draft" for record in self)):
            raise AccessError(self.env._("You cannot change an export request."))
        return super().write(vals)

    # ------------------------------------------------------------
    # What is in the export
    # ------------------------------------------------------------

    @api.model
    def _fingerprint(self, path, params):
        return hashlib.sha256(json.dumps([path.rstrip("/"), params], sort_keys=True).encode()).hexdigest()

    @api.model
    def _describe(self, path, params):
        """Name, rows and columns for the person who decides. Read with the rights of the person who asks."""
        try:
            data = json.loads(params.get("data") or params.get("report_data") or "{}")
        except ValueError:
            data = {}
        values = {"path": path.rstrip("/"), "payload": params, "fingerprint": self._fingerprint(path, params)}
        if path.startswith("/web/export/"):
            model = data["model"]
            Model = self.env[model].with_context(**{k: v for k, v in (data.get("context") or {}).items() if k != "import_compat"})
            names = [field["name"] for field in data["fields"]]
            count = len(data["ids"]) if data.get("ids") else Model.search_count(data.get("domain") or [])
            return {
                **values, "name": self.env["ir.model"].sudo()._get(model).name, "row_count": count,
                "columns": ", ".join(field.get("label") or field["name"] for field in data["fields"]),
                "is_sensitive": model.startswith(SENSITIVE_MODELS) or any(word in name for name in names for word in SENSITIVE_FIELDS)}
        if path.startswith("/web/pivot/"):
            return {**values, "name": self.env._("Pivot table: %s", data.get("title") or ""), "row_count": len(data.get("rows") or [])}
        if path.startswith("/product/"):
            return {**values, "name": self.env._("Price list"), "is_sensitive": True}
        options = data.get("options") or {}
        period = " - ".join(str(options[key]) for key in ("date_from", "date_to") if options.get(key))
        title = self.env["ir.model"].sudo()._get(data.get("model") or "").name
        return {
            **values, "name": self.env._("Report: %s", title or self.env._("Accounting")),
            "columns": ", ".join(text for text in (period, data.get("format")) if text)}

    # ------------------------------------------------------------
    # The person asks
    # ------------------------------------------------------------

    @api.model
    def ask(self, path, params):
        """Called by the browser in place of a download. Returns the window that asks for the reason."""
        if path.rstrip("/") not in EXPORTS or not self.env.user._is_internal():
            raise AccessError(self.env._("This is not an export."))
        record = self.sudo().create({**self._describe(path, params), "user_id": self.env.uid})
        return {
            "type": "ir.actions.act_window", "name": self.env._("Ask for an Export"), "res_model": self._name,
            "res_id": record.id, "views": [(self.env.ref("dm_access.export_request_ask").id, "form")], "target": "new"}

    def action_send(self):
        self.ensure_one()
        if self.user_id != self.env.user or self.state != "draft":
            raise UserError(self.env._("This request is not new."))
        if not (self.reason or "").strip():
            raise UserError(self.env._("Write the reason."))
        record = self.sudo()
        record.state = "sent"
        for approver in self._super_admins() - self.env.user:
            record.activity_schedule(
                "mail.mail_activity_data_todo", user_id=approver.id,
                summary=self.env._("%(user)s asks to export: %(name)s", user=self.user_id.name, name=self.name))
        return {"type": "ir.actions.client", "tag": "display_notification", "params": {
            "type": "success", "message": self.env._("The request is with the Super Admins. Odoo tells you the answer."),
            "next": {"type": "ir.actions.act_window_close"}}}

    @api.model
    def _super_admins(self):
        return self.env.ref("base.group_system").sudo().all_user_ids.filtered(lambda u: u.active and u.id != SUPERUSER_ID)

    # ------------------------------------------------------------
    # A Super Admin decides
    # ------------------------------------------------------------

    def _decide(self, state):
        self.ensure_one()
        if not self.env.user.has_group("base.group_system"):
            raise AccessError(self.env._("Only a Super Admin can decide."))
        if self.user_id == self.env.user:
            raise UserError(self.env._("You cannot decide about your own request."))
        if self.state != "sent":
            raise UserError(self.env._("This request has an answer."))
        record = self.sudo()
        record.write({
            "state": state, "approver_id": self.env.uid,
            "valid_until": fields.Datetime.now() + VALID if state == "approved" else False})
        record.activity_ids.unlink()
        text = self.env._("Approved. You can download the file one time, in the next 24 hours.") if state == "approved" \
            else self.env._("Refused.")
        record.activity_schedule("mail.mail_activity_data_todo", user_id=self.user_id.id, summary=f"{self.name}: {text}")

    def action_approve(self):
        self._decide("approved")

    def action_refuse(self):
        self._decide("refused")

    # ------------------------------------------------------------
    # The file leaves Odoo
    # ------------------------------------------------------------

    def action_download(self):
        self.ensure_one()
        if self.user_id != self.env.user or self.state != "approved" or self.is_expired:
            raise UserError(self.env._("This request has no valid approval."))
        record = self.sudo()
        return {"type": "ir.actions.client", "tag": "dm_access_download", "params": {"url": record.path, "data": record.payload}}

    @api.model
    def _find_approval(self, path, params):
        """The approval is for exactly this data: the same records, columns and format."""
        found = self.sudo().search([
            ("user_id", "=", self.env.uid), ("state", "=", "approved"), ("valid_until", ">=", fields.Datetime.now()),
            ("fingerprint", "=", self._fingerprint(path, params))], limit=1)
        # Two downloads at the same moment must not use one approval.
        found.lock_for_update()
        return found

    def _mark_used(self):
        self.write({"state": "done", "downloaded_at": fields.Datetime.now()})
        self.activity_ids.unlink()

    @api.model
    def _log_direct(self, path, params):
        record = self.sudo().create({
            **self._describe(path, params), "user_id": self.env.uid, "state": "direct", "downloaded_at": fields.Datetime.now()})
        # A report that is free is on the list, and it is no news for the others.
        others = self._super_admins() - self.env.user
        if others and self.env.user.has_group("base.group_allow_export"):
            record.message_notify(
                partner_ids=others.partner_id.ids, subject=self.env._("Export: %s", record.name),
                body=Markup("<p>%s</p>") % self.env._(
                    "%(user)s exported %(rows)s rows: %(name)s.", user=self.env.user.name, rows=record.row_count, name=record.name))

    @api.autovacuum
    def _gc_drafts(self):
        self.sudo().search([("state", "=", "draft"), ("create_date", "<", fields.Datetime.now() - timedelta(days=1))]).unlink()
