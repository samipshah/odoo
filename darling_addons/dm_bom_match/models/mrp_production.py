from odoo import api, models


class MrpProduction(models.Model):
    _inherit = "mrp.production"

    @api.onchange("bom_id")
    def _onchange_dm_master(self):
        if self.bom_id.dm_is_master and self.product_id:
            self.bom_id = self.bom_id._dm_variant_bom(self.product_id._origin, raise_problems=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            bom = self.env["mrp.bom"].browse(vals.get("bom_id"))
            product = self.env["product.product"].browse(vals.get("product_id"))
            if bom.dm_is_master and product:
                vals["bom_id"] = bom._dm_variant_bom(product, raise_problems=True).id
        return super().create(vals_list)

    def action_update_bom(self):
        """After a change of the master, continue with the new BOM of the valve."""
        for order in self:
            old = order.bom_id
            if old.dm_master_id and not old.active and old.dm_master_id.active:
                order._link_bom(old.dm_master_id._dm_variant_bom(order.product_id, raise_problems=True))
        return super().action_update_bom()
