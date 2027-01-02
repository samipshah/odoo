from odoo import api, fields, models
from odoo.exceptions import ValidationError


class DmBomPart(models.Model):
    """One part of the valve, without naming its variant."""

    _name = "dm.bom.part"
    _description = "Automatic BOM Part"
    _order = "sequence, id"
    _rec_name = "product_tmpl_id"

    sequence = fields.Integer(default=10)
    bom_id = fields.Many2one("mrp.bom", required=True, ondelete="cascade", index=True)
    bom_product_tmpl_id = fields.Many2one(related="bom_id.product_tmpl_id")
    bom_operation_ids = fields.One2many(related="bom_id.operation_ids")
    product_tmpl_id = fields.Many2one(
        "product.template", "Part", required=True, ondelete="restrict", domain="[('type', '=', 'consu')]"
    )
    product_qty = fields.Float("Quantity", default=1.0, digits="Product Unit", required=True)
    uom_id = fields.Many2one(
        "uom.uom", "Unit", required=True, compute="_compute_uom_id", store=True, readonly=False, precompute=True
    )
    operation_id = fields.Many2one(
        "mrp.routing.workcenter", "Consumed in Operation", domain="[('id', 'in', bom_operation_ids)]"
    )
    possible_value_ids = fields.Many2many(related="bom_id.possible_product_template_attribute_value_ids")
    apply_value_ids = fields.Many2many(
        "product.template.attribute.value", "dm_bom_part_apply_rel", string="Only for",
        ondelete="restrict", domain="[('id', 'in', possible_value_ids)]",
        help="Leave empty to use this part in every valve.",
    )
    rule_ids = fields.One2many("dm.bom.part.rule", "part_id", "How to Select the Variant", copy=True)
    rule_summary = fields.Text("Selection", compute="_compute_rule_summary")
    problem = fields.Text("To Complete", compute="_compute_problem")

    @api.depends("product_tmpl_id")
    def _compute_uom_id(self):
        for part in self:
            part.uom_id = part.product_tmpl_id.uom_id

    def _part_attribute_lines(self):
        return self.product_tmpl_id.attribute_line_ids.filtered(
            lambda line: line.attribute_id.create_variant != "no_variant"
        )

    def _default_rules(self):
        """The obvious choice for each attribute. What needs an engineer stays open."""
        self.ensure_one()
        valve_lines = self.bom_id.product_tmpl_id.attribute_line_ids
        rules = []
        for line in self._part_attribute_lines():
            same = valve_lines.filtered(lambda v: v.attribute_id == line.attribute_id)
            rule = {"attribute_id": line.attribute_id.id, "mode": "todo"}
            if len(line.value_ids) == 1:
                rule.update(mode="fixed", value_id=line.value_ids.id)
            elif same and same.value_ids <= line.value_ids:
                rule["mode"] = "same"
            rules.append(rule)
        return rules

    @api.onchange("product_tmpl_id")
    def _onchange_product_tmpl_id(self):
        self.rule_ids = [fields.Command.clear()] + [fields.Command.create(r) for r in self._default_rules()]

    @api.model_create_multi
    def create(self, vals_list):
        parts = super().create(vals_list)
        for part, vals in zip(parts, vals_list):
            if not vals.get("rule_ids"):
                part.rule_ids = [fields.Command.create(rule) for rule in part._default_rules()]
        parts.bom_id._dm_forget_variant_boms()
        return parts

    def write(self, vals):
        result = super().write(vals)
        self.bom_id._dm_forget_variant_boms()
        return result

    def unlink(self):
        boms = self.bom_id
        result = super().unlink()
        boms._dm_forget_variant_boms()
        return result

    @api.constrains("rule_ids")
    def _check_one_quantity(self):
        for part in self:
            if len(part.rule_ids.filtered(lambda rule: rule.mode == "table").table_id.filtered("with_quantity")) > 1:
                raise ValidationError(self.env._(
                    "%s: only one table can give the quantity.", part.product_tmpl_id.name))

    @api.constrains("product_tmpl_id", "bom_id")
    def _check_not_itself(self):
        for part in self:
            if part.product_tmpl_id == part.bom_id.product_tmpl_id:
                raise ValidationError(self.env._("A product cannot be a part of itself."))

    @api.depends("rule_ids.mode", "rule_ids.value_id", "rule_ids.table_id.with_quantity", "rule_ids.attribute_id")
    def _compute_rule_summary(self):
        for part in self:
            same = part.rule_ids.filtered(lambda rule: rule.mode == "same").attribute_id.mapped("name")
            lines = [self.env._("Same: %s", ", ".join(same))] if same else []
            lines += [rule._summary() for rule in part.rule_ids if rule.mode != "same"]
            part.rule_summary = "\n".join(lines)

    @api.depends(
        "rule_ids.mode", "rule_ids.value_id", "rule_ids.table_id.line_ids.source_value_ids",
        "rule_ids.table_id.line_ids.target_value_id", "rule_ids.table_id.line_ids.pressure_from",
        "rule_ids.table_id.line_ids.pressure_to", "rule_ids.table_id.by_pressure", "bom_id.dm_pressure", "apply_value_ids",
        "product_tmpl_id.attribute_line_ids.value_ids", "bom_id.product_tmpl_id.attribute_line_ids.value_ids",
    )
    def _compute_problem(self):
        for part in self:
            part.problem = "\n".join(part._problems()) or False

    def _problems(self):
        """What is missing for some valve. Checks the rules, not each of the thousands of valves."""
        self.ensure_one()
        problems = []
        valve_values = {}
        for line in self.bom_id.product_tmpl_id.attribute_line_ids:
            only = self.apply_value_ids.filtered(lambda v: v.attribute_id == line.attribute_id)
            valve_values[line.attribute_id] = only.product_attribute_value_id or line.value_ids
        rules = {rule.attribute_id: rule for rule in self.rule_ids}
        for line in self._part_attribute_lines():
            attribute = line.attribute_id
            rule = rules.get(attribute)
            if not rule or rule.mode == "todo":
                problems.append(self.env._("%s: select a rule", attribute.name))
            elif rule.mode == "fixed":
                if rule.value_id not in line.value_ids:
                    problems.append(self.env._("%s: select a value that the part has", attribute.name))
            else:
                source = attribute if rule.mode == "same" else rule.table_id.source_attribute_id
                missing = [
                    value.name for value in valve_values.get(source, self.env["product.attribute.value"])
                    if rule._wanted(value, self.bom_id.dm_pressure) not in line.value_ids
                ]
                if source not in valve_values:
                    problems.append(self.env._("%s: the valve does not have this attribute", source.name or attribute.name))
                elif missing:
                    problems.append(self.env._(
                        "%(attribute)s: nothing for %(values)s", attribute=attribute.name, values=", ".join(missing)))
        return problems

    def _applies_to(self, combination):
        """Like a BOM line of Odoo: one of the values, for each attribute that is named."""
        return all(
            combination & self.apply_value_ids.filtered(lambda v: v.attribute_id == attribute)
            for attribute in self.apply_value_ids.attribute_id
        )

    def _quantity(self, combination, pressure=0.0):
        """How many pieces one valve needs: from a table that gives it, or the quantity of the part."""
        self.ensure_one()
        table = self.rule_ids.filtered(lambda rule: rule.mode == "table").table_id.filtered("with_quantity")[:1]
        if not table:
            return self.product_qty
        source = combination.filtered(lambda v: v.attribute_id == table.source_attribute_id).product_attribute_value_id
        return table._find_line(source, pressure or self.bom_id.dm_pressure).quantity or self.product_qty

    def _find_variant(self, combination, pressure=0.0):
        """Return (part variant, problem). Exactly one of them is empty.

        ``combination`` is the values of the valve and not the valve itself, because
        Odoo makes a valve only when somebody orders it. ``pressure`` replaces the
        set pressure of the stock valves.
        """
        self.ensure_one()
        none = self.env["product.product"]
        name = self.product_tmpl_id.display_name
        pressure = pressure or self.bom_id.dm_pressure
        valve_values = {v.attribute_id: v.product_attribute_value_id for v in combination}
        rules = {rule.attribute_id: rule for rule in self.rule_ids}
        part_values = self.env["product.template.attribute.value"]
        for line in self._part_attribute_lines():
            rule = rules.get(line.attribute_id)
            wanted = self.env["product.attribute.value"]
            source_value = wanted
            if rule and rule.mode == "fixed":
                wanted = rule.value_id
            elif rule and rule.mode in ("same", "table"):
                source = rule.attribute_id if rule.mode == "same" else rule.table_id.source_attribute_id
                source_value = valve_values.get(source, wanted)
                wanted = rule._wanted(source_value, pressure) if source_value else wanted
            value = line.product_template_value_ids.filtered(
                lambda v: v.ptav_active and v.product_attribute_value_id == wanted
            )
            if not wanted or not value:
                text = (wanted or source_value).name or self.env._("this valve")
                if rule and rule.mode == "table" and rule.table_id.by_pressure:
                    text = self.env._("%(value)s at %(pressure)s kg/cm2", value=text, pressure=f"{pressure:g}")
                return none, self.env._(
                    "%(part)s: no %(attribute)s for %(value)s",
                    part=name, attribute=line.attribute_id.name, value=text,
                )
            part_values |= value
        template = self.product_tmpl_id
        variant = template._get_variant_for_combination(part_values)
        if not variant and template.has_dynamic_attributes():
            variant = template.sudo()._create_product_variant(part_values).sudo(False)
        if not variant or not variant.active:
            return none, self.env._(
                "%(part)s: the variant %(values)s does not exist",
                part=name, values=", ".join(part_values.mapped("name")))
        return variant, False


