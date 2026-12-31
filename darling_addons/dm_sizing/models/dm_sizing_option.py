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
        ("bonnet", "Bonnet Type"), ("cap", "Cap Type"), ("lever", "Lever"), ("design", "Design Type"),
        ("mat_bonnet", "Bonnet Material"), ("mat_cap", "Cap Material"), ("mat_disc", "Disc Material"),
        ("mat_guide", "Guide Material"), ("mat_gasket", "Gasket Material"), ("mat_spring", "Spring Material"),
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


class ProductProduct(models.Model):
    _inherit = "product.product"

    @api.model_create_multi
    def create(self, vals_list):
        products = super().create(vals_list)
        products._dm_set_drawing()
        return products

    def _dm_set_drawing(self):
        """Give each valve the drawing of its own datasheet. An open and a closed bonnet must not look the same."""
        for product in self.filtered("product_tmpl_id.dm_sizing_type"):
            values = product.product_template_attribute_value_ids.product_attribute_value_id
            codes = {o.role: o.code for o in product.product_tmpl_id.sudo().dm_sizing_option_ids if o.value_id in values}
            image = self.env["dm.sizing.api"]._drawing(product.product_tmpl_id.dm_sizing_type, codes.get("bonnet"), codes.get("model"))
            if image and not product.image_variant_1920:
                product.sudo().image_variant_1920 = image
