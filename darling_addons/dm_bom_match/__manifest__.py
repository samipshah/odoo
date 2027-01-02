{
    "name": "Darling Muesco: one BOM for all variants",
    "summary": "Enter each part once; Odoo picks the variant of the part that matches the valve.",
    "version": "20.0.1.2.0",
    "category": "Manufacturing",
    "license": "LGPL-3",
    "author": "Darling Muesco",
    "depends": ["mrp_subcontracting"],
    "data": [
        "security/ir.access.csv",
        "wizard/bom_check_views.xml",
        "views/bom_table_views.xml",
        "views/mrp_bom_views.xml",
    ],
    "installable": True,
}
