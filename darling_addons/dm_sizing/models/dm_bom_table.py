from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError


class DmBomTable(models.Model):
    _inherit = "dm.bom.table"

    from_sizing = fields.Boolean(
        "Ask the Sizing Software", help="The sizing software selects the spring for the orifice and the set pressure. This table has no lines.")

    @api.constrains("from_sizing", "by_pressure", "line_ids")
    def _check_from_sizing(self):
        for table in self.filtered("from_sizing"):
            if not table.by_pressure or table.line_ids:
                raise ValidationError(self.env._("%s: the sizing software gives the springs. Remove the lines.", table.name))

    def _lookup(self, source_value, pressure=0.0):
        if not self.from_sizing:
            return super()._lookup(source_value, pressure)
        value = self.env["product.attribute.value"]
        if pressure <= 0:
            return value
        # "H1-28mm Dia" is orifice H1.
        code = self.env["dm.sizing.api"]._spring((source_value.name or "").split("-")[0].strip(), pressure)
        return value.search([("attribute_id", "=", self.target_attribute_id.id), ("name", "=", code)], limit=1) if code else value


class DmBomPart(models.Model):
    _inherit = "dm.bom.part"

    def _compute_problem(self):
        # The parts list must open when the sizing software does not answer.
        for part in self:
            try:
                super(DmBomPart, part)._compute_problem()
            except UserError as error:
                part.problem = error.args[0]

    def _find_variant(self, combination, pressure=0.0):
        # No answer is a part to complete by hand. It must not stop a sales order or a delivery.
        try:
            return super()._find_variant(combination, pressure)
        except UserError as error:
            return self.env["product.product"], f"{self.product_tmpl_id.name}: {error.args[0]}"
