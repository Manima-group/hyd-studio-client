# Requirements checklist

Source of truth: the HYD Studio master build prompt (sections 1–20 and the QA matrix). Statuses:

- **TESTED**: implemented and covered by an automated test (named in Evidence) that passes.
- **IMPLEMENTED**: built and exercised by hand or through the UI build, without a dedicated automated test yet.
- **BLOCKED**: cannot be completed in local development; needs an owner decision, real devices, or an approved environment. The blocker is stated.
- **NOT STARTED**: not done.

Test locations: backend `apps/api/tests/` (pytest, 59 passing), web unit `apps/web/tests/unit/` (vitest, 22 passing), browser `apps/web/e2e/` (Playwright, desktop and mobile, 14 passing). Exact commands and results are in [test-evidence.md](test-evidence.md).

## Build rules (prompt preamble)

| # | Requirement | Status | Evidence |
|---|---|---|---|
| R1 | Read prompt and HTML reference; rebuild UI as reusable components (no iframe, no demo JS, no role switcher) | IMPLEMENTED | `apps/web/src/components/ui`, real sign-in at `/login`, no role selector in code |
| R2 | Neutral role labels; no real names, honorifics, business data or credentials in code, fixtures, docs | TESTED | `scripts/scan_sensitive.py` (run in CI); fixtures use `Sample …` and `@example.com` only |
| R3 | Branding HYD Studio; credit configurable (`NEXT_PUBLIC_TECH_CREDIT`); business details from settings | IMPLEMENTED | `components/shell.tsx`, Settings → Organization |
| R4 | No client Reject Quotation action, state, API or validation branch | TESTED | `test_no_client_reject_state_exists`, `test_quote_approval_invoice_and_verified_payment` (REJECT → 422), `tests/unit/i18n.test.ts`, e2e `quote-approval.spec.ts` |
| R5 | One identity, union of role permissions, project-scoped restrictions | TESTED | `test_multi_role_user_still_cannot_self_approve_bill`, `test_project_deny_override_wins`, `test_granted_permission_appears_and_revoked_permission_is_denied` |
| R6 | Decimal math, persistent records, server-controlled transitions, pagination, accessible controls | TESTED | `test_core.py` calculations, `test_advance_rejects_illegal_transition` |
| R7 | Engineering plan, ADRs, inventory, traceability matrix, risks, repo structure | IMPLEMENTED | [engineering-plan.md](engineering-plan.md), [traceability.md](traceability.md) |
| R8 | Requirements checklist with statuses and evidence | IMPLEMENTED | this file |
| R9 | No production deploy, real credentials, external services, spend or secrets | IMPLEMENTED | `.env.example` placeholders only; admin created by CLI with operator-set password |
| R10 | Admin bootstrap without a shipped password; dev fixtures refuse to run outside development/test | TESTED | `hyd create-admin`, `hyd dev-fixtures` guard; e2e global setup uses it |

## Sections 1–16

