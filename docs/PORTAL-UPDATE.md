# Portal product lookup → Magic Link

Branch: `feature/portal_update`, based on develop `3749507`.

## สรุป Flow ที่ปรับ

เลือก Product → กรอก username/อีเมล → ISMS เรียก API ของ Product ด้วย App ID/Secret
→ ส่ง Magic Link ไปยังอีเมลที่ระบบต้นทางยืนยัน → กดลิงก์และยืนยัน → ดู/แจ้งเคสของ Product นั้น

ไม่ต้องใช้หรือเก็บรหัสผ่าน Product และไม่ต้องสร้างระบบล็อกอินกลางใหม่
ตอนนี้ยังไม่มี API จริงจากทีม Product จึงทดสอบตัวเชื่อมด้วย API จำลอง
เมื่อยังไม่ตั้งค่า `PORTAL_DIRECTORIES` หน้าเว็บจะยังรับอีเมลผู้ติดต่อเดิม
อย่านำค่า URL/ID ตัวอย่างไปใช้กับข้อมูลจริงโดยไม่ตรวจสอบ

## What changes

The customer chooses a Product and enters its username or email. ISMS calls a
server-side directory API with its own App ID/App Secret, looks up the source
account and maps its organization to the local registry. It emails a one-time
15-minute link **only to the email returned by that trusted API**. Clicking the
link and confirming signs into ISMS. ISMS never requests or stores the customer's
Product password and does not distribute a shared cookie to Product websites.

App credentials authenticate ISMS to the directory; email possession authenticates
the customer. A successful directory lookup alone never creates a session.

The portal session is scoped to the selected Product and existing contact scope
(`own` or `organization`). Lists, case detail and case creation enforce that
boundary on the server. Each authenticated request rechecks the source account;
disabled accounts, changed email, changed source identity or removed product
access stop working. A source outage returns a retryable error, not access based
on stale data. No directory cache is used in this version.

`/portal/login?product=geta` preselects a configured Product; a changed URL never
grants access. Portal branding shows the Product after login. Case filters say
กำลังดำเนินการ / แก้ไขแล้ว / ปิดเคสแล้ว / ทั้งหมด.

## Integration status — not connected to real Product APIs yet

No actual GETA/GetX/Logbook API specification or credentials were supplied.
The adapter below is a **proposed ISMS contract**, tested with HTTP mocks. It must
be mapped to the company's actual API before claiming live integration. No
customer data was imported and no real email was sent during implementation.

Ask each Product team for:

- approved HTTPS lookup endpoint and authentication mechanism;
- stable user ID, authoritative registered email and account enabled flag;
- stable organization/project identifier and the mapping to ISMS organizations;
- whether one account can belong to multiple projects (this first contract
  requires one unambiguous organization per Product lookup; never pick one silently);
- required availability/rate limits and approval for customer-directory access.

If a Product's response/auth format differs, adapt `portal_directory.lookup()`;
do not change the customer-facing session or trust browser-supplied organization IDs.

## Proposed API contract

Server-side configuration `PORTAL_DIRECTORIES` is JSON, with one key per Product.
Do not put App Secret in frontend env, URLs, source control or logs.

```json
{
  "geta": {
    "name": "GETA",
    "product_id": 2,
    "lookup_url": "https://directory.example.org/isms/lookup",
    "app_id": "replace-with-issued-app-id",
    "app_secret": "replace-with-issued-secret",
    "organization_map": {"source-school-42": 7}
  }
}
```

`product_id` and organization map values are **existing local IDs**, not the
example numbers above. Add GetX/Logbook or a new Product using another entry.
Only active local Products appear in the sign-in dropdown. Local organization
and active customer-system registration must also exist before a link is queued.

ISMS sends `POST lookup_url` with headers `X-App-ID`, `X-App-Secret` and JSON
`{"login":"entered-username-or-email"}`. HTTPS is mandatory; credentials never
follow redirects. Timeout is five seconds. Expected response:

```json
{
  "subject": "stable-user-123",
  "organization_id": "source-school-42",
  "name": "Customer name",
  "email": "registered@example.org",
  "active": true
}
```

Use HTTP 404 for unknown accounts. A disabled/unmapped/ineligible account receives
the same generic browser message as an unknown account. 401/403, redirects,
malformed data, invalid configuration and outages fail closed with a generic 503.
No token or recipient address is returned by the product-link request, including
local mode. Request throttling is shared in the database: 3 attempts per exact
Product/login per minute, plus 120 total requests per minute. The successful-link
resend delay is also 60 seconds. Deployment should add gateway/IP rate limits.

