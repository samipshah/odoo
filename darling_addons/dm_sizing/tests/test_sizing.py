import datetime
import io
from unittest.mock import patch

from PIL import Image

from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tests import Form, HttpCase, new_test_user, tagged
from odoo.tools.binary import BinaryBytes

from odoo.addons.dm_sizing.models import sizing_api

STEAM = {
    "flange_rating": {
        "inlet": {"flange_class": "Class150", "face_type": "RFSerrated"}, "outlet": {"flange_class": "Class150", "face_type": "RFSerrated"},
        "max_temperature": {"value": 400, "unit": "deg_f"}, "max_pressure": {"value": 200, "unit": "psi"}},
    "body_material": "WCB",
    "calculated_data": {"calculated_orifice": {"nozzle_area": 5.874, "diameter": 2.7348}, "superheat_factor": 1, "constant": 45},
    "selected_valve": [
        {"valve_size": size, "orifice": {"orifice_dia": 28, "orifice_code": "H1", "rated": {"value": 3144.47, "sunit": "kg_per_hour"}}}
        for size in ("40 X 80", "50 X 80")],
    "valve_dimension": [
        {"A": a, "B": 124, "C": 530, "D": 26, "E": 38, "N": 14, "weight": 32, "spring_code": "H 100", "spring_range": "9.18 - 11.42"}
        for a in (130, 133)],
    "generated_fields": {
        "valve_design": {
            "valve_type": "SafetyValve", "design_type": "Conventional", "nozzle_type": "FullNozzle", "seat_type": "MetalToMetal",
            "seat_tightness": "STIBR", "bonnet_type": "Open", "cap_type": "CTOpen", "lever": "Plain"},
        "materials": {
            "body_material": "A216GradeWCB", "bonnet_material": "BMA216GradeWCB", "cap_material": "CMA216GradeWCB",
            "spring_material": "ChromeVanadium", "gasket_material": "NonAsbestos", "nozzle_material": "NMSS410",
            "disc_material": "DMSS410", "guide_material": "GMSS304"},
        "tests": [], "accessories": []},
    "saturated_temperature": {"value": 185.8, "unit": "deg_c"},
}

PICTURES = {}
for _bonnet, _color in (("open", "black"), ("closed", "gray")):
    _file = io.BytesIO()
    Image.new("RGB", (8, 8), _color).save(_file, "PNG")
    PICTURES[_bonnet] = _file.getvalue()


