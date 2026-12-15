# Portal: Product username/password login

## Final flow (1 December 2026)

เลือก Product → กรอก username/password ของ Product นั้น → ISMS เรียก API ต้นทาง
เพื่อตรวจรหัสผ่าน → ตรวจองค์กร/สิทธิ์ → ตั้ง session ของ Portal → เข้าดูเคส

- ไม่ใช้ Magic Link, ไม่ขอลิงก์อีเมล และไม่เก็บรหัสผ่าน Product ใน ISMS
- App ID/Secret ยืนยันตัว ISMS กับ API ไม่ใช่หลักฐานยืนยันลูกค้า
- Product API ต้องตรวจรหัสผ่านจริง การค้นเจอ username อย่างเดียวไม่พอ
- ชื่อผู้ใช้ซ้ำกันได้ข้าม Product จึงเลือก Product ก่อน Login หรือใช้ `?product=geta`
- หลังเข้า ไม่แสดงปุ่มเลือก Product เคสและฟอร์มถูกจำกัดด้วย Product ของ session
- เปลี่ยนรหัสที่ Product แล้วใช้รหัสใหม่ตอน Login ครั้งถัดไป ไม่ต้อง sync รหัสมา ISMS
- การเปลี่ยนรหัสไม่ได้แปลว่า session ทุกเว็บถูกยกเลิกทันที หากต้องการต้องมี API/version
  สำหรับเพิกถอน session จากทีม Product เพิ่มเติม

## Current integration status

ยังไม่ได้รับ API specification/URL/App ID/Secret จริงจาก GETA / Logbook / EXAMPLUS
โค้ดเป็นตัวเชื่อมกลางตามสัญญาที่เสนอด้านล่าง และทดสอบด้วย HTTP mocks เท่านั้น
หน้าเว็บแสดง Product จากทะเบียน ISMS แต่ Product ที่ไม่มี auth endpoint จะขึ้นว่า
กำลังเตรียมเปิดให้บริการและกด Login ไม่ได้ ไม่มี demo-password หรือ local-email bypass
ต้องไม่อ้างว่าบัญชีบริษัท Login จริงได้ก่อนเชื่อมและทดสอบกับทีมต้นทาง

## Proposed server-side configuration

`PORTAL_DIRECTORIES` JSON (do not commit real secrets):

```json
{
  "geta": {
    "name": "GETA",
    "product_id": 2,
    "auth_url": "https://directory.example.org/isms/authenticate",
    "lookup_url": "https://directory.example.org/isms/lookup",
    "app_id": "replace-with-issued-app-id",
    "app_secret": "replace-with-issued-secret",
    "organization_map": {"source-school-42": 7}
  }
}
```

Local Product and organization IDs must exist and the customer system must be
active. Each key is an independent Product integration. Adapt the adapter when
teams provide their real contract; these URLs/header names are examples, not
known existing company endpoints.

1. Authentication: POST `auth_url` with `X-App-ID`, `X-App-Secret` and JSON
   `{"username":"entered-username","password":"entered-password"}`.
2. Account recheck: POST `lookup_url` with the same app headers and
   `{"login":"entered-username"}`. This cannot create a session by itself;
   it only revalidates an already authenticated session.
3. Successful response from either endpoint:

```json
{"subject":"stable-user-id","organization_id":"source-school-42","name":"Customer","email":"registered@example.org","active":true}
```

`active` must confirm entitlement to this Product, not just a global account.
IDs must be stable and not reassigned. Multi-project memberships in one Product
need an explicit contract; the adapter must not silently choose an organization.
Auth 401/403/404 produce one generic login failure. Timeout, redirects, bad payload,
invalid settings or server failures produce retryable 503 and no session.
HTTPS is mandatory, timeout five seconds, and app credentials never follow redirects.
Passwords are forwarded only for authentication, never put into URLs, logs,
JWTs, database records, cookies or source lookup calls. Validation errors are
sanitized so a malformed login request does not echo the password.

## Session and access checks

- Next.js requires same-origin login POSTs and stores the session in an HttpOnly,
  SameSite=Lax cookie. Browser JSON never receives the session token.
- Login response and server requests use no-store. Password fields clear on
  failure and when switching Product; successful navigation destroys the form.
- Backend JWT records Product key/source subject plus contact and organization;
  there is no password claim. Staff and Portal tokens remain separate.
- Each authenticated API request checks source identity, active account, current
  registered email and active local organization/Product registration.
- Case list/detail/create enforce Product, organization and own/organization
  contact scope on the server. Editing a URL/system ID cannot expand access.

## Local demo data consistency

