#!/usr/bin/env bash
# Builds BTC-Voice.apk with only the Android SDK and a JDK. No outside libraries are downloaded.
set -euo pipefail
cd "$(dirname "$0")"
SDK="${ANDROID_HOME:-${ANDROID_SDK_ROOT:?Android SDK not found}}"
BT="$(ls -d "$SDK"/build-tools/[0-9]* | grep -v rc | sort -V | tail -1)"
PLATFORM="$(ls -d "$SDK"/platforms/android-* | grep -E 'android-3[4-9]$' | sort -V | tail -1)/android.jar"
CODE="${VERSION_CODE:-1}"
echo "build-tools: $BT"; echo "platform: $PLATFORM"
rm -rf out && mkdir -p out/gen out/obj out/test out/dex

echo "== logic checks"
javac -nowarn -d out/test src/in/btcvoice/Core.java test/CoreTest.java
java -cp out/test in.btcvoice.CoreTest

echo "== resources"
"$BT/aapt2" compile --dir res -o out/res.zip
"$BT/aapt2" link -o out/base.apk -I "$PLATFORM" --manifest AndroidManifest.xml --java out/gen \
  --min-sdk-version 29 --target-sdk-version 34 --version-code "$CODE" --version-name "1.$CODE" out/res.zip

echo "== code"
find src out/gen -name '*.java' > out/files.txt
javac -nowarn -source 8 -target 8 -bootclasspath "$PLATFORM" -classpath "$PLATFORM" -d out/obj @out/files.txt
find out/obj -name '*.class' > out/classes.txt
"$BT/d8" --release --lib "$PLATFORM" --min-api 29 --output out/dex @out/classes.txt

echo "== package and sign"
cp out/base.apk out/raw.apk
(cd out/dex && zip -q ../raw.apk classes.dex)
"$BT/zipalign" -p -f 4 out/raw.apk out/aligned.apk
# A fresh signing key for every build. It is never saved, so nobody (us included) can make a fake "update" for the installed app.
PASS="$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')"
keytool -genkeypair -keystore out/sign.p12 -storetype PKCS12 -storepass "$PASS" -alias a -keyalg RSA -keysize 3072 -validity 9000 -dname "CN=BTC Voice" 2>/dev/null
"$BT/apksigner" sign --ks out/sign.p12 --ks-pass "pass:$PASS" --out out/BTC-Voice.apk out/aligned.apk
rm -f out/sign.p12

echo "== check"
"$BT/apksigner" verify --verbose out/BTC-Voice.apk | head -6
"$BT/aapt2" dump badging out/BTC-Voice.apk | grep -E "^package|uses-permission|SdkVersion|launchable" || true
(cd out && sha256sum BTC-Voice.apk | tee BTC-Voice.apk.sha256)
