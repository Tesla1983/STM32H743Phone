#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""R11-05 楔死现场取证：一次性把 STM32 侧的"原始留证"全量读出来。

背景（2026-12-19）：
  楔死时的指纹是 `g_spi_rx_bytes=+0`（ESP32 一个响应字节都没发）而
  `g_net_rx_bytes` 仍在涨 ⇒ 那批字节**全来自 UART8**（PE0 ← ESP32 UART0 TX GPIO1，
  而 UART0 同时是 ESP32 的日志口 LOG_DEST_SAME）。所以必须看清
  UART8 上到底进了什么字节：是命令行残留（有 '$'）、还是无 '$' 的日志噪声。

本脚本只读，不改任何状态；不需要 --snap 0（楔死期本来就没有 SPD 传输活动，
读 SWD 不会干扰）。用**两次采样算增量**，避免把开机以来的累计当成本次现场。
"""
import sys
import time

sys.path.insert(0, "tools")
import bench

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# 原始留证缓冲（要按字节读）
_RAW_KEYS = ["g_uart_line", "g_uart_raw"]
_CNT_KEYS = [
    "g_uart_rx_bytes", "g_spi_rx_bytes", "g_net_rx_bytes",
    "g_uart_frames", "g_uart_rx_drop", "g_uart_idle_ms", "g_uart_last_ms",
    "g_uart_err_ore", "g_uart_err_ne", "g_uart_err_fe", "g_uart_err_pe",
    "g_net_bad_pkts", "g_net_proto_seen", "g_net_esp_uptime_ms",
    "g_cmd_bd_done", "g_cmd_bd_pkts", "g_cmd_bd_timeout", "g_cmd_bd_want",
    "g_cmd_bd_got", "g_cmd_bd_crc_bad", "g_cmd_bd_toobig",
    "g_cmd_rx", "g_cmd_btf_rs", "g_cmd_btf_rc", "g_cmd_tx",
    "g_net_btf_state", "g_net_btf_recv", "g_net_btf_size", "g_net_bt_pkts",
    "g_bt_sess", "g_bt_err", "g_bt_rc", "g_bt_chunks", "g_bt_get_n",
    "g_bt_get_to", "g_bt_ms", "g_spi_alive_tx_n", "g_spi_miss_n",
    "g_spi_degrade_n", "g_spi_err", "g_net_wd_pkts", "g_net_dt_pkts",
    "g_net_rd_pkts",
]


def _fmt_hex(bytes_list):
    return " ".join("%02X" % b for b in bytes_list)


def snap():
    out = {}
    for k in _CNT_KEYS:
        try:
            out[k] = bench.rd(k)[0]
        except Exception:
            out[k] = None
    return out


def raw_read(name, n):
    try:
        return bench.rd(name, n)
    except Exception as e:
        return ["ERR:%s" % e]


def dump_line(tag, s):
    print("\n" + "=" * 90)
    print(tag)
    print("=" * 90)

    # g_uart_line 原文
    line_bytes = raw_read("g_uart_line", 200)
    n = snap()  # 读长度
    try:
        ll = bench.rd("g_uart_line_len")[0]
    except Exception:
        ll = None
    print("g_uart_line_len = %s" % ll)
    print("g_uart_line     = %s" % _fmt_hex([b for b in line_bytes if isinstance(b, int)]))
    # 可打印渲染
    try:
        asc = "".join(chr(b) if 32 <= b < 127 else "." for b in line_bytes)
        print("  ascii         = %s" % asc)
    except Exception:
        pass

    raw = raw_read("g_uart_raw", 16)
    print("g_uart_raw      = %s" % _fmt_hex([b for b in raw if isinstance(b, int)]))

    print("\n%-26s %8s" % ("计数", "值"))
    print("-" * 40)
    for k in _CNT_KEYS:
        v = s.get(k)
        print("%-26s %8s" % (k, ("-" if v is None else ("0x%08X(%d)" % (v, v)))))


def main():
    if bench.rd("g_boot_magic")[0] != 0x594D4731:
        print("[FAIL] 固件没在跑")
        return

    a = snap()
    print("采样 1 ... 等 6 s 采增量 ...")
    time.sleep(6)
    b = snap()

    def d(k):
        va, vb = a.get(k), b.get(k)
        if va is None or vb is None:
            return None
        return vb - va

    print("\n===== 6 s 增量（现场活动度）=====")
    for k in ["g_net_rx_bytes", "g_uart_rx_bytes", "g_spi_rx_bytes",
              "g_uart_frames", "g_net_bad_pkts", "g_cmd_rx", "g_cmd_btf_rs",
              "g_spi_alive_tx_n", "g_cmd_tx", "g_cmd_bd_pkts", "g_cmd_bd_done"]:
        print("  %-24s +%s" % (k, d(k)))

    dump_line("楔死现场原始留证", b)


if __name__ == "__main__":
    main()
