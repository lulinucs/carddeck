#!/usr/bin/env bash
# Build CardDeckDisplay.apk on Linux (minSdk=17, zero external dependencies) using Android SDK + JDK 17+
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SDK_ROOT="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/Android/Sdk}}"

# Pick highest installed android.jar and build-tools
ANDROID_JAR="$(ls -1d "${SDK_ROOT}"/platforms/android-*/android.jar 2>/dev/null | sort -V | tail -n 1 || true)"
BUILD_TOOLS="$(ls -1d "${SDK_ROOT}"/build-tools/* 2>/dev/null | sort -V | tail -n 1 || true)"

if [[ -z "${ANDROID_JAR}" || ! -f "${ANDROID_JAR}" ]]; then
  echo "ERROR: android.jar not found under ${SDK_ROOT}/platforms" >&2
  exit 1
fi
if [[ -z "${BUILD_TOOLS}" || ! -d "${BUILD_TOOLS}" ]]; then
  echo "ERROR: Android build-tools not found under ${SDK_ROOT}/build-tools" >&2
  exit 1
fi

JAVAC_BIN="$(command -v javac || true)"
if [[ -z "${JAVAC_BIN}" ]]; then
  echo "ERROR: javac not found in PATH. Install OpenJDK 17+." >&2
  exit 1
fi
JDK_BIN="$(dirname "${JAVAC_BIN}")"
export JAVA_HOME="$(dirname "${JDK_BIN}")"
export PATH="${JDK_BIN}:${PATH}"

AAPT2="${BUILD_TOOLS}/aapt2"
D8="${BUILD_TOOLS}/d8"
ZIPALIGN="${BUILD_TOOLS}/zipalign"
APKSIGNER="${BUILD_TOOLS}/apksigner"
KEYTOOL="${JDK_BIN}/keytool"

BUILD_DIR="${ROOT}/build"
RES_FLAT="${BUILD_DIR}/res_flat"
GEN_DIR="${BUILD_DIR}/gen"
CLASSES_DIR="${BUILD_DIR}/classes"
DEX_DIR="${BUILD_DIR}/dex"
KEYSTORE="${CARDDECK_KEYSTORE:-${BUILD_DIR}/carddeck-local.keystore}"
KS_ALIAS="${CARDDECK_KEY_ALIAS:-carddeck}"
KS_PASS="${CARDDECK_KEYSTORE_PASS:-carddeck}"

rm -rf "${RES_FLAT}" "${GEN_DIR}" "${CLASSES_DIR}" "${DEX_DIR}"
mkdir -p "${BUILD_DIR}" "${RES_FLAT}" "${GEN_DIR}" "${CLASSES_DIR}" "${DEX_DIR}"

echo "[1/6] Compiling resources with aapt2..."
"${AAPT2}" compile --dir "${ROOT}/res" -o "${RES_FLAT}/resources.zip"

UNALIGNED_APK="${BUILD_DIR}/app-unaligned.apk"
echo "[2/6] Linking AndroidManifest + resources..."
"${AAPT2}" link \
  -o "${UNALIGNED_APK}" \
  -I "${ANDROID_JAR}" \
  --manifest "${ROOT}/AndroidManifest.xml" \
  --java "${GEN_DIR}" \
  --min-sdk-version 17 \
  --target-sdk-version 17 \
  --auto-add-overlay \
  "${RES_FLAT}/resources.zip"

echo "[3/6] Compiling Java sources (--release 8)..."
mapfile -t JAVA_FILES < <(find "${ROOT}/src" "${GEN_DIR}" -name '*.java' | sort)
"${JAVAC_BIN}" --release 8 -encoding UTF-8 -classpath "${ANDROID_JAR}" -d "${CLASSES_DIR}" "${JAVA_FILES[@]}"

echo "[4/6] Converting .class -> DEX (min-api 17) with d8..."
mapfile -t CLASS_FILES < <(find "${CLASSES_DIR}" -name '*.class' | sort)
"${D8}" --min-api 17 --lib "${ANDROID_JAR}" --output "${DEX_DIR}" "${CLASS_FILES[@]}"

echo "[5/6] Packaging classes.dex into APK + zipalign..."
/usr/bin/python3 - "${UNALIGNED_APK}" "${DEX_DIR}/classes.dex" <<'PYEOF'
import sys, zipfile
apk_path, dex_path = sys.argv[1], sys.argv[2]
with zipfile.ZipFile(apk_path, "a", compression=zipfile.ZIP_DEFLATED) as zf:
    zf.write(dex_path, "classes.dex")
PYEOF

ALIGNED_APK="${BUILD_DIR}/app-aligned.apk"
"${ZIPALIGN}" -f -p 4 "${UNALIGNED_APK}" "${ALIGNED_APK}"

if [[ ! -f "${KEYSTORE}" ]]; then
  echo "Generating local signing keystore (${KEYSTORE})..."
  "${KEYTOOL}" -genkeypair -v -keystore "${KEYSTORE}" -alias "${KS_ALIAS}" \
    -keyalg RSA -keysize 2048 -validity 10000 \
    -storepass "${KS_PASS}" -keypass "${KS_PASS}" \
    -dname "CN=CardDeck Local, O=CardDeck, C=BR"
fi

FINAL_APK="${BUILD_DIR}/CardDeckDisplay.apk"
echo "[6/6] Signing APK (v1+v2, min-sdk-version 17)..."
"${APKSIGNER}" sign \
  --ks "${KEYSTORE}" \
  --ks-key-alias "${KS_ALIAS}" \
  --ks-pass "pass:${KS_PASS}" \
  --key-pass "pass:${KS_PASS}" \
  --min-sdk-version 17 \
  --v1-signing-enabled true \
  --v2-signing-enabled true \
  --out "${FINAL_APK}" \
  "${ALIGNED_APK}"

"${APKSIGNER}" verify --min-sdk-version 17 --verbose "${FINAL_APK}" | head -n 8
SIZE_KB="$(awk "BEGIN {printf \"%.1f\", $(stat -c%s "${FINAL_APK}") / 1024}")"
echo "SUCCESS: Built ${FINAL_APK} (${SIZE_KB} KB)"
