from odoo import api, fields, models
from odoo.exceptions import ValidationError


class DmBomTable(models.Model):
    """A choice that several parts share, such as valve size -> cap size."""

    _name = "dm.bom.table"
    _description = "Part Selection Table"
    _order = "name"

    name = fields.Char(required=True)
    source_attribute_id = fields.Many2one("product.attribute", "Attribute of the Valve", required=True)
    target_attribute_id = fields.Many2one("product.attribute", "Attribute of the Part", required=True)
    by_pressure = fields.Boolean(
        "Depends on the Set Pressure", help="Each line is for a range of set pressure, for example to select the spring.")
    with_quantity = fields.Boolean(
        "Gives the Quantity", help="Each line also says how many pieces one valve needs, for example 4 or 12 studs.")
    line_ids = fields.One2many("dm.bom.table.line", "table_id", "Lines", copy=True)
    rule_ids = fields.One2many("dm.bom.part.rule", "table_id")

    def _find_line(self, source_value, pressure=0.0):
        lines = self.line_ids.filtered(lambda line: source_value in line.source_value_ids)
        if self.by_pressure:
            # Without a pressure there is no answer: 0 would silently give the weakest spring.
            lines = lines.filtered(lambda line: 0 < pressure and line.pressure_from <= pressure < line.pressure_to)
        return lines[:1]

    def _lookup(self, source_value, pressure=0.0):
        return self._find_line(source_value, pressure).target_value_id

    @api.constrains("line_ids", "source_attribute_id", "target_attribute_id", "by_pressure", "with_quantity")
    def _check_lines(self):
        for table in self:
            seen = self.env["product.attribute.value"]
            if table.by_pressure:
                table._check_pressures()
            for line in table.line_ids:
                if table.with_quantity and line.quantity <= 0:
                    raise ValidationError(self.env._(
                        "%(table)s: enter the quantity for %(value)s.",
                        table=table.name, value=", ".join(line.source_value_ids.mapped("name"))))
                if not table.by_pressure and (double := seen & line.source_value_ids):
                    raise ValidationError(self.env._(
                        "%(table)s: %(value)s is in two lines.", table=table.name, value=double[0].name))
                seen |= line.source_value_ids
                if (
                    line.source_value_ids.attribute_id - table.source_attribute_id
                    or line.target_value_id.attribute_id != table.target_attribute_id
                ):
                    raise ValidationError(self.env._("%s: a value belongs to another attribute.", table.name))

    def _check_pressures(self):
        """Two springs for one pressure would make the selection depend on the order of the lines."""
        for line in self.line_ids:
            if line.pressure_from >= line.pressure_to:
                raise ValidationError(self.env._(
                    "%(table)s: the pressure range of %(value)s is wrong.",
                    table=self.name, value=line.target_value_id.name))
        for value in self.line_ids.source_value_ids:
            lines = self.line_ids.filtered(lambda line: value in line.source_value_ids).sorted("pressure_from")
            for line, following in zip(lines, lines[1:]):
                if line.pressure_to > following.pressure_from:
                    raise ValidationError(self.env._(
                        "%(table)s: %(first)s and %(second)s have the same pressure for %(value)s.",
                        table=self.name, first=line.target_value_id.name,
                        second=following.target_value_id.name, value=value.name))

    def write(self, vals):
        result = super().write(vals)
        self.rule_ids.part_id.bom_id._dm_forget_variant_boms()
        return result


class DmBomTableLine(models.Model):
    _name = "dm.bom.table.line"
    _description = "Part Selection Table Line"
    _order = "sequence, id"

    sequence = fields.Integer(default=10)
    table_id = fields.Many2one("dm.bom.table", required=True, ondelete="cascade", index=True)
    source_attribute_id = fields.Many2one(related="table_id.source_attribute_id")
    target_attribute_id = fields.Many2one(related="table_id.target_attribute_id")
    source_value_ids = fields.Many2many(
        "product.attribute.value", string="When the Valve Has", required=True,
        domain="[('attribute_id', '=', source_attribute_id)]",
    )
    pressure_from = fields.Float("From (kg/cm2)", digits=(16, 2))
    pressure_to = fields.Float("To, Not Included (kg/cm2)", digits=(16, 2))
    target_value_id = fields.Many2one(
        "product.attribute.value", "The Part Has", required=True, ondelete="restrict",
        domain="[('attribute_id', '=', target_attribute_id)]",
    )
    quantity = fields.Float(default=1.0, digits="Product Unit")

    @api.constrains("source_value_ids", "target_value_id", "pressure_from", "pressure_to", "quantity")
    def _check_table(self):
        self.table_id._check_lines()

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines.table_id.rule_ids.part_id.bom_id._dm_forget_variant_boms()
        return lines

    def write(self, vals):
        result = super().write(vals)
        self.table_id.rule_ids.part_id.bom_id._dm_forget_variant_boms()
        return result

    def unlink(self):
        boms = self.table_id.rule_ids.part_id.bom_id
        result = super().unlink()
        boms._dm_forget_variant_boms()
        return result
