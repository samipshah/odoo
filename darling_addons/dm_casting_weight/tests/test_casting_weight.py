from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import Form, TransactionCase, tagged


@tagged("post_install", "-at_install", "dm_casting_weight")
class TestCastingWeight(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.kg = cls.env.ref("uom.product_uom_kgm")
        cls.vendor = cls.env["res.partner"].create({"name": "Test Foundry"})
        cls.casting = cls.env["product.product"].create({
            "name": "Test Body Casting", "is_storable": True, "dm_priced_by_weight": True,
            "weight": 20.0, "purchase_method": "receive",
        })
        cls.bolt = cls.env["product.product"].create({"name": "Test Bolt", "is_storable": True, "purchase_method": "receive"})
        cls.vendor_price = cls.env["product.supplierinfo"].create({
            "partner_id": cls.vendor.id, "product_tmpl_id": cls.casting.product_tmpl_id.id, "dm_price_per_kg": 300.0,
        })

    def _po(self, qty=10, rate=300.0):
        self.vendor_price.dm_price_per_kg = rate
        po = self.env["purchase.order"].create({
            "partner_id": self.vendor.id,
            "order_line": [
                Command.create({"product_id": self.casting.id, "product_qty": qty}),
                Command.create({"product_id": self.bolt.id, "product_qty": 5, "price_unit": 10.0}),
            ],
        })
        po.button_confirm()
        return po

    def _receive(self, po, qty, kg, backorder=True):
        picking = po.picking_ids.filtered(lambda p: p.state not in ("done", "cancel"))
        move = picking.move_ids.filtered(lambda m: m.product_id == self.casting)
        move.quantity = qty
        move.picked = True
        picking.move_ids.filtered(lambda m: m.product_id == self.bolt).write({"quantity": 0})
        move.dm_weight = kg
        res = picking.button_validate()
        if isinstance(res, dict):
            wiz = self.env[res["res_model"]].with_context(res["context"]).browse(res.get("res_id")) or \
                Form.from_action(self.env, res).save()
            wiz.process() if backorder else wiz.process_cancel_backorder()
        return picking

    def _bill(self, po):
        po.action_create_invoice()
        return po.invoice_ids.filtered(lambda b: b.state == "draft")[-1:]

    def test_po_estimate(self):
        po = self._po()
        line = po.order_line.filtered("dm_by_weight")
        self.assertEqual(line.dm_est_weight, 200.0)
        self.assertAlmostEqual(line.price_subtotal, 60000.0)  # 200 kg x 300
        self.assertFalse(po.order_line.filtered(lambda l: l.product_id == self.bolt).dm_by_weight)

    def test_grn_requires_weight(self):
        po = self._po()
        picking = po.picking_ids
        move = picking.move_ids.filtered(lambda m: m.product_id == self.casting)
        move.quantity = 6
        move.picked = True
        with self.assertRaises(UserError):
            picking.button_validate()

    def test_bill_on_grn_weight_and_release(self):
        po = self._po()
        line = po.order_line.filtered("dm_by_weight")
        self._receive(po, 6, 130.5)
        self.assertEqual(line.qty_received, 6)
        self.assertAlmostEqual(line.dm_received_weight, 130.5)
        bill = self._bill(po)
        bl = bill.invoice_line_ids.filtered(lambda l: l.purchase_line_id == line)
        self.assertEqual(bl.product_uom_id, self.kg)
        self.assertAlmostEqual(bl.quantity, 130.5)
        self.assertAlmostEqual(bl.price_subtotal, 39150.0)
        # accounts cannot bill more kg than the GRN recorded
        bl.quantity = 140
        bill.invoice_date = bill.date
        with self.assertRaises(UserError):
            bill.action_post()
        bl.quantity = 130.5
        bill.action_post()
        self.assertAlmostEqual(line.dm_billed_weight, 130.5)
        self.assertAlmostEqual(line.qty_invoiced, 6)
        # second delivery, 4 pieces at 85 kg, bills only the new 85 kg
        self._receive(po, 4, 85.0)
        bill2 = self._bill(po)
        bl2 = bill2.invoice_line_ids.filtered(lambda l: l.purchase_line_id == line)
        self.assertAlmostEqual(bl2.quantity, 85.0)
        bill2.invoice_date = bill2.date
        bill2.action_post()
        self.assertAlmostEqual(line.qty_invoiced, 10)
        self.assertAlmostEqual(line.dm_billed_weight, 215.5)

    def test_bill_blocked_without_grn_weight(self):
        po = self._po()
        line = po.order_line.filtered("dm_by_weight")
        bill = self.env["account.move"].create({
            "move_type": "in_invoice", "partner_id": self.vendor.id, "invoice_date": "2026-12-01",
            "invoice_line_ids": [Command.create({
                "product_id": self.casting.id, "purchase_line_id": line.id, "quantity": 50,
                "product_uom_id": self.kg.id, "price_unit": 300})],
        })
        with self.assertRaises(UserError):
            bill.action_post()

    def test_return_reduces_weight(self):
        po = self._po()
        line = po.order_line.filtered("dm_by_weight")
        picking = self._receive(po, 6, 130.5)
        ret = picking._create_return()
        ret.move_ids.filtered(lambda m: m.product_id != self.casting).unlink()
        ret.move_ids.product_uom_qty = 1
        ret.action_assign()
        rmove = ret.move_ids.filtered(lambda m: m.product_id == self.casting)
        rmove.quantity = 1
        rmove.picked = True
        with self.assertRaises(UserError):
            ret.button_validate()
        rmove.dm_weight = 21.0
        ret.button_validate()
        self.assertAlmostEqual(line.dm_received_weight, 109.5)
        self.assertEqual(line.qty_received, 5)

    def test_vendor_price_per_kg(self):
        info = self.vendor_price
        self.assertAlmostEqual(info.price, 6000.0)  # 300/kg x 20 kg per piece
        self.assertEqual(info.dm_weight_per_piece, 20.0)
        po = self.env["purchase.order"].create({
            "partner_id": self.vendor.id,
            "order_line": [Command.create({"product_id": self.casting.id, "product_qty": 10})],
        })
        line = po.order_line
        self.assertAlmostEqual(line.dm_rate_per_kg, 300.0)
        self.assertEqual(line.dm_est_weight, 200.0)
        self.assertAlmostEqual(line.price_unit, 6000.0)
        self.assertAlmostEqual(line.price_subtotal, 60000.0)
        # weight change on the product reprices the vendor line
        self.casting.weight = 25.0
        self.assertAlmostEqual(info.price, 7500.0)
        # a normal product's vendor price is untouched
        bolt_info = self.env["product.supplierinfo"].create({
            "partner_id": self.vendor.id, "product_tmpl_id": self.bolt.product_tmpl_id.id, "price": 12.0})
        self.assertAlmostEqual(bolt_info.price, 12.0)

    def test_rate_comes_from_vendor_only(self):
        po = self.env["purchase.order"].create({
            "partner_id": self.vendor.id,
            "order_line": [Command.create({"product_id": self.casting.id, "product_qty": 10})],
        })
        line = po.order_line
        line.dm_rate_per_kg = 999.0          # a manual rate is not kept
        self.vendor_price.dm_price_per_kg = 310.0
        po.button_confirm()
        self.assertAlmostEqual(line.dm_rate_per_kg, 310.0)
        self.assertAlmostEqual(line.price_subtotal, 62000.0)  # 200 kg x 310

    def test_confirm_blocked_without_vendor_price(self):
        other = self.env["res.partner"].create({"name": "Foundry Without Price"})
        po = self.env["purchase.order"].create({
            "partner_id": other.id,
            "order_line": [Command.create({"product_id": self.casting.id, "product_qty": 4})],
        })
        self.assertEqual(po.order_line.dm_rate_per_kg, 0.0)
        with self.assertRaisesRegex(UserError, "Price / kg"):
            po.button_confirm()

    def test_grn_weight_tolerance_default_20(self):
        po = self._po(qty=10)               # 20 kg/pc -> 200 kg expected for 10 pcs
        self.assertEqual(self.casting.dm_weight_tol_minus, 20.0)
        self.assertEqual(self.casting.dm_weight_tol_plus, 20.0)
        move = po.picking_ids.move_ids.filtered(lambda m: m.product_id == self.casting)
        move.quantity = 10
        self.assertAlmostEqual(move.dm_expected_weight, 200.0)
        with self.assertRaisesRegex(UserError, "tolerance"):
            self._receive(po, 10, 241.0)    # > 240 (+20%)
        with self.assertRaisesRegex(UserError, "tolerance"):
            self._receive(po, 10, 159.0)    # < 160 (-20%)
        self._receive(po, 10, 240.0)        # exactly +20% is allowed
        self.assertAlmostEqual(po.order_line.filtered("dm_by_weight").dm_received_weight, 240.0)

    def test_grn_weight_tolerance_per_product(self):
        self.casting.write({"dm_weight_tol_minus": 0.0, "dm_weight_tol_plus": 5.0})
        po = self._po(qty=4)                # 80 kg expected
        with self.assertRaisesRegex(UserError, "tolerance"):
            self._receive(po, 4, 79.0)      # nothing below expected allowed
        with self.assertRaisesRegex(UserError, "tolerance"):
            self._receive(po, 4, 85.0)      # > 84 (+5%)
        self._receive(po, 4, 84.0)

    def test_grn_tolerance_uses_po_estimate_and_skips_without_weight(self):
        po = self._po(qty=10)
        line = po.order_line.filtered("dm_by_weight")
        line.dm_est_weight = 250.0          # buyer's own estimate: 25 kg/pc
        self._receive(po, 10, 290.0, backorder=False)   # within 250 +20% = 300
        nowt = self.env["product.product"].create({
            "name": "Casting without weight", "is_storable": True, "dm_priced_by_weight": True,
            "purchase_method": "receive"})
        self.env["product.supplierinfo"].create({
            "partner_id": self.vendor.id, "product_tmpl_id": nowt.product_tmpl_id.id, "dm_price_per_kg": 100.0})
        po2 = self.env["purchase.order"].create({
            "partner_id": self.vendor.id,
            "order_line": [Command.create({"product_id": nowt.id, "product_qty": 2})]})
        po2.button_confirm()
        mv = po2.picking_ids.move_ids
        mv.write({"quantity": 2, "picked": True, "dm_weight": 999.0})
        po2.picking_ids.button_validate()   # no expected weight -> no tolerance check
        self.assertEqual(mv.state, "done")

    def test_po_pdf_shows_weight_not_unit_price(self):
        self.vendor_price.dm_price_per_kg = 300.0
        po = self.env["purchase.order"].create({
            "partner_id": self.vendor.id,
            "order_line": [Command.create({"product_id": self.casting.id, "product_qty": 10})],
        })
        html = self.env["ir.actions.report"]._render_qweb_html(
            "purchase.report_purchaseorder", po.ids)[0].decode()
        self.assertIn("Kg / unit", html)
        self.assertIn("Rate / kg", html)
        self.assertNotIn("Unit Price", html)      # every line is by weight: no unit price column
        self.assertAlmostEqual(po.order_line.dm_weight_per_unit, 20.0)
        # mixed order keeps Unit Price for the normal item
        po.order_line = [Command.create({"product_id": self.bolt.id, "product_qty": 5, "price_unit": 10.0})]
        html = self.env["ir.actions.report"]._render_qweb_html(
            "purchase.report_purchaseorder", po.ids)[0].decode()
        self.assertIn("Unit Price", html)
        self.assertIn("Rate / kg", html)
