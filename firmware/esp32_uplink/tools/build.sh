#!/usr/bin/env bash
# 编译工程
#
# 注意：刻意 **不接管道**（不写 `| tail`）。把 idf.py 的输出接进管道会让
# 管道最后一个命令的退出码覆盖 idf.py 的真实退出码，从而把失败读成成功。
set -u

cd "$(dirname "$0")/.." || exit 1
# shellcheck source=idf_env.sh
source tools/idf_env.sh

# ---- 本地 WiFi 凭据叠加（2026-12-20）--------------------------------------
# ⚠ 背景（实测事故）：sdkconfig 是生成物（已被 .gitignore），丢失后 CMake 只会
#   按 sdkconfig.defaults 重建 —— 里面是**占位凭据** YOUR_WIFI_SSID。结果固件
#   能编译能烧录，却永远 reason=201 NO_AP_FOUND；天气/时间全部不可用，界面
#   只显示「等待天气」。所以：
#   1) 真实凭据放 sdkconfig.defaults.local（不入库），这里把它叠加到默认值上；
#   2) 若现有 sdkconfig 仍是占位凭据而本地凭据文件存在 → 自动重新生成；
#   3) 编译完若仍编进占位 SSID → 退出码 2，绝不让"看着成功"的坏固件溜出去。
PROJ_WIN="$(cygpath -m "$PWD" 2>/dev/null || echo "$PWD")"   # 原生 CMake 不认 /e/... 形式
BASE_DEFAULTS="$PROJ_WIN/sdkconfig.defaults"
LOCAL_DEFAULTS="$PROJ_WIN/sdkconfig.defaults.local"
if [ -f "$LOCAL_DEFAULTS" ]; then
    export SDKCONFIG_DEFAULTS="$BASE_DEFAULTS;$LOCAL_DEFAULTS"
    if [ -f sdkconfig ] && grep -q '^CONFIG_ESP_WIFI_SSID="YOUR_WIFI_SSID"' sdkconfig; then
        echo ">>> sdkconfig 里还是占位 WiFi 凭据，按 sdkconfig.defaults + sdkconfig.defaults.local 重新生成"
        mv -f sdkconfig sdkconfig.old
    fi
else
    export SDKCONFIG_DEFAULTS="$BASE_DEFAULTS"
    echo "!!! 未找到 sdkconfig.defaults.local：本次构建只有占位 WiFi 凭据（天气/时间不可用）"
fi

echo ">>> idf.py build  (IDF_PATH=$IDF_PATH)"
idf build
rc=$?
echo "<<< build 退出码 = $rc"

if [ "$rc" -eq 0 ] && grep -q 'define CONFIG_ESP_WIFI_SSID "YOUR_WIFI_SSID"' build/config/sdkconfig.h 2>/dev/null; then
    echo "!!! 构建产物仍编进占位 WiFi SSID（YOUR_WIFI_SSID）：WiFi 连不上，天气/时间不会工作。"
    echo "!!! 请创建 firmware/esp32_uplink/sdkconfig.defaults.local 写入真实"
    echo "!!! CONFIG_ESP_WIFI_SSID / CONFIG_ESP_WIFI_PASSWORD（该文件已被 gitignore），再重跑本脚本。"
    exit 2
fi
exit $rc
