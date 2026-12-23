from odoo import api, fields, models


class ProductSupplierinfo(models.Model):
    _inherit = "product.supplierinfo"

    dm_by_weight = fields.Boolean(related="product_tmpl_id.dm_priced_by_weight", string="By Weight")
    dm_price_per_kg = fields.Float(
        string="Price / kg", digits="Product Price",
        help="For products bought by weight: the vendor's rate per kg. "
        "The unit price becomes Price / kg x the product's weight per piece (Inventory tab).",
    )
    dm_weight_per_piece = fields.Float(
        string="Est. kg / pc", digits="Stock Weight", compute="_compute_dm_weight_per_piece",
        help="The product's Weight from its Inventory tab.",
    )
    # Unit price per piece = rate per kg x weight per piece, for by-weight products.
    price = fields.Float(compute="_compute_dm_price", store=True, readonly=False, precompute=True)

    @api.model_create_multi
    def create(self, vals_list):
        # Odoo's default price (0.0) arrives with the values and would win over the compute.
        records = super().create(vals_list)
        records.filtered(lambda r: r.dm_by_weight and r.dm_price_per_kg)._compute_dm_price()
        return records

    @api.depends("product_id.weight", "product_tmpl_id.weight")
    def _compute_dm_weight_per_piece(self):
        for info in self:
            info.dm_weight_per_piece = (info.product_id or info.product_tmpl_id).weight

    @api.depends("dm_price_per_kg", "dm_by_weight", "product_id.weight", "product_tmpl_id.weight")
    def _compute_dm_price(self):
        for info in self:
            if info.dm_by_weight and info.dm_price_per_kg:
                info.price = info.dm_price_per_kg * (info.product_id or info.product_tmpl_id).weight
            else:
                info.price = info.price or 0.0
