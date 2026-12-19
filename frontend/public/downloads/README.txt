ReferHub Android APK Hosting Directory
========================================

Place your compiled Android APK here as `referhub.apk` so users clicking
"Download for Android (.APK)" on the ReferHub website can install it directly.

Steps to generate & publish locally:
1. Build the Capacitor web bundle and sync Android:
   cd frontend
   npm run build
   npx cap sync android

2. Build the debug (or signed release) APK:
   cd android
   ./gradlew assembleDebug

3. Copy the generated APK into this folder:
   copy app\build\outputs\apk\debug\app-debug.apk ..\..\public\downloads\referhub.apk

Once `frontend/public/downloads/referhub.apk` exists, `/downloads/referhub.apk`
will serve it directly (or override `VITE_ANDROID_APK_URL` in `.env` with a
GitHub Release / CDN URL).
