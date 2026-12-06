# Modifications (AGPL-3.0 section 5a)

This is a modified build of Jenny v2.1.0
(https://github.com/flagdizero/jenny-android-ai-agent, tag v2.1.0), distributed
under the name **Kira**. It is not the official Jenny and is not affiliated with
or endorsed by flagDiZero.

Changes against upstream v2.1.0:

- App name changed to "Kira" and applicationId to `com.abdallah.pocketagent`
  (TRADEMARK.md: a modified build ships under its own name and package id). The
  package id is the one used by the earlier Pocket Agent build of this same
  derivative, so Kira installs as an update over it and keeps its data.
- Launcher icon replaced with an original drawn character (the Jenny mascot
  artwork is not used as the icon).
- Native libraries limited to `armeabi-v7a` (32-bit ARM), for older phones such
  as the Samsung Galaxy J6.
- Release APK signed with APK Signature Scheme v2 only (v3 disabled).
- **New tools, not in upstream:**
  - `chrome_*` (10 tools) and `KiraChromeService`: drive the user's own Chrome
    through a second accessibility service limited to Chrome's packages, for
    pages the in-app WebView cannot open (Google sign-in, sites that refuse a
    WebView). Acts only in a tab it opens itself, never types into password or
    code fields. Works from Android 8, unlike upstream's `phone_do`.
  - `save_to_phone_folder` and `open_downloads_folder`, plus a silent copy after
    every `download_file`: files the user asks for are also written to the
    shared `Download/Kira` folder through `MediaStore`, so they can be opened in
    any file manager. The workspace itself stays in private app storage.
- Added `.github/workflows/build-kira.yml`, which builds and signs the APK.

The full source is this repository. LICENSE (AGPL-3.0) and all notices are
unchanged.