| § | Capability | Status | Evidence |
|---|---|---|---|
| 1 | Approved boundaries: no paid AI, WhatsApp API, payment gateway, continuous GPS, native app | TESTED | WhatsApp is a manual `wa.me` share (`access.tsx`); `test_exceptions_are_reasoned`; OCR off by default (`ocr_mode=off`) |
| 2 | Roles and project-level authorization, 404 outside scope, field restrictions (costing) | TESTED | `test_unassigned_staff_get_404_and_workers_cannot_see_finance`, `test_project_deny_override_wins` |
| 3 | Lifecycle state machines (enquiry → warranty) | TESTED | `hyd/core/workflow.py`, `test_advance_rejects_illegal_transition` |
| 4.1 | Dashboard, CRM, enquiries, follow-ups, site visits, conversion to project | IMPLEMENTED | `/`, `/enquiries`; e2e signs in to dashboard |
| 4.2 | Owner estimation: costs, wastage, overhead, contingency, margin, budgets | TESTED | `routers/estimates.py`; `test_room_area_times_rate`; budget approval in UI |
| 4.3 | Quotation builder, revisions, issue freeze, PDF | TESTED | `test_quote_approval_invoice_and_verified_payment`, `test_quotation_pdf_renders_each_language_with_repeated_headers`, `test_document_discount_is_allocated_and_reconciles` |
| 4.4 | Design versions, client decision | IMPLEMENTED | `design.tsx`, portal Decisions tab |
| 5 | Planning: rooms, stages, tasks, dependencies, weighted verified progress, reopen | TESTED | `test_weighted_progress_only_counts_verified`, `test_task_progress_counts_only_independently_verified_work`, `test_dependency_cycle_detection` |
| 6 | GPS-assisted attendance (one-shot reading, geofence, exceptions, corrections) | TESTED | `test_attendance_inside_passes_outside_creates_exception`, `test_attendance_retry_is_deduplicated`, `test_haversine_known_distance` |
| 7 | Procurement: MR, PO, deliveries, returns, stock ledger, bills | TESTED | `test_procurement_delivery_and_no_negative_stock`, `test_duplicate_bill_is_flagged_not_discarded` |
| 8 | Local bill extraction, no external AI; manual correction; no auto-approval | TESTED | `test_rule_based_bill_parsing_with_arithmetic_check`, `test_extraction_job_on_uploaded_pdf_produces_editable_draft`, `test_absent_fields_are_never_invented` |
| 9 | Budget, invoices, offline payments, verification, receipts, reversal, refund | TESTED | `test_quote_approval_invoice_and_verified_payment`, `test_final_invoice_takes_exact_remainder`, `test_payment_reversal_needs_a_second_person`, `test_invoice_pdf_renders`, `test_auto_invoices.py`, e2e `billing.spec.ts` |
| 10 | Private client access: link + separate code, lockout, rotate, revoke, no pre-auth data | TESTED | `test_portal_reveals_nothing_before_verification_and_locks`, `test_revoke_and_rotate_end_client_sessions`, e2e `portal.spec.ts` |
| 11 | Photos (metadata stripped), publication review, inspections, documents, warranty | TESTED | `test_uploaded_photo_has_location_metadata_stripped`, `test_client_cannot_read_unpublished_or_other_project_media`, `test_handover_blocked_by_snags_then_finalized_with_client_acceptance` |
| 12 | Responsive PWA, offline drafts, en/te/hi | TESTED | `public/sw.js`, `lib/offline.ts`, e2e mobile project, `tests/unit/i18n.test.ts`, `npm run i18n:check` |
| 13 | Architecture: modular monolith, jobs, private storage, Compose | IMPLEMENTED | [engineering-plan.md](engineering-plan.md), `infra/docker-compose.yml`; both images built and smoke-tested locally |
| 14 | Logical database design with constraints and audit | TESTED | 89 tables in `migrations/versions/20261217_0001_initial_schema.py`; append-only audit trigger exercised by tests |
| 15 | Versioned REST API | IMPLEMENTED | `/api/v1`, `packages/contracts/openapi.json` (250 paths), checked in CI |
| 16 | Security: CSRF, sessions, rate limits, uploads, headers, idempotency | TESTED | `test_security.py` (13 tests) |

## Section 17 QA acceptance matrix

