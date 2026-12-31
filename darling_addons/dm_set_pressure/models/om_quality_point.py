from odoo import api, fields, models
from odoo.exceptions import ValidationError


class OmQualityPoint(models.Model):
    _inherit = "om.quality.point"

    dm_attribute_id = fields.Many2one(
        "product.attribute", "Target From the Quotation", ondelete="restrict", tracking=True,
        help="The target is the value of this attribute that the salesperson typed in the quotation, "
             "for example Set Pressure. The check has one line for each valve.",
    )
    dm_tolerance = fields.Float("Tolerance (%)", default=3.0, tracking=True)

    @api.constrains("dm_attribute_id", "dm_tolerance", "test_type", "point_type")
    def _check_dm_attribute(self):
        for point in self.filtered("dm_attribute_id"):
            if point.test_type != "measure" or point.point_type != "picking":
                raise ValidationError(self.env._("A target from the quotation needs the test Measure on Transfers."))
            if point.dm_tolerance <= 0:
                raise ValidationError(self.env._("The tolerance must be more than 0%."))

    def _filter_product(self, product, partner=None):
        """A product without the attribute, such as a spare part, has no set pressure."""
        return super()._filter_product(product, partner).filtered(
            lambda point: not point.dm_attribute_id
            or point.dm_attribute_id in product.product_tmpl_id.attribute_line_ids.attribute_id
        )
