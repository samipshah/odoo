from markupsafe import Markup

from odoo import api, fields, models


class DmBomCheck(models.TransientModel):
    _name = "dm.bom.check"
    _description = "Check the Parts of One Valve"

    bom_id = fields.Many2one("mrp.bom", required=True, ondelete="cascade")
    product_tmpl_id = fields.Many2one(related="bom_id.product_tmpl_id")
    possible_value_ids = fields.Many2many(related="bom_id.possible_product_template_attribute_value_ids")
    # Nobody finds one valve in a list of thousands. A few values are enough.
    value_ids = fields.Many2many(
        "product.template.attribute.value", string="Valve With", domain="[('id', 'in', possible_value_ids)]"
    )
    product_id = fields.Many2one("product.product", "First Valve Found", compute="_compute_product_id")
    result = fields.Html(compute="_compute_result", sanitize=False)

    @api.depends("value_ids", "bom_id")
    def _compute_product_id(self):
        for check in self:
            values = check.value_ids._origin
            domain = [("product_tmpl_id", "=", check.product_tmpl_id.id)]
            domain += [("product_template_attribute_value_ids", "in", value.ids) for value in values]
            check.product_id = self.env["product.product"].search(domain, limit=1) if values else False

    @api.depends("product_id", "bom_id")
    def _compute_result(self):
        for check in self:
            if not check.product_id:
                check.result = self.env._("No valve has all these values.") if check.value_ids else False
                continue
            found, problems = check.bom_id._dm_resolve(check.product_id)
            rows = Markup("").join(
                Markup("<tr><td>%s</td><td>%s</td><td class='text-end'>%s %s</td></tr>") % (
                    part.product_tmpl_id.name,
                    ", ".join(variant.product_template_attribute_value_ids.mapped("name")) or "-",
                    f"{part.product_qty:g}", part.uom_id.name)
                for part, variant in found
            )
            warning = Markup("")
            if problems:
                warning = Markup("<div class='alert alert-warning'><b>%s</b><ul class='mb-0'>%s</ul></div>") % (
                    self.env._("Odoo cannot select these parts"),
                    Markup("").join(Markup("<li>%s</li>") % problem for problem in problems))
            check.result = warning + Markup(
                "<table class='table table-sm'><thead><tr><th>%s</th><th>%s</th><th class='text-end'>%s</th></tr></thead>"
                "<tbody>%s</tbody></table>") % (self.env._("Part"), self.env._("Variant"), self.env._("Quantity"), rows)
