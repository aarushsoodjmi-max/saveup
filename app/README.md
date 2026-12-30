# SaveUp — Flutter app (Android first)

The mobile client for SaveUp. It talks to the FastAPI backend in `../backend` over REST/JSON.
Android is the launch platform; `ios/` is the Flutter template with only the bundle id set and has
never been built or configured.

> **Status: prototype.** The main flows exist but several are broken or placeholder, and the
> Android project is still the Flutter template (debug signing, no release `INTERNET` permission).
> See `../Dev_Map.md` (defects DEF-01, 07, 08, 15, 16, 26–29 are app-side) and the feature table in
> `../docs/requirements.md`.

## Requirements

- Flutter SDK matching `pubspec.yaml` (`sdk: ^3.9.2`), Android SDK / emulator
- A running backend (see `../README.md`)

## Run (debug)

```bash
cd app
flutter pub get
flutter run            # Android emulator
```

The API base URL is a compile-time constant in `lib/core/constants/api_constants.dart`
(`http://10.0.2.2:8000` = the host machine as seen from the Android emulator). For a physical
device change it to your machine's LAN IP (and note cleartext HTTP is blocked on modern Android
unless the debug manifest allows it). There are no build flavors or `--dart-define` environments
yet — adding them is a launch prerequisite (`Dev_Map.md`, Phase 7).

With the backend's default dev settings (`OTP_DEBUG_EXPOSE=true`, mock SMS) the app shows the OTP
on the OTP screen as a "Debug OTP" banner. That banner must not exist in release builds.

## Structure

```
lib/
  main.dart                  App entry; ProviderScope + MaterialApp.router; dark theme only
  routes/app_router.dart     go_router routes: / (splash), /login, /otp, /dashboard,
                             /goal-detail, /create-goal, /deposit, /withdrawal, /profile
  services/
    api_client.dart          http-based singleton: bearer auth, retry-once-on-401 refresh
    token_storage.dart       flutter_secure_storage wrapper (access/refresh tokens)
    app_state.dart           Small shared UI state (e.g. debug OTP)
    *_repository.dart        one repository per API area (auth, user, dashboard, goal,
                             transaction, payment, emergency contact + withdrawal)
    providers.dart           Riverpod providers (repositories, goals, dashboard, transactions...)
  models/api_models.dart     Hand-written JSON models mirroring backend schemas (money as double)
  models/goal.dart, transaction.dart   Older duplicate models (not used by the screens)
  features/                  splash, auth (login, otp), dashboard, goals (create, detail),
                             deposit (deposit, withdrawal), profile
  widgets/                   Shared UI (glass cards/buttons, charts, nav, OTP field, ...)
  core/                      theme, constants, utils
```

State management: `flutter_riverpod`. Navigation: `go_router` (the splash screen decides whether to
go to login or dashboard; there is no router-level auth guard). Networking: `package:http`
(`dio` is declared in `pubspec.yaml` but unused).

## What works / what doesn't (code-read, not run)

| Area | State |
|---|---|
| Login (phone → OTP), token storage, logout | Built |
| Dashboard (totals, goal cards, recent transactions) | Built; bell icon inert; ACTIVE goals, first page only |
| Create goal (title, category, target, lock type) | Built; lock-rule copy is wrong (Medium "48 h", Hard "cannot withdraw") |
| Goal detail | Built; no edit/pause/archive/delete actions |
| Deposit | Built UI; **server rejects the signature the app sends** (DEF-01); hard-coded fake bank list |
| Withdrawal (EASY direct, MEDIUM/HARD emergency flow, contacts) | Built UI; **sends reason codes the API rejects** (DEF-26); contact has no way to approve (DEF-27) |
| Profile | Displays data; contact add/delete; Notifications / Security / Linked Banks / Preferences rows are inert; "Refer & Earn" is a placeholder |
| Error messages | Backend error envelope is not parsed → generic "Request failed" (DEF-07) |
| Notifications inbox, achievements, streak calendar, settings, auto-save, profile editing | Not built |
| Tests | None (`test/` does not exist) |

## Release checklist (not done)

Real `applicationId`/label/icons, release keystore + Play App Signing, `INTERNET` permission in the
main manifest, R8/obfuscation, HTTPS + environment config, crash reporting, tests. Full list:
`../Dev_Map.md` Phase 7.
