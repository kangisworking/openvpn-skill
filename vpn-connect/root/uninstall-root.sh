#!/bin/bash
# 되돌리기: sudo bash <이 스킬 폴더>/root/uninstall-root.sh
[ "$(id -u)" = 0 ] || { echo "sudo 로 치세요"; exit 1; }
[ -x /usr/local/libexec/vpn-root ] && /usr/local/libexec/vpn-root down 2>/dev/null
rm -f /etc/sudoers.d/vpn-tool /usr/local/libexec/vpn-root /var/log/vpn-tool.log /var/log/vpn-tool.full.log /var/run/vpn-tool.pid /var/run/vpn-tool.url
rm -rf /usr/local/libexec/vpn-tool /usr/local/etc/vpn-tool; echo "지움"
