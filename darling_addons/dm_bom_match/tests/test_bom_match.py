from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command
from odoo.tests import Form, TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestBomMatch(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.attribute = {}
        cls.value = {}
        for name, values in {
            "Size": ["40x50", "40x80", "80x100"], "Material": ["WCB", "CF8M"],
            "Fluid": ["Steam", "Gas"], "Cap": ["Small", "Large"], "Trim": ["SS316", "SS410"],
        }.items():
            attribute = cls.env["product.attribute"].create({
                "name": f"T {name}", "create_variant": "always",
                "value_ids": [Command.create({"name": v}) for v in values]})
            cls.attribute[name] = attribute
            cls.value.update({v.name: v for v in attribute.value_ids})
        cls.valve = cls.template("Valve", Size=["40x50", "40x80", "80x100"], Material=["WCB", "CF8M"], Fluid=["Steam", "Gas"])
        cls.body = cls.template("Body", Size=["40x50", "40x80", "80x100"], Material=["WCB", "CF8M"])
        cls.cap = cls.template("Cap", Cap=["Small", "Large"], Material=["WCB", "CF8M"])
        cls.disc = cls.template("Disc", Size=["40x50", "40x80", "80x100"], Material=["CF8M"])
        cls.stem = cls.template("Stem", Size=["40x50", "40x80"], Trim=["SS316", "SS410"])
        cls.washer = cls.env["product.template"].create({"name": "Washer", "type": "consu"})
        cls.table = cls.env["dm.bom.table"].create({
            "name": "Cap size", "source_attribute_id": cls.attribute["Size"].id, "target_attribute_id": cls.attribute["Cap"].id,
            "line_ids": [
                Command.create({"source_value_ids": (cls.value["40x50"] + cls.value["40x80"]).ids, "target_value_id": cls.value["Small"].id}),
                Command.create({"source_value_ids": cls.value["80x100"].ids, "target_value_id": cls.value["Large"].id})]})
        cls.master = cls.env["mrp.bom"].create({
            "product_tmpl_id": cls.valve.id,
            "dm_part_ids": [Command.create({"product_tmpl_id": t.id}) for t in (cls.body, cls.cap, cls.disc, cls.washer)]})
        cls.part = {p.product_tmpl_id: p for p in cls.master.dm_part_ids}
        cls.rule(cls.cap, "Cap", mode="table", table_id=cls.table.id)

    @classmethod
    def template(cls, name, **attributes):
        return cls.env["product.template"].create({
            "name": name, "type": "consu", "is_storable": True,
            "attribute_line_ids": [Command.create({
                "attribute_id": cls.attribute[a].id, "value_ids": [cls.value[v].id for v in values]})
                for a, values in attributes.items()]})

    @classmethod
    def rule(cls, template, attribute, **values):
        cls.part[template].rule_ids.filtered(lambda r: r.attribute_id == cls.attribute[attribute]).write(values)

    def variant(self, template, *names):
        return template.product_variant_ids.filtered(
            lambda p: set(names) <= set(p.product_template_attribute_value_ids.mapped("name")))

    def order(self, *names):
        return self.env["mrp.production"].create({"product_id": self.variant(self.valve, *names).id, "product_qty": 2})

    def test_defaults(self):
        self.assertEqual(self.part[self.body].rule_ids.mapped("mode"), ["same", "same"])
        self.assertEqual(self.part[self.disc].rule_ids.mapped("mode"), ["same", "fixed"])
        self.assertFalse(self.master.dm_problem_count)

    def test_every_valve_gets_its_own_parts(self):
        for valve in self.valve.product_variant_ids:
            size, material, _fluid = valve.product_template_attribute_value_ids.mapped("name")
            order = self.env["mrp.production"].create({"product_id": valve.id})
            self.assertEqual(order.move_raw_ids.product_id, (
                self.variant(self.body, size, material)
                + self.variant(self.cap, "Large" if size == "80x100" else "Small", material)
                + self.variant(self.disc, size) + self.washer.product_variant_id))
            self.assertEqual(len(order.move_raw_ids), 4)
            self.assertEqual(order.bom_id.dm_master_id, self.master)

    def test_same_bom_again(self):
        self.assertEqual(self.order("40x50", "WCB", "Gas").bom_id, self.order("40x50", "WCB", "Gas").bom_id)

    def test_order_from_the_master_and_form(self):
        valve = self.variant(self.valve, "40x80", "WCB", "Gas")
        order = self.env["mrp.production"].create({"product_id": valve.id, "bom_id": self.master.id})
        self.assertEqual(order.bom_id.product_id, valve)
        form = Form(self.env["mrp.production"])
        form.product_id = valve
        order = form.save()
        order.action_confirm()
        self.assertEqual(order.state, "confirmed")
        self.assertIn(self.variant(self.body, "40x80", "WCB"), order.move_raw_ids.product_id)

    def test_missing_part_stops_the_order(self):
        part = self.env["dm.bom.part"].create({"bom_id": self.master.id, "product_tmpl_id": self.stem.id})
        self.assertIn("select a rule", part.problem)
        part.rule_ids.filtered(lambda r: r.mode == "todo" and r.attribute_id == self.attribute["Size"]).mode = "same"
        part.rule_ids.filtered(lambda r: r.attribute_id == self.attribute["Trim"]).write({"mode": "fixed", "value_id": self.value["SS316"].id})
        self.assertEqual(part.problem, "T Size: nothing for 80x100")
        self.assertIn(self.variant(self.stem, "40x50", "SS316"), self.order("40x50", "WCB", "Gas").move_raw_ids.product_id)
        with self.assertRaisesRegex(UserError, "Stem: no T Size for 80x100"):
            self.order("80x100", "WCB", "Gas")

    def test_only_for(self):
        self.part[self.washer].apply_value_ids = self.master.possible_product_template_attribute_value_ids.filtered(lambda v: v.name == "Steam")
        self.assertIn(self.washer.product_variant_id, self.order("40x50", "WCB", "Steam").move_raw_ids.product_id)
        self.assertNotIn(self.washer.product_variant_id, self.order("40x50", "WCB", "Gas").move_raw_ids.product_id)

    def test_change_of_the_master(self):
        order = self.order("40x50", "WCB", "Gas")
        order.action_confirm()
        old = order.bom_id
        self.part[self.disc].product_qty = 3
        self.assertFalse(old.active)
        self.assertEqual(order.move_raw_ids.filtered(lambda m: m.product_id.product_tmpl_id == self.disc).product_uom_qty, 2)
        self.assertTrue(order.is_outdated_bom)
        order.action_update_bom()
        self.assertNotEqual(order.bom_id, old)
        self.assertEqual(order.move_raw_ids.filtered(lambda m: m.product_id.product_tmpl_id == self.disc).product_uom_qty, 6)
        self.table.line_ids[0].target_value_id = self.value["Large"]
        self.assertIn(self.variant(self.cap, "Large", "WCB"), self.order("40x50", "WCB", "Steam").move_raw_ids.product_id)

    def test_generated_bom_is_protected(self):
        bom = self.order("40x50", "WCB", "Gas").bom_id
        with self.assertRaises(UserError):
            bom.product_qty = 5
        with self.assertRaises(UserError):
            bom.bom_line_ids[0].product_qty = 5

    def test_table_value_once(self):
        with self.assertRaises(ValidationError):
            self.table.line_ids[1].source_value_ids += self.value["40x50"]

    def test_quantity_from_the_table(self):
        def caps(*names):
            order = self.order(*names)
            return order.move_raw_ids.filtered(lambda m: m.product_id.product_tmpl_id == self.cap).product_uom_qty
        self.part[self.cap].product_qty = 3
        self.assertEqual(caps("40x50", "WCB", "Gas"), 6)
        self.table.line_ids[0].quantity = 4
        self.table.line_ids[1].quantity = 12
        self.assertEqual(caps("40x50", "WCB", "Gas"), 6, "The table does not give the quantity yet")
        self.table.with_quantity = True
        self.assertEqual(caps("40x50", "WCB", "Gas"), 8)
        self.assertEqual(caps("80x100", "WCB", "Gas"), 24)
        self.table.line_ids[1].quantity = 16
        self.assertEqual(caps("80x100", "WCB", "Gas"), 32)
        check = self.env["dm.bom.check"].create({"bom_id": self.master.id, "value_ids": self.master.possible_product_template_attribute_value_ids.filtered(lambda v: v.name == "80x100").ids})
        self.assertIn("16 Units", check.result)
        with self.assertRaises(ValidationError):
            self.table.line_ids[0].quantity = 0

    def test_two_levels_operations_and_overview(self):
        rough = self.template("Rough", Size=["40x50", "40x80", "80x100"], Material=["WCB", "CF8M"])
        self.env["mrp.bom"].create({"product_tmpl_id": self.body.id, "dm_part_ids": [Command.create({"product_tmpl_id": rough.id})]})
        center = self.env["mrp.workcenter"].create({"name": "Threading"})
        operation = self.env["mrp.routing.workcenter"].create({"name": "Threading", "bom_id": self.master.id, "workcenter_id": center.id})
        self.part[self.body].operation_id = operation
        order = self.order("40x80", "CF8M", "Gas")
        self.assertEqual(order.workorder_ids.mapped("name"), ["Threading"])
        line = order.bom_id.bom_line_ids.filtered(lambda l: l.product_id.product_tmpl_id == self.body)
        self.assertEqual(line.operation_id.bom_id, order.bom_id)
        self.assertEqual(line.child_bom_id.bom_line_ids.product_id, self.variant(rough, "40x80", "CF8M"))
        data = self.env["report.mrp.report_bom_structure"]._get_report_data(self.master.id, 1, order.product_id.id)
        self.assertEqual(len(data["lines"]["components"]), 4)
        self.assertEqual(len(data["variants"]), 12)

    def test_cost(self):
        self.variant(self.body, "40x50", "WCB").standard_price = 700
        self.washer.product_variant_id.standard_price = 5
        valve = self.variant(self.valve, "40x50", "WCB", "Gas")
        if hasattr(valve, "button_bom_cost"):
            valve.button_bom_cost()
            self.assertEqual(valve.standard_price, 705)

    def test_check_window(self):
        form = Form(self.env["dm.bom.check"].with_context(default_bom_id=self.master.id))
        self.assertFalse(form.result)
        check = self.env["dm.bom.check"].create({"bom_id": self.master.id, "value_ids": self.master.possible_product_template_attribute_value_ids.filtered(lambda v: v.name in ("80x100", "WCB")).ids})
        self.assertIn("Large", check.result)
        self.assertNotIn("Small", check.result)
        both = self.master.possible_product_template_attribute_value_ids.filtered(lambda v: v.name in ("40x50", "80x100"))
        check.value_ids = both
        self.assertIn("No valve", check.result)

    def spring_master(self):
        """A valve made on demand, with a spring that depends on size and pressure."""
        attribute = self.env["product.attribute"].create({
            "name": "T Spring", "create_variant": "always",
            "value_ids": [Command.create({"name": v}) for v in ("G64", "G100", "G125")]})
        g64, g100, g125 = attribute.value_ids
        spring = self.env["product.template"].create({
            "name": "Spring", "type": "consu", "is_storable": True,
            "attribute_line_ids": [Command.create({"attribute_id": attribute.id, "value_ids": attribute.value_ids.ids})]})
        sizes = (self.value["40x50"] + self.value["40x80"]).ids
        table = self.env["dm.bom.table"].create({
            "name": "Spring", "source_attribute_id": self.attribute["Size"].id,
            "target_attribute_id": attribute.id, "by_pressure": True,
            "line_ids": [
                Command.create({"source_value_ids": sizes, "target_value_id": v.id, "pressure_from": a, "pressure_to": b})
                for v, a, b in ((g64, 5.71, 7.24), (g100, 9.18, 11.42), (g125, 11.42, 14.28))]})
        part = self.env["dm.bom.part"].create({"bom_id": self.master.id, "product_tmpl_id": spring.id})
        part.rule_ids.write({"mode": "table", "table_id": table.id})
        self.master.dm_pressure = 10.54
        return table, part

    def test_spring_for_stock_and_for_an_order(self):
        table, part = self.spring_master()
        valve = self.variant(self.valve, "40x80", "WCB", "Gas")
        order = self.env["mrp.production"].create({"product_id": valve.id})
        self.assertIn("G100", order.move_raw_ids.product_id.product_template_attribute_value_ids.mapped("name"))

        def needed(pressure):
            [(_part, stock, spring, problem)] = self.env["mrp.bom"]._dm_pressure_parts(valve, pressure)
            self.assertEqual(stock.product_template_attribute_value_ids.name, "G100")
            return spring.product_template_attribute_value_ids.name or problem
        self.assertEqual(needed(7), "G64")
        # The start of a range belongs to it, the end does not.
        self.assertEqual(needed(11.42), "G125")
        self.assertEqual(needed(11.41), "G100")
        self.assertIn("at 8 kg/cm2", needed(8))
        self.assertIn("80x100", part.problem)
        self.assertNotIn("40x80", part.problem)

    def test_no_pressure_no_spring(self):
        _table, part = self.spring_master()
        self.master.dm_pressure = 0
        self.assertIn("40x80", part.problem)
        with self.assertRaises(UserError):
            self.order("40x80", "WCB", "Gas")

    def test_new_pressure_makes_new_boms(self):
        self.spring_master()
        old = self.order("40x80", "WCB", "Gas").bom_id
        self.master.dm_pressure = 12
        new = self.order("40x80", "WCB", "Gas")
        self.assertNotEqual(new.bom_id, old)
        self.assertIn("G125", new.move_raw_ids.product_id.product_template_attribute_value_ids.mapped("name"))

    def test_pressure_ranges_cannot_overlap(self):
        table, _part = self.spring_master()
        with self.assertRaises(ValidationError):
            table.line_ids[0].pressure_to = 9.5
        with self.assertRaises(ValidationError):
            table.line_ids[0].pressure_to = 5

    def test_valve_made_on_demand(self):
        """Odoo makes the valve when somebody orders it, and then its parts."""
        dynamic = self.env["product.attribute"].create({
            "name": "T IBR", "create_variant": "dynamic",
            "value_ids": [Command.create({"name": v}) for v in ("IBR", "NON-IBR")]})
        self.valve.attribute_line_ids = [Command.create({"attribute_id": dynamic.id, "value_ids": dynamic.value_ids.ids})]
        self.assertFalse(self.valve.product_variant_ids)
        values = self.valve.attribute_line_ids.product_template_value_ids.filtered(
            lambda v: v.name in ("40x80", "CF8M", "Gas", "IBR"))
        check = self.env["dm.bom.check"].create({"bom_id": self.master.id, "value_ids": values.ids})
        self.assertIn("Small", check.result)
        self.assertFalse(self.valve.product_variant_ids)
        valve = self.valve._create_product_variant(values)
        order = self.env["mrp.production"].create({"product_id": valve.id})
        self.assertEqual(len(order.move_raw_ids), 4)

    def test_normal_bom_unchanged(self):
        self.master.active = False
        self.env["mrp.bom"].create({"product_tmpl_id": self.valve.id, "bom_line_ids": [Command.create({"product_id": self.washer.product_variant_id.id})]})
        self.assertEqual(self.order("40x50", "WCB", "Gas").move_raw_ids.product_id, self.washer.product_variant_id)

    def test_add_a_part_by_hand(self):
        with Form(self.master) as form, form.dm_part_ids.new() as part:
            part.product_tmpl_id = self.stem
            self.assertEqual(len(part.rule_ids), 2)
            for i in range(2):
                with part.rule_ids.edit(i) as rule:
                    if rule.attribute_id == self.attribute["Trim"]:
                        rule.mode = "fixed"
                        rule.value_id = self.value["SS410"]
                    else:
                        rule.mode = "same"
        self.assertIn(self.variant(self.stem, "40x80", "SS410"), self.order("40x80", "WCB", "Gas").move_raw_ids.product_id)

    def test_normal_user_makes_the_order(self):
        user = self.env["res.users"].create({
            "name": "Shop", "login": "dm_shop", "group_ids": [Command.set(self.env.ref("mrp.group_mrp_user").ids)]})
        form = Form(self.env["mrp.production"].with_user(user))
        form.product_id = self.variant(self.valve, "40x80", "WCB", "Steam")
        order = form.save()
        order.action_confirm()
        self.assertEqual(len(order.move_raw_ids), 4)

    def test_archive_a_valve(self):
        order = self.order("40x50", "WCB", "Gas")
        order.product_id.action_archive()
        self.assertFalse(order.product_id.active)
        self.assertEqual(order.bom_id.dm_master_id, self.master)
