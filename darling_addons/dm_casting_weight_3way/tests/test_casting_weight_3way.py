from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.dm_casting_weight.tests.test_casting_weight import TestCastingWeight as Base


@tagged("post_install", "-at_install", "dm_casting_weight_3way")
class TestCastingWeight3Way(Base):
    # only the tests below: the inherited ones already run with dm_casting_weight

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.write({
            "om_3way_enabled": True, "om_3way_payment_policy": "block",
            "om_3way_price_tol_percent": 0.0, "om_3way_price_tol_amount": 0.0, "om_3way_qty_tol_percent": 0.0,
        })

    def _received_bill(self, kg=220.0):
        po = self._po()  # 10 pcs x 20 kg = 200 kg estimated, 300 / kg
        self._receive(po, 10, kg)
        bill = self._bill(po)
        bill.invoice_date = "2026-12-01"
        return bill, bill.invoice_line_ids.filtered("purchase_line_id.dm_by_weight")

    def test_3way_matched_in_kg(self):
        bill, line = self._received_bill()
        self.assertEqual(line.om_match_state, "matched")
        self.assertEqual(line.om_po_uom_id, self.kg)
        self.assertAlmostEqual(line.om_received_qty, 220.0)
        self.assertAlmostEqual(line.om_billed_qty, 220.0)
        self.assertAlmostEqual(line.om_po_price_unit, 300.0)
        bill.action_post()
        self.assertEqual(bill.om_release_state, "yes")
        bill._om_check_payment_allowed()

    def test_3way_rate_above_po(self):
        bill, line = self._received_bill()
        line.price_unit = 310.0
        self.assertEqual(line.om_match_state, "price")
        self.assertEqual(bill.om_release_state, "exception")
        with self.assertRaises(UserError):
            bill._om_check_payment_allowed()

    def test_3way_more_kg_than_grn(self):
        bill, line = self._received_bill(190.0)
        line.quantity = 195.0  # within the 200 kg estimate, above the 190 kg received
        self.assertEqual(line.om_match_state, "waiting")
        self.assertEqual(bill.om_release_state, "no")
        line.quantity = 230.0
        self.assertEqual(line.om_match_state, "qty")

    def test_3way_piece_lines_unchanged(self):
        po = self._po()
        picking = po.picking_ids
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty
            move.picked = True
            if move.product_id == self.casting:
                move.dm_weight = 200.0
        picking.button_validate()
        bill = self._bill(po)
        bolt = bill.invoice_line_ids.filtered(lambda l: l.product_id == self.bolt)
        self.assertEqual(bolt.om_match_state, "matched")
        self.assertEqual(bolt.om_po_uom_id, bolt.purchase_line_id.uom_id)
        bolt.price_unit = 12.0
        self.assertEqual(bolt.om_match_state, "price")
