import math
import re

from odoo import api, fields, models
from odoo.exceptions import UserError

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
        return super()._evaluate_lines(raise_missing=raise_missing)

    @api.model
    def om_quality_dialog_data(self, check_ids):
        self.browse(check_ids).exists().filtered(lambda c: c.state == "todo")._dm_sync_lines()
        return super().om_quality_dialog_data(check_ids)

    def _dialog_values(self):
        values = super()._dialog_values()
        if self.dm_attribute_id:
            for value in self.move_id.sale_line_id.sudo().product_custom_attribute_value_ids:
                text = (value.custom_value or "").strip()
                attribute = value.custom_product_template_attribute_value_id.attribute_id
                if text and attribute != self.dm_attribute_id:
                    values["extra"].append([attribute.name, text])
        return values
