# FloraGrove on Android (Expo)

`grove-mobile/` is a thin shell: it loads the deployed web app in a WebView. Nothing here needs the Apple Developer
Program. Everything below was checked only as far as "the JavaScript bundle compiles for Android" and "the shell's rules
pass `npm test`". **Nothing has been run on an Android device yet.**

## 1. Try it on your phone now (free)

1. Deploy the web app (Vercel) so it has an https address.
2. `cd grove-mobile && cp .env.example .env`, put the web address in `EXPO_PUBLIC_APP_URL` (https, no trailing slash).
3. `npm install && npx expo start`, then open the QR code in **Expo Go** on an Android phone (same Wi-Fi).

## 2. An installable file (free Expo account, no store)

1. `npm install -g eas-cli && eas login`.
2. Give the build the web address (builds in the cloud do not read your `.env`):
   `eas env:create --environment preview --name EXPO_PUBLIC_APP_URL --value https://YOUR-WEB-ADDRESS --visibility plain`
   (and the same with `--environment production` before a store build).
3. Choose the Android package id (below), then `eas build -p android --profile preview`. The result is an `.apk` link to
   install on a phone or send to testers.

## 3. Google Play (later)

- A Play Console account has a one-time fee (about $25). Check Google's current rules for new personal accounts: as of
  last check, they require a closed test with a minimum number of testers over a couple of weeks before publishing.
- `eas build -p android --profile production` builds the `.aab` Play wants. `eas submit` uploads it.

## Before the first real build: decisions and gaps

- **Android package id: not set, on purpose.** `app.json` has no `android.package`. It is permanent once published, so it
  is your call (for example `app.floragrove.mobile`). Add it under `expo.android.package`. iOS needs a bundle id too.
- **Sign-in:** Google refuses sign-in inside an embedded WebView (Android too), so the first build should offer email
  sign-in only, or use native Google sign-in. Apple requires Sign in with Apple on iPhone if Google is offered.
- **Camera:** `CAMERA` is declared so photo capture from the web page's file picker can work. Not tested on a device.
- **Back button, safe areas, new windows, crashed pages:** handled in `App.js` (rules in `webviewRules.js`, tested).
  Check them on a real device: the status bar and bottom gesture bar padding, and Back from the first page.
- **Store review:** Google Play, like Apple, can reject an app that is only a website. Push reminders are the obvious
  native feature to add.
- **Plant-notes file saving** (Profile, Delete account) may not work in the WebView; the Copy button does.

## Checks

- `cd grove-mobile && npm test` runs the shell's rules (what stays in the app, what Back does).
- `EXPO_PUBLIC_APP_URL=https://example.test npx expo export --platform android --output-dir /tmp/android-export`
  proves the app bundles.
