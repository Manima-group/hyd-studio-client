# Permission and approval matrix

Generated from `apps/api/hyd/core/permissions.py` (`ROLE_PRESETS`). Roles are data: an administrator can edit them in **People → Roles**, and per-person grant/deny overrides apply on top (deny always wins). Project scope is enforced separately: unless a person holds `projects.all`, they only reach projects they are a member of, and anything outside scope answers 404.

Role presets are a starting point for a small team: one person can hold several roles and gets the union of their permissions in one sign-in.

**Owners and admins.** There can be any number of owners, all with the same access; each gets the notifications, and the first to decide settles an approval. An admin sees and does what an owner does and creates the other people, except that only an owner can add, change, switch off or reset an owner, two-step sign-in included. Nobody can hand out access that they do not have themselves. At least one owner who can sign in always remains; somebody who has not yet accepted the invitation does not count (`services/people.py`).

**The office team is on every project.** Whoever issues invoices (`invoices.manage`) or places orders (`procurement.manage`) is added as a member of each new project, and of every running project when they are given such a role, so that accounts and procurement can work without being added by hand. They are ordinary members: an administrator can remove them from a project, and they are not put back (`services/office_team.py`).

| Permission | Meaning | Owner | Admin | Project Manager | Interior Designer | Site Supervisor | Worker / Contractor | Accounts | Procurement |
|---|---|---|---|---|---|---|---|---|---|
| `admin.users` | Manage people, roles, permission grants and project membership | ✓ | ✓ |  |  |  |  |  |  |
| `admin.settings` | Manage organization identity, numbering, units, templates and thresholds | ✓ | ✓ |  |  |  |  |  |  |
| `admin.audit` | View the audit log | ✓ | ✓ |  |  |  |  |  |  |
| `tax.configure` | Maintain accountant-reviewed tax configuration | ✓ | ✓ |  |  |  |  | ✓ |  |
| `projects.all` | Access every project without membership | ✓ | ✓ |  |  |  |  |  |  |
| `projects.view` | View assigned projects | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `projects.manage` | Create projects, edit details and change project status | ✓ | ✓ | ✓ |  |  |  |  |  |
| `crm.manage` | Manage clients, properties, enquiries, follow-ups and site visits | ✓ | ✓ | ✓ |  |  |  |  |  |
| `visits.approve` | Approve completed site visits, or send them back to the visitor | ✓ | ✓ |  |  |  |  |  |  |
| `survey.edit` | Record site surveys and room measurements | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |
| `survey.verify` | Verify submitted measurement revisions | ✓ | ✓ | ✓ |  |  |  |  |  |
| `survey.publish` | Publish verified measurements to the client | ✓ | ✓ | ✓ |  |  |  |  |  |
| `design.manage` | Upload and revise designs | ✓ | ✓ | ✓ | ✓ |  |  |  |  |
| `design.publish` | Send design versions for client decision | ✓ | ✓ | ✓ | ✓ |  |  |  |  |
| `costing.view` | See internal costs, supplier rates and margins | ✓ | ✓ |  |  |  |  |  |  |
| `estimate.manage` | Prepare internal estimates | ✓ | ✓ |  |  |  |  |  |  |
| `estimate.approve` | Approve estimates and project budgets | ✓ | ✓ |  |  |  |  |  |  |
| `quote.manage` | Prepare quotation drafts and revisions | ✓ | ✓ | ✓ |  |  |  | ✓ |  |
| `quote.issue` | Issue reviewed quotations and record offline acceptance | ✓ | ✓ | ✓ |  |  |  | ✓ |  |
| `changeorder.request` | Raise change orders | ✓ | ✓ | ✓ |  |  |  |  |  |
| `changeorder.approve` | Owner approval of change orders | ✓ | ✓ |  |  |  |  |  |  |
| `tasks.manage` | Plan stages, tasks, dependencies and assignments | ✓ | ✓ | ✓ |  |  |  |  |  |
| `tasks.submit` | Submit updates on own assigned tasks | ✓ | ✓ |  | ✓ | ✓ | ✓ |  |  |
| `tasks.verify` | Verify or return submitted task work | ✓ | ✓ | ✓ |  | ✓ |  |  |  |
| `milestones.verify` | Review milestones | ✓ | ✓ | ✓ |  |  |  |  |  |
| `reports.daily` | Submit daily site reports | ✓ | ✓ | ✓ |  | ✓ |  |  |  |
| `updates.publish` | Review and publish client-facing updates and photos | ✓ | ✓ | ✓ |  |  |  |  |  |
| `attendance.self` | Check in and out on assigned sites | ✓ | ✓ |  |  | ✓ | ✓ |  |  |
| `attendance.review` | Review attendance exceptions | ✓ | ✓ | ✓ |  | ✓ |  |  |  |
| `attendance.adjust` | Approve attendance corrections as independent approver | ✓ | ✓ |  |  |  |  |  |  |
| `attendance.configure` | Configure site geofences and attendance policy | ✓ | ✓ | ✓ |  |  |  |  |  |
| `materials.request` | Raise material requests | ✓ | ✓ | ✓ |  | ✓ | ✓ |  |  |
| `materials.validate` | Manage material requests for a site | ✓ | ✓ | ✓ |  | ✓ |  |  |  |
| `materials.approve` | Approve purchase orders; with owner approval, material requests | ✓ | ✓ |  |  |  |  |  | ✓ |
| `procurement.manage` | Manage vendors, purchase orders, deliveries and returns | ✓ | ✓ |  |  |  |  |  | ✓ |
| `stock.adjust` | Record documented stock adjustments | ✓ | ✓ |  |  |  |  |  | ✓ |
| `bills.submit` | Submit site bills | ✓ | ✓ | ✓ |  | ✓ | ✓ |  | ✓ |
| `bills.verify` | Project verification of bills (attribution) | ✓ | ✓ | ✓ |  |  |  |  |  |
| `bills.review` | Accounts review of bills | ✓ | ✓ |  |  |  |  | ✓ |  |
| `bills.approve` | Approve expenses | ✓ | ✓ |  |  |  |  |  |  |
| `finance.view` | View budgets, collections and finance summaries | ✓ | ✓ | ✓ |  |  |  | ✓ |  |
| `invoices.manage` | Prepare and issue client invoices | ✓ | ✓ |  |  |  |  | ✓ |  |
| `payments.record` | Record offline client payments | ✓ | ✓ |  |  |  |  | ✓ |  |
| `payments.verify` | Verify recorded payments and approve reversals | ✓ | ✓ |  |  |  |  | ✓ |  |
| `vendorpayments.manage` | Record vendor payments | ✓ | ✓ |  |  |  |  | ✓ |  |
| `media.upload` | Upload project photos and documents | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |
| `client_access.manage` | Create, rotate and revoke client access | ✓ | ✓ | ✓ |  |  |  |  |  |
| `quality.manage` | Run inspections, snags and handover checklists | ✓ | ✓ | ✓ |  | ✓ |  |  |  |
| `quality.verify` | Verify snag corrections and approve waivers | ✓ | ✓ | ✓ |  |  |  |  |  |
| `handover.finalize` | Finalize handover | ✓ | ✓ |  |  |  |  |  |  |
| `warranty.manage` | Manage warranty items and service tickets | ✓ | ✓ | ✓ |  |  |  |  |  |
| `reports.view` | View and export reports | ✓ | ✓ | ✓ |  |  |  | ✓ |  |

