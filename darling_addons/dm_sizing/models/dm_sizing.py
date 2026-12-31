import json
import uuid

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command

TEMPERATURE = [("deg_c", "°C"), ("deg_f", "°F"), ("deg_k", "K")]
PRESSURE = [("kg_per_cm2", "kg/cm² g"), ("bar", "bar g"), ("psi", "psi g"), ("kPa", "kPa g")]
TO_KG_CM2 = {"kg_per_cm2": 1.0, "bar": 1.01972, "psi": 0.070307, "kPa": 0.0101972}
STEAM_FLOW = [("kg_per_hour", "kg/hr")]
GAS_FLOW = [("nm3_per_hour", "Nm³/hr"), ("nm3_per_min", "Nm³/min"), ("scfm", "SCFM"), ("kg_per_hour_1", "kg/hr"), ("t_per_hour", "t/hr")]
LIQUID_FLOW = [("m3_per_hour", "m³/hr"), ("lpm", "lpm")]
CLASSES = [(f"Class{n}", f"Class {n}") for n in (150, 300, 400, 600, 900, 1500, 2500)] + [
    ("NPT_M", "NPT (M)"), ("NPT_F", "NPT (F)"), ("BSPT_M", "BSPT (M)"), ("BSPT_F", "BSPT (F)")]
FACES = [("RFSerrated", "RF Serrated"), ("FFSerrated", "FF Serrated")]
CASTINGS = [
    ("A216GradeWCB", "A216 Grade WCB"), ("A217GradeWC6", "A217 Grade WC6"), ("A217GradeWC9", "A217 Grade WC9"),
    ("A351GradeCF8SS304", "A351 Grade CF8 (SS304)"), ("A351GradeCF8MSS316", "A351 Grade CF8M (SS316)"),
    ("A352GradeLCB", "A352 Grade LCB"), ("SSA351GradeCF3M", "SSA351 Grade CF3M (SS316L)"),
    ("SSA351GradeCF3", "SSA351 Grade CF3 (SS304L)")]
STEELS = ("SS410", "SS304", "SS316", "SS304L", "SS316L")


def prefixed(prefix, values):
    return [(prefix + code, label) for code, label in values]


# Odoo field -> (group in the answer of the sizing software, name there)
DESIGN = {
    "design_valve": ("valve_design", "valve_type"), "design_type": ("valve_design", "design_type"),
    "design_nozzle": ("valve_design", "nozzle_type"), "design_seat": ("valve_design", "seat_type"),
    "design_tightness": ("valve_design", "seat_tightness"), "design_bonnet": ("valve_design", "bonnet_type"),
    "design_cap": ("valve_design", "cap_type"), "design_lever": ("valve_design", "lever"),
    "mat_body": ("materials", "body_material"), "mat_bonnet": ("materials", "bonnet_material"),
    "mat_cap": ("materials", "cap_material"), "mat_spring": ("materials", "spring_material"),
    "mat_gasket": ("materials", "gasket_material"), "mat_nozzle": ("materials", "nozzle_material"),
    "mat_disc": ("materials", "disc_material"), "mat_guide": ("materials", "guide_material"),
}
TESTS = {
    "test_hydro": "HydroTest", "test_seat": "SeatLeakageTest", "test_pop": "PopTest",
    "test_ibr": "IBRCertificate", "test_en10204": "CertificateAsPerEN10204"}
ACCESSORIES = {
    "acc_stellited": "StellitedNozzle", "acc_packed_lever": "PackedLever", "acc_gag": "TestGag", "acc_flanges": "CompanionFlanges"}
DIMENSIONS = {"dim_a": "A", "dim_b": "B", "dim_c": "C", "dim_d": "D", "dim_e": "E", "dim_n": "N", "weight": "weight"}


