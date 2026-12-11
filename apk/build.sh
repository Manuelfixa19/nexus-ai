#!/usr/bin/env bash
# Compila o APK do NEXUS AI usando o toolchain do Termux (aapt, d8, apksigner).
set -euo pipefail
cd "$(dirname "$0")"

ANDROID_JAR="android34.jar"
if [ ! -f "$ANDROID_JAR" ]; then
    echo "Faltando $ANDROID_JAR."
    echo "Copie o android.jar da API 34 para esta pasta, por exemplo:"
    echo "  cp ~/papo-app/android34.jar ./android34.jar"
    exit 1
fi

rm -rf build
mkdir -p build/obj build/dexout build/gen

echo "[1/5] Empacotando manifest e recursos..."
aapt package -f -m -M AndroidManifest.xml -S res -I "$ANDROID_JAR" \
    -J build/gen -F build/app.unaligned.apk

echo "[2/5] Compilando Java..."
javac --release 8 -cp "$ANDROID_JAR" -d build/obj \
    $(find build/gen java -name '*.java')

echo "[3/5] Gerando classes.dex..."
d8 --lib "$ANDROID_JAR" --output build/dexout $(find build/obj -name '*.class')

echo "[4/5] Inserindo o dex no APK..."
(cd build/dexout && aapt add -f ../app.unaligned.apk classes.dex)

echo "[5/5] Alinhando e assinando..."
zipalign -f 4 build/app.unaligned.apk build/app.aligned.apk

if [ ! -f nexus.keystore ]; then
    keytool -genkeypair -keystore nexus.keystore -alias nexus \
        -keyalg RSA -keysize 2048 -validity 10000 \
        -storepass nexus12345 -keypass nexus12345 \
        -dname "CN=NEXUS AI, O=Personal, C=BR" >/dev/null 2>&1
fi

apksigner sign --ks nexus.keystore \
    --ks-pass pass:nexus12345 --key-pass pass:nexus12345 \
    --out build/NEXUS-AI.apk build/app.aligned.apk

apksigner verify --print-certs build/NEXUS-AI.apk | head -3
echo
echo "APK gerado:"
ls -lh build/NEXUS-AI.apk
