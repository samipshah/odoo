{
    "name": "Darling Muesco: Roles and Export Control",
    "summary": "Super Admin and Admin roles, jobs for employees, and an approval for every export.",
    "version": "20.0.1.0.0",
    "category": "Administration",
    "license": "LGPL-3",
    "author": "Darling Muesco",
    "depends": ["hr", "auth_signup", "sale_management", "purchase", "stock", "mrp", "account", "project"],
    "data": [
        "security/groups.xml",
        "security/ir.access.csv",
        "data/jobs.xml",
        "views/export_request_views.xml",
        "views/hr_employee_views.xml",
        "views/access_job_views.xml",
    ],
    "assets": {"web.assets_backend": ["dm_access/static/src/**/*"]},
    "installable": True,
}
