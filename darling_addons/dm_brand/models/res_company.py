from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    dm_catalog_url = fields.Char("Catalogs Link", default="https://www.darlingmuesco.com/catalog.html")
    dm_products_url = fields.Char("Products Link", default="https://www.darlingmuesco.com/product_list.html")
    dm_powered_by = fields.Char("Powered By", default="Asturisk")
    dm_powered_by_url = fields.Char(
        "Powered By Link", help="The name in the last line opens this page. Without a link, the name is only text.")