When `APP_ENV=local` and `PORTAL_DEMO_ENABLED=true` (the Docker override used
for development), application startup runs the idempotent reference seed in
`backend/scripts/seed_demo.py`. This creates/normalizes the documented staff
accounts, demo contacts, products, teams, and product-to-tier routes on every
developer's MariaDB volume. It never runs outside local/demo mode. Existing
real customer data is not copied between machines; only the deterministic demo
dataset is shared through source control.
- Three attempts per exact Product/username per minute and 120 total per minute
  are tracked in the database. Add deployment/IP limits at the gateway too.
- Existing signed Product SSO intake remains available. Old email-link sessions
  and unscoped sessions are rejected. Magic-link routes return 410, old verify
  pages cannot issue cookies, and old token query parameters show a retirement notice.
- Historical magic-link tables/migrations remain for compatibility and archival
  cleanup; no new sign-in links or sign-in emails are issued.

## Deployment

Rebuild the backend/frontend and shared worker image, then run
`python -m alembic upgrade head` before startup. This branch includes the historical
additive revisions `por03_product_directory` and `por04_email_portal` already used
in local development. Do not reset the database or remove those migrations.
Backend must receive `PORTAL_DIRECTORIES`. No Product integration is enabled by
default and no existing customer password is copied into configuration.
Reply-notification email remains separate from login and is not removed.

## Manual checks

1. Open `/portal/login`: Product, username and password fields; no email-link button.
2. Before integration: choose an unconnected Product; see the pending state and
   disabled Login. This confirms the intended flow, not successful authentication.
3. With the Product team's test API configured: correct credentials log in directly;
   wrong credentials stay on Login with generic error and cleared password field.
4. Use the same username in two Products; confirm the chosen Product/organization
   is used and the session cannot see another Product's case or create its case.
5. Change Product password; old password fails and new password succeeds. Do not
   claim this alone revokes already open sessions.
6. Disable account/change registered email/remove system access; next account
   recheck must reject the session. Source outage must fail closed without fallback.
7. Open a historical Magic Link: no redemption form and no session created.
8. Open public status and return to Login; no redirect loop. After sign-in,
   case detail/history and new-case form should retain normal authorized behavior.

## Customer UI work retained in this PR

Customer details have paired equal-height cards, consistent gaps, a separated
back button/title, and responsive tables. Master-data name/description inputs
start at equal height. Text links use normal text with hover/keyboard emphasis
and retain navigation/download behavior. No Product filter buttons after login.

## Verification limits

Automated backend and browser tests use mock source APIs/isolated data. No actual
company credentials or live Product APIs have been verified. Real integration
and its credential-handling contract must be agreed with Product teams first.
The previous frontend lockfile installation reported existing dependency audit
findings (9 moderate / 1 critical); dependency updates are outside this change.

Latest local validation: backend 185 passed / 4 skipped; Portal browser tests 6 passed; changed-file ESLint and Docker production build (including TypeScript) passed.


## Local Demo mode (2 December 2026)

`PORTAL_DEMO_ENABLED=true` plus local/test/dev APP_ENV enables a separate Demo
email login. The local compose override enables it; the setting defaults to false.
Production/staging reject Demo login and Demo cookies even when the flag is true.

On `/portal/login`, Demo is selected by default when enabled. Choose a Product,
enter an existing active registry contact email, and press ทดลองเข้า Portal.
No Product password or Magic Link is used. Contact/organization and selected
Product system must be active. Ambiguous contacts are rejected, not silently
assigned. Demo sessions last one hour; changing/removing access or disabling the
Demo flag rejects them. A persistent Demo banner explains that case creation
writes to the current local database. Use development data only.

The ใช้บัญชี Product tab retains actual upstream username/password authentication
and stays unavailable until a real auth endpoint is configured. Demo does not
verify a company Product account, send email, or call Product APIs.
PR #17 was closed without merging. On 2 December the user requested a new PR into develop including the local Demo changes. No automatic merge is authorized.

Local demo account prepared: `demo.portal@example.com` (Portal Demo, MAI-Enterprise). Verified browser login for EXAMPLUS and GETA. No password or email delivery required. Existing `lol@example.com` belongs to an organization with no active Product instances in this database.

Latest Demo validation: targeted backend tests 28 passed; Portal browser tests 7 passed; changed-file ESLint and Docker frontend build passed. Live local Demo email login verified for EXAMPLUS and GETA. The earlier 185 passed / 4 skipped result predates Demo. Demo contact data is local only, not automatically seeded on other installations. Current Thai handoff: PORTAL-WORK-SUMMARY-2026-12-02.txt.
