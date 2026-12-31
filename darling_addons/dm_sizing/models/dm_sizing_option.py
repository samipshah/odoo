from odoo import api, fields, models


class DmSizingOption(models.Model):
    """How the sizing software and the Odoo product name the same option."""
    _name = "dm.sizing.option"
    _description = "Sizing Option Name"
    _order = "role, sequence, id"

    product_tmpl_id = fields.Many2one("product.template", "Product", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    role = fields.Selection([
        ("size", "Valve Size"), ("orifice", "Orifice"), ("class", "Class"), ("body", "Body Material"),
        ("trim", "Nozzle Material"), ("model", "Model"), ("standard", "IBR"), ("fluid", "Fluid"),
    ], "Option", required=True)
    code = fields.Char("Name in the Sizing Software", required=True)
    value_id = fields.Many2one("product.attribute.value", "Value in Odoo", required=True, ondelete="cascade")

    _code_unique = models.Constraint("unique(product_tmpl_id, role, code)", "This name is in the list two times.")

    @api.model
    def _clean(self, code):
        return "".join((code or "").lower().split())

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            vals["code"] = self._clean(vals.get("code"))
        return super().create(vals_list)

    def write(self, vals):
        if "code" in vals:
            vals = {**vals, "code": self._clean(vals["code"])}
        return super().write(vals)


class ProductTemplate(models.Model):
    _inherit = "product.template"

    dm_sizing_type = fields.Selection(
        [("SRV", "Safety Relief Valve"), ("TRV", "Thermal Relief Valve")], "Product for Sizing", copy=False,
        help="A sized valve of this type goes on the quotation as this product.")
    dm_sizing_option_ids = fields.One2many("dm.sizing.option", "product_tmpl_id", "Option Names")
