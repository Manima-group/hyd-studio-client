# Administrator guide (Owner / Admin)

## First day
1. Sign in with the account created by `hyd create-admin`. Open **My account** and turn on two-step sign-in.
2. **Settings → Organization**: legal and display name, address, phone, email, GSTIN, website, logo. These appear on PDFs and the client portal.
3. **Settings → Document numbers**: prefixes, digits and yearly restart for projects, quotations, invoices, receipts, change orders, material requests, purchase orders and service requests. Numbers are assigned only when a document is issued.
4. **Settings → Taxes**: add the tax rates your accountant confirms (for example GST split into CGST and SGST). A rate is a draft until approved; only approved rates can be used.
5. **Settings → Terms**: quotation, invoice and handover terms. Editing creates a new version; issued documents keep the version they used.
6. **Settings → Templates**: project stage/task outlines. Write `# Stage | weight` lines with `- Task` lines under them, add `[photo]` to require photo evidence.
7. **Settings → General**: approval thresholds, quotation validity, attendance defaults, client upload limits.

## People and permissions
- **People → Invite person**: enter email and name, choose roles, then share the one-time link shown (it is shown once). The person sets their own password.
- One person can hold several roles. Their permissions add up. Use **Permission overrides** to grant or deny a single permission, for all projects or one project. A deny always wins.
- Approvals that move money or verify work need a second person; nobody can approve what they recorded themselves.
- **Sign out all devices** ends a person's sessions immediately. **Password reset link** creates a one-time link.
- **Support access** gives a support engineer time-limited access; every action is audited.

## Oversight
- **Approvals** lists everything waiting for you, grouped by type. Your own submissions are never shown to you.
- **Audit trail** shows who did what and when. It cannot be edited.
- **Reports** run operational and finance reports and export CSV.
