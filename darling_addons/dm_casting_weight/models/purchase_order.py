from odoo import _, models
from odoo.exceptions import UserError


class PurchaseOrder(models.Model):
    _inherit = "purchase.order"

    def button_confirm(self):
        """Rate / kg always comes from the vendor's Price / kg on the product."""
        missing = []
        for line in self.order_line.filtered(lambda l: l.dm_by_weight and not l.display_type and not l.invoice_lines):
            rate = line._dm_vendor_rate()
            if not rate:
                missing.append(f"{line.order_id.name}: {line.product_id.display_name}")
            elif rate != line.dm_rate_per_kg:
                line.dm_rate_per_kg = rate  # vendor price changed since the line was made
        if missing:
            raise UserError(_(
                "These products are bought by weight but the vendor has no Price / kg. "
                "Add it on the product's Purchase tab, then confirm again:\n%s", "\n".join(missing)))
        return super().button_confirm()
