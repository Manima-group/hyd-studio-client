"""Permission catalog and optional role presets.

Roles are data (table ``roles``); these presets are only inserted by ``hyd seed-config`` and can be
edited by an administrator afterwards. Permissions are additive; project scope and field restrictions
are applied separately by the access policy and always win.
"""

PERMISSIONS: dict[str, str] = {
    # Administration
    "admin.users": "Manage people, roles, permission grants and project membership",
    "admin.settings": "Manage organization identity, numbering, units, templates and thresholds",
    "admin.audit": "View the audit log",
    "tax.configure": "Maintain accountant-reviewed tax configuration",
    # Projects & CRM
    "projects.all": "Access every project without membership",
    "projects.view": "View assigned projects",
    "projects.manage": "Create projects, edit details and change project status",
    "crm.manage": "Manage clients, properties, enquiries, follow-ups and site visits",
    "visits.approve": "Approve completed site visits, or send them back to the visitor",
    # Survey & design
    "survey.edit": "Record site surveys and room measurements",
    "survey.verify": "Verify submitted measurement revisions",
    "survey.publish": "Publish verified measurements to the client",
    "design.manage": "Upload and revise designs",
    "design.publish": "Send design versions for client decision",
    # Estimates, quotes, change orders
    "costing.view": "See internal costs, supplier rates and margins",
    "estimate.manage": "Prepare internal estimates",
    "estimate.approve": "Approve estimates and project budgets",
    "quote.manage": "Prepare quotation drafts and revisions",
    "quote.issue": "Issue reviewed quotations and record offline acceptance",
    "changeorder.request": "Raise change orders",
    "changeorder.approve": "Owner approval of change orders",
    # Planning and execution
    "tasks.manage": "Plan stages, tasks, dependencies and assignments",
    "tasks.submit": "Submit updates on own assigned tasks",
    "tasks.verify": "Verify or return submitted task work",
    "milestones.verify": "Review milestones",
    "reports.daily": "Submit daily site reports",
    "updates.publish": "Review and publish client-facing updates and photos",
    # Attendance
    "attendance.self": "Check in and out on assigned sites",
    "attendance.review": "Review attendance exceptions",
    "attendance.adjust": "Approve attendance corrections as independent approver",
    "attendance.configure": "Configure site geofences and attendance policy",
    # Materials & procurement
    "materials.request": "Raise material requests",
    "materials.validate": "Manage material requests for a site",
    "materials.approve": "Approve purchase orders; with owner approval, material requests",
    "procurement.manage": "Manage vendors, purchase orders, deliveries and returns",
    "stock.adjust": "Record documented stock adjustments",
    # Expenses & finance
    "bills.submit": "Submit site bills",
    "bills.verify": "Project verification of bills (attribution)",
    "bills.review": "Accounts review of bills",
    "bills.approve": "Approve expenses",
    "finance.view": "View budgets, collections and finance summaries",
    "invoices.manage": "Prepare and issue client invoices",
    "payments.record": "Record offline client payments",
    "payments.verify": "Verify recorded payments and approve reversals",
    "vendorpayments.manage": "Record vendor payments",
    # Media / client
    "media.upload": "Upload project photos and documents",
    "client_access.manage": "Create, rotate and revoke client access",
    # Quality and aftercare
    "quality.manage": "Run inspections, snags and handover checklists",
    "quality.verify": "Verify snag corrections and approve waivers",
    "handover.finalize": "Finalize handover",
    "warranty.manage": "Manage warranty items and service tickets",
    "reports.view": "View and export reports",
}

ALL = sorted(PERMISSIONS)

ROLE_PRESETS: dict[str, dict] = {
    # An administrator runs the office with the owners. Only an owner can add, change or remove an owner (services/people.py).
    "owner": {"label": "Owner", "permissions": ALL},
    "admin": {"label": "Admin", "permissions": ALL},
    "manager": {
        "label": "Project Manager",
        "permissions": [
            "projects.view", "projects.manage", "crm.manage", "survey.edit", "survey.verify", "survey.publish",
            "design.manage", "design.publish", "tasks.manage", "tasks.verify", "milestones.verify",
            "reports.daily", "updates.publish", "attendance.review", "attendance.configure",
            "materials.request", "materials.validate", "bills.verify", "media.upload", "client_access.manage",
            "quality.manage", "quality.verify", "warranty.manage", "changeorder.request", "reports.view",
            "quote.manage", "quote.issue", "finance.view", "bills.submit",
        ],
    },
    "designer": {
        "label": "Interior Designer",
        "permissions": ["projects.view", "survey.edit", "design.manage", "design.publish", "media.upload", "tasks.submit"],
    },
    "supervisor": {
        "label": "Site Supervisor",
        "permissions": [
            "projects.view", "survey.edit", "tasks.verify", "reports.daily", "attendance.self",
            "attendance.review", "materials.request", "materials.validate", "bills.submit", "media.upload",
            "quality.manage", "tasks.submit",
        ],
    },
    "worker": {
        "label": "Worker / Contractor",
        "permissions": ["projects.view", "tasks.submit", "attendance.self", "bills.submit", "media.upload",
                        "materials.request"],
    },
    "accounts": {
        "label": "Accounts",
        "permissions": [
            "projects.view", "quote.manage", "quote.issue", "tax.configure", "bills.review",
            "finance.view", "invoices.manage", "payments.record", "payments.verify", "vendorpayments.manage",
            "reports.view",
        ],
    },
    "procurement": {
        "label": "Procurement",
        "permissions": ["projects.view", "materials.approve", "procurement.manage", "stock.adjust",
                        "bills.submit"],
    },
}

# Navigation modules -> permission(s) granting them (any of). Consumed by GET /me.
MODULES: dict[str, list[str]] = {
    "dashboard": ["projects.view", "projects.all"],
    "enquiries": ["crm.manage"],
    "site_visits": ["crm.manage", "survey.edit"],
    "projects": ["projects.view", "projects.all"],
    "surveys": ["survey.edit", "survey.verify", "survey.publish"],
    "design": ["design.manage", "design.publish"],
    "estimates": ["estimate.manage", "estimate.approve"],
    "quotations": ["quote.manage", "quote.issue"],
    "tasks": ["tasks.manage", "tasks.submit", "tasks.verify"],
    "attendance": ["attendance.self", "attendance.review", "attendance.configure"],
    "materials": ["materials.request", "materials.validate", "materials.approve", "procurement.manage"],
    "bills": ["bills.submit", "bills.verify", "bills.review", "bills.approve"],
    "invoices": ["invoices.manage", "finance.view", "payments.record", "payments.verify"],
    "payments": ["payments.record", "payments.verify", "vendorpayments.manage"],
    "photos": ["media.upload", "updates.publish"],
    "quality": ["quality.manage", "quality.verify", "handover.finalize", "warranty.manage"],
    "service": ["warranty.manage"],
    "client_access": ["client_access.manage"],
    "approvals": ["projects.view", "projects.all"],  # everyone: what waits for them, and what they sent
    "reports": ["reports.view"],
    "people": ["admin.users"],
    "settings": ["admin.settings", "tax.configure"],
    "audit": ["admin.audit"],
}