| ID | Expected behavior | Status | Evidence |
|---|---|---|---|
| 01 | Unassigned staff blocked from other projects and private costing, also via API | TESTED | `test_unassigned_staff_get_404_and_workers_cannot_see_finance`, e2e worker test |
| 02 | Invalid/expired/revoked client code rejected; rate limit; no pre-auth data | TESTED | `test_portal_reveals_nothing_before_verification_and_locks`, `test_revoke_and_rotate_end_client_sessions`, e2e |
| 03 | Client cannot read unpublished photos, internal finance or GPS via guessed IDs | TESTED | `test_client_cannot_read_unpublished_or_other_project_media`, `test_uploaded_photo_has_location_metadata_stripped` |
| 04 | GST presentation and decimal arithmetic reconcile; approved tax settings | TESTED | `test_package_with_gst_and_thirty_percent_invoice`, `test_inclusive_tax_backs_out_tax`, `test_document_discount_is_allocated_and_reconciles` |
| 05 | Approved quote/design version immutable; revision needs fresh acceptance | TESTED | `test_client_requests_correction_and_staff_revises` |
| 06 | Change order changes scope/budget/timeline only with approvals; no self-approval | TESTED | `test_change_order_needs_independent_owner_and_client_approval` |
| 07 | Unverified worker work does not inflate progress; return triggers rework | TESTED | `test_task_progress_counts_only_independently_verified_work` |
| 08 | Progress weights and dependencies validated; reopening audited | TESTED | `test_dependency_cycle_detection`, `test_weighted_progress_only_counts_verified` |
| 09 | GPS outside/inaccurate/denied/stale/offline → exception; no continuous tracking | TESTED | `test_exceptions_are_reasoned`, `test_outside_working_window`, `test_attendance_retry_is_deduplicated` |
| 10 | Duplicate check-in/out deduplicated; corrections logged and approved | TESTED | `test_attendance_retry_is_deduplicated`; correction approval independence in `attendance.py` |
| 11 | Partial receipt, return and stock variance reconcile with PO and ledger | TESTED | `test_procurement_delivery_and_no_negative_stock` |
| 12 | Duplicate bill flagged; poor OCR correctable; no approval from extraction | TESTED | `test_duplicate_bill_is_flagged_not_discarded`, `test_missing_dimensions_are_not_invented` |
| 13 | No network OCR/API; strict no-ML mode never initializes a neural engine | TESTED | `test_rule_based_bill_parsing_with_arithmetic_check`; default `HYD_OCR_MODE=off` |
| 14 | Unsafe/oversize/malware/failed upload handled without exposure | TESTED | `test_upload_rejects_malware_and_disguised_files`, `test_upload_fails_closed_when_configured_scanner_is_down` |
| 15 | Offline payment pending until verified; allocation, reversal and receipt reconcile | TESTED | `test_quote_approval_invoice_and_verified_payment`, `test_payment_reversal_needs_a_second_person` |
| 16 | WhatsApp opens a manual share only; no automatic send or fake delivery receipt | IMPLEMENTED | `access.tsx` uses `wa.me` links; share log records "shared", never "delivered" |
| 17 | Offline draft retry idempotent; revoked permission rejected; conflicts reviewed | TESTED | Idempotency-Key replay in `test_quote_approval…`, `test_attendance_retry_is_deduplicated`, `test_granted_permission_appears_and_revoked_permission_is_denied` |
| 18 | English/Telugu/Hindi UI and PDFs legible | TESTED (machine), BLOCKED (human review) | `test_quotation_pdf_renders_each_language_with_repeated_headers`, `i18n.test.ts`, e2e language switch. Telugu and Hindi wording needs a fluent reviewer: see [i18n.md](i18n.md) |
| 19 | Handover blocked by missing mandatory quality items; waivers documented | TESTED | `test_handover_blocked_by_snags_then_finalized_with_client_acceptance` |
| 20 | Post-handover warranty tracked without editing the finalized project | TESTED | same test (warranty + client view after finalize) |
| 21 | Logout/revoke, cache isolation, export filtering, field-level scope | TESTED | `test_revoke_and_rotate_end_client_sessions`, `test_reports_respect_permissions_and_csv_is_safe`, `test_password_hash_and_tokens_never_serialized`; service worker never caches `/api/` |
| 22 | Mobile/tablet/desktop, 320 px, keyboard, PWA | IMPLEMENTED | e2e runs desktop and Pixel 7; real-device and 320 px review is **BLOCKED** on owner devices |
| 23 | Load, job failure/retry, restore and rollback | IMPLEMENTED (restore drill), NOT STARTED (load test) | Restore drill in [runbooks/backup-restore.md](runbooks/backup-restore.md); no load test has been run |
| 24 | Full UAT enquiry → warranty including change order | BLOCKED | Automated coverage spans the chain in pieces (see above); owner UAT sign-off is required |

## Section 20 (latest detailed requirements)

