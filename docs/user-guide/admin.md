# Administrator guide (Owner and Admin)

## First day
1. Sign in with the account created by `hyd create-admin`. Open **My account** and turn on two-step sign-in.
2. **Settings → Organization**: legal and display name, address, phone, email, GSTIN, website, logo. These appear on PDFs and the client portal.
3. **Settings → Document numbers**: prefixes, digits and yearly restart for projects, quotations, invoices, receipts, change orders, material requests, purchase orders and service requests. Numbers are assigned only when a document is issued.
4. **Settings → Taxes**: add the tax rates your accountant confirms (for example GST split into CGST and SGST). A rate is a draft until approved; only approved rates can be used.
5. **Settings → Terms**: the saved terms and conditions people tick on quotations and invoices, in each language, and which are ticked from the start. Write `{tax}` in a term to have the sentence on GST filled in to match the document. Below them are longer texts used as one block. **Settings → Quotation and invoice template**: colours, logo, the person who signs, the wording in each language, the client signature line and the PAID stamp, with a preview. Documents already sent do not change.
6. **Settings → Templates**: project stage/task outlines. Write `# Stage | weight` lines with `- Task` lines under them, add `[photo]` to require photo evidence.
7. **Settings → General**: approval thresholds, quotation validity, the payment splits offered on quotations, days to pay an invoice, the bank or UPI details printed on invoices, attendance defaults, client upload limits.

## People and permissions
- **People → Invite person**: enter email and name, choose roles, then share the one-time link shown (it is shown once and works for 7 days). The person sets their own password.
- Accounts and procurement people are put on every running project by themselves. Everyone else sees the projects you add them to.
- You can have several **owners**. To add one, invite the person and choose *Owner*. Only an owner can do that, and only an owner can change or switch off another owner. The app never lets the last owner who can sign in be removed.
- An **admin** runs the office with the owners and adds everybody else.
- Everyone signs in on the same page with their own email and password, and sees only the screens of their own role.
- One person can hold several roles. Their permissions add up. Use **Permission overrides** to grant or deny a single permission, for all projects or one project. A deny always wins.
- Approvals that move money or verify work need a second person; nobody can approve what they recorded themselves.
- **Sign out all devices** ends a person's sessions immediately. **Password reset link** creates a one-time link.
- **Two-step sign-in**: each person turns it on or off in **My account**; turning it off asks for the password and a current code. If somebody loses their phone, press **Reset two-step sign-in** beside their name in **People**. They are signed out everywhere and sign in with only their password until they set it up again. Only an owner can reset another owner, and nobody can reset their own, so keep at least two owners.
- **Support access** gives a support engineer time-limited access; every action is audited.

## From enquiry to project
1. **Enquiries → New enquiry**: add the client and what they need. The lead starts as *New*. Under **Site location**, save the exact place: paste the link from the maps app (Share, then copy link) or the coordinates, or use your phone's location when you are at the site. The visitor and, later, everyone on the project get a **Directions** button that opens the route in their maps app. Without an exact place, directions use the address. You can change it later on the enquiry or the project overview.
2. **Schedule site visit**: choose the time, the person who will go (you, a manager, a designer or a site supervisor), the address and the priority. The visit appears on that person's dashboard and they are notified.
3. The assigned person starts the visit, records whether the client approves measurements and photos, adds them, and submits the visit for approval. Only that person can record it. The stage moves by itself. If the client declines, the reason is recorded and the lead returns to *Contacted*, ready to reschedule or close.
4. **Approve the visit**: you get a "Site visit to approve" notification, and it is listed under **Approvals**. Check who went, the photos, room sizes, start time and where their phone was when they pressed Start. Approve it, or send it back with what is missing. The visitor is told either way, and the lead cannot move on until you approve. You can approve your own visit too, and the audit trail records that. Team members can never approve their own.
5. **Quotations**: prepare the quotation from the approved visit and issue it. The lead is won by itself when the client approves it. You can close a lead with a reason at any stage.
6. **Start the project**: the rooms and photos from the visit are copied into it.

Administrators get a short notification at every stage, including for changes they make themselves. The person who owns the enquiry is notified too. A lead cannot be won before the client approves a quotation.

## Oversight
- **Requests for materials or tools** come straight to you from the site supervisor, project manager or worker, on **Approvals** and **Materials**. Press **Check and approve**: you see the client, what it is needed for, the quantities, and how much of the same item the project already asked for. Confirm that the client's project needs it, then approve, or reject with a reason. The requester is told, and procurement is told when it is ready to order. Nothing can be ordered against a request before that.
- **Approvals** lists everything waiting for you, grouped by type. Your own submissions are never in that list; they are under **Sent by you**.
- **View** is on every item, on the Approvals page and on each project screen. It opens everything that was sent: amounts, quantities, dates, notes, who sent it, photos and files, and a warning when something is missing (no bill photo, no proof of payment, a possible duplicate). The approve or verify button is under those details, so nothing is approved unseen. Roles that may not see cost or prices do not see them here either.
- **Audit trail** shows who did what and when. It cannot be edited.
- **Reports** run operational and finance reports and export CSV.
