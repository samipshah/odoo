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
    line_ids = fields.One2many("dm.bom.table.line", "table_id", "Lines", copy=True)
    rule_ids = fields.One2many("dm.bom.part.rule", "table_id")

    def _lookup(self, source_value):
        return self.line_ids.filtered(lambda line: source_value in line.source_value_ids)[:1].target_value_id

    @api.constrains("line_ids", "source_attribute_id", "target_attribute_id")
    def _check_lines(self):
        for table in self:
            seen = self.env["product.attribute.value"]
            for line in table.line_ids:
                if double := seen & line.source_value_ids:
                    raise ValidationError(self.env._(
                        "%(table)s: %(value)s is in two lines.", table=table.name, value=double[0].name))
                seen |= line.source_value_ids
                if (
                    line.source_value_ids.attribute_id - table.source_attribute_id
                    or line.target_value_id.attribute_id != table.target_attribute_id
                ):
                    raise ValidationError(self.env._("%s: a value belongs to another attribute.", table.name))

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
    target_value_id = fields.Many2one(
        "product.attribute.value", "The Part Has", required=True, ondelete="restrict",
        domain="[('attribute_id', '=', target_attribute_id)]",
    )

    @api.constrains("source_value_ids", "target_value_id")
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
