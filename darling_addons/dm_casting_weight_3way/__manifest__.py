{
    "name": "Darling Muesco: 3-way matching for castings bought by weight",
    "summary": "Match bills for weight-priced lines in kg: billed kg against GRN kg, bill rate against the PO rate per kg.",
    "version": "20.0.1.0.0",
    "category": "Accounting/Accounting",
    "license": "LGPL-3",
    "author": "Darling Muesco",
    "depends": ["dm_casting_weight", "om_account_3way_match"],
    "post_init_hook": "_dm_3way_post_init",
    "auto_install": True,
    "installable": True,
}