class DmSizing(models.Model):
    _name = "dm.sizing"
    _description = "Valve Sizing"
    _inherit = ["mail.thread"]
    _order = "id desc"

    name = fields.Char("Number", default="/", readonly=True, copy=False)
    state = fields.Selection(
        [("sizing", "Sizing"), ("datasheet", "Datasheet"), ("ready", "Ready"), ("quoted", "On the Quotation")],
        "Status", default="sizing", required=True, readonly=True, copy=False, tracking=True, index=True)
    rfq_id = fields.Many2one("dm.sales.email", "RFQ Email", ondelete="set null", index="btree_not_null")
    rfq_body = fields.Html(related="rfq_id.body", string="RFQ")
    order_id = fields.Many2one("sale.order", "Quotation", ondelete="set null", index="btree_not_null", copy=False)
    order_line_id = fields.Many2one("sale.order.line", ondelete="set null", readonly=True, copy=False, index="btree_not_null")
    partner_id = fields.Many2one("res.partner", "Customer")
    user_id = fields.Many2one("res.users", "Engineer", default=lambda self: self.env.user, tracking=True)
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company, required=True)

    # Header of the datasheet
    tag_number = fields.Char()
    item_number = fields.Char()
    quantity = fields.Integer(default=1, required=True)
    calculation_date = fields.Date("Date of Calculation", default=fields.Date.context_today, required=True, copy=False)
    revision = fields.Integer(readonly=True, copy=False)

    # What the customer needs
    fluid_kind = fields.Selection([("steam", "Steam"), ("gas", "Gas"), ("liquid", "Liquid")], "Fluid", default="steam", required=True)
    valve_type = fields.Selection([("SRV", "Safety Relief Valve"), ("TRV", "Thermal Relief Valve")], default="SRV", required=True)
    standard = fields.Selection([("IBR", "IBR"), ("API", "API")], default="IBR", required=True)
    equation = fields.Selection([("LEQAPI", "API"), ("LEQSTD", "Standard")], default="LEQAPI", required=True)
    steam_type = fields.Selection([("Saturated", "Saturated"), ("Superheated", "Superheated")], default="Saturated", required=True)
    without_flow = fields.Boolean("No Flow Given", help="Make a datasheet for an orifice that you select. The software calculates no orifice.")
    body = fields.Selection([("WCB", "WCB"), ("WC6", "WC6"), ("WC9", "WC9")], "Body for the Calculation", default="WCB", required=True)
    flow = fields.Float("Required Capacity", digits=(16, 3))
    flow_steam_unit = fields.Selection(STEAM_FLOW, default="kg_per_hour")
    flow_gas_unit = fields.Selection(GAS_FLOW, default="nm3_per_hour")
    flow_liquid_unit = fields.Selection(LIQUID_FLOW, default="m3_per_hour")
    pressure = fields.Float("Set Pressure", digits=(16, 3), tracking=True)
    pressure_unit = fields.Selection(PRESSURE, default="kg_per_cm2", required=True)
    pressure_kg = fields.Float("Set Pressure (kg/cm²)", compute="_compute_pressure_kg", digits=(16, 2))
    back_pressure = fields.Float(digits=(16, 3))
    temperature = fields.Float(digits=(16, 2))
    temperature_unit = fields.Selection(TEMPERATURE, default="deg_c", required=True)
    over_pressure = fields.Selection(
        [("Zero", "0 %"), ("Five", "5 %"), ("Ten", "10 %"), ("Twenty", "20 %"), ("TwentyOne", "21 %"), ("TwentyFive", "25 %")],
        "Overpressure for the Calculation", compute="_compute_over_pressure", store=True, readonly=False)
    gas_name = fields.Selection(lambda self: self._select_fluids("gas"), "Gas")
    liquid_name = fields.Selection(lambda self: self._select_fluids("liquid"), "Liquid")
    molecular_weight = fields.Float(digits=(16, 3))
    specific_gravity = fields.Float(digits=(16, 4))
    gas_constant = fields.Integer("Gas Constant C")
    heat_ratio = fields.Float("Specific Heat Ratio k", digits=(16, 3))
    viscosity = fields.Float("Viscosity (cP)", default=1.0, digits=(16, 3))
    discharge_coefficient = fields.Float("Discharge Coefficient Kd", digits=(16, 3), help="Empty: the software uses its own value.")
    rupture_disc = fields.Boolean("Rupture Disc")
    screwed_ends = fields.Boolean("Screwed Ends")
    orifice_wanted = fields.Selection(lambda self: self._select_orifices(), "Use Orifice", help="Empty: the software selects the orifice.")

    # What the sizing software answers
    request = fields.Json(copy=False, readonly=True)
    response = fields.Json(copy=False, readonly=True)
    is_outdated = fields.Boolean(compute="_compute_is_outdated")
    candidate_ids = fields.One2many("dm.sizing.valve", "sizing_id", "Possible Valves", copy=False)
    needed_area = fields.Float("Calculated Area (cm²)", digits=(16, 3), readonly=True, copy=False)
    needed_diameter = fields.Float("Calculated Diameter (mm)", digits=(16, 3), readonly=True, copy=False)
    limit_text = fields.Char("Limit of the Flange", readonly=True, copy=False)
    saturated_text = fields.Char("Steam Temperature", readonly=True, copy=False)
    valve_size = fields.Char(copy=False, tracking=True)
    orifice_code = fields.Char("Orifice", copy=False, readonly=True, tracking=True)
    orifice_diameter = fields.Float("Orifice Diameter (mm)", digits=(16, 2), copy=False, readonly=True)
    rated = fields.Float("Rated Capacity", digits=(16, 3), copy=False, readonly=True)
    rated_text = fields.Char("Rated Capacity", compute="_compute_rated_text")
    is_too_small = fields.Boolean(compute="_compute_rated_text")
    spring_code = fields.Char(copy=False)
    spring_range = fields.Char(copy=False)

    # The datasheet. The software proposes the values and the engineer can change them.
    inlet_class = fields.Selection(CLASSES, copy=False)
    inlet_face = fields.Selection(FACES, copy=False)
    outlet_class = fields.Selection(CLASSES, copy=False)
    outlet_face = fields.Selection(FACES, copy=False)
    sheet_overpressure = fields.Selection([("3", "3 %"), ("5", "5 %"), ("10", "10 %"), ("21", "21 %")], "Overpressure", copy=False)
    blowdown = fields.Selection([("5", "5 %"), ("10", "10 %"), ("15-20", "15-20 %")], copy=False)
    design_valve = fields.Selection([
        ("SafetyValve", "Safety Valve"), ("ReliefValve", "Relief Valve"), ("SafetyReliefValve", "Safety Relief Valve"),
        ("ThermalReliefValve", "Thermal Relief Valve")], "Valve", copy=False)
    design_type = fields.Selection([("Conventional", "Conventional"), ("BellowSealed", "Bellow Sealed"), ("PilotOperated", "Pilot Operated")], copy=False)
    design_nozzle = fields.Selection([("FullNozzle", "Full Nozzle"), ("SemiNozzle", "Semi Nozzle")], "Nozzle Type", copy=False)
    design_seat = fields.Selection([
        ("MetalToMetal", "Metal To Metal"), ("SoftSeatElastomer", "Soft Seat Elastomer"), ("SoftSeatPTFE", "Soft Seat PTFE")], "Seat Type", copy=False)
    design_tightness = fields.Selection([("STAPI527", "API527"), ("STIBR", "IBR")], "Seat Tightness", copy=False)
    design_bonnet = fields.Selection([("Open", "Open"), ("Closed", "Closed")], "Bonnet Type", copy=False)
    design_cap = fields.Selection([("CTOpen", "Open"), ("CTClosedScrewed", "Closed Screwed"), ("CTClosedBolted", "Closed Bolted")], "Cap Type", copy=False)
    design_lever = fields.Selection([("Plain", "Plain"), ("Packed", "Packed"), ("None", "None")], "Lever", copy=False)
    mat_body = fields.Selection(CASTINGS, "Body", copy=False)
    mat_bonnet = fields.Selection(prefixed("BM", CASTINGS) + [("BMSGIron", "SG Iron")], "Bonnet", copy=False)
    mat_cap = fields.Selection(prefixed("CM", CASTINGS), "Cap", copy=False)
    mat_spring = fields.Selection([
        ("ChromeVanadium", "Chrome Vanadium"), ("Inconel", "Inconel"), ("InconelX750", "InconelX750"), ("SS316", "SS316"),
        ("TungstenAlloy", "Tungsten Alloy")], "Spring", copy=False)
    mat_gasket = fields.Selection([
        ("CAF", "CAF"), ("NonAsbestos", "Non Asbestos"), ("SpiralWoundGraphiteFilled", "Spiral Wound Graphite Filled"), ("PTFE", "PTFE")],
        "Internal Gasket", copy=False)
    mat_nozzle = fields.Selection([(f"NM{s}", s) for s in STEELS], "Nozzle", copy=False)
    mat_disc = fields.Selection([(f"DM{s}", s) for s in STEELS], "Disc", copy=False)
    mat_guide = fields.Selection([(f"GM{s}", s) for s in STEELS], "Guide", copy=False)
    mat_bellows = fields.Char("Bellows", copy=False)
    test_hydro = fields.Boolean("Hydro Test")
    test_seat = fields.Boolean("Seat Leakage Test")
    test_pop = fields.Boolean("Pop Test")
    test_ibr = fields.Boolean("IBR Certificate")
    test_en10204 = fields.Boolean("Certificate As Per EN10204")
    acc_stellited = fields.Boolean("Stellited Nozzle")
    acc_packed_lever = fields.Boolean("Packed Lever")
    acc_gag = fields.Boolean("Test Gag")
    acc_flanges = fields.Boolean("Companion Flanges")
    dim_a = fields.Float("A (mm)", digits=(16, 1), copy=False)
    dim_b = fields.Float("B (mm)", digits=(16, 1), copy=False)
    dim_c = fields.Float("C (mm)", digits=(16, 1), copy=False)
    dim_d = fields.Float("D (mm)", digits=(16, 1), copy=False)
    dim_e = fields.Float("E (mm)", digits=(16, 1), copy=False)
    dim_n = fields.Float("N (mm)", digits=(16, 1), copy=False)
    weight = fields.Float("Weight (kg)", digits=(16, 1), copy=False)
    valve_model = fields.Char("Valve Model", compute="_compute_valve_model", store=True, readonly=False, copy=False)
    drawing = fields.Binary(compute="_compute_drawing")
    notes = fields.Text("Notes on the Datasheet")
    # The PDF is in the sizing software and only there. Odoo keeps its number.
    record_ref = fields.Char("Number in the Sizing Software", readonly=True, copy=False)

    # The valve for the quotation
    product_tmpl_id = fields.Many2one(
        "product.template", "Product", compute="_compute_product_tmpl_id", store=True, readonly=False, domain=[("sale_ok", "=", True)])
    value_ids = fields.Many2many(
        "product.template.attribute.value", string="Options", compute="_compute_value_ids", store=True, readonly=False, copy=False,
        domain="[('product_tmpl_id', '=', product_tmpl_id), ('ptav_active', '=', True)]")
    option_problem = fields.Char("To Complete", compute="_compute_option_problem")

    # ------------------------------------------------------------
    # Lists of the sizing software
    # ------------------------------------------------------------

    @api.model
    def _select_fluids(self, kind):
        return [(name, name) for name in sorted(self.env["dm.sizing.api"]._fluids(kind), key=str.lower)]

    @api.model
    def _orifices(self, fluid, valve_type, standard):
        if fluid == "steam":
            method, request = "SteamSRVSizing/ListOfSteamSRVOrifice", {"standard": standard}
        else:
            name = fluid.capitalize()
            method, request = f"{name}SRVSizing/ListOf{name}Orifice", {"fluid_srv_type": valve_type}
        return self.env["dm.sizing.api"]._list(method, request).get("orifice_code", [])

    @api.model
    def _select_orifices(self):
        codes = {code for arguments in (("steam", "SRV", "IBR"), ("steam", "SRV", "API"), ("gas", "SRV", ""), ("gas", "TRV", ""))
                 for code in self._orifices(*arguments)}
        return [(code, code) for code in sorted(codes)]

    # ------------------------------------------------------------
    # Computed fields
    # ------------------------------------------------------------

    @api.depends("pressure", "pressure_unit")
    def _compute_pressure_kg(self):
        for sizing in self:
            sizing.pressure_kg = sizing.pressure * TO_KG_CM2.get(sizing.pressure_unit, 0)

    @api.depends("fluid_kind")
    def _compute_over_pressure(self):
        for sizing in self:
            # The first values of the forms in the sizing software.
            sizing.over_pressure = "Ten" if sizing.fluid_kind == "liquid" else "Zero"

    @api.onchange("gas_name", "liquid_name", "fluid_kind")
    def _onchange_fluid(self):
        if self.fluid_kind == "steam":
            self.valve_type = "SRV"
            return
        fluid = self.env["dm.sizing.api"]._fluids(self.fluid_kind).get(self.gas_name if self.fluid_kind == "gas" else self.liquid_name)
        if fluid:
            self.specific_gravity = fluid.get("specific_gravity")
            if self.fluid_kind == "gas":
                self.molecular_weight = fluid.get("molecular_weight")
                self.gas_constant = fluid.get("constant")
                self.heat_ratio = fluid.get("specific_heat_ratio")

    @api.depends(
        "request", "fluid_kind", "valve_type", "standard", "equation", "steam_type", "without_flow", "body", "flow", "flow_steam_unit",
        "flow_gas_unit", "flow_liquid_unit", "pressure", "pressure_unit", "back_pressure", "temperature", "temperature_unit",
        "over_pressure", "gas_name", "liquid_name", "molecular_weight", "specific_gravity", "gas_constant", "heat_ratio", "viscosity",
        "discharge_coefficient", "rupture_disc", "screwed_ends", "orifice_wanted")
    def _compute_is_outdated(self):
        for sizing in self:
            sizing.is_outdated = bool(sizing.request) and sizing.request != json.loads(json.dumps(sizing._build_request()))

    def _flow_unit(self):
        """(name of the unit in the request, unit)."""
        return {
            "steam": ("sunit", self.flow_steam_unit), "gas": ("gunit", self.flow_gas_unit), "liquid": ("lunit", self.flow_liquid_unit),
        }[self.fluid_kind]

    @api.depends("rated", "flow", "fluid_kind", "flow_steam_unit", "flow_gas_unit", "flow_liquid_unit", "without_flow")
    def _compute_rated_text(self):
        units = dict(STEAM_FLOW + GAS_FLOW + LIQUID_FLOW)
        for sizing in self:
            sizing.rated_text = f"{sizing.rated:,.1f} {units.get(sizing._flow_unit()[1], '')}" if sizing.rated else False
            sizing.is_too_small = bool(sizing.rated) and not sizing.without_flow and sizing.rated < sizing.flow

    @api.depends("design_bonnet", "design_cap", "design_lever", "mat_body", "mat_nozzle", "mat_disc", "inlet_class", "orifice_code")
    def _compute_valve_model(self):
        """The model number as the sizing software writes it."""
        for sizing in self:
            if not sizing.orifice_code or not sizing.response:
                sizing.valve_model = False
                continue
            if sizing.fluid_kind == "steam":
                model = {"Open": "SVC500", "Closed": "SVC520"}.get(sizing.design_bonnet, "")
            else:
                model = (sizing.response.get("valve_model") or "").split("-")[0]
            body = {
                "A216GradeWCB": "1", "A217GradeWC6": "2", "A217GradeWC9": "3", "A351GradeCF8SS304": "4",
                "A351GradeCF8MSS316": "6", "A352GradeLCB": "7"}.get(sizing.mat_body, "0")
            trim = {("NMSS410", "DMSS410"): "1", ("NMSS316", "DMSS316"): "2"}.get((sizing.mat_nozzle, sizing.mat_disc), "3")
            inlet = {
                "Class150": "1", "Class300": "3", "Class400": "4", "Class600": "6", "Class900": "9", "Class1500": "5",
                "Class2500": "2", "NPT_M": "N", "BSPT_M": "B"}.get(sizing.inlet_class, "")
            if sizing.design_cap == "CTOpen":
                lever = "O" if sizing.design_lever == "Plain" else ""
            else:
                lever = {"None": "C", "Packed": "P"}.get(sizing.design_lever, "")
            sizing.valve_model = f"{model}-{sizing.orifice_code}-{body}{trim}{inlet}{lever}"

    @api.depends("valve_type", "design_bonnet", "valve_model")
    def _compute_drawing(self):
        for sizing in self:
            sizing.drawing = sizing.response and self.env["dm.sizing.api"]._drawing(
                sizing.valve_type, sizing.design_bonnet, (sizing.valve_model or "").split("-")[0])

    @api.depends("valve_type")
    def _compute_product_tmpl_id(self):
        for sizing in self:
            sizing.product_tmpl_id = self.env["product.template"].search([("dm_sizing_type", "=", sizing.valve_type)], limit=1)

    def _option_codes(self):
        """What to look for on the product: {option: names in the sizing software, best first}."""
        self.ensure_one()
        clean = self.env["dm.sizing.option"]._clean
        codes = {
            "size": [self.valve_size],
            # G is 19 mm for steam and 20 mm for gas, so the diameter can decide.
            "orifice": [f"{self.orifice_code}/{round(self.orifice_diameter, 1):g}", self.orifice_code] if self.orifice_code else [],
            "class": [f"{self.inlet_class}x{self.outlet_class}"] if self.inlet_class else [],
            "body": [self.mat_body],
            "trim": [(self.mat_nozzle or "")[2:]],
            "model": [(self.valve_model or "").split("-")[0]],
            "standard": ["IBR" if self.test_ibr or (self.fluid_kind == "steam" and self.standard == "IBR") else "NON-IBR"],
            "fluid": [self.fluid_kind],
            # These four decide which parts go in the valve.
            "bonnet": [self.design_bonnet], "cap": [self.design_cap], "lever": [self.design_lever], "design": [self.design_type],
            # The sizing software writes BM, CM, DM or GM before the material.
            **{name: [(self[name] or "")[2:]] for name in ("mat_bonnet", "mat_cap", "mat_disc", "mat_guide")},
            "mat_gasket": [self.mat_gasket], "mat_spring": [self.mat_spring],
        }
        return {role: [clean(name) for name in names if name] for role, names in codes.items()}

    def _match_options(self):
        """Return (values of the product, [what Odoo cannot find])."""
        self.ensure_one()
        template = self.product_tmpl_id._origin
        lines = template.valid_product_template_attribute_line_ids
        possible = lines.product_template_value_ids._only_active()
        found, missing = self.env["product.template.attribute.value"], []
        labels = dict(self.env["dm.sizing.option"]._fields["role"]._description_selection(self.env))
        for role, names in self._option_codes().items():
            options = template.dm_sizing_option_ids.filtered(lambda o: o.role == role)
            if not options or not names:
                continue
            option = next((o for name in names for o in options if o.code == name), options.browse())
            value = possible.filtered(lambda v: v.product_attribute_value_id == option.value_id)[:1]
            if value:
                found |= value
            else:
                name = names[-1].upper()
                if role == "size":
                    name = self.valve_size
                elif role == "class":
                    name = " x ".join(side.replace("CLASS", "") + "#" if "CLASS" in side else side for side in name.split("X"))
                missing.append(f"{labels[role]} {name}")
        # An option with one value, such as the box for the set pressure, needs no choice.
        found |= lines.filtered(lambda l: len(l.product_template_value_ids._only_active()) == 1).product_template_value_ids._only_active()
        return found, missing

    @api.depends(
        "product_tmpl_id", "valve_size", "orifice_code", "orifice_diameter", "inlet_class", "outlet_class", "mat_body", "mat_nozzle",
        "valve_model", "test_ibr", "standard", "fluid_kind", "design_bonnet", "design_cap", "design_lever", "design_type",
        "mat_bonnet", "mat_cap", "mat_disc", "mat_guide", "mat_gasket", "mat_spring")
    def _compute_value_ids(self):
        for sizing in self:
            sizing.value_ids = sizing._match_options()[0] if sizing.product_tmpl_id and sizing.orifice_code else False

    @api.depends("value_ids", "product_tmpl_id")
    def _compute_option_problem(self):
        for sizing in self:
            sizing.option_problem = False
            if not sizing.orifice_code:
                continue
            if not sizing.product_tmpl_id:
                sizing.option_problem = self.env._("Select the product.")
                continue
            values, template = sizing.value_ids._origin, sizing.product_tmpl_id._origin
            lines = template.valid_product_template_attribute_line_ids
            empty = lines - values.attribute_line_id
            double = values.attribute_line_id.filtered(lambda l: len(values.filtered(lambda v: v.attribute_line_id == l)) > 1)
            if empty:
                names = sizing._match_options()[1]
                sizing.option_problem = self.env._("Select: %s.", ", ".join(empty.attribute_id.mapped("name")))
                if names:
                    sizing.option_problem += " " + self.env._("The product does not have: %s.", ", ".join(names))
            elif double:
                sizing.option_problem = self.env._("Select one value only: %s.", ", ".join(double.attribute_id.mapped("name")))
            elif not template._is_combination_possible(values):
                sizing.option_problem = self.env._("The product does not allow this combination, for example this orifice in this size.")

    # ------------------------------------------------------------
    # Create, copy, delete
    # ------------------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "/") == "/":
                vals["name"] = self.env["ir.sequence"].next_by_code("dm.sizing") or "/"
        sizings = super().create(vals_list)
        sizings.rfq_id.sudo()._update_sizing_state()
        return sizings

    def write(self, vals):
        result = super().write(vals)
        if "state" in vals or "rfq_id" in vals:
            self.rfq_id.sudo()._update_sizing_state()
        return result

    @api.ondelete(at_uninstall=False)
    def _unlink_except_quoted(self):
        if self.filtered(lambda s: s.state == "quoted"):
            raise UserError(self.env._("This valve is on a quotation. Remove the quotation line first."))

    def unlink(self):
        rfqs = self.rfq_id
        result = super().unlink()
        rfqs.sudo()._update_sizing_state()
        return result

    def _list_action(self):
        action = {
            "type": "ir.actions.act_window", "name": self.env._("Sizings"), "res_model": "dm.sizing",
            "views": [(False, "list"), (False, "form")], "domain": [("id", "in", self.ids)]}
        if len(self) == 1:
            action.update(res_id=self.id, views=[(False, "form")])
        return action

    # ------------------------------------------------------------
    # Step 1: sizing
    # ------------------------------------------------------------

    def _build_request(self):
        """The request, with the names of the sizing software."""
        self.ensure_one()
        unit_name, unit = self._flow_unit()
        request = {
            "common_request": {
                "body_material": self.body,
                "discharge_capacity": {"value": 0 if self.without_flow else self.flow, unit_name: unit},
                "pressure": {"value": self.pressure, "unit": self.pressure_unit},
                "temperature": {"value": self.temperature, "unit": self.temperature_unit},
                "over_pressure_percentage": self.over_pressure,
            },
            "blank_datasheet": self.without_flow,
        }
        if self.orifice_wanted:
            request["override_orifice_code"] = self.orifice_wanted
        if self.fluid_kind == "steam":
            return {**request, "standard": self.standard, "type": self.steam_type}
        request.update(
            back_pressure={"value": self.back_pressure, "unit": self.pressure_unit},
            fluid_srv_type=self.valve_type, equation_type=self.equation, has_rupture_disc=self.rupture_disc,
            trv_screwed_ends=self.valve_type == "TRV" and self.screwed_ends)
        if self.fluid_kind == "gas":
            request["gas_info"] = {
                "name": self.gas_name or "", "molecular_weight": self.molecular_weight, "specific_gravity": self.specific_gravity,
                "constant": self.gas_constant, "specific_heat_ratio": self.heat_ratio}
        else:
            request.update(
                liquid_info={"name": self.liquid_name or "", "specific_gravity": self.specific_gravity},
                viscosity=self.viscosity, override_eq_kd=self.discharge_coefficient)
        return request

    def _check_input(self):
        """A missing number must never become a zero in a safety calculation."""
        needed = {"pressure": self.pressure}
        if self.without_flow:
            needed["orifice_wanted"] = self.orifice_wanted
        else:
            needed["flow"] = self.flow
        if self.fluid_kind == "steam" and self.steam_type == "Superheated":
            needed["temperature"] = self.temperature
        if self.fluid_kind == "gas":
            needed.update({name: self[name] for name in ("gas_name", "molecular_weight", "gas_constant", "heat_ratio")})
        if self.fluid_kind == "liquid":
            needed.update(liquid_name=self.liquid_name, specific_gravity=self.specific_gravity)
            if self.equation == "LEQAPI":
                needed["viscosity"] = self.viscosity
        numbers = [value for value in (*needed.values(), self.back_pressure) if isinstance(value, (int, float))]
        empty = [self._fields[name]._description_string(self.env) for name, value in needed.items() if not value]
        if empty:
            raise UserError(self.env._("Fill in: %s.", ", ".join(empty)))
        if any(number < 0 for number in numbers) or self.quantity < 1:
            raise UserError(self.env._("A capacity, a pressure or a quantity cannot be negative."))
        if self.orifice_wanted and self.orifice_wanted not in self._orifices(self.fluid_kind, self.valve_type, self.standard):
            raise UserError(self.env._("The sizing software has no orifice %s for this fluid and standard.", self.orifice_wanted))

    def action_calculate(self):
        self.ensure_one()
        if self.state == "quoted":
            raise UserError(self.env._("Click Change first."))
        self._check_input()
        request = self._build_request()
        name = self.fluid_kind.capitalize()
        response = self.env["dm.sizing.api"]._call(f"{name}SRVSizing/Get{name}SRVData", request)
        valves, dimensions = response.get("selected_valve") or [], response.get("valve_dimension") or []
        if isinstance(valves, dict):
            valves, dimensions = [valves], [dimensions or {}]
        valves = [(v, d) for v, d in zip(valves, dimensions) if v.get("valve_size")]
        if not valves:
            raise UserError(self.env._("The sizing software found no valve for these values."))
        calculated = (response.get("calculated_data") or response.get("calculation_data") or {}).get("calculated_orifice") or {}
        flange = response.get("flange_rating") or {}
        fields_ = response.get("generated_fields") or {}
        values = {
            "request": request, "response": response, "state": "sizing",
            "needed_area": calculated.get("nozzle_area"), "needed_diameter": (calculated.get("diameter") or 0) * 10,
            "limit_text": self._limit_text(flange),
            "saturated_text": self._quantity_text(response.get("saturated_temperature"), TEMPERATURE),
            "sheet_overpressure": "10", "blowdown": "10",
            "candidate_ids": [Command.clear()] + [Command.create({
                # The software writes 80 X 100 for some valves and 80x100 for others.
                "size": " x ".join(valve["valve_size"].lower().replace("x", " ").split()), "orifice": valve["orifice"]["orifice_code"],
                "diameter": valve["orifice"].get("orifice_dia"), "rated": (valve["orifice"].get("rated") or {}).get("value"),
                "spring_code": dimension.get("spring_code"), "spring_range": dimension.get("spring_range"),
                "weight": dimension.get("weight"), "dimensions": dimension,
            }) for valve, dimension in valves],
        }
        for side in ("inlet", "outlet"):
            values[f"{side}_class"] = (flange.get(side) or {}).get("flange_class")
            values[f"{side}_face"] = (flange.get(side) or {}).get("face_type")
        for field, (group, key) in DESIGN.items():
            values[field] = (fields_.get(group) or {}).get(key)
        self.write(values)
        self.candidate_ids[:1].action_use()
        return True

    def _quantity_text(self, quantity, units):
        return f"{quantity['value']:.1f} {dict(units).get(quantity.get('unit'), '')}" if quantity else False

    def _limit_text(self, flange):
        parts = [self._quantity_text(flange.get("max_pressure"), PRESSURE), self._quantity_text(flange.get("max_temperature"), TEMPERATURE)]
        return " / ".join(part for part in parts if part)

    def action_to_datasheet(self):
        self.ensure_one()
        if not self.response or self.is_outdated:
            raise UserError(self.env._("Click Calculate first. The values changed after the last calculation."))
        self.state = "datasheet"

    def action_back_to_sizing(self):
        self.ensure_one()
        self.state = "sizing"

    # ------------------------------------------------------------
    # Step 2: datasheet
    # ------------------------------------------------------------

    def _sheet_response(self):
        """The answer of the software with the changes of the engineer."""
        response = json.loads(json.dumps(self.response))
        candidate = self.candidate_ids.filtered("is_used")[:1]
        unit_name, unit = self._flow_unit()
        valve = {
            "valve_size": self.valve_size, "overpressure": int(self.sheet_overpressure or 10), "blowdown_string": self.blowdown or "",
            "orifice": {"orifice_code": self.orifice_code, "orifice_dia": self.orifice_diameter}}
        if self.rated:
            valve["orifice"]["rated"] = {"value": self.rated, unit_name: unit}
        dimension = {
            **(candidate.dimensions or {}), **{key: self[field] for field, key in DIMENSIONS.items()},
            "spring_code": self.spring_code or "", "spring_range": self.spring_range or ""}
        steam = self.fluid_kind == "steam"
        response["selected_valve"], response["valve_dimension"] = ([valve], [dimension]) if steam else (valve, dimension)
        rating = response.setdefault("flange_rating", {})
        for side in ("inlet", "outlet"):
            rating[side] = {"flange_class": self[f"{side}_class"] or "Class150", "face_type": self[f"{side}_face"] or "RFSerrated"}
        generated = response["generated_fields"] = {"valve_design": {}, "materials": {}}
        for field, (group, key) in DESIGN.items():
            if self[field]:
                generated[group][key] = self[field]
        generated["tests"] = [name for field, name in TESTS.items() if self[field]]
        generated["accessories"] = [name for field, name in ACCESSORIES.items() if self[field]]
        return response

    def _sheet(self):
        """The datasheet in the format that the software prints and saves."""
        # The number of the quotation is the offer number.
        self.ensure_one()
        return {
            "header": {
                "customer_name": self.partner_id.commercial_partner_id.name or "", "tag_number": self.tag_number or "",
                "item_number": self.item_number or "", "qty_required": self.quantity, "number_of_valve": self.quantity,
                "date_of_calculation": f"{self.calculation_date.isoformat()}T00:00:00Z",
                "offer_number": self.order_id.name or "", "revision": self.revision},
            "request": self.request, "response": self._sheet_response(), "notes": self.notes or "", "valve_model": self.valve_model or ""}

    def _datasheet_name(self):
        return "-".join(filter(None, ["Datasheet", self.name, (self.tag_number or "").replace("/", "-"), f"R{self.revision}"])) + ".pdf"

    def _datasheet_pdf(self):
        """The saved file, or a new print while the engineer still works on the sheet."""
        self.ensure_one()
        api_ = self.env["dm.sizing.api"]
        if self.record_ref:
            return api_._saved_pdf(self.record_ref)
        self._check_sheet()
        return api_._print(self.fluid_kind, {**self._sheet(), "bellows": self.mat_bellows or ""})

    def _check_sheet(self):
        if self.state == "sizing" or not self.response or self.is_outdated:
            raise UserError(self.env._("Calculate the valve first."))

    def action_preview(self):
        self.ensure_one()
        self._check_sheet()
        return {"type": "ir.actions.act_url", "url": f"/dm_sizing/{self.id}/datasheet", "target": "new"}

    def action_ready(self):
        self.ensure_one()
        self._check_sheet()
        self.state = "ready"

    def action_change(self):
        """A datasheet that the customer can have gets a new revision number."""
        self.ensure_one()
        if self.order_line_id and self.order_id.state not in ("draft", "sent"):
            raise UserError(self.env._("The order is confirmed. Copy this sizing for a new valve."))
        if self.state == "quoted":
            self.revision += 1
        self.write({"state": "datasheet", "record_ref": False})

    # ------------------------------------------------------------
    # Step 3: quotation
    # ------------------------------------------------------------

    def _line_values(self):
        self.ensure_one()
        if self.option_problem:
            raise UserError(f"{self.name}: {self.option_problem}")
        product = self.product_tmpl_id.sudo()._create_product_variant(self.value_ids.sudo())
        if not product:
            raise UserError(self.env._("%s: Odoo cannot make this valve. Look at the options.", self.name))
        texts = {"set pressure": f"{self.pressure_kg:.2f}".rstrip("0").rstrip("."),
                 "remarks": ", ".join(filter(None, [self.tag_number and self.env._("Tag %s", self.tag_number), self.env._("Datasheet %s", self.name)]))}
        custom = [
            Command.create({"custom_product_template_attribute_value_id": value.id,
                            "custom_value": texts.get(value.attribute_id.name.lower().strip(" ."), "")})
            for value in self.value_ids if value.is_custom]
        return {
            "product_id": product.id, "product_uom_qty": self.quantity,
            "product_no_variant_attribute_value_ids": [Command.set(self.value_ids.filtered(lambda v: v.attribute_id.create_variant == "no_variant").ids)],
            "product_custom_attribute_value_ids": [Command.clear()] + custom}

    def _add_to_order(self, order):
        for sizing in self:
            values = sizing._line_values()
            sizing.order_id = order
            if sizing.order_line_id:
                sizing.order_line_id.write(values)
            else:
                values["product_custom_attribute_value_ids"] = values["product_custom_attribute_value_ids"][1:]
                sizing.order_line_id = self.env["sale.order.line"].create({**values, "order_id": order.id})
            sizing._save_datasheet()
            sizing.state = "quoted"

    def _save_datasheet(self):
        """Save the sheet in the sizing software. Here and not earlier: it shows the quotation number."""
        self.ensure_one()
        self.record_ref = False
        pdf, reference = self._datasheet_pdf(), str(uuid.uuid4())
        self.env["dm.sizing.api"]._record(self.fluid_kind, {**self._sheet(), "record_id": reference}, pdf)
        self.record_ref = reference

    def action_quote(self):
        self.ensure_one()
        if self.state != "ready":
            raise UserError(self.env._("Finish the datasheet first."))
        order = self.order_id
        if order and order.state not in ("draft", "sent"):
            raise UserError(self.env._("The order is confirmed."))
        if not order:
            if self.rfq_id and self.rfq_id.state != "quoted":
                return self.rfq_id.action_create_quotation()
            if not self.partner_id:
                raise UserError(self.env._("Select the customer first."))
            order = self.env["sale.order"].create({"partner_id": self.partner_id.id, "user_id": self.user_id.id, "rfq_id": self.rfq_id.id})
        self._add_to_order(order)
        return {"type": "ir.actions.act_window", "res_model": "sale.order", "res_id": order.id, "views": [(False, "form")]}


