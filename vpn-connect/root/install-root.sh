#!/bin/bash
# 사용자가 한 번만, 직접 친다(AI 가 대신 치지 않음):  sudo bash <이 스킬 폴더>/root/install-root.sh [--dry-run]
# 하는 일: ① build-openfortivpn.sh 가 만든 사본(dist/)을 root 소유 /usr/local/libexec/vpn-tool 에 설치(지문 대조)
#          ② ~/.vpn-connect/conf.env 의 게이트웨이 · 인증서 지문으로 root 소유 설정을 만들어 설치
#          ③ sudoers 에 「vpn-root up · vpn-root down 두 명령만 비밀번호 없이」 허용.
# 열리는 것: 이 계정이 root 소유 vpn-root up/down 을 비밀번호 없이 칠 수 있음. up 은 고정 설정으로 openfortivpn 사본만 띄움(옵션 못 넣음).
# --dry-run: 아무것도 설치하지 않고 값 검사와 만들 설정만 보여 줌(root 필요 없음).
set -eu
DRY=0; [ "${1:-}" = "--dry-run" ] && DRY=1
if [ "$DRY" = 0 ]; then [ "$(id -u)" = 0 ] || { echo "sudo 로 치세요(사용자가 직접)"; exit 1; }; fi
U="${SUDO_USER:-$(id -un)}"; [ "$U" != root ] || { echo "sudo 를 쓰는 일반 계정에서 치세요"; exit 1; }
D="$(cd "$(dirname "$0")/.." && pwd)"
if [ -n "${SUDO_USER:-}" ]; then UH="$(dscl . -read "/Users/$U" NFSHomeDirectory 2>/dev/null | awk '{print $2}')"; fi; UH="${UH:-$HOME}"
C="$UH/.vpn-connect/conf.env"
[ -f "$C" ] || { echo "$C 가 없습니다. 먼저 vpn init 으로 만들고 채우세요"; exit 1; }
val() { grep -E "^$1=" "$C" | head -1 | cut -d= -f2- | sed -E 's/^[[:space:]]+|[[:space:]]+$//g'; }
SERVER="$(val SERVER)"; PORT="$(val PORT)"; DIGEST="$(val DIGEST)"
# root 소유 설정에 들어가는 값이라 엄격히 검사한다(줄바꿈 · 공백 · 옵션 끼워 넣기 방지)
echo "$SERVER" | grep -Eq '^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$' || { echo "SERVER 는 도메인 또는 IP 한 단어여야 합니다"; exit 1; }
echo "$PORT" | grep -Eq '^[0-9]{1,5}$' || { echo "PORT 는 숫자여야 합니다"; exit 1; }
echo "$DIGEST" | grep -Eq '^[0-9a-f]{64}$' || { echo "DIGEST 는 소문자 16진수 64자리여야 합니다(vpn fingerprint)"; exit 1; }
CONF_TXT="# vpn-connect 용 openfortivpn 설정(root 소유 600). conf.env 에서 만들어짐.
host = $SERVER
port = $PORT
trusted-cert = $DIGEST
set-routes = 1
half-internet-routes = 0
set-dns = 0
pppd-use-peerdns = 0
pppd-accept-remote = 0"
if [ "$DRY" = 1 ]; then
  echo "== 검사 통과(dry-run, 아무것도 설치하지 않음). 만들 root 설정 줄 수: $(echo "$CONF_TXT" | wc -l | tr -d ' ')"
  [ -f "$D/dist/MANIFEST" ] && echo "== dist/MANIFEST 있음" || echo "== dist/MANIFEST 없음: 먼저 scripts/build-openfortivpn.sh 를 돌리세요"
  exit 0
fi
[ -f "$D/dist/MANIFEST" ] || { echo "먼저 scripts/build-openfortivpn.sh 를 돌려야 합니다"; exit 1; }
( cd "$D/dist" && shasum -a 256 -c MANIFEST >/dev/null ) || { echo "사본 지문이 맞지 않음, 설치 안 함"; exit 1; }
install -d -o root -g wheel -m 755 /usr/local/libexec /usr/local/libexec/vpn-tool /usr/local/libexec/vpn-tool/lib /usr/local/etc/vpn-tool /usr/local/etc/vpn-tool/empty.d
install -o root -g wheel -m 755 "$D/dist/openfortivpn" /usr/local/libexec/vpn-tool/openfortivpn
for f in "$D"/dist/lib/*.dylib; do install -o root -g wheel -m 755 "$f" /usr/local/libexec/vpn-tool/lib/; done
( cd /usr/local/libexec/vpn-tool && shasum -a 256 -c "$D/dist/MANIFEST" >/dev/null ) || { echo "설치 뒤 지문 불일치"; exit 1; }
: > /usr/local/etc/vpn-tool/empty.cnf; chown root:wheel /usr/local/etc/vpn-tool/empty.cnf; chmod 644 /usr/local/etc/vpn-tool/empty.cnf
T0="$(mktemp)"; printf '%s\n' "$CONF_TXT" > "$T0"
install -o root -g wheel -m 600 "$T0" /usr/local/etc/vpn-tool/openfortivpn.conf; rm -f "$T0"
install -o root -g wheel -m 755 "$D/root/vpn-root" /usr/local/libexec/vpn-root
T="$(mktemp)"; printf '%s ALL=(root) NOPASSWD: /usr/local/libexec/vpn-root up, /usr/local/libexec/vpn-root down\n' "$U" > "$T"
visudo -cf "$T" >/dev/null || { echo "sudoers 검사 실패, 설치 안 함"; rm -f "$T"; exit 1; }
install -o root -g wheel -m 440 "$T" /etc/sudoers.d/vpn-tool; rm -f "$T"
echo "설치 끝. 되돌리기: sudo bash $D/root/uninstall-root.sh"