## Independent approval (segregation of duties)

The server refuses these when the approver is the same person who created, estimated, recorded or submitted the item, whatever roles they hold (`self_approval_forbidden`). A second eligible person must act; if none exists, the item stays pending and appears in **Approvals** for whoever is eligible.

| Action | Who cannot do it (server check in `apps/api/hyd/routers`) |
|---|---|
| Verify a recorded client payment, or reject it | The person who recorded it (`finance.py`) |
| Approve a payment reversal | The person who requested the reversal (`finance.py`) |
| Cancel an issued invoice | The person who issued it (`finance.py`) |
| Verify, review or approve an expense bill | The person who submitted it; above the configured bill threshold, approval also needs someone other than the accounts reviewer (`finance.py`) |
| Reverse an approved expense or pay a bill | The submitter (and for reversal, the approver) (`finance.py`) |
| Reverse a vendor payment | The person who recorded it (`finance.py`) |
| Owner decision on a change order | The requester and the estimator (`estimates.py`) |
| Verify or return submitted task work | The submitter, the person it was recorded on behalf of, and the assignee (`projects.py`) |
| Review a daily site report | Its author (`projects.py`) |
| Approve a material request | The requester, and anyone who is not an administrator (`materials.approve` with `estimate.approve`). An administrator's own request goes to another administrator, else another purchase approver (`services/material_requests.py`) |
| Approve a site visit | The visitor, unless they are an administrator (`visits.approve`), who may approve their own visit; the audit trail marks it `self_approved` (`services/enquiry_flow.py`) |
| Approve a purchase order | Its creator (`procurement.py`) |
| Resolve an attendance exception or correction | The person it is about (`attendance.py`) |
| Verify a snag correction | The person who corrected it (`quality.py`) |
| Verify a resolved service ticket | Its assignee (`quality.py`) |

A quotation without GST can only be issued by someone with `tax.configure`. The quotation and invoice template is changed with `admin.settings`; saved terms by anyone who prepares quotations (`quote.manage`) or invoices (`invoices.manage`), or has `admin.settings`.

Measurement verification, quotation issue, tax-rate and terms approval are permission-gated but not independence-checked, so a two-person team can operate them; tighten this per the owner's approval policy if required (see the open decisions in `docs/requirements-checklist.md`).

## Client (portal) actions

Clients never sign in as staff. With a valid private link and access code they can: view published progress, photos, measurements and documents; respond to a quotation with **Approve**, **Request correction** or **Request new quotation** (there is no reject action anywhere), where **Ask for a discount** is a correction request that names a percentage; approve or ask for changes on design decisions; approve or decline change orders; send messages and reference photos; view verified payments and receipts; accept handover; raise warranty service requests after handover.
