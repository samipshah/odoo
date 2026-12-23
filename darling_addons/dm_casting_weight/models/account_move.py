from odoo import _, api, models
from odoo.exceptions import UserError


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    @api.depends("product_id", "purchase_line_id")
    def _compute_allowed_uom_ids(self):
        super()._compute_allowed_uom_ids()
        kg = self.env.ref("uom.product_uom_kgm")
        for line in self:
            if line.purchase_line_id.dm_by_weight or line.product_id.dm_priced_by_weight:
                line.allowed_uom_ids |= kg


class AccountMove(models.Model):
    _inherit = "account.move"

    def _post(self, soft=True):
        self._dm_check_weight_billing()
        return super()._post(soft=soft)

    def _dm_check_weight_billing(self):
        """Release for payment only when billed kg is backed by GRN weight."""
        kg = self.env.ref("uom.product_uom_kgm")
        problems = []
        bills = self.filtered(lambda m: m.move_type == "in_invoice")
        for po_line in bills.invoice_line_ids.purchase_line_id.filtered("dm_by_weight"):
            lines_here = bills.invoice_line_ids.filtered(lambda l: l.purchase_line_id == po_line)
            label = f"{po_line.order_id.name} - {po_line.product_id.display_name}"
            if any(l.product_uom_id != kg for l in lines_here):
                problems.append(_("%s: bill this line in kg (it is priced by weight).", label))
                continue
            if po_line.dm_received_weight <= 0:
                problems.append(_("%s: no weight has been recorded on the GRN yet.", label))
                continue
            posted = po_line.invoice_lines.filtered(
                lambda l: l.move_id.state == "posted" or l.move_id in bills)
            billed = po_line._dm_billed_kg(posted)
            if kg.compare(billed, po_line.dm_received_weight) > 0:
                problems.append(_(
                    "%(line)s: billing %(billed)s kg but only %(received)s kg was received on the GRN.",
                    line=label, billed=round(billed, 3), received=round(po_line.dm_received_weight, 3)))
        if problems:
            raise UserError(_("This bill can't be posted yet:\n%s", "\n".join(problems)))
