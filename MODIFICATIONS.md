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
  - `mcp`, `mcp_authorize` and one dynamically discovered tool per remote tool:
    remote MCP servers over streamable HTTP with a legacy SSE fallback. OAuth
    (resource metadata, dynamic registration, PKCE, Chrome Custom Tabs, refresh)
    and API tokens are kept in the Android Keystore, never in `config.json`.
    Tool results are marked as untrusted content.
  - `browser_copy`: clicks a site's own Copy button and captures the text
    through an internal buffer, so the phone clipboard is never written.
  - `browser_watch`: shows the running browser session full screen and
    non-interactive, so the user can watch what the agent does. It is the same
    WebView, not a second browser.
- Browser session changes: a stale ref is repaired by role and accessible name
  when exactly one element matches, and a click or type on a disabled element
  fails instead of reporting success.
- Page engine rewritten (`android/app/src/main/res/raw/browser_agent.js`), with
  three MIT libraries compiled into `res/raw/browser_lib.js` by
  `scripts/vendor_browser_lib.sh` and vendored as source (see
  `THIRD_PARTY_NOTICES.md` and `scripts/browser_lib/licenses/`):
  dom-accessibility-api for accessible names and roles, @medv/finder for a
  stable selector per element, text-field-edit for writing into fields the way
  controlled inputs and rich editors expect. On top of them: shadow DOM is
  searched, elements that exist but are not ready yet are waited for and the
  step retried once, text typed into a field is read back and a field that
  rewrites it is reported instead of reported as success, and after a click the
  page is checked for an actual change. Elements are no longer taken from an
  iframe: iframe support was deliberately left out of this build. The previous
  engine can be restored from configuration (`tools.androidWeb.browser.engine`
  set to `v1`).
- Interface translated into Arabic (`assets/i18n/ar.json`, native
  `values-ar`), with right-to-left layout; English and Italian are unchanged.
  The brand rename reaches the interface strings and the default assistant
  name, which is now "Kira".
- The launcher icon and the in-app mascot are derived from artwork supplied by
  the owner of this build, who holds its rights. That artwork is **not** in this
  repository: `scripts/kira_icon.py` and `scripts/kira_mascot.py` regenerate the
  derived assets from a local copy before an APK is built, and `.gitignore`
  keeps them out of git. A build from this repository alone therefore ships the
  upstream Jenny artwork, not Kira's.
- Added `.github/workflows/build-kira.yml`, which builds and signs the APK.

The full source is this repository. LICENSE (AGPL-3.0) and all notices are
unchanged.
