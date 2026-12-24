#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
host=${1:-}
if [[ -z "$host" && -f .login-host ]]; then
    host=$(<.login-host)
fi
if [[ -z "$host" || "$host" == -* ]]; then
    printf '用法：./setup.command 用户名@SSH主机\n' >&2
    exit 1
fi

read -r -p '输入 1 配置 QQ 开放平台，或 2 设置管理员名单：' action
case "$action" in
    1)
        read -r -p 'AppID：' app_id
        read -rs -p 'AppSecret（输入时不显示）：' secret
        printf '\n'
        [[ -n "$secret" ]] || exit 1
        ;;
    2)
        read -r -p '全部授权编号（空格分隔，输入 clear 清空）：' admins
        [[ -n "$admins" ]] || exit 1
        ;;
    *) exit 1 ;;
esac
printf '%s\n' "$action" "${app_id:-}" "${secret:-}" "${admins:-}" | \
    ssh -T -o StrictHostKeyChecking=yes "$host" 'cd /d D:\Caelia && python -I configure.py && docker compose up -d --no-build --pull never bot'
