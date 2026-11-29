#!/bin/bash
# 맥용 빌드 + 서명: 더블클릭 대신 ./build_mac.command
cd "$(dirname "$0")"
source .venv/bin/activate || { echo "먼저 ./setup.sh 를 실행하세요"; exit 1; }
pip install -q pyinstaller
APP=Grimmon
BID="com.grimmon.app"                  # 번들 ID: 절대 바꾸지 말 것 (바뀌면 입력 모니터링 권한이 새로 필요)
CERT="GrimmonLocalSign"                  # 그림몬 전용 서명 인증서 (이 맥에만 있음. 처음 한 번 자동 생성)
USE_CERT=1                               # 0 이면 임시 서명 (빌드마다 입력 모니터링 다시 설정해야 함)

pkill -x "$APP" >/dev/null 2>&1 && echo "켜져 있던 그림몬을 종료했어요."

# 1) 서명용 인증서: 없으면 만들고, '신뢰' 상태가 아니면 신뢰로 설정 (신뢰 안 된 인증서는 맥이 권한을 앱에 연결해주지 않음)
KC="$HOME/Library/Keychains/login.keychain-db"
cert_exists() { security find-certificate -c "$CERT" "$KC" >/dev/null 2>&1; }
cert_valid()  { security find-identity -v -p codesigning 2>/dev/null | grep -q "$CERT"; }
SIGN="-"
if [ "$USE_CERT" = "1" ]; then
  if ! cert_exists; then
    echo; echo "처음 한 번: 서명용 인증서($CERT)를 만들어요. 맥 비밀번호를 물어보면 입력해 주세요."
    T="$(mktemp -d)"
    cat > "$T/o.cnf" <<EOC
[req]
distinguished_name = dn
x509_extensions = ext
prompt = no
[dn]
CN = $CERT
[ext]
basicConstraints = critical,CA:false
keyUsage = critical,digitalSignature
extendedKeyUsage = critical,codeSigning
EOC
    /usr/bin/openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -config "$T/o.cnf" -keyout "$T/k.pem" -out "$T/c.pem" >/dev/null 2>&1 \
      && /usr/bin/openssl pkcs12 -export -inkey "$T/k.pem" -in "$T/c.pem" -out "$T/c.p12" -passout pass:gm >/dev/null 2>&1 \
      && security import "$T/c.p12" -k "$KC" -P gm -T /usr/bin/codesign >/dev/null 2>&1
    rm -rf "$T"
  fi
  if cert_exists && ! cert_valid; then
    echo; echo "서명용 인증서를 '신뢰'로 설정해요. 맥 비밀번호(또는 Touch ID)를 물어보면 입력해 주세요."
    T="$(mktemp -d)"; security find-certificate -c "$CERT" -p "$KC" > "$T/c.pem" 2>/dev/null
    security add-trusted-cert -r trustRoot -p codeSign -k "$KC" "$T/c.pem" || echo "(신뢰 설정이 취소되었거나 실패했어요)"
    rm -rf "$T"
  fi
  if cert_valid; then SIGN="$CERT"; echo "서명 인증서: 사용 가능 ($CERT)"
  else echo "⚠️ 서명 인증서를 사용할 수 없어요 → 임시 서명으로 진행해요."; fi
fi

# 2) 앱 만들기
rm -rf build dist *.spec
ICON=""; [ -f assets/icon.icns ] && ICON="--icon assets/icon.icns"
echo "BUILD = \"$(date +%Y%m%d%H%M%S)\"" > geurimmon/_build.py
pyinstaller --noconfirm --clean --windowed --name "$APP" --osx-bundle-identifier "$BID" --add-data "assets:assets" $ICON \
  --hidden-import Quartz --hidden-import AppKit \
  --exclude-module tkinter --exclude-module unittest \
  --exclude-module PySide6.QtMultimedia --exclude-module PySide6.QtMultimediaWidgets \
  --exclude-module PySide6.QtNetwork --exclude-module PySide6.QtQml --exclude-module PySide6.QtQuick \
  --exclude-module PySide6.QtOpenGL --exclude-module PySide6.QtPdf --exclude-module PySide6.QtSvg \
  main.py || exit 1
rm -rf "dist/$APP"                       # 터미널용 중간 산출물 (앱 안에 이미 들어있음)
APPPATH="dist/$APP.app"
# 안 쓰는 Qt 조각 제거 (플러그인이 끌고 온 것들). 서명 전에 해야 서명이 깨지지 않음
find "$APPPATH" \( -name "QtPdf*" -o -name "QtQuick*" -o -name "QtQml*" -o -name "QtNetwork*" -o -name "QtOpenGL*" -o -name "QtSvg*" -o -name "QtVirtualKeyboard*" \
  -o -name "libqpdf*" -o -name "libqsvg*" -o -name "libqwebp*" -o -name "libqtiff*" -o -name "libqicns*" -o -name "libqmacheif*" -o -name "libqmacjp2*" -o -name "libqtga*" -o -name "libqwbmp*" \) -prune -exec rm -rf {} + 2>/dev/null

# 3) 서명: 인증서로 서명 → 검증 실패하면 임시 서명으로 대체
if [ "$SIGN" != "-" ]; then
  if ! codesign --force --deep --sign "$SIGN" "$APPPATH" 2>/dev/null || ! codesign --verify --deep --strict "$APPPATH" 2>/dev/null; then
    echo "⚠️ 인증서 서명이 올바르게 되지 않아 임시 서명으로 대신해요."; SIGN="-"
  fi
fi
if [ "$SIGN" = "-" ]; then codesign --force --deep --sign - "$APPPATH" || { echo "서명에 실패했어요."; exit 1; }; fi
echo "서명 확인: $(codesign -dr - "$APPPATH" 2>&1 | grep designated | cut -c1-110)"      # cdhash 로 나오면 임시 서명, certificate leaf 로 나오면 인증서 서명

VER=$(python -c "from geurimmon import config; print(config.VERSION)")
ditto -c -k --sequesterRsrc --keepParent "$APPPATH" "Grimmon-mac-$VER.zip"
du -sh "$APPPATH" "Grimmon-mac-$VER.zip"
shasum -a 256 "Grimmon-mac-$VER.zip" | cut -d" " -f1 > "Grimmon-mac-$VER.zip.sha256"      # 릴리즈에 zip 과 같이 올리기 (자동 업데이트 검증용)
echo "완료 → Grimmon-mac-$VER.zip"
if [ "$SIGN" = "-" ]; then echo "   서명: 임시 서명 — 새로 설치할 때마다 입력 모니터링을 지웠다가 다시 추가해야 해요"; else echo "   서명: $CERT (업데이트해도 입력 모니터링 유지)"; fi
OLD="$(mdfind "kMDItemCFBundleIdentifier == '$BID'" 2>/dev/null | grep -v "^$(pwd)/dist/" | grep -v '^$')"
if [ -n "$OLD" ]; then echo; echo "⚠️ 다른 위치에 그림몬 앱이 남아 있어요. 옛 버전이면 지워 주세요 (옛 앱이 열릴 수 있어요):"; echo "$OLD"; fi
