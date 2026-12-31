from odoo import models
from odoo.exceptions import AccessError


class ResPartner(models.Model):
    _inherit = "res.partner"

    def write(self, vals):
        # The link for a new password goes to this email. Who can change it can take the account.
        if "email" in vals and self.env["res.users"]._dm_editor_is_limited():
            for user in self.sudo().with_context(active_test=False).user_ids:
                if user != self.env.user and user._dm_is_reserved() and user.partner_id.email != vals["email"]:
                    raise AccessError(self.env._("Only a Super Admin can change the email of %s.", user.name))
        return super().write(vals)
