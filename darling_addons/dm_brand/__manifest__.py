{
    "name": "Darling Muesco: Quotation Links and Footer",
    "summary": "Catalog and product links on quotations, and 'Powered by Asturisk' as the last line",
    "version": "20.0.1.0.0",
    "category": "Sales/Sales",
    "license": "LGPL-3",
    "author": "Darling Muesco",
    "depends": ["sale_management", "digest", "portal"],
    "data": ["views/company_views.xml", "views/footer_templates.xml", "views/quotation_templates.xml"],
    "post_init_hook": "_add_links_to_quotation_email",
    "installable": True,
}