class DmBomPartRule(models.Model):
    _name = "dm.bom.part.rule"
    _description = "Automatic BOM Part Rule"
    _order = "id"

    part_id = fields.Many2one("dm.bom.part", required=True, ondelete="cascade", index=True)
    attribute_id = fields.Many2one("product.attribute", "Attribute of the Part", required=True)
    mode = fields.Selection(
        [
            ("todo", "Not selected yet"),
            ("same", "Same as the valve"),
            ("table", "From a table"),
            ("fixed", "Always one value"),
        ],
        "Rule", required=True, default="todo",
    )
    value_id = fields.Many2one(
        "product.attribute.value", "Value", ondelete="restrict", domain="[('attribute_id', '=', attribute_id)]"
    )
    table_id = fields.Many2one(
        "dm.bom.table", "Table", ondelete="restrict", domain="[('target_attribute_id', '=', attribute_id)]"
    )

    @api.model_create_multi
    def create(self, vals_list):
        rules = super().create(vals_list)
        rules.part_id.bom_id._dm_forget_variant_boms()
        return rules

    def write(self, vals):
        result = super().write(vals)
        self.part_id.bom_id._dm_forget_variant_boms()
        return result

    def _wanted(self, valve_value, pressure=0.0):
        return self.table_id._lookup(valve_value, pressure) if self.mode == "table" else valve_value

    def _summary(self):
        self.ensure_one()
        how = {
            "todo": "?",
            "table": (
                self.env._("%s, with the quantity", self.table_id.name) if self.table_id.with_quantity
                else self.table_id.name or "?"),
            "fixed": self.value_id.name or "?",
        }.get(self.mode)
        return f"{self.attribute_id.name}: {how}"
