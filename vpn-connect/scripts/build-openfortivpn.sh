#!/bin/bash
# openfortivpn(GPL-3.0 + OpenSSL 예외, adrienverge/openfortivpn)을 받는 사람 맥에서 직접 빌드해 dist/ 에 사본을 만든다.
# 왜 받아 빌드하나: root 로 돌 프로그램이라 남이 만든 실행 파일을 받아 쓰지 않고(맥 칩 · OpenSSL 위치도 사람마다 다름) 공식 소스의 태그 · 커밋을 확인한 뒤 내 맥에서 만든다.
# 필요: Xcode 명령줄 도구(cc), Homebrew 의 openssl, git. (사용자가 직접 `brew install openssl` — 이 스크립트는 설치하지 않는다)
# 쓰는 법: bash scripts/build-openfortivpn.sh [--src <이미 받은 openfortivpn 폴더>]   (--src 는 오프라인 확인용, 태그 · 커밋은 그대로 대조)
# 바꾼 것(공식 소스 한 줄): SAML 로그인 대기 max_tries 5 → 36(10초씩이라 50초 → 6분). 첫 SSO 로그인이 50초를 넘기면 원본은 로그인 도중에 끝난다.
set -eu
TAG=v1.24.2; COMMIT=decb38238e110bb144e866921f6c8245958aebae; REPO=https://github.com/adrienverge/openfortivpn.git
cd "$(dirname "$0")/.."; R="$PWD"; W="$R/build"; SRC=""
[ "${1:-}" = "--src" ] && SRC="${2:?--src 뒤에 폴더}"
command -v cc >/dev/null || { echo "cc 가 없습니다: xcode-select --install 을 사용자가 직접 실행하세요"; exit 1; }
command -v git >/dev/null || { echo "git 이 없습니다"; exit 1; }
command -v brew >/dev/null || { echo "Homebrew 가 필요합니다(brew.sh). openssl 위치를 찾는 데 씁니다"; exit 1; }
O=""; for f in openssl@4 openssl@3 openssl; do p="$(brew --prefix "$f" 2>/dev/null || true)"; [ -n "$p" ] && [ -f "$p/lib/libssl.dylib" ] && { O="$p"; break; }; done
[ -n "$O" ] || { echo "openssl 이 없습니다: 사용자가 직접 brew install openssl 을 하세요"; exit 1; }
rm -rf "$W"; mkdir -p "$W"
git clone --quiet --branch "$TAG" --depth 1 "${SRC:-$REPO}" "$W/src" 2>/dev/null || git clone --quiet "${SRC:-$REPO}" "$W/src"
( cd "$W/src" && git checkout --quiet "$TAG" 2>/dev/null || true; [ "$(git rev-parse HEAD)" = "$COMMIT" ] ) || { echo "소스 커밋이 기대와 다릅니다($TAG = $COMMIT). 중단"; exit 1; }
# 한 줄 패치(확인하고 바꿈)
F="$W/src/src/http_server.c"; grep -q 'int max_tries = 5;' "$F" || { echo "패치할 줄이 없음(소스가 다름). 중단"; exit 1; }
sed -i '' 's|int max_tries = 5;|int max_tries = 36; // vpn-connect: 50초 → 6분|' "$F"; grep -q 'int max_tries = 36;' "$F"
# autotools 없이 손으로 빌드: macOS 는 pppd 를 쓰고(LEGACY_PPPD), 경로는 시스템 기본
cd "$W/src"
DEF=(-DHAVE_USR_SBIN_PPPD=1 -DLEGACY_PPPD=1 -DHAVE_UTIL_H=1 -DHAVE_STRUCT_TERMIOS=1 -DHAVE_VDPRINTF=1 '-DSYSCONFDIR="/usr/local/etc"' '-DPPP_PATH="/usr/sbin/pppd"' '-DNETSTAT_PATH="/usr/sbin/netstat"' '-DRESOLVCONF_PATH="/sbin/resolvconf"' "-DREVISION=\"$TAG\"" "-DVERSION=\"${TAG#v}\"")
OBJ=(); for c in src/*.c; do o="$W/$(basename "$c" .c).o"; cc -c -O2 -Wall "${DEF[@]}" -I"$O/include" "$c" -o "$o"; OBJ+=("$o"); done
cc "${OBJ[@]}" -L"$O/lib" -lssl -lcrypto -o "$W/openfortivpn"
# dist/: root 로 옮길 사본. 라이브러리 경로를 사본 안으로 고정하고 임시 서명한 뒤 지문 목록(MANIFEST)을 적는다
cd "$R"; rm -rf dist; mkdir -p dist/lib
cp "$W/openfortivpn" dist/openfortivpn
SSL="$(otool -L dist/openfortivpn | awk '/libssl/{print $1}')"; CRY="$(otool -L dist/openfortivpn | awk '/libcrypto/{print $1}')"
SN="$(basename "$SSL")"; CN="$(basename "$CRY")"
cp -L "$O/lib/$SN" "$O/lib/$CN" dist/lib/ 2>/dev/null || cp -L "$(dirname "$SSL")/$SN" "$(dirname "$CRY")/$CN" dist/lib/
chmod u+w dist/openfortivpn dist/lib/*
install_name_tool -id "@rpath/$SN" "dist/lib/$SN"; install_name_tool -id "@rpath/$CN" "dist/lib/$CN"
inner="$(otool -L "dist/lib/$SN" | awk '/libcrypto/{print $1}' | head -1)"; [ -z "$inner" ] || install_name_tool -change "$inner" "@loader_path/$CN" "dist/lib/$SN"
install_name_tool -change "$SSL" "@executable_path/lib/$SN" dist/openfortivpn; install_name_tool -change "$CRY" "@executable_path/lib/$CN" dist/openfortivpn
codesign -f -s - dist/lib/*.dylib dist/openfortivpn 2>/dev/null
echo "== 사본이 물고 있는 라이브러리(Homebrew 자리가 남으면 안 됨)"
for f in dist/openfortivpn dist/lib/*.dylib; do otool -L "$f" | tail -n +2 | awk '{print $1}'; done | sort -u
if for f in dist/openfortivpn dist/lib/*.dylib; do otool -L "$f"; done | grep -Eq '/opt/homebrew|/usr/local/(opt|Cellar)'; then echo "실패: Homebrew 경로가 남음"; exit 1; fi
./dist/openfortivpn --version
( cd dist && shasum -a 256 openfortivpn lib/*.dylib ) > dist/MANIFEST
echo "== MANIFEST"; cat dist/MANIFEST
echo "끝. 다음: 사용자가 직접 sudo bash $R/root/install-root.sh"
