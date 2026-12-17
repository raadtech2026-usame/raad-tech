# Releasing the RAAD mobile app to Google Play

Written 2026-12-17 (ADR-0067). The build itself is already automated; what is left are account and
listing steps only the account owner can do.

## What the repository already does
- `.github/workflows/mobile-pipeline.yml` builds a **signed** App Bundle (`app-release.aab`) when the
  `ANDROID_KEYSTORE_BASE64` and `KEY_PROPERTIES` secrets exist, and uploads it as the artifact
  `raad-tech-mobile-aab`. Without them it signs with the debug key, which Play refuses.
- `applicationId` is `so.raad.raad_mobile`; the version comes from `mobile/pubspec.yaml`
  (`1.2.0+9`). The number after `+` must go up on every upload.
- The privacy policy is `frontend/public/privacy.html`, served by the web dashboard at
  `https://<dashboard-domain>/privacy.html` once the frontend is deployed.

## Steps for the account owner
1. Create a Google Play Console developer account (one-time fee, identity verification).
2. Create the app "RAAD", default language Somali, add English.
3. **Keep the keystore** (`mobile/android/raad-release.jks` and its passwords) somewhere safe: an app
   can only ever be updated with the key it was first signed with. Prefer enrolling in Play App Signing.
4. Run the Mobile CI workflow, download the `raad-tech-mobile-aab` artifact, upload it to an
   **Internal testing** track first.
5. Store listing: name, short and full description (Somali + English), icon 512x512, feature graphic
   1024x500, at least two phone screenshots, a **contact email** (required), and the privacy-policy URL above.
6. Complete "App content": privacy policy, ads (none), app access (provide a test parent, driver and
   admin login for the reviewers), target audience (adults; not a children's app), data safety (below).
7. Promote to Production after the internal test is clean. A new personal developer account must first
   run a closed test with at least 12 testers for 14 days before production access (Google's rule for
   accounts created after Nov 2023; check the console for the current requirement).

## Data safety answers (match the privacy policy)
| Data | Collected | Shared | Purpose | Optional |
|---|---|---|---|---|
| Name, phone, email | yes | no | account, app functionality | no |
| Approximate/precise location | yes, only when the user taps "use my location" | no | app functionality (pickup stop) | yes |
| Audio | only during intercom started by an admin | no | app functionality | yes |
| Device or other IDs (push token) | yes | no | notifications | no |
| Financial info (invoice amounts) | yes | no | app functionality | no |
Encrypted in transit: yes. Users can request deletion: yes, through the school.

## Permissions to declare
`ACCESS_FINE_LOCATION` / `ACCESS_COARSE_LOCATION` (foreground, on demand only: no background location),
`RECORD_AUDIO` (intercom), `POST_NOTIFICATIONS`, `USE_FULL_SCREEN_INTENT` (urgent bus alerts; Play may ask
for a justification), `RECEIVE_BOOT_COMPLETED`, `VIBRATE`, `WAKE_LOCK`. **No SMS permission**: see ADR-0068.

## Not verified here
No Android SDK exists on the development machine, so no APK/AAB was built locally; the first build is the
CI run. Push notifications need a Firebase project (`GOOGLE_SERVICES_JSON` secret).
