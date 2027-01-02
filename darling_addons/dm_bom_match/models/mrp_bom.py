from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command

GENERATE = "dm_generate_bom"


class MrpBom(models.Model):
    """A master BOM names each part once. The first time somebody needs a valve,
    Odoo makes a normal BOM for exactly that valve from the master.

    Odoo reads the product of a BOM line in more than eighty places (cost, stock,
    subcontracting, reports). With normal BOMs all of them work unchanged.
    """

    _inherit = "mrp.bom"

    dm_part_ids = fields.One2many("dm.bom.part", "bom_id", "Automatic Parts", copy=True)
    dm_is_master = fields.Boolean(compute="_compute_dm_is_master", store=True)
    dm_master_id = fields.Many2one(
        "mrp.bom", "Made From", readonly=True, copy=False, index="btree_not_null", ondelete="cascade"
    )
    dm_pressure = fields.Float(
        "Set Pressure of Stock Valves", digits=(16, 2),
        help="In kg/cm2. A valve for stock has no customer yet, so it gets the spring for this pressure.",
    )
    dm_problem_count = fields.Integer(compute="_compute_dm_problem_count")

    @api.depends("dm_part_ids")
    def _compute_dm_is_master(self):
        for bom in self:
            bom.dm_is_master = bool(bom.dm_part_ids)

    @api.depends("dm_part_ids.problem")
    def _compute_dm_problem_count(self):
        for bom in self:
            bom.dm_problem_count = len(bom.dm_part_ids.filtered("problem"))

    @api.constrains("dm_part_ids", "product_id", "type")
    def _check_dm_master(self):
        for bom in self.filtered("dm_part_ids"):
            if bom.product_id:
                raise ValidationError(self.env._("Automatic parts need a BOM without a Product Variant."))
            if bom.type == "phantom":
                raise ValidationError(self.env._("A kit cannot use automatic parts."))

    # ------------------------------------------------------------
    # From master to the BOM of one valve
    # ------------------------------------------------------------

    def _dm_resolve(self, combination):
        """Return ([(part, variant)], [problem]) for the values of one valve."""
        self.ensure_one()
        found, problems = [], []
        for part in self.dm_part_ids:
            if not part._applies_to(combination):
                continue
            variant, problem = part._find_variant(combination)
            if problem:
                problems.append(problem)
            else:
                found.append((part, variant))
        return found, problems

    def _dm_raise_problems(self, valve, problems):
        raise UserError(self.env._(
            "Odoo cannot select all the parts of %(valve)s:\n\n%(problems)s\n\n"
            "Complete the Automatic Parts of the bill of materials.",
            valve=valve.display_name, problems="\n".join(f"- {p}" for p in problems)))

    def _dm_variant_bom(self, valve, raise_problems=False):
        """The normal BOM of ``valve``. Empty if the master has no answer for a part."""
        self.ensure_one()
        master = self.sudo()
        bom = master.search([("dm_master_id", "=", master.id), ("product_id", "=", valve.id)], limit=1)
        if bom:
            return bom.with_env(self.env)
        found, problems = master._dm_resolve(valve.sudo().product_template_attribute_value_ids)
        if problems:
            if raise_problems:
                self._dm_raise_problems(valve, problems)
            return self.browse()
        generator = master.with_context(
            **{GENERATE: True}, tracking_disable=True, mail_create_nolog=True, mail_create_nosubscribe=True)
        values = generator.copy_data()[0]
        for name in ("dm_part_ids", "bom_line_ids", "byproduct_ids", "operation_ids"):
            values.pop(name, None)
        bom = generator.create({
            **values, "product_id": valve.id, "dm_master_id": master.id, "active": True, "code": master.code,
        })
        operations = {}
        for operation in generator.operation_ids.filtered(lambda o: not o._skip_operation_line(valve)):
            operations[operation] = operation.copy({
                "bom_id": bom.id, "name": operation.name, "bom_product_template_attribute_value_ids": False,
            })
        for operation, new in operations.items():
            new.blocked_by_operation_ids = [
                Command.link(operations[o].id) for o in operation.blocked_by_operation_ids if o in operations
            ]

        def operation_id(record):
            return operations[record.operation_id].id if record.operation_id in operations else False

        lines = [{
            "sequence": part.sequence,
            "product_id": variant.id,
            "product_qty": part._quantity(valve.sudo().product_template_attribute_value_ids),
            "uom_id": part.uom_id.id,
            "operation_id": operation_id(part),
        } for part, variant in found]
        # Parts that need no selection can stay normal lines of the master.
        for line in generator.bom_line_ids.filtered(lambda l: not l._skip_bom_line(valve)):
            lines.append({
                **line.copy_data()[0],
                "operation_id": operation_id(line), "bom_product_template_attribute_value_ids": False,
            })
        byproducts = [{
            **line.copy_data()[0],
            "operation_id": operation_id(line), "bom_product_template_attribute_value_ids": False,
        } for line in generator.byproduct_ids.filtered(lambda b: not b._skip_byproduct_line(valve))]
        for values in lines + byproducts:
            values.pop("bom_id", None)
        bom.write({
            "bom_line_ids": [Command.create(v) for v in lines],
            "byproduct_ids": [Command.create(v) for v in byproducts],
        })
        return bom.with_env(self.env)

    def _dm_forget_variant_boms(self):
        """The master changed. Make the BOMs of the valves again when needed.

        A BOM that an order used stays in the archive, so the order still shows
        what it was built from.
        """
        if self.env.context.get(GENERATE) or not self:
            return
        boms = self.env["mrp.bom"].sudo().search([("dm_master_id", "in", self.ids)])
        if not boms:
            return
        boms = boms.with_context(**{GENERATE: True}, tracking_disable=True)
        orders = self.env["mrp.production"].sudo().search([("bom_id", "in", boms.ids)])
        orders.filtered(lambda o: o.state not in ("done", "cancel")).is_outdated_bom = True
        used = orders.bom_id
        used.with_context(**{GENERATE: True}, tracking_disable=True).write({"active": False})
        (boms - used).unlink()

    @api.model
    def _dm_pressure_parts(self, valve, pressure):
        """The parts of ``valve`` that depend on the set pressure, such as the spring.

        Return [(part, stock variant, variant for ``pressure``, problem)].
        """
        bom = self._bom_find(valve)[valve].sudo()
        master = bom.dm_master_id or bom
        combination = valve.sudo().product_template_attribute_value_ids
        result = []
        for part in master.dm_part_ids.filtered(lambda p: p.rule_ids.table_id.filtered("by_pressure")):
            if part._applies_to(combination):
                stock, _problem = part._find_variant(combination)
                needed, problem = part._find_variant(combination, pressure)
                result.append((part, stock, needed, problem))
        return result

    # ------------------------------------------------------------
    # Standard searches
    # ------------------------------------------------------------

    @api.model
    def _bom_find(self, products, picking_type=None, company_id=False, bom_type=False):
        result = super()._bom_find(products, picking_type=picking_type, company_id=company_id, bom_type=bom_type)
        for product, bom in list(result.items()):
            if bom.dm_is_master:
                # Without an answer the master stays, and an order from it says what is missing.
                result[product] = bom._dm_variant_bom(product) or bom
        return result

    def _bom_subcontract_find(self, product, picking_type=None, company_id=False, bom_type="subcontract", subcontractor=False):
        bom = super()._bom_subcontract_find(
            product, picking_type=picking_type, company_id=company_id, bom_type=bom_type, subcontractor=subcontractor)
        return bom._dm_variant_bom(product, raise_problems=True) if bom.dm_is_master else bom

    def explode(self, product, quantity, picking_type=False, never_attribute_values=False):
        bom = self
        if self.dm_is_master and product._name == "product.product":
            bom = self._dm_variant_bom(product, raise_problems=True)
        return super(MrpBom, bom).explode(
            product, quantity, picking_type=picking_type, never_attribute_values=never_attribute_values)

    # ------------------------------------------------------------
    # Changes
    # ------------------------------------------------------------

    def _dm_check_not_generated(self):
        if not self.env.context.get(GENERATE) and self.sudo().filtered("dm_master_id"):
            raise UserError(self.env._(
                "Odoo made this bill of materials from a master. Change the master instead: %s",
                self.sudo().dm_master_id[:1].display_name))

    def write(self, vals):
        content = {name for name in vals if not name.startswith(("message_", "activity_", "dm_is_master"))}
        # Odoo archives the BOM of a valve together with the valve.
        if content - {"active"}:
            self._dm_check_not_generated()
        result = super().write(vals)
        if content:
            self._dm_forget_variant_boms()
        return result

    def unlink(self):
        self._dm_forget_variant_boms()
        return super().unlink()

    def action_dm_check(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Check One Valve"),
            "res_model": "dm.bom.check",
            "views": [(False, "form")],
            "target": "new",
            "context": {"default_bom_id": self.id},
        }

    def action_dm_open_master(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": "mrp.bom",
            "res_id": self.dm_master_id.id,
            "views": [(False, "form")],
        }


