# ADR-0068: Recognising parents' mobile-money payments automatically

Status: **Proposed**. The matching engine and channel A (paste) are **built (2026-12-17)** ahead of the
user's two decisions below, because they need no SMS permission and no provider samples; channel C and
provider-specific parsers remain undone.

## Context
Parents pay the school by sending mobile money (EVC Plus, Zaad, Sahal) to the school's number. Today
an Org Admin records each payment by hand (`POST /school-finance/parent-invoices/{id}/payments`,
ADR-0047). The user wants the system to recognise "money arrived from this parent's number" and mark
the invoice paid by itself, and an app for whoever collects the money.

Facts that shape the design:
- **No provider API.** There is no merchant API documentation for EVC Plus/Zaad in this repository
  (ADR-0022 left them as stubs for that reason), so a webhook from the provider is not available.
- **The only signal the school already receives** is the confirmation message on the phone that owns
  the receiving number: "you received $X from <number>" (wording differs per provider and changes
  without notice; we have no sample and must not invent a format).
- **Google Play restricts `READ_SMS`/`RECEIVE_SMS`** to apps whose core function is SMS handling and
  that pass a declaration review. A parent/driver/admin app asking for it risks rejection. A
  notification-listener permission is allowed but is reviewed and invasive.

## Decision
Build the *matching engine* now; feed it through the least risky channel first.

1. **Payment notice** (new `school_erp` aggregate `PaymentNotice`, organization-scoped): raw text,
   the provider's own transaction reference when present, parsed amount/currency/sender number,
   `received_at`, `source` (`share`, `manual`, `device`), `status`
   (`applied` / `needs_review` / `rejected`) and the `ParentPayment` it produced.
2. **Matching rule, conservative and deterministic.** Apply automatically only when *all* hold:
   exactly one active parent in that organization has the sender's number (normalised to `+252...`
   by the existing `normalize_phone_identifier`, also matching `alternate_phone`); the amount is
   greater than zero, in the organization's currency, and no more than that parent's outstanding
   balance; the month is open (ADR-0065); the notice is not a duplicate (provider reference or a hash
   of the normalised text becomes the `ParentPayment.idempotency_key`). Money is applied to the
   oldest unpaid invoice first, spilling to the next. Anything else is `needs_review`: the Org Admin
   sees it in a queue and picks the parent/invoice in one tap. **A wrong auto-match is worse than a
   slow one**, so the default on any doubt is review, never a guess.
3. **Parsing is tolerant and honest.** It extracts a currency amount, phone numbers and a reference
   with generic patterns and leaves the rest. Provider-specific parsers are added only against real
   sample messages supplied by the school, each with tests built from those samples.
4. **Channels, in order of risk:**
   - **A. Share/paste (ships first, no special permission).** On the collector's phone the person
     long-presses the confirmation SMS and shares it to RAAD, or pastes it. Works under Play policy.
   - **B. Provider API** if and when the school obtains a merchant account with documented callbacks:
     it posts into the same `PaymentNotice` pipeline through a signed webhook (ADR-0022's pattern).
   - **C. Dedicated collection phone** reading SMS or notifications automatically, distributed
     **outside Play** (direct APK) or via a separate app that passes the SMS declaration. Not part of
     the public parent/driver/admin app.
5. **Authorization.** New permissions `school_erp.payment_notices.create|list|review`, granted to
   `org_admin` only (and `list` to RAAD finance staff read-only). Notices never carry another
   organization's data; a parent never sees them. The collector uses an ordinary Org Admin login.
6. **Audit and safety.** Every notice and every auto-application flows through the outbox/audit
   pipeline (ADR-0007). An auto-applied payment can be voided by the existing void flow.
   The parent is told by notification when their payment is recognised.

## Decisions needed from the user
1. Which channel first: **A (share/paste, recommended, ships with the next release)**, or also plan **C**
   with a separate collection phone outside the Play listing?
2. Please send 5-10 real confirmation messages (hide the names if you wish; the amounts and format
   matter) from each provider the school uses, so the parsers are written against real text.

## Consequences
New table `erp_payment_notices` and three permissions in a migration; no change to the parent app.
The public app's permission list stays free of SMS access. Until real samples exist the engine runs
generic parsing and sends nearly everything to review, which is the intended safe behaviour.

## Implemented (2026-12-17)
- `erp_payment_notices` (migration `c0d1e2f3a4b5`), permissions `school_erp.payment_notices.list`
  (org_admin, RAAD staff) and `.manage` (org_admin only).
- `POST/GET /school-finance/payment-notices`, `POST .../{id}/assign` (a person picks the parent) and
  `POST .../{id}/reject`. The mobile Org Admin finance screen has a "Payment messages" screen that pastes
  the text and lists results. **The assign step has no mobile screen yet** (web/another pass); a held
  notice can be rejected from mobile.
- The phone lookup goes through `ParentPhoneLookupPort` (adapter in `core/di/erp_adapters.py`) using
  `transport_ops`' own application service; it matches `phone` and `alternate_phone`, active parents only.
- Duplicate guard: the provider reference when one is labelled, else a hash of the normalised text, unique
  per organization; each recorded payment carries an idempotency key derived from notice + invoice.
- **Not built:** Android "share to RAAD" (needs an intent filter and a share-receiving plugin, a new
  dependency that needs approval), automatic SMS/notification reading, provider-specific parsers.
- **Verified:** unit tests for parsing and the matching rule, and PostgreSQL tests for storage and the
  duplicate guard. **Not verified:** a full pay-through against real parent invoices over HTTP, and any real
  provider message.
