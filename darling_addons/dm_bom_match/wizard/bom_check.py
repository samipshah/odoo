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
    pressure = fields.Float("Set Pressure (kg/cm2)", digits=(16, 2), help="Empty: the set pressure of the stock valves.")
    result = fields.Html(compute="_compute_result", sanitize=False)

    def _combination(self):
        """The selected values, and the first possible value of each other attribute.

        The valve itself often does not exist yet: Odoo makes it when somebody orders it.
        """
        self.ensure_one()
        values = self.value_ids._origin
        template = self.product_tmpl_id._origin
        lines = template.valid_product_template_attribute_line_ids._without_no_variant_attributes()
        if len(values.attribute_line_id) < len(values):
            return self.env["product.template.attribute.value"]
        return next(
            (c for c in template._get_possible_combinations(necessary_values=values)),
            self.env["product.template.attribute.value"],
        ).filtered(lambda v: v.attribute_line_id in lines)

    @api.depends("value_ids", "pressure", "bom_id")
    def _compute_result(self):
        for check in self:
            combination = check._combination() if check.value_ids else None
            if not combination:
                check.result = self.env._("No valve has all these values.") if check.value_ids else False
                continue
            found, problems = [], []
            for part in check.bom_id._origin.dm_part_ids.filtered(lambda p: p._applies_to(combination)):
                variant, problem = part._find_variant(combination, check.pressure)
                if problem:
                    problems.append(problem)
                else:
                    found.append((part, variant))
            rows = Markup("").join(
                Markup("<tr><td>%s</td><td>%s</td><td class='text-end'>%s %s</td></tr>") % (
                    part.product_tmpl_id.name,
                    ", ".join(variant.product_template_attribute_value_ids.mapped("name")) or "-",
                    f"{part._quantity(combination, check.pressure):g}", part.uom_id.name)
                for part, variant in found
            )
            warning = Markup("")
            if problems:
                warning = Markup("<div class='alert alert-warning'><b>%s</b><ul class='mb-0'>%s</ul></div>") % (
                    self.env._("Odoo cannot select these parts"),
                    Markup("").join(Markup("<li>%s</li>") % problem for problem in problems))
            check.result = Markup("<p>%s</p>") % ", ".join(combination.mapped("name")) + warning + Markup(
                "<table class='table table-sm'><thead><tr><th>%s</th><th>%s</th><th class='text-end'>%s</th></tr></thead>"
                "<tbody>%s</tbody></table>") % (self.env._("Part"), self.env._("Variant"), self.env._("Quantity"), rows)
