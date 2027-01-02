# Builds StrataRemote.apk - a full-screen WebView shell around Strata Remote -
# without Android Studio or Gradle, using only the downloaded SDK pieces:
#
#   ..\.android-sdk\jdk\jdk-17*\           (javac, keytool, jar)
#   ..\.android-sdk\build-tools\android-14\  (aapt2, d8, zipalign, apksigner)
#   ..\.android-sdk\platform\android-35\android.jar
#
# Run from the strata-remote folder:  pwsh -File tools\build-android.ps1
# Output: StrataRemote.apk next to server.py.
#
# Nothing about the PC is baked into the APK and nothing is ever broadcast:
# on first launch the app asks for the server address and access key (stored
# in the app's preferences; long-press the screen to change them later), so
# a new PC IP or rotated key never requires a reinstall. The APK only needs
# rebuilding when the app itself changes.

$ErrorActionPreference = "Stop"
$repo = Split-Path $PSScriptRoot -Parent
$sdk  = Join-Path (Split-Path $repo -Parent) ".android-sdk"

$jdkBin = (Get-ChildItem "$sdk\jdk" -Directory | Select-Object -First 1).FullName + "\bin"
$bt     = "$sdk\build-tools\android-14"
$jar    = "$sdk\platform\android-35\android.jar"
foreach ($p in @($jdkBin, $bt, $jar)) {
    if (-not (Test-Path $p)) { throw "Missing $p - see the header of this script for what to download." }
}
$env:JAVA_HOME = $jdkBin.TrimEnd("\bin")
$env:PATH = "$jdkBin;$env:PATH"

$build = Join-Path $repo "android\build"
Remove-Item $build -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $build, "$repo\android\res\drawable" | Out-Null

# Launcher icon: same art as the PWA icons.
Copy-Item "$repo\pwa\icon-512.png" "$repo\android\res\drawable\ic_launcher.png" -Force

# 1. Resources -> base APK with manifest.
& "$bt\aapt2.exe" compile --dir "$repo\android\res" -o "$build\res.zip"
& "$bt\aapt2.exe" link -o "$build\base.apk" -I $jar `
    --manifest "$repo\android\AndroidManifest.xml" "$build\res.zip" `
    --min-sdk-version 24 --target-sdk-version 34 `
    --version-code 3 --version-name "1.2"
if ($LASTEXITCODE) { throw "aapt2 link failed" }

# 2. Java -> dex.
New-Item -ItemType Directory -Force -Path "$build\classes", "$build\dex" | Out-Null
& "$jdkBin\javac.exe" --release 8 -encoding UTF-8 -classpath $jar -d "$build\classes" `
    "$repo\android\src\dev\strata\remote\MainActivity.java"
if ($LASTEXITCODE) { throw "javac failed" }
# ALL class files: anonymous/inner classes (e.g. MainActivity$1 for the
# WebChromeClient) compile to separate files and must go into the dex too.
$classFiles = Get-ChildItem "$build\classes" -Recurse -Filter *.class |
    ForEach-Object { $_.FullName }
& "$bt\d8.bat" --release --min-api 24 --lib $jar --output "$build\dex" @classFiles
if ($LASTEXITCODE) { throw "d8 failed" }
& "$jdkBin\jar.exe" uf0 "$build\base.apk" -C "$build\dex" classes.dex

# 3. Align + sign (debug key, created once; fine for sideloading).
$ks = "$repo\android\strata-remote.jks"
if (-not (Test-Path $ks)) {
    & "$jdkBin\keytool.exe" -genkeypair -keystore $ks -storepass strata123 `
        -alias strata -keyalg RSA -keysize 2048 -validity 10000 `
        -dname "CN=Strata Remote"
}
& "$bt\zipalign.exe" -f 4 "$build\base.apk" "$build\aligned.apk"
& "$bt\apksigner.bat" sign --ks $ks --ks-pass pass:strata123 `
    --out "$repo\StrataRemote.apk" "$build\aligned.apk"
if ($LASTEXITCODE) { throw "apksigner failed" }
& "$bt\apksigner.bat" verify "$repo\StrataRemote.apk"
Write-Host "OK: $repo\StrataRemote.apk"