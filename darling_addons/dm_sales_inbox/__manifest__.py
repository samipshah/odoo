{
    "name": "Darling Muesco: Sales Inbox",
    "summary": "See sales@ emails in Odoo, pick the RFQs, and send the quotation as a reply to the RFQ.",
    "version": "20.0.1.0.1",
    "category": "Sales/Sales",
    "license": "LGPL-3",
    "author": "Darling Muesco",
    "depends": ["sale_management", "iap"],
    "data": [
        "security/ir.access.csv",
        "data/config.xml",
        "views/sales_email_views.xml",
        "views/sale_order_views.xml",
    ],
    "installable": True,
}
