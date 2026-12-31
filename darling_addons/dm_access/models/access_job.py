from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.fields import Command

# Who has one of these can give themselves every other right.
SYSTEM_GROUPS = ("base.group_system", "base.group_erp_manager")
# (group, record that gets it) for apps that are not on every database
OPTIONAL = [
    ("om_quality.group_om_quality_user", "job_quality"),
    ("om_quality.group_om_quality_manager", "job_quality_manager"),
    ("om_quality.group_om_quality_manager", "group_admin"),
    ("hr_timesheet.group_timesheet_manager", "group_admin"),
    ("survey.group_survey_manager", "group_admin"),
]


class DmAccessJob(models.Model):
    """What a person does, in words that the office uses. It hides the list of groups."""

    _name = "dm.access.job"
    _description = "Odoo Job"
    _order = "sequence, id"

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    description = fields.Char("What This Person Can Do")
    group_ids = fields.Many2many("res.groups", string="Rights", required=True)

    @api.model
    def _reserved_groups(self):
        """Rights that only a Super Admin can give."""
        ids = [self.env.ref(name).id for name in (*SYSTEM_GROUPS, "base.group_allow_export", "dm_access.group_admin",
                                              "dm_access.group_accounting_reports")]
        return self.env["res.groups"].sudo().browse(ids)

    @api.constrains("group_ids")
    def _check_groups(self):
        reserved = self._reserved_groups()
        for job in self:
            if bad := job.sudo().group_ids.all_implied_ids & reserved:
                raise ValidationError(self.env._("%(job)s cannot include %(group)s.", job=job.name, group=bad[0].full_name))

    def write(self, vals):
        result = super().write(vals)
        if "group_ids" in vals:
            self.env["hr.employee"].sudo().search([("dm_job_ids", "in", self.ids)])._dm_apply_jobs()
        return result

    @api.model
    def _link_optional_groups(self):
        for group_name, target_name in OPTIONAL:
            group = self.env.ref(group_name, raise_if_not_found=False)
            target = self.env.ref(f"dm_access.{target_name}", raise_if_not_found=False)
            if group and target:
                target["implied_ids" if target._name == "res.groups" else "group_ids"] = [Command.link(group.id)]
