# openvpn-skill

맥에서 FortiGate SSL VPN(SAML 로그인)을 AI 에게 「VPN 연결」이라고 말해 붙이는 Claude Code 스킬 `vpn-connect` 입니다.
끊기면 맥 알림으로 알려 주고, 승인 번호는 곧바로 사용자에게 전합니다.

**비밀번호 · OTP · 휴대폰 승인은 사람이 합니다.** 도구와 AI 는 그것들을 대신 넣거나 누르지 않습니다.
스킬 본문(`vpn-connect/SKILL.md`) 맨 위에 이 규칙이 못 박혀 있습니다.

## 무엇을 하나
- `vpn up --user-ready --detach`: 사용자가 휴대폰을 들고 준비됐다고 한 뒤에만 연결을 시작합니다. 번호 맞추기 번호가 뜨면(보통 5초 안) 바로 돌려줘서 AI 가 사용자에게 곧장 알립니다.
- `vpn wait`: 승인이 끝나기를 기다려 결과를 봅니다(새 승인 요청은 보내지 않습니다).
- `vpn status` · `vpn ensure`: 지금 사내망에 닿는지 확인만 합니다.
- `vpn watch`: 1분마다 확인해 끊기면 맥 알림과 기록만 남깁니다(자동으로 다시 붙이지 않습니다).
- `vpn doctor` · `vpn init` · `vpn fingerprint`: 처음 쓰는 사람을 위한 점검 · 설정 틀 · 인증서 지문 받기.

## 요구 사항
| | |
|---|---|
| 필요 | macOS(Apple Silicon · Intel), 기본 `pppd`, Python 3.9 이상, Xcode 명령줄 도구, Homebrew 의 `openssl`, `git` |
| 대상 | FortiGate SSL VPN 이고 **SAML(회사 계정 SSO) 로그인**인 곳 |
| 있으면 좋음 | Aside 브라우저(`aside` 명령): 계정 고르기 · 알림 보내기 · 번호 표시 · 인증서 경고(같은 지문일 때만)를 자동으로 진행. 없으면 기본 브라우저가 열리고 사람이 직접 로그인합니다 |
| 지원하지 않음 | Linux · Windows, 비밀번호 · 인증서만 쓰는 로그인, 다른 VPN(Cisco · GlobalProtect · WireGuard 등), 접속 프로그램을 회사가 막은 경우 |

openfortivpn 은 이 저장소에 들어 있지 않습니다. 설치할 때 공식 소스를 받아 **내 맥에서 직접 빌드**합니다(아래 「라이선스」).

## 설치 (처음 한 번, 약 10분)
`vpn` 은 `vpn-connect/bin/vpn` 입니다. 편하게 쓰려면 PATH 에 두거나 별칭을 만드세요.

1. 스킬 폴더를 Claude Code 스킬 자리에 둡니다.
   ```
   git clone <이 저장소 주소> openvpn-skill
   cp -R openvpn-skill/vpn-connect ~/.claude/skills/vpn-connect
   ```
2. `vpn doctor` 로 빠진 것을 봅니다.
3. **설정 틀 채우기.** `vpn init` 이 `~/.vpn-connect/conf.env`(본인만 읽음, 600)를 만듭니다. 칸을 채웁니다.
   - `SERVER` · `PORT`: VPN 게이트웨이(회사 IT 안내, 또는 지금 쓰는 VPN 프로그램의 연결 설정)
   - `GIT_HOST` · `GIT_PORT`: 회사 안쪽에서만 닿는 서버 하나(「붙었나」 확인용)
   - `DIGEST`: 다음 단계에서 채웁니다.
   - 선택: `LOGIN_HINT`(로그인 화면에 미리 채울 계정 이름) · `TRUST_GATEWAY_CERT` · `USE_ASIDE` · `BROWSER`
4. `vpn fingerprint` 로 게이트웨이 인증서 지문을 받고, **회사 안내나 지금 쓰는 VPN 프로그램의 인증서 정보와 직접 맞는지 사람이 대조한 뒤** `DIGEST` 에 넣습니다. 맞는지 모르면 넣지 않습니다(틀린 서버를 믿게 될 수 있습니다).
5. `xcode-select --install`(없으면), `brew install openssl`(없으면)을 직접 실행합니다.
6. `bash ~/.claude/skills/vpn-connect/scripts/build-openfortivpn.sh` 로 공식 소스를 받아 빌드합니다(1~2분).
7. `sudo bash ~/.claude/skills/vpn-connect/root/install-root.sh --dry-run`(값 검사만) 뒤, 문제 없으면 `--dry-run` 없이 한 번 더. **이 한 번만 관리자 비밀번호를 씁니다.** 열리는 것은 내 계정이 `vpn-root up` · `vpn-root down` 두 명령만 비밀번호 없이 칠 수 있게 되는 것입니다(옵션은 못 넣음).
8. `vpn doctor` 가 모두 `[ok]` 면 끝입니다.

되돌리기: `sudo bash ~/.claude/skills/vpn-connect/root/uninstall-root.sh`(설치한 것을 모두 지움), `~/.vpn-connect/` 폴더 삭제.

## 쓰는 법
AI 에게 「VPN 연결해줘」라고 말합니다. AI 가 휴대폰을 들고 있는지 묻고, 「네」 하면 연결을 시작해 **승인 번호**를 알려 줍니다.
휴대폰 Authenticator 에 그 번호를 넣고 승인하세요(번호는 비밀이 아니며, 맥 알림에도 남은 시간과 함께 20초마다 다시 뜹니다).

