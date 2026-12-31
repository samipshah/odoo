import math
import re

from odoo import api, fields, models
from odoo.exceptions import UserError

# To kg/cm2, the unit of the spring table.
TO_KG_CM2 = {"kgcm2": 1.0, "kgcm2g": 1.0, "bar": 1.01972, "barg": 1.01972, "psi": 0.070307, "psig": 0.070307}

NUMBER = re.compile(r"(?<![\w.,-])\d+(?:\.\d+)?(?![\d,])")


class OmQualityCheck(models.Model):
    _inherit = "om.quality.check"

    dm_attribute_id = fields.Many2one(related="point_id.dm_attribute_id")
    dm_ordered_text = fields.Char("Typed in the Quotation", readonly=True, copy=False)
    dm_target = fields.Float(
        "Ordered Value", digits="Quality Measure", copy=False, tracking=True,
        help="Odoo reads it from the quotation. Type it here if Odoo cannot read it.",
    )
    dm_unit = fields.Char("Ordered Unit", readonly=True, copy=False)

    dm_part_name = fields.Char("Part to Fit", compute="_compute_dm_spring", store=True)
    dm_stock_spring_id = fields.Many2one(
        "product.product", "In the Stock Valve", compute="_compute_dm_spring", store=True,
        help="A valve for stock is made before the order, with the part for the usual set pressure.")
    dm_spring_id = fields.Many2one(
        "product.product", "For This Order", compute="_compute_dm_spring", store=True, readonly=False,
        help="Odoo selects it for the ordered set pressure. Change it if you fit another one.")
    dm_spring_problem = fields.Char(compute="_compute_dm_spring", store=True)
    dm_spring_tmpl_id = fields.Many2one(related="dm_stock_spring_id.product_tmpl_id")
    dm_change_spring = fields.Boolean(compute="_compute_dm_change_spring")
    dm_spring_moved = fields.Boolean(readonly=True, copy=False)

    @api.depends("dm_target", "dm_unit", "product_id")
    def _compute_dm_spring(self):
        for check in self:
            values = {"dm_part_name": False, "dm_stock_spring_id": False, "dm_spring_id": False, "dm_spring_problem": False}
            factor = TO_KG_CM2.get(re.sub(r"[^a-z0-9]", "", (check.dm_unit or "").lower()))
            if check.point_id.dm_attribute_id and check.dm_target > 0 and check.product_id:
                parts = self.env["mrp.bom"]._dm_pressure_parts(check.product_id, check.dm_target * (factor or 0))
                for part, stock, needed, problem in parts[:1]:
                    if not factor:
                        needed, problem = needed.browse(), self.env._("Odoo does not know the unit %s", check.dm_unit or "-")
                    values = {
                        "dm_part_name": part.product_tmpl_id.name,
                        "dm_stock_spring_id": stock.id,
                        "dm_spring_id": needed.id,
                        "dm_spring_problem": problem,
                    }
            check.update(values)

    @api.depends("dm_spring_id", "dm_stock_spring_id")
    def _compute_dm_change_spring(self):
        for check in self:
            check.dm_change_spring = bool(check.dm_spring_id) and check.dm_spring_id != check.dm_stock_spring_id

    @staticmethod
    def _dm_spring_name(product):
        return ", ".join(product.product_template_attribute_value_ids.mapped("name")) or product.display_name

    def _dm_move_springs(self):
        """The assembler changed the spring of a stock valve: correct the stock of both springs."""
        for check in self.sudo():
            if check.dm_spring_moved or not check.dm_change_spring or check.state != "passed":
                continue
            move, quantity = check.move_id, check._dm_quantity()
            stock = check.picking_id.picking_type_id.warehouse_id.lot_stock_id or move.location_id
            production = check.dm_spring_id.with_company(check.company_id).property_stock_production
            changes = [(check.dm_spring_id, stock, production)]
            if check.dm_stock_spring_id:
                changes.append((check.dm_stock_spring_id, production, stock))
            moves = self.env["stock.move"].sudo().create([{
                "product_id": product.id, "product_uom_qty": quantity, "uom_id": product.uom_id.id,
                "location_id": source.id, "location_dest_id": destination.id, "company_id": check.company_id.id,
                "origin": check.picking_id.name, "reference": self.env._("%s: change of spring", check.picking_id.name),
            } for product, source, destination in changes])
            moves._action_confirm(merge=False)
            for new in moves:
                new.quantity = quantity
            moves.picked = True
            moves._action_done()
            check.dm_spring_moved = True

    @api.model
    def _dm_read_target(self, text, unit):
        """The number in what the salesperson typed, or 0 if a person must decide.

        A wrong pressure is dangerous. So one clear number only, and no other unit:
        "10.5" and "10.5 Kg/cm2 G" are clear, "10 bar" for kg/cm2G and "10 / 12" are not.
        """
        text = text or ""
        numbers = NUMBER.findall(text)
        if len(numbers) != 1:
            return 0.0

        def letters(value):
            return re.sub(r"[^a-z0-9]", "", value.lower())
        rest = letters(NUMBER.sub(" ", text, count=1))
        return float(numbers[0]) if rest in ("", letters(unit or "")) else 0.0

    def _dm_quantity(self):
        """The number of valves to test: what this delivery takes, else what it needs."""
        self.ensure_one()
        move = self.move_id
        quantity = move.uom_id._compute_quantity(move.quantity, move.product_id.uom_id) or move.product_qty or self.quantity
        return max(math.ceil(quantity), 1)

    def _dm_line_values(self):
        self.ensure_one()
        margin = self.dm_target * self.point_id.dm_tolerance / 100
        return {
            "name": f"{self.point_id.name} ({self.dm_unit})" if self.dm_unit else self.point_id.name,
            "norm_min": self.dm_target - margin,
            "norm_target": self.dm_target,
            "norm_max": self.dm_target + margin,
            "instructions": self.env._("Ordered: %s", self.dm_ordered_text) if self.dm_ordered_text else False,
        }

    def _create_measure_lines(self):
        ordered = self.filtered(lambda check: check.point_id.dm_attribute_id and check.test_type == "measure")
        super(OmQualityCheck, self - ordered)._create_measure_lines()
        for check in ordered:
            value = check.move_id.sale_line_id.product_custom_attribute_value_ids.filtered(
                lambda v: v.custom_product_template_attribute_value_id.attribute_id == check.point_id.dm_attribute_id
            )[:1]
            unit = value.custom_product_template_attribute_value_id.name
            check.write({
                "dm_ordered_text": (value.custom_value or "").strip(),
                "dm_unit": unit,
                "dm_target": self._dm_read_target(value.custom_value, unit),
            })
            check._dm_sync_lines()

    def _dm_sync_lines(self):
        """One line for each valve. A recorded value always stays."""
        for check in self.filtered(lambda c: c.point_id.dm_attribute_id and c.test_type == "measure"):
            lines, wanted = check.measure_line_ids, check._dm_quantity()
            if len(lines) > wanted:
                lines.filtered(lambda line: not line.value_set).sorted("sample", reverse=True)[:len(lines) - wanted].unlink()
            elif len(lines) < wanted:
                last = max(lines.mapped("sample"), default=0)
                self.env["om.quality.measure.line"].sudo().create([{
                    "check_id": check.id, "sample": number, "sequence": number, "test_kind": "measure",
                    **check._dm_line_values(),
                } for number in range(last + 1, last + 1 + wanted - len(lines))])
                if check.state == "passed" and not check.is_overridden:
                    # The delivery grew after the test: the new valves need the test too.
                    check.action_reset()

    def write(self, vals):
        result = super().write(vals)
        if "dm_target" in vals:
            for check in self.filtered("measure_line_ids"):
                check.sudo().measure_line_ids.write(check._dm_line_values())
        return result

    def _evaluate_lines(self, raise_missing=False):
        self._dm_sync_lines()
        if self.point_id.dm_attribute_id and self.dm_target <= 0:
            raise UserError(self.env._(
                "%(attribute)s in the quotation is not clear: \"%(text)s\". Click Open the Check and type the Ordered Value.",
                attribute=self.point_id.dm_attribute_id.name, text=self.dm_ordered_text or self.env._("empty")))
        if self.dm_part_name and not self.dm_spring_id:
            raise UserError(self.env._(
                "%(problem)s. Click Open the Check and select the part in For This Order.", problem=self.dm_spring_problem))
        return super()._evaluate_lines(raise_missing=raise_missing)

    @api.model
    def om_quality_dialog_data(self, check_ids):
        self.browse(check_ids).exists().filtered(lambda c: c.state == "todo")._dm_sync_lines()
        return super().om_quality_dialog_data(check_ids)

    def _dialog_values(self):
        values = super()._dialog_values()
        if self.dm_attribute_id:
            if self.dm_part_name:
                if not self.dm_spring_id:
                    text = self.dm_spring_problem
                elif self.dm_change_spring:
                    text = self.env._(
                        "CHANGE to %(new)s (the stock valve has %(old)s)",
                        new=self._dm_spring_name(self.dm_spring_id),
                        old=self._dm_spring_name(self.dm_stock_spring_id) if self.dm_stock_spring_id else "-")
                else:
                    text = self.env._("%s, no change", self._dm_spring_name(self.dm_spring_id))
                values["extra"].append([self.dm_part_name, text])
            for value in self.move_id.sale_line_id.sudo().product_custom_attribute_value_ids:
                text = (value.custom_value or "").strip()
                attribute = value.custom_product_template_attribute_value_id.attribute_id
                if text and attribute != self.dm_attribute_id:
                    values["extra"].append([attribute.name, text])
        return values
