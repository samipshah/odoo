from odoo import api, models


class ReportBomStructure(models.AbstractModel):
    _inherit = "report.mrp.report_bom_structure"

    @api.model
    def _get_report_data(self, bom_id, searchQty=0, searchVariant=False):
        """Open the overview on a valve that has all its parts, if there is one."""
        bom = self.env["mrp.bom"].browse(bom_id)
        if bom.dm_is_master and not searchVariant:
            variants = bom.product_tmpl_id.product_variant_ids
            complete = next((v for v in variants[:200] if not bom.sudo()._dm_resolve(v.product_template_attribute_value_ids)[1]), variants[:1])
            searchVariant = complete.id
        return super()._get_report_data(bom_id, searchQty=searchQty, searchVariant=searchVariant)

    @api.model
    def _get_bom_data(self, bom, warehouse, product=False, *args, **kwargs):
        if bom.dm_is_master and product:
            bom = bom._dm_variant_bom(product, raise_problems=True)
        return super()._get_bom_data(bom, warehouse, product, *args, **kwargs)
