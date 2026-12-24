#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
host=${1:-}
if [[ -z "$host" && -f .login-host ]]; then
    host=$(<.login-host)
fi
if [[ -z "$host" || "$host" == -* ]]; then
    printf '用法：./login.command 用户名@SSH主机\n' >&2
    exit 1
fi

session=$(mktemp -d /tmp/caelia.XXXXXXXX)
control="$session/ssh"
cleanup() {
    ssh -S "$control" -O exit "$host" 2>/dev/null || true
    rmdir "$session"
}
trap cleanup EXIT
ssh -M -S "$control" -fNT -o StrictHostKeyChecking=yes -o ExitOnForwardFailure=yes \
    -L 127.0.0.1:16099:127.0.0.1:16099 "$host"
token=$(ssh -S "$control" "$host" 'docker exec caelia-napcat-1 printenv WEBUI_TOKEN' | tr -d '\r\n')
[[ "$token" =~ ^[a-f0-9]{64}$ ]] || exit 1
printf '%s' "$token" | pbcopy
printf '管理令牌已复制。请在打开的本机页面按 ⌘V，登录后用 Caelia 的手机 QQ 扫码。\n'
open http://127.0.0.1:16099/webui/
read -r -p '操作完成后按回车关闭隧道。' _
if [[ "$(pbpaste)" == "$token" ]]; then
    pbcopy </dev/null
fi
