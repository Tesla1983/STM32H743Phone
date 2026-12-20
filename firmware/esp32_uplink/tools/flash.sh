#!/usr/bin/env bash
# 烧录到指定串口（默认 COM8）
#
# 注意：刻意 **不接管道**，否则 idf.py 的真实退出码会被管道末端命令覆盖。
set -u

cd "$(dirname "$0")/.." || exit 1
# shellcheck source=idf_env.sh
source tools/idf_env.sh

# 与 build.sh 保持一致：把不入库的本地 WiFi 凭据叠加到 sdkconfig.defaults 上，
# 否则 flash 触发的重新配置可能按占位凭据生成（见 build.sh 里的说明）。
PROJ_WIN="$(cygpath -m "$PWD" 2>/dev/null || echo "$PWD")"   # 原生 CMake 不认 /e/... 形式
BASE_DEFAULTS="$PROJ_WIN/sdkconfig.defaults"
LOCAL_DEFAULTS="$PROJ_WIN/sdkconfig.defaults.local"
if [ -f "$LOCAL_DEFAULTS" ]; then
    export SDKCONFIG_DEFAULTS="$BASE_DEFAULTS;$LOCAL_DEFAULTS"
    if [ -f sdkconfig ] && grep -q '^CONFIG_ESP_WIFI_SSID="YOUR_WIFI_SSID"' sdkconfig; then
        mv -f sdkconfig sdkconfig.old
    fi
else
    export SDKCONFIG_DEFAULTS="$BASE_DEFAULTS"
fi

PORT="${1:-COM8}"
BAUD="${2:-460800}"     # CH340 上 460800 比较稳；想更快可试 921600

echo ">>> 烧录到 $PORT (baud=$BAUD)"
idf -p "$PORT" -b "$BAUD" flash
rc=$?
echo "<<< flash 退出码 = $rc"
exit $rc
