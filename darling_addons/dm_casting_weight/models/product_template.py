from odoo import fields, models


class ProductTemplate(models.Model):
    _inherit = "product.template"

    dm_priced_by_weight = fields.Boolean(
        string="Bought by Weight",
        help="Castings and similar items: ordered in pieces at a rate per kg. "
        "The weight is recorded on the receipt (GRN) and the vendor is paid "
        "for that weight. Set the product's Weight to its usual weight per piece "
        "so purchase orders can show an estimate.",
    )
