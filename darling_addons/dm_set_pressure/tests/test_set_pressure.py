from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestSetPressure(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.warehouse = cls.env["stock.warehouse"].search([("company_id", "=", cls.env.company.id)], limit=1)
        cls.env["om.quality.point"].search([]).active = False
        cls.attribute = cls.env["product.attribute"].create({
            "name": "T Pressure", "create_variant": "always",
            "value_ids": [Command.create({"name": "kg/cm2G", "is_custom": True})]})
        cls.valve = cls.env["product.template"].create({
            "name": "Valve", "type": "consu", "is_storable": True,
            "attribute_line_ids": [Command.create({
                "attribute_id": cls.attribute.id, "value_ids": cls.attribute.value_ids.ids})]}).product_variant_id
        cls.spare = cls.env["product.product"].create({"name": "Spare", "type": "consu"})
        cls.env["stock.quant"]._update_available_quantity(cls.valve, cls.warehouse.lot_stock_id, 10)
        cls.point = cls.env["om.quality.point"].create({
            "name": "Set pressure", "point_type": "picking", "picking_type_ids": cls.warehouse.out_type_id.ids,
            "test_type": "measure", "is_blocking": True, "dm_attribute_id": cls.attribute.id, "dm_tolerance": 3})

    def deliver(self, text, quantity=2, product=None):
        product = product or self.valve
        ptav = product.product_template_attribute_value_ids
        order = self.env["sale.order"].create({
            "partner_id": self.env["res.partner"].create({"name": "Customer"}).id,
            "order_line": [Command.create({
                "product_id": product.id, "product_uom_qty": quantity,
                "product_custom_attribute_value_ids": [Command.create({
                    "custom_product_template_attribute_value_id": ptav.id, "custom_value": text})] if ptav else []})]})
        order.action_confirm()
        order.picking_ids.action_assign()
        return order.picking_ids

    def record(self, check, *values):
        for line, value in zip(check.measure_line_ids, values):
            line.write({"value": value, "value_set": True})
        check.action_record_measures()

    def test_read_target(self):
        read = self.env["om.quality.check"]._dm_read_target
        for text in ("10.5", " 10.5 Kg/cm2 G", "10.5 kg/cm2G"):
            self.assertEqual(read(text, "kg/cm2G"), 10.5, text)
        for text in ("", "10 bar", "10 / 12", "10,5", "-1", "T H x E 10.54", "10-12", "ten"):
            self.assertEqual(read(text, "kg/cm2G"), 0, text)

    def test_target_from_the_quotation(self):
        picking = self.deliver("10.5")
        check = picking.om_quality_check_ids
        self.assertEqual(len(check.measure_line_ids), 2)
        line = check.measure_line_ids[0]
        self.assertAlmostEqual(line.norm_target, 10.5)
        self.assertAlmostEqual(line.norm_min, 10.185)
        self.assertAlmostEqual(line.norm_max, 10.815)

    def test_delivery_waits_for_every_valve(self):
        picking = self.deliver("10.5")
        check = picking.om_quality_check_ids
        picking.button_validate()
        self.assertNotEqual(picking.state, "done")
        self.record(check, 10.4, 11.2)
        self.assertEqual(check.state, "failed")
        picking.button_validate()
        self.assertNotEqual(picking.state, "done")
        check.action_reset()
        self.record(check, 10.4, 10.6)
        self.assertEqual(check.state, "passed")
        picking.button_validate()
        self.assertEqual(picking.state, "done")

    def test_unclear_pressure(self):
        picking = self.deliver("10 bar", quantity=1)
        check = picking.om_quality_check_ids
        with self.assertRaisesRegex(UserError, "not clear"):
            self.record(check, 10)
        check.dm_target = 10.2
        self.record(check, 10.2)
        self.assertEqual(check.state, "passed")

    def test_more_valves_after_the_test(self):
        picking = self.deliver("10.5", quantity=3)
        picking.move_ids.quantity = 2
        check = picking.om_quality_check_ids
        check.om_quality_dialog_data(check.ids)
        self.assertEqual(len(check.measure_line_ids), 2)
        self.record(check, 10.5, 10.5)
        picking.move_ids.quantity = 3
        picking.button_validate()
        self.assertEqual(check.state, "todo")
        self.assertEqual(check.measure_line_ids.mapped("value_set"), [True, True, False])

    def test_spare_part_has_no_check(self):
        self.assertFalse(self.deliver("", product=self.spare).om_quality_check_ids)

    def spring_valve(self):
        """A stock valve with the spring for 10.54."""
        attribute = self.env["product.attribute"].create({
            "name": "T Spring", "value_ids": [Command.create({"name": v}) for v in ("G64", "G100")]})
        spring = self.env["product.template"].create({
            "name": "Spring", "type": "consu", "is_storable": True,
            "attribute_line_ids": [Command.create({"attribute_id": attribute.id, "value_ids": attribute.value_ids.ids})]})
        weak, usual = spring.product_variant_ids
        table = self.env["dm.bom.table"].create({
            "name": "Spring", "source_attribute_id": self.attribute.id, "target_attribute_id": attribute.id, "by_pressure": True,
            "line_ids": [Command.create({
                "source_value_ids": self.attribute.value_ids.ids, "target_value_id": v.id, "pressure_from": a, "pressure_to": b})
                for v, a, b in zip(attribute.value_ids, (5.71, 9.18), (7.24, 11.42))]})
        bom = self.env["mrp.bom"].create({
            "product_tmpl_id": self.valve.product_tmpl_id.id, "dm_pressure": 10.54,
            "dm_part_ids": [Command.create({"product_tmpl_id": spring.id})]})
        bom.dm_part_ids.rule_ids.write({"mode": "table", "table_id": table.id})
        for product in (weak, usual):
            self.env["stock.quant"]._update_available_quantity(product, self.warehouse.lot_stock_id, 10)
        return weak, usual

    def test_usual_spring_stays(self):
        weak, usual = self.spring_valve()
        picking = self.deliver("10.5")
        check = picking.om_quality_check_ids
        self.assertEqual(check.dm_spring_id, usual)
        self.assertIn(["Spring", "G100, no change"], check._dialog_values()["extra"])
        self.record(check, 10.5, 10.5)
        picking.button_validate()
        self.assertEqual((weak.qty_available, usual.qty_available), (10, 10))

    def test_other_spring_corrects_the_stock(self):
        weak, usual = self.spring_valve()
        picking = self.deliver("7")
        check = picking.om_quality_check_ids
        self.assertEqual((check.dm_stock_spring_id, check.dm_spring_id), (usual, weak))
        self.assertIn("CHANGE to G64", dict(check._dialog_values()["extra"])["Spring"])
        self.record(check, 7, 7)
        picking.button_validate()
        self.assertEqual(picking.state, "done")
        self.assertEqual((weak.qty_available, usual.qty_available), (8, 12))

    def test_assembler_selects_when_the_table_has_no_answer(self):
        weak, usual = self.spring_valve()
        picking = self.deliver("8", quantity=1)
        check = picking.om_quality_check_ids
        with self.assertRaisesRegex(UserError, "at 8 kg/cm2"):
            self.record(check, 8)
        check.dm_spring_id = usual
        self.record(check, 8)
        self.assertEqual(check.state, "passed")
