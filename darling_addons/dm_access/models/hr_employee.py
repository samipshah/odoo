from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.fields import Command
from odoo.tools import email_normalize


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    dm_job_ids = fields.Many2many(
        "dm.access.job", string="Odoo Jobs", groups="hr.group_hr_user", tracking=True,
        help="The rights of this person in Odoo. A person with two jobs has the rights of both.")
    dm_can_manage_account = fields.Boolean(compute="_compute_dm_can_manage_account", groups="hr.group_hr_user")
    dm_account_active = fields.Boolean(compute="_compute_dm_can_manage_account", groups="hr.group_hr_user")

    @api.depends_context("uid")
    @api.depends("user_id.active", "user_id.group_ids")
    def _compute_dm_can_manage_account(self):
        manager = self._dm_is_account_manager()
        system = self.env.user.has_group("base.group_system")
        for employee in self:
            user = employee.sudo().user_id
            employee.dm_account_active = user.active
            employee.dm_can_manage_account = manager and (not user or system or not user._dm_is_reserved())

    @api.model
    def _dm_is_account_manager(self):
        return self.env.su or self.env.user.has_group("base.group_system") or self.env.user.has_group("dm_access.group_admin")

    @api.model_create_multi
    def create(self, vals_list):
        if any(vals.get("dm_job_ids") for vals in vals_list) and not self._dm_is_account_manager():
            raise AccessError(self.env._("Only an Admin can select the Odoo jobs."))
        employees = super().create(vals_list)
        employees.filtered("dm_job_ids")._dm_apply_jobs()
        return employees

    def write(self, vals):
        if "dm_job_ids" in vals and not self._dm_is_account_manager():
            raise AccessError(self.env._("Only an Admin can select the Odoo jobs."))
        result = super().write(vals)
        if "dm_job_ids" in vals:
            self._dm_apply_jobs()
        return result

    def _dm_groups(self):
        self.ensure_one()
        return self.env.ref("base.group_user_regular") + self.env.ref("base.group_user") + self.sudo().dm_job_ids.group_ids

    def _dm_apply_jobs(self):
        for employee in self:
            user = employee.sudo().user_id
            # The role of an Admin or a Super Admin is on the user page, and the jobs do not reduce it.
            if user and not user._dm_is_reserved():
                user.group_ids = [Command.set(employee._dm_groups().ids)]

    def _dm_check_account(self):
        self.ensure_one()
        if not self.dm_can_manage_account:
            raise AccessError(self.env._("Only a Super Admin can change this account."))

    def action_dm_create_account(self):
        self._dm_check_account()
        if self.user_id:
            raise UserError(self.env._("This employee has an account."))
        if not self.dm_job_ids:
            raise UserError(self.env._("Select the Odoo jobs first."))
        login = email_normalize(self.work_email)
        if not login:
            raise UserError(self.env._("Write the work email of this person first."))
        Users = self.env["res.users"].sudo().with_context(active_test=False, no_reset_password=True)
        if Users.search_count([("login", "=ilike", login)]):
            raise UserError(self.env._("The email %s has an account. Each person needs their own email.", login))
        user = Users.create({"name": self.name, "login": login, "email": login, "group_ids": [Command.set(self._dm_groups().ids)]})
        self.sudo().user_id = user
        return self.action_dm_send_link()

    def action_dm_send_link(self):
        """Send the email with which the person sets their own password. Nobody else sees a password."""
        self._dm_check_account()
        user = self.sudo().user_id
        user.with_context(create_user=not user.login_date).action_reset_password()
        return self._dm_tell(self.env._("Odoo sent the password link to %s.", user.email))

    def action_dm_close_account(self):
        self._dm_check_account()
        self.sudo().user_id.active = False
        return self._dm_tell(self.env._("The account is closed. The history stays."))

    def action_dm_open_account(self):
        self._dm_check_account()
        self.sudo().user_id.active = True
        return self._dm_tell(self.env._("The account is open again."))

    def _dm_tell(self, message):
        return {"type": "ir.actions.client", "tag": "display_notification", "params": {
            "type": "success", "message": message, "next": {"type": "ir.actions.client", "tag": "soft_reload"}}}
