from . import models

ANCHOR = "Do not hesitate to contact us if you have any questions."
LINKS = """<t t-if="object.company_id.dm_catalog_url or object.company_id.dm_products_url">
            See also:
            <a t-if="object.company_id.dm_catalog_url" t-att-href="object.company_id.dm_catalog_url">Catalogs</a>
            <t t-if="object.company_id.dm_catalog_url and object.company_id.dm_products_url"> | </t>
            <a t-if="object.company_id.dm_products_url" t-att-href="object.company_id.dm_products_url">Products</a>
            <br><br>
        </t>
        """


def _add_links_to_quotation_email(env):
    # The template belongs to the office, which can change it on the screen. So this adds the links one time,
    # and does not replace the text on each update.
    template = env.ref("sale.email_template_edi_sale", raise_if_not_found=False)
    body = str(template and template.body_html or "")  # Markup would escape the tags
    if ANCHOR in body and "dm_catalog_url" not in body:
        template.body_html = body.replace(ANCHOR, LINKS + ANCHOR, 1)