The source `active` flag must confirm current access to the selected Product,
not merely that a global directory account exists. Each configured endpoint/app
credential pair must enforce that Product's account membership.

The one-time link stores source Product/login/subject; identity mapping uses
Product + stable source subject. Source account IDs must not be reassigned.
Matching contacts by verified email stays within the mapped organization and
preserves existing `portal_scope` (new contacts default to `own`). This is not a
bulk contact import or a general replacement of registry contact emails.

## Compatibility and deployment

With empty `PORTAL_DIRECTORIES`, the existing registered-email login remains
available so development is usable before Product APIs exist. Configuring any
directory switches public login to Product selection and disables the unscoped
registry-email route and old unscoped sessions/links. Existing signed SSO intake
endpoints remain available. Newly exchanged SSO grants create Product-scoped
sessions, based on the already verified grant; these use local contact and
organization/Product eligibility checks, not the new email directory flow.

Rebuild backend, frontend **and the existing routing/mail worker**, then apply
`python -m alembic upgrade head` before startup. This adds three nullable fields
on `portal_magic_link` and a small rate-limit table; it does not replace customer
data. Pass `PORTAL_DIRECTORIES` to the backend (base compose now supports it).
Keep the mail worker running with `POR_SMTP_*` configured to deliver queued links.
Use the deployment's existing `PORTAL_BASE_URL` and HTTPS.

## Manual acceptance checks once the real API is available

1. Open `/portal/login`. Choose a Product, enter an existing username, request a
   link. Expect a generic confirmation. Inspect that the email arrives at the
   **source account's registered address**, not an arbitrary entered address.
2. Before clicking, confirm you cannot access `/api/portal/self/me` without a
   session. Click the email link and press เข้าสู่ระบบ. Expect correct customer,
   organization, Product heading and eligible systems only.
3. Create a case; view its detail and the list. An `own` contact cannot view a
   colleague's case; an `organization` contact can, within the same Product.
   Attempting another Product's case URL/system ID must be denied.
4. Try the same username in another Product with a different source account.
   Expect its own identity and Product context, not the first Product's account.
5. Change the Product password: request another email link and sign in normally
   (no copied password exists). Change registered email: an old unused link and
   active session must stop working; a new link goes to the current email.
6. Disable the source account or local organization/system. Expect no new link;
   existing sessions and pending links are denied at their next check.
7. Click a used link again, or wait over 15 minutes: expect rejection. Request
   repeatedly: expect throttling, with no duplicate successful email in 60 seconds.
8. Stop the directory API: expect a retryable error without logging in. Restore
   it and retry. No App Secret, token or customer email should appear in the
   request-link response or product-list response.
9. Test all four status filters against cases in their corresponding statuses.

Automated directory coverage uses `httpx.MockTransport`, not live customer APIs:

```powershell
Set-Location backend
python -m pytest tests/test_portal_directory.py tests/test_portal_self_service.py tests/test_portal_sso.py -q
```

## Verification on 1 December 2026

- Full backend suite: 183 passed / 4 skipped. Afterwards, the final directory
  and migration suite passed 17 tests, including SSO compatibility and status filters.
- Frontend lint, TypeScript check and production build passed.
- Browser tests on Edge: 3 passed, including mobile login, invalid Product and
  directory failure, Product branding and status filter requests.
- New migration upgraded/downgraded twice against a disposable SQLite schema
  while preserving an existing pending link. Alembic has one head.
- No live Product API, real SMTP delivery or live MariaDB migration was tested.
- Installing the existing frontend lockfile reported 10 dependency audit
  findings (9 moderate / 1 critical). This branch does not change dependencies;
  those findings need a separate dependency update/review.


## Product selection before the directory is connected

The public login page now lists all active Products from the ISMS catalogue.
Each card opens its own bookmarkable login context. Unconnected Products display
กำลังเตรียมเปิดให้บริการ and a disabled sign-in form; selecting a card never grants
access or falls back to an unscoped email session. Configured Products retain the
verified directory/Magic Link flow. Existing email login is explicitly separate
at `/portal/login?registry=1`, labelled Portal รวมสำหรับผู้ติดต่อ.