class MrpBomLine(models.Model):
    _inherit = "mrp.bom.line"

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines.bom_id._dm_check_not_generated()
        lines.bom_id._dm_forget_variant_boms()
        return lines

    def write(self, vals):
        self.bom_id._dm_check_not_generated()
        result = super().write(vals)
        self.bom_id._dm_forget_variant_boms()
        return result

    def unlink(self):
        boms = self.bom_id
        boms._dm_check_not_generated()
        result = super().unlink()
        boms._dm_forget_variant_boms()
        return result


class MrpBomByproduct(models.Model):
    _inherit = "mrp.bom.byproduct"

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines.bom_id._dm_forget_variant_boms()
        return lines

    def write(self, vals):
        result = super().write(vals)
        self.bom_id._dm_forget_variant_boms()
        return result

    def unlink(self):
        boms = self.bom_id
        result = super().unlink()
        boms._dm_forget_variant_boms()
        return result


class MrpRoutingWorkcenter(models.Model):
    _inherit = "mrp.routing.workcenter"

    @api.model_create_multi
    def create(self, vals_list):
        operations = super().create(vals_list)
        operations.bom_id._dm_forget_variant_boms()
        return operations

    def write(self, vals):
        result = super().write(vals)
        self.bom_id._dm_forget_variant_boms()
        return result

    def unlink(self):
        boms = self.bom_id
        result = super().unlink()
        boms._dm_forget_variant_boms()
        return result
