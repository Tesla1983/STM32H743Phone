#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""R11-05 冻结触发器探针：会话活跃期用 SWD 多次停核，检验"SWD 停核打断进行中的 SPI 事务"
是否就是把命令通道打成**单向冻结**（STM32 照发、ESP32 收到的 rx 全零）的扳机。

背景（stress9 / E:/tmp/esp_live_sample.log，t=2647.1 s ~ 2921.8 s 冻结 275 s）：
  · 冻结起点恰好在 stress 第 16 轮的 `snap()`（连续 24 次 probe-rs read ≈ 每次停核）
    且那一轮会话**尚未收完**（块=33/50）—— 也就是全跑里第一次在**传输 busy 期**停核；
  · 冻结期 ESP32 采样：收下命令冻在 3337、末rx0=00、无命令满每采样 +512、
    事务速率 ≈55/s（= 主循环空闲节拍 17 ms 一笔）→ 命令环空 / 或 ESP32 rx 读零。

每轮步骤：
  1) 写 g_bt_recv_req=1 开会话；睡 --lead 秒（默认 2.0 s，让块传输进入 busy 突发）；
  2) 连续 --halts 次 bench.rd（每次 probe-rs read = 停核一次，随机落在主循环任一指令上）；
  3) 判冻：读 g_cmd_rx（任何 $! 帧都 +1）基线 → 写 g_cmd_req=1 发 `$?PING` → 等 --ping 秒 → 再读；
     没涨 ⇒ 命令通道冻结（STM32 发了但 ESP32 没回；期间也不该有别的 $! 帧）。
     同时记 cmdTr/txBytes/fb/spierr（判"命令有没有上过线"）。

  ⚠ 判据为什么不用 g_cmd_ping_ok：它只在 cmd 状态机处于 PING 等待态时才累加，
    手工 `g_cmd_req=1` 走的不是那个状态 ⇒ 恒不涨（误判冻结，实测踩过）。
  4) 写 g_bt_recv_req=2 清场，进下一轮；一旦判冻，多采几次计数后退出（保留现场）。
"""
import sys
import time

sys.path.insert(0, "tools")
import bench

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

_ERR = {0: "NONE", 1: "OPEN(被拒)", 2: "OPEN_TO(没人应)", 3: "SINK", 4: "WRITE",
        5: "STALL", 6: "BADSEQ"}

_KEYS = ["g_bt_chunks", "g_bt_err", "g_bt_ms", "g_cmd_tx", "g_spi_tx_bytes",
         "g_spi_cmd_tr_n", "g_cmd_fb_n", "g_spi_err", "g_spi_alive_tx_n",
         "g_spi_healthy", "g_cmd_rx", "g_cmd_ping_ok", "g_spi_rx_bytes", "g_bt_sess",
         "g_spi_heal_n"]


def rd(k):
    try:
        return bench.rd(k)[0]
    except Exception:
        return None


def snap():
    return {k: rd(k) for k in _KEYS}


def main():
    args = sys.argv[1:]
    rounds = int(args[args.index("--rounds") + 1]) if "--rounds" in args else 20
    lead = float(args[args.index("--lead") + 1]) if "--lead" in args else 2.0
    halts = int(args[args.index("--halts") + 1]) if "--halts" in args else 8
    ping_s = float(args[args.index("--ping") + 1]) if "--ping" in args else 1.2

    if rd("g_boot_magic") != 0x594D4731:
        print("[FAIL] 固件没在跑")
        return
    print("=" * 100)
    print("R11-05 冻结探针：%d 轮，活跃期停核 %d 次/轮，lead=%.1fs ping=%.1fs"
          % (rounds, halts, lead, ping_s))
    print("=" * 100)

    for ri in range(1, rounds + 1):
        # 1) 开会话
        bench.wr("g_bt_recv_req", [1])
        time.sleep(lead)
        # 2) 活跃期连续停核
        for _ in range(halts):
            rd("g_loop_count")
        # 3) PING 判通
        p0 = rd("g_cmd_rx")
        bench.wr("g_cmd_req", [1])
        time.sleep(ping_s)
        p1 = rd("g_cmd_rx")
        d1 = snap()
        froze = (p0 is not None and p1 is not None and p1 == p0)
        print("[%2d] %s ping %s→%s  err=%s 块=%s cmdTx=%s txBytes=%s cmdTr=%s fb=%s spierr=%s "
              "alive=%s rxb=%s healthy=%s heal=%s"
              % (ri, "★冻结" if froze else "正常 ", p0, p1,
                 _ERR.get(d1["g_bt_err"], d1["g_bt_err"]), d1["g_bt_chunks"],
                 d1["g_cmd_tx"], d1["g_spi_tx_bytes"], d1["g_spi_cmd_tr_n"],
                 d1["g_cmd_fb_n"], d1["g_spi_err"], d1["g_spi_alive_tx_n"],
                 d1["g_spi_rx_bytes"], d1["g_spi_healthy"], d1["g_spi_heal_n"]))
        if froze:
            print("    ★ 判冻：命令通道冻结。快照（先看 g_cmd_req 是否被 cmd_tick 消费、"
                  "主循环 g_loop_count 速率、aliveTx 速率）：")
            r = {}
            r["g_cmd_req"] = rd("g_cmd_req")
            l0 = rd("g_loop_count")
            t0 = time.time()
            time.sleep(2.0)
            l1 = rd("g_loop_count")
            t1 = time.time()
            r["g_loop_count"] = l1 - l0
            r["loop_hz"] = round((l1 - l0) / max(0.1, t1 - t0), 1)
            for k in _KEYS:
                if k in ("g_cmd_rx", "g_bt_chunks", "g_bt_err", "g_bt_ms", "g_cmd_tx",
                         "g_spi_tx_bytes", "g_spi_cmd_tr_n", "g_cmd_fb_n", "g_spi_err",
                         "g_spi_alive_tx_n", "g_spi_rx_bytes", "g_spi_healthy"):
                    r[k] = rd(k)
            for k in r:
                print("      %-20s %s" % (k, r[k]))
            # 再等 2s 看是否自愈 / 计数是否继续动
            time.sleep(2.0)
            print("      再次 PING：")
            q0 = rd("g_cmd_rx")
            bench.wr("g_cmd_req", [1])
            time.sleep(1.2)
            q1 = rd("g_cmd_rx")
            print("        g_cmd_rx %s → %s  %s" % (q0, q1, "仍冻结" if q1 == q0 else "已自愈"))
            return
        # 4) 清场
        bench.wr("g_bt_recv_req", [2])
        time.sleep(0.3)


if __name__ == "__main__":
    main()
