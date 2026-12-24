{
    "name": "Darling Muesco: castings bought by weight",
    "summary": "Purchase castings in pieces at a rate per kg; weigh them on the GRN; bill and release payment on GRN weight.",
    "version": "20.0.1.2.0",
    "category": "Inventory/Purchase",
    "license": "LGPL-3",
    "author": "Darling Muesco",
    "depends": ["purchase_stock"],
    "data": [
        "views/product_views.xml",
        "views/supplierinfo_views.xml",
        "views/purchase_views.xml",
        "views/stock_picking_views.xml",
        "views/purchase_report.xml",
    ],
    "installable": True,
}
