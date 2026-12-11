# 출처 · 제3자 소프트웨어

## openfortivpn
- 원본: https://github.com/adrienverge/openfortivpn (태그 v1.24.2)
- 라이선스: GPL-3.0 + OpenSSL 링크 예외(원본 `LICENSE` · `LICENSE.OpenSSL`)
- 이 저장소는 openfortivpn 의 소스도 실행 파일도 담지 않습니다. `vpn-connect/scripts/build-openfortivpn.sh` 가 공식 저장소의 고정된 태그 · 커밋을 받아 사용자의 맥에서 빌드하며, 빌드 결과는 그 사용자의 맥에만 남습니다.
- 빌드 때 공식 소스에 하는 수정은 한 줄입니다: `src/http_server.c` 의 SAML 로그인 대기 `max_tries` 5 → 36(10초씩이라 50초 → 6분). 원본은 50초 안에 SSO 를 끝내지 못하면 로그인 도중 끝납니다.
- 라이브러리 경로 고정(`install_name_tool`)과 임시 서명은 사용자의 맥에서 만든 사본에만 합니다.
- **만든 실행 파일을 다른 사람에게 나눠 주면 GPL-3.0 의무(대응하는 소스와 수정 한 줄의 제공 등)가 그 나눈 사람에게 따릅니다.** 이 저장소의 방식(각자 빌드)은 그것을 피하려는 것입니다.

## OpenSSL
- 빌드 때 사용자의 Homebrew `openssl` 에 링크하고, 사본에 라이브러리를 복사해 root 소유 자리에 둡니다. 이 저장소에는 들어 있지 않습니다.
