#!/bin/bash
set -u
umask 077

resources=$(cd "$(/usr/bin/dirname "$0")" && /bin/pwd -P) || exit 1
domain="gui/$(/usr/bin/id -u)"
label="local.kamalifoss.shikong-roundtable"
job="$domain/$label"
plist="$resources/$label.plist"
log_dir="$HOME/Library/Logs/时空圆桌"
[[ -r $resources/web-url ]] || { printf '%s\n' '请先安装「时空圆桌.app」。' >&2; exit 1; }
url=$(< "$resources/web-url")
port=${url##*:}
mode=${1:-start}

record() {
    printf '[%s] %s\n' "$(/bin/date '+%F %T')" "$1" >&3
}

fail() {
    record "$1"
    printf '%s\n' "$1" >&2
    exit 1
}

if ! /bin/mkdir -p "$log_dir" || ! { exec 3>>"$log_dir/launcher.log"; }; then
    exec 3>/dev/null
    fail "无法写入日志目录 $log_dir，请检查权限。"
fi

ready() {
    [[ $(/usr/bin/curl -q --noproxy '*' -fsS --max-time 1 "$url/healthz" 2>/dev/null) == '{"service": "shikong-roundtable", "status": "ok"}' ]]
}

port_in_use() {
    /usr/bin/nc -z -G 1 127.0.0.1 "$port" >/dev/null 2>&1
}

job_loaded() {
    /bin/launchctl print "$job" >/dev/null 2>&1
}

port_error() {
    fail "本机 $port 端口已被占用，无法确认为时空圆桌。请检查占用程序后重试。"
}

start() {
    if ready; then
        record '复用已通过健康检查的时空圆桌服务。'
    else
        if port_in_use; then
            ready || port_error
        elif job_loaded; then
            /bin/launchctl kickstart "$job" 1>&3 2>&3 || ready || \
                fail "无法启动后台服务，详情见 $log_dir/launcher.log。"
        else
            [[ -r $plist ]] || fail '找不到后台配置，请重新安装「时空圆桌.app」。'
            /bin/launchctl bootstrap "$domain" "$plist" 1>&3 2>&3 || job_loaded || \
                fail "无法注册后台服务，详情见 $log_dir/launcher.log。"
        fi

        local deadline=$((SECONDS + 8))
        until ready; do
            if (( SECONDS >= deadline )); then
                port_in_use && port_error
                fail "时空圆桌未能通过健康检查，详情见 $log_dir/server.log。"
            fi
            /bin/sleep 0.2
        done
        record '后台服务已通过健康检查。'
    fi

    if [[ ${NO_OPEN:-0} == 1 ]]; then
        record '无头启动：未打开浏览器。'
    else
        /usr/bin/open "$url/" 1>&3 2>&3 || fail "服务已就绪，但系统未能打开浏览器，请访问 $url/。"
        record "已请系统用默认浏览器打开 $url/。"
    fi
}

stop() {
    if job_loaded; then
        /bin/launchctl bootout "$job" 1>&3 2>&3 || ! job_loaded || \
            fail "无法停止后台服务，详情见 $log_dir/launcher.log。"
    fi
    if ready; then
        fail '仍有手动启动的时空圆桌在监听，请在原启动处停止；本应用不会结束它。'
    fi
    record '本应用启动的后台服务已停止。'
}

case $mode in
    start) start ;;
    stop) stop ;;
    *) fail '入口参数只能是 start 或 stop。' ;;
esac