| 하고 싶은 것 | 명령 |
|---|---|
| 지금 닿나(확인만) | `vpn status` · `vpn ensure` |
| 연결(휴대폰 준비 뒤) | `vpn up --user-ready --detach` → 번호를 알리고 → `vpn wait` |
| 승인 번호 다시 보기 | `vpn number` |
| 끊기 | `vpn down` |
| 끊김 알림 켜 두기 | `vpn watch`(배경) |
| 기록 보기 | `vpn drops` |

`vpn up` 종료 코드: 0 닿음 · 1 실패 · 2 로그인 시간 초과 · 중단 · 3 도구 준비 안 됨 · 4 승인 요청 한도 · 5 `--user-ready` 없음 · 6 이미 다른 시도 진행 중 · 7(`--detach` 만) 번호가 떠서 승인 대기 중. 자세한 대응은 `SKILL.md`.

## 안전 장치
- **승인 요청은 시도당 한 번.** 시간 초과 · 끊김 때 자동으로 다시 보내지 않습니다. 로그인 화면(Aside)도 시도당 한 번만 엽니다.
- **한도:** 24시간에 6번, 마지막 요청에서 10분 간격. 도구가 지키며(종료 코드 4, 「승인 요청 한도: HH:MM 부터 다시 가능」) 우회 옵션이 없습니다. 승인 요청이 계속 가면 계정이 잠길 수 있어서입니다.
- **비밀번호 · OTP · 승인을 도구가 넣지 않습니다.** 비밀번호 칸이 나오면 멈추고 사용자에게 알립니다.
- **`--user-ready` 없이는 아무것도 보내지 않습니다**(종료 코드 5, 「시작하지 않았습니다」). 사용자가 준비됐다고 한 뒤에만 AI 가 붙입니다.
- **인증서 지문 대조:** 게이트웨이가 내미는 인증서 지문이 저장한 `DIGEST` 와 다르면 연결을 멈춥니다(재요청 없음).
- **붙은 터널을 스스로 내리지 않습니다.** 승인 기다림이 끝난 뒤 내리기 전에 터널이 붙는지 한 번 더 보고, 붙었으면 그대로 둡니다.
- **주소 · 쿠키 · 계정은 출력하지 않습니다.** 설정은 `~/.vpn-connect/`(700, 안의 파일 600)와 root 소유 설정 한 개에만 있고 이 저장소에는 틀만 있습니다.
- **root 몫:** root 로 도는 것은 `vpn-root up|down` 두 명령뿐입니다. root 소유 고정 설정과 root 소유 openfortivpn 사본만 띄우고, 로그에서 쿠키 · 세션 값은 가려집니다. `sudo` 는 사용자가 직접 칩니다(AI 가 대신 치지 않음).
- **되돌리는 법:** 위 「설치」 끝의 `uninstall-root.sh` 와 `~/.vpn-connect/` 삭제.

## 알려진 한계
- 서버가 8시간 안팎으로 끊으면 SSO 창이 다시 뜹니다. 감시는 알리기만 하고, 다시 붙이려면 한 번 더 시켜야 합니다(승인 요청이 밤중에 가면 안 되므로).
- 같은 계정 동시 로그인을 막는 회사에서는 도구가 붙는 순간 지금 쓰는 VPN 프로그램(FortiClient 등)이 끊길 수 있습니다. 둘이 동시에 붙으면 경로가 겹치니, 돌아가려면 먼저 `vpn down`.
- 승인 화면 기다림은 Aside 한 번의 한계(약 100초)입니다. 넘기면 시간 초과로 끝나고, 다시 하려면 한도 안에서 새로 시작해야 합니다.
- 로그인 화면이 예상과 달라 멈추면(`unknown` 등) 열려 있는 창에서 사람이 이어 갑니다. `USE_ASIDE=0` 으로 기본 브라우저 수동 방식으로 바꿀 수 있습니다.
- openssl 이 기본 인증서 폴더(Homebrew 자리)를 읽을 수 있는 틈은 닫지 못했습니다(서버 인증서는 지문으로 고정).
- 실제 회사 VPN 에 붙여 본 범위는 한 환경입니다. 다른 회사 설정에서의 동작은 보증하지 않습니다.

## 빌드를 받는 사람이 하는 까닭
| | 받는 사람이 빌드(채택) | 미리 만든 실행 파일을 넣음 |
|---|---|---|
| 맞는 칩 · OpenSSL 위치 | 내 맥에서 만들어 항상 맞음 | 칩(arm64 · x86_64)과 Homebrew 위치마다 따로 |
| 믿을 수 있나 | 공식 소스의 태그 · 커밋을 확인하고 내가 만듦 | root 로 도는 파일을 남이 만든 것으로 쓰게 됨 |
| 라이선스(GPL-3.0) | 소스를 그대로 받아 씀(바꾼 한 줄은 스크립트에 보임) | 소스 제공 의무가 따라옴 |

## 라이선스 · 출처
- 이 저장소의 코드(스킬 · 스크립트): MIT, `LICENSE`.
- 연결은 [openfortivpn](https://github.com/adrienverge/openfortivpn)(GPL-3.0 + OpenSSL 예외)이 맡습니다. 이 저장소에는 그 소스도 실행 파일도 들어 있지 않고, `scripts/build-openfortivpn.sh` 가 공식 태그(커밋까지 대조)를 받아 사용자의 맥에서 빌드합니다. 바꾸는 것은 한 줄(SAML 로그인 대기 `max_tries` 5 → 36, 50초 → 6분)이며, 빌드 스크립트에 그대로 보입니다. 자세한 것은 `NOTICE.md`.