| § | Requirement | Status | Evidence |
|---|---|---|---|
| 20.1 | Two management accounts, multi-role RBAC, grant/revoke without re-login | TESTED | `test_multi_role_user_still_cannot_self_approve_bill`, `test_granted_permission_appears_and_revoked_permission_is_denied` |
| 20.2 | Room-wise measurement (ft/in segments, deductions, bases), BOQ, rate pricing | TESTED | `test_measurement_510_sqft_verified_published_to_client`, `test_feet_and_inches`, `test_openings_are_deducted`, `test_manual_quantity_requires_reason` |
| 20.3 | Quotation builder, acceptance with exactly three client actions | TESTED | `test_quote_approval…`, e2e `quote-approval.spec.ts` |
| 20.4 | Invoice generator, collections, reconciliation, no overbilling | TESTED | `test_final_invoice_takes_exact_remainder`, `test_package_with_gst_and_thirty_percent_invoice` |
| 20.5 | Toasts: top-right, 5.5 s, max 4, pause on hover/focus, screen reader roles | TESTED | `tests/unit/toast.test.tsx` |
| 20.6 | Screen inventory connected to data | IMPLEMENTED | see [traceability.md](traceability.md) |
| 20.7 | Additional DB/API contracts | IMPLEMENTED | `packages/contracts/openapi.json` |

## Section 20.8 release acceptance tests

| # | Scenario | Status | Evidence |
|---|---|---|---|
| 1 | Combined roles, grant finance then revoke → API denied | TESTED | `test_granted_permission_appears_and_revoked_permission_is_denied` |
| 2 | Same identity cannot self-approve via another role; second identity can | TESTED | `test_multi_role_user_still_cannot_self_approve_bill`, `test_payment_reversal_needs_a_second_person` |
| 3 | 25′6″ × 20′ = 510 sq ft; ₹120 → ₹61,200; 2,000 × ₹500 = ₹10 lakh; invalid input rejected | TESTED | `test_measurement_510_sqft_verified_published_to_client`, `test_room_area_times_rate`, `test_package_with_gst…` |
| 4 | Quote editing, tax modes, rounding, frozen issue, multilingual PDF | TESTED | `test_inclusive_tax_backs_out_tax`, `test_invalid_discount_rejected`, `test_quotation_pdf_renders_each_language…` |
| 5 | Correction / new quote / revision / approve latest; no reject; stale not approvable | TESTED | `test_client_requests_correction_and_staff_revises`, `test_no_client_reject_state_exists` |
| 6 | Accepted quote → invoices; no overbilling; offline payment verification | TESTED | `test_quote_approval…`, `test_final_invoice_takes_exact_remainder` |
| 7 | Photos/measurements only after publish; client uploads separate; progress after verification | TESTED | `test_client_cannot_read_unpublished_or_other_project_media`, `test_measurement_510_sqft_verified_published_to_client`, `test_staff_sees_and_answers_client_feedback` |
| 8 | Toast behaviour, no raw server errors, reduced motion, locales | TESTED | `toast.test.tsx`, `errorText()` maps server errors to translated text |
| 9 | PWA offline drafts, reconnect, revocation, location denied → review | IMPLEMENTED | `lib/offline.ts`, `shell.tsx` sync; denied location covered by `test_attendance_retry_is_deduplicated` |
| 10 | Clean checkout builds, migrations from empty DB, no demo names/credentials | TESTED | CI workflow; e2e global setup migrates an empty database; `scripts/scan_sensitive.py` |
| 11 | Full browser journey enquiry → warranty on desktop and mobile | BLOCKED | Partial automated browser coverage; complete journey is part of owner UAT |

## Open owner decisions (configuration, not scope)

These are safe defaults today and adjustable without code changes: tax rates and invoice rules (accounts review), approval thresholds (`approval.*` settings), GPS radius/accuracy/window, client session and code expiry, OCR mode (off until the owner confirms local OCR fits the no-AI policy), file size limits, retention periods, hosting location, and whether measurement verification, quotation issue and tax approval must be independence-checked.