@tagged("post_install", "-at_install")
class TestSizing(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["product.template"].search([("dm_sizing_type", "!=", False)]).dm_sizing_type = False
        cls.engineer = new_test_user(
            cls.env, "sizing_engineer", "sales_team.group_sale_salesman_all_leads,base.group_partner_manager", email="e@own.example.com")
        cls.customer = cls.env["res.partner"].create({"name": "Buyer", "email": "asha@buyer.example.com"})
        cls.value = {}

        def line(name, mode, *values, custom=False):
            attribute = cls.env["product.attribute"].create({
                "name": name, "create_variant": mode, "value_ids": [Command.create({"name": v, "is_custom": custom}) for v in values]})
            cls.value.update({v.name: v for v in attribute.value_ids})
            return Command.create({"attribute_id": attribute.id, "value_ids": attribute.value_ids.ids})
        cls.valve = cls.env["product.template"].create({
            "name": "Relief Valve", "type": "consu", "is_storable": True, "list_price": 100, "dm_sizing_type": "SRV",
            "attribute_line_ids": [
                line("T Size", "always", "40 X 80", "50x80"), line("T Orifice", "always", "H1-28mm Dia", "J-32.5mm Dia"),
                line("T Bonnet", "dynamic", "Open Bonnet", "Closed Bonnet"),
                line("T Disc", "dynamic", "Disc SS410", "Disc SS316"), line("T Gasket", "dynamic", "CAF", "Non-Asbestos"),
                line("T IBR", "dynamic", "IBR", "NON-IBR"), line("T Fluid", "no_variant", "Steam", "Gas"),
                line("Set Pressure", "always", "kg/cm2G", custom=True)]})
        cls.env["dm.sizing.option"].create([
            {"product_tmpl_id": cls.valve.id, "role": role, "code": code, "value_id": cls.value[value].id}
            for role, code, value in (
                ("size", "40 X 80", "40 X 80"), ("size", "50 X 80", "50x80"), ("orifice", "H1", "H1-28mm Dia"), ("standard", "IBR", "IBR"),
                ("standard", "NON-IBR", "NON-IBR"), ("fluid", "steam", "Steam"), ("fluid", "gas", "Gas"),
                ("bonnet", "Open", "Open Bonnet"), ("bonnet", "Closed", "Closed Bonnet"),
                ("mat_disc", "SS410", "Disc SS410"), ("mat_disc", "SS316", "Disc SS316"),
                ("mat_gasket", "CAF", "CAF"), ("mat_gasket", "NonAsbestos", "Non-Asbestos"))])

    def setUp(self):
        super().setUp()
        self.calls, self.saved = [], {}
        sizing_api._lists.clear()
        self.addCleanup(sizing_api._lists.clear)
        self.down = False

        def call(api, method, request, missing=None):
            if self.down:
                raise UserError("no answer")
            self.calls.append((method, request))
            if "ListOfGases" in method:
                return {"gas": [{"name": "Air", "molecular_weight": 28.97, "specific_gravity": 1, "constant": 356, "specific_heat_ratio": 1.4}]}
            if "ListOfLiquids" in method:
                return {"liquid": []}
            if "ListOf" in method:
                return {"orifice_code": ["G", "H1", "J"]}
            if method.endswith("/GetDatasheetPdfUrl"):
                return {"url": f"https://files.example.com/{request}"}
            if "/Record" in method:
                self.saved[request["record_id"]] = request
                return {}
            if method == "/private/spring":
                return {"spring_code": "H 100"} if request["pressure_kg_per_cm2"] < 11.42 else missing
            return STEAM
        api = type(self.env["dm.sizing.api"])
        for name, function in (
            ("_call", call), ("_print", lambda api, kind, props: b"%PDF print " + props["header"]["offer_number"].encode()),
            ("_drawing", lambda api, valve_type, bonnet, model: BinaryBytes(PICTURES[bonnet.lower()]) if bonnet else False),
            ("_saved_pdf", lambda api, reference: b"%PDF saved " + reference.encode())):
            patcher = patch.object(api, name, function)
            patcher.start()
            self.addCleanup(patcher.stop)

    def sizing(self, **values):
        return self.env["dm.sizing"].with_user(self.engineer).create({
            "partner_id": self.customer.id, "tag_number": "PSV-1", "quantity": 2, "flow": 3000, "pressure": 10.54, **values})

    def rfq(self):
        return self.env["dm.sales.email"].create({
            "name": "RFQ", "state": "rfq", "partner_id": self.customer.id, "user_id": self.engineer.id}).with_user(self.engineer)

    def ready(self, **values):
        sizing = self.sizing(**values)
        sizing.action_calculate()
        sizing.action_to_datasheet()
        sizing.action_ready()
        return sizing

    def test_calculate(self):
        sizing = self.sizing()
        with self.assertRaises(UserError):
            sizing.action_to_datasheet()
        sizing.action_calculate()
        request = self.calls[-1][1]
        self.assertEqual(request["common_request"]["discharge_capacity"], {"value": 3000, "sunit": "kg_per_hour"})
        self.assertEqual((sizing.valve_size, sizing.orifice_code, sizing.rated, sizing.dim_a), ("40 x 80", "H1", 3144.5, 130))
        self.assertEqual(sizing.valve_model, "SVC500-H1-111O")
        self.assertFalse(sizing.is_outdated or sizing.is_too_small)
        sizing.candidate_ids[1].action_use()
        self.assertEqual((sizing.valve_size, sizing.dim_a), ("50 x 80", 133))
        sizing.flow = 4000
        self.assertTrue(sizing.is_outdated and sizing.is_too_small)
        with self.assertRaises(UserError):
            sizing.action_to_datasheet()

    def test_a_missing_number_is_not_zero(self):
        for values in ({"pressure": 0}, {"flow": 0}, {"steam_type": "Superheated"}, {"without_flow": True}, {"flow": -1}):
            sizing = self.sizing(**values)
            self.calls.clear()
            with self.assertRaises(UserError, msg=values):
                sizing.action_calculate()
            self.assertFalse([c for c in self.calls if "/Get" in c[0]])

    def test_gas_fills_the_properties(self):
        form = Form(self.env["dm.sizing"].with_user(self.engineer))
        form.fluid_kind = "gas"
        form.gas_name = "Air"
        self.assertEqual((form.molecular_weight, form.gas_constant), (28.97, 356))

    def test_changes_of_the_engineer_are_on_the_sheet(self):
        sizing = self.sizing()
        sizing.action_calculate()
        sizing.action_to_datasheet()
        sizing.write({"mat_nozzle": "NMSS316", "mat_disc": "DMSS316", "inlet_class": "Class300", "test_hydro": True, "dim_c": 540})
        self.assertEqual(sizing.valve_model, "SVC500-H1-123O")
        sheet = sizing._sheet()["response"]
        self.assertEqual(len(sheet["selected_valve"]), 1)
        self.assertEqual(sheet["generated_fields"]["materials"]["nozzle_material"], "NMSS316")
        self.assertEqual(sheet["generated_fields"]["tests"], ["HydroTest"])
        self.assertEqual(sheet["valve_dimension"][0]["C"], 540)
        self.assertEqual(sheet["flange_rating"]["inlet"]["flange_class"], "Class300")

    def test_rfq_to_quotation(self):
        rfq = self.rfq()
        sizing = self.sizing(rfq_id=rfq.id)
        self.assertEqual(rfq.state, "sizing")
        sizing.action_calculate()
        sizing.action_to_datasheet()
        self.assertEqual(rfq.state, "datasheet")
        self.assertFalse(sizing.option_problem)
        sizing.action_ready()
        order = self.env["sale.order"].browse(sizing.action_quote()["res_id"])
        self.assertEqual((rfq.state, sizing.state, sizing.order_id), ("quoted", "quoted", order))
        line = order.order_line
        self.assertEqual(line.product_uom_qty, 2)
        self.assertEqual(
            set(line.product_id.product_template_attribute_value_ids.mapped("name")), {"40 X 80", "H1-28mm Dia", "Open Bonnet", "Disc SS410", "Non-Asbestos", "IBR", "kg/cm2G"})
        self.assertEqual(line.product_no_variant_attribute_value_ids.name, "Steam")
        self.assertEqual(line.product_custom_attribute_value_ids.custom_value, "10.54")
        # One file, in the sizing software, with the number of the quotation.
        [(reference, record)] = self.saved.items()
        self.assertEqual((sizing.record_ref, record["header"]["offer_number"]), (reference, order.name))
        self.assertFalse(self.env["ir.attachment"].search([("res_model", "=", "dm.sizing"), ("res_id", "=", sizing.id)]))

    def test_datasheet_goes_with_the_email(self):
        sizing = self.ready()
        order = self.env["sale.order"].browse(sizing.action_quote()["res_id"])
        values = order._process_attachments_for_template_post(self.env.ref("sale.email_template_edi_sale"))
        self.assertEqual(values[order.id]["attachments"], [(f"Datasheet-{sizing.name}-PSV-1-R0.pdf", b"%PDF saved " + sizing.record_ref.encode())])

    def test_datasheet_selects_the_valve(self):
        """The bonnet on the datasheet decides the valve, its picture and its model number."""
        valves = {}
        for code, value in (("Open", "Open Bonnet"), ("Closed", "Closed Bonnet")):
            sizing = self.sizing()
            sizing.action_calculate()
            sizing.action_to_datasheet()
            sizing.design_bonnet = code
            sizing.action_ready()
            line = self.env["sale.order"].browse(sizing.action_quote()["res_id"]).order_line
            valves[code] = line.product_id
            self.assertIn(self.value[value], line.product_id.product_template_attribute_value_ids.product_attribute_value_id)
            self.assertIn(f"Model: {sizing.valve_model}", line.name)
        self.assertNotEqual(valves["Open"], valves["Closed"])
        self.assertNotEqual(valves["Open"].image_128.content, valves["Closed"].image_128.content)

    def test_materials_select_the_valve(self):
        sizing = self.sizing()
        sizing.action_calculate()
        sizing.action_to_datasheet()
        sizing.write({"mat_disc": "DMSS316", "mat_gasket": "CAF"})
        self.assertLessEqual({"Disc SS316", "CAF"}, set(sizing.value_ids.mapped("name")))
        # A material that the product does not have must not become another one.
        sizing.mat_disc = "DMSS304"
        self.assertIn("SS304", sizing.option_problem)

    def test_model_follows_a_change(self):
        sizing = self.ready()
        line = self.env["sale.order"].browse(sizing.action_quote()["res_id"]).order_line
        self.assertIn("Model: SVC500-H1-111O", line.name)
        sizing.action_change()
        sizing.design_bonnet = "Closed"
        sizing.action_ready()
        sizing.action_quote()
        self.assertIn("Model: SVC520-H1-111O", line.name)
        self.assertNotIn("SVC500", line.name)

    def test_quotation_without_sizing(self):
        rfq = self.rfq()
        order = self.env["sale.order"].browse(rfq.action_create_quotation()["res_id"])
        self.assertFalse(order.order_line)
        self.assertEqual(rfq.state, "quoted")

    def test_change_after_the_quotation(self):
        sizing = self.ready()
        order = self.env["sale.order"].browse(sizing.action_quote()["res_id"])
        first, line = sizing.record_ref, order.order_line
        sizing.action_change()
        sizing.quantity = 3
        sizing.action_ready()
        sizing.action_quote()
        self.assertEqual((order.order_line, line.product_uom_qty, sizing.revision), (line, 3, 1))
        # The customer has the first sheet, so its file stays.
        self.assertEqual(set(self.saved), {first, sizing.record_ref})
        self.assertNotEqual(first, sizing.record_ref)
        line.unlink()
        self.assertEqual(sizing.state, "ready")

    def test_option_that_odoo_does_not_have(self):
        sizing = self.sizing()
        with patch.dict(STEAM, selected_valve=[{**STEAM["selected_valve"][0], "valve_size": "65 X 100"}]):
            sizing.action_calculate()
        self.assertIn("65 x 100", sizing.option_problem)
        sizing.action_to_datasheet()
        sizing.action_ready()
        with self.assertRaises(UserError):
            sizing.action_quote()

    def test_software_does_not_answer(self):
        self.down = True
        self.assertEqual(self.env["dm.sizing"]._select_fluids("gas"), [])
        with self.assertRaises(UserError):
            self.sizing().action_calculate()

    def test_view_the_datasheet(self):
        sizing = self.ready()
        self.authenticate("sizing_engineer", "sizing_engineer")
        self.assertEqual(self.url_open(sizing.action_preview()["url"]).content, b"%PDF print ")
        new_test_user(self.env, "sizing_other", "base.group_user")
        self.authenticate("sizing_other", "sizing_other")
        self.assertNotIn(b"%PDF", self.url_open(sizing.action_preview()["url"]).content)

    def test_spring_from_the_software(self):
        attribute = self.env["product.attribute"].create({"name": "T Spring", "value_ids": [Command.create({"name": "H100"})]})
        orifice = self.value["H1-28mm Dia"]
        table = self.env["dm.bom.table"].create({
            "name": "Spring", "source_attribute_id": orifice.attribute_id.id, "target_attribute_id": attribute.id,
            "by_pressure": True, "from_sizing": True})
        self.assertEqual(table._lookup(orifice, 10.54), attribute.value_ids)
        self.assertEqual(self.calls[-1], ("/private/spring", {"orifice_code": "H1", "pressure_kg_per_cm2": 10.54}))
        self.assertFalse(table._lookup(orifice, 12))
        self.assertFalse(table._lookup(orifice, 0))

    def test_signature(self):
        """The example that AWS publishes cannot test Lambda, so compare with a value from boto3's signer."""
        headers = sizing_api._sign(
            "ap-south-1", "lambda.ap-south-1.amazonaws.com", "/2015-03-31/functions/f/invocations", b"{}",
            {"key": "AKID", "secret": "SECRET", "token": "TOKEN"}, datetime.datetime(2026, 1, 2, 3, 4, 5))
        self.assertTrue(headers["authorization"].endswith("Signature=cfdd904057eb3792e94f3774e247e64ae9a00ef997109f95d7ddb552a90ca4c9"), headers["authorization"])
