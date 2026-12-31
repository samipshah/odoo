from odoo import SUPERUSER_ID, api, fields, models
from odoo.exceptions import AccessDenied, AccessError
from odoo.fields import Command

IDENTITY = {"login", "password", "email", "active", "group_ids", "role", "partner_id", "totp_secret"}


class ResUsers(models.Model):
    _inherit = "res.users"

    role = fields.Selection(selection_add=[("dm_admin", "Admin"), ("group_system", "Super Admin")])

    @api.depends("all_group_ids")
    def _compute_role(self):
        super()._compute_role()
        admin = self.env.ref("dm_access.group_admin", raise_if_not_found=False)
        for user in self:
            if user.role != "group_system" and admin and admin in user.group_ids._origin.all_implied_ids:
                user.role = "dm_admin"

    @api.onchange("role")
    def _onchange_role(self):
        def group(name):
            return self.env["res.groups"].new(origin=self.env.ref(name))

        role, admin = self.role, group("dm_access.group_admin")
        if role == "dm_admin":
            # The export right and "Access Rights" can be on the user one by one, from before.
            self.group_ids -= group("base.group_system") + group("base.group_erp_manager") + group("base.group_allow_export")
            self.group_ids += admin
        else:
            self.group_ids -= admin
            # Odoo computed the role again from the groups, and the next line reads it.
            self.role = role
            super()._onchange_role()

    def _dm_is_reserved(self):
        """A Super Admin or an Admin: nobody below a Super Admin may change this account."""
        self.ensure_one()
        return bool(self.sudo().all_group_ids & self.env["dm.access.job"]._reserved_groups())

    def _dm_editor_is_limited(self):
        # env.user and not env.su: Odoo itself uses sudo in many places, for a person who may not do this.
        # A visitor who sets a password with the link from the email is not an internal user.
        editor = self.env.user
        return self.env.uid != SUPERUSER_ID and editor._is_internal() and not editor.has_group("base.group_system")

    def _dm_check_rights(self, before=None):
        reserved = self.env["dm.access.job"]._reserved_groups()
        for user in self.sudo():
            had = (before or {}).get(user.id, self.env["res.groups"])
            if (user.all_group_ids & reserved) - had:
                raise AccessError(self.env._("Only a Super Admin can give this role."))

    @api.model_create_multi
    def create(self, vals_list):
        users = super().create(vals_list)
        if self._dm_editor_is_limited():
            users._dm_check_rights()
        return users

    def write(self, vals):
        limited = IDENTITY & vals.keys() and self._dm_editor_is_limited()
        if limited and any(user._dm_is_reserved() for user in self if user != self.env.user):
            raise AccessError(self.env._("Only a Super Admin can change this account."))
        before = {user.id: user.all_group_ids for user in self.sudo()} if limited else None
        result = super().write(vals)
        if limited:
            self._dm_check_rights(before)
        return result

    def _check_uid_passwd(self, uid, passwd):
        # The XML-RPC and JSON-RPC login. A script with a password can read every list without the export screen.
        if not self.env["res.users"].browse(uid).has_group("base.group_system"):
            raise AccessDenied()
        return super()._check_uid_passwd(uid, passwd)


class ApiKeyDescription(models.TransientModel):
    _inherit = "res.users.apikeys.description"

    def check_access_make_key(self):
        super().check_access_make_key()
        if not self.env.user.has_group("base.group_system"):
            raise AccessError(self.env._("Only a Super Admin can create an API key."))