class DmSizingValve(models.Model):
    _name = "dm.sizing.valve"
    _description = "Possible Valve"

    sizing_id = fields.Many2one("dm.sizing", required=True, ondelete="cascade", index=True)
    size = fields.Char("Valve Size", readonly=True)
    orifice = fields.Char(readonly=True)
    diameter = fields.Float("Diameter (mm)", digits=(16, 2), readonly=True)
    rated = fields.Float("Rated Capacity", digits=(16, 1), readonly=True)
    spring_code = fields.Char(readonly=True)
    spring_range = fields.Char(readonly=True)
    weight = fields.Float("Weight (kg)", digits=(16, 1), readonly=True)
    dimensions = fields.Json(readonly=True)
    is_used = fields.Boolean("Used", readonly=True)

    def action_use(self):
        self.ensure_one()
        sizing = self.sizing_id
        if sizing.state in ("ready", "quoted"):
            raise UserError(self.env._("Click Change first."))
        sizing.candidate_ids.is_used = False
        self.is_used = True
        sizing.write({
            "valve_size": self.size, "orifice_code": self.orifice, "orifice_diameter": self.diameter, "rated": self.rated,
            "spring_code": self.spring_code, "spring_range": self.spring_range,
            **{field: (self.dimensions or {}).get(key) for field, key in DIMENSIONS.items()}})
        return True
