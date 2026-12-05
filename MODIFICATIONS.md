# Modifications (AGPL-3.0 section 5a)

This branch is a modified build of Jenny v2.1.0 (https://github.com/flagdizero/jenny-android-ai-agent, tag v2.1.0).
It is not the official Jenny and is not affiliated with or endorsed by flagDiZero.

Changes against upstream v2.1.0:
- App name changed to "Pocket Agent" and applicationId changed to com.abdallah.pocketagent (TRADEMARK.md: modified builds need a different name and package id).
- Launcher icon replaced with a plain generated icon (the Jenny mascot artwork is not used for the icon).
- Native libraries limited to armeabi-v7a (32-bit ARM), for older phones such as the Samsung J6.
- Release APK signed with v2 only (v3 signing switched off).
- Added .github/workflows/build-armv7.yml, which builds and signs the APK.

The full source is this repository. The LICENSE (AGPL-3.0) and all notices are unchanged.
