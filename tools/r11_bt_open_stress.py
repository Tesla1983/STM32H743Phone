#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""R11-05 定向复现：把"**会话启动命令丢应答**"这一路径打爆。

R11-05 楔死的判据（从代码 + 多轮 soak 反推）：
  · **干净轮**：一轮 ~6 s 发 ~57 条命令（SET/GET/ABORT 连跑）。
  · **楔死轮**：`g_cmd_tx` 只涨 **4~6** ⇒ 会话几乎没进 GET 循环，
    一直卡在 `bt_recv.c` 的阶段① `s_opening`（等 `$!RS,BTF,<rc>` 受理回执）；
    重发 2 次（共 3 次、每 4 s 一次）后 `fail(BTE_OPEN_TO)`。
    即：**"$?BTF,<start>" 这条命令的应答在 12 s 窗口里一个都没回来**。

本工具就是这个路径的加速器：
  · 每轮触发一次会话启动（q=1 → `$?BTF,TEST,224,152`，与 soak 同一事务路径）；
  · **等满 13 s**（> 3×OPEN_ACK_MS=12 s），足以让"启动命令全丢"的会话判死；
  · 每 0.5 s 采一次 `g_bt_err`/`g_bt_rc`，一旦出现 `err=2 (OPEN_TO)` 或 5 (STALL)
    立刻记录并继续（不改行为，只观察）；
  · 结束后 `abort`（q=2），把会话清干净给下一轮。

与 `r11_bt_session_soak.py` 的区别：**等待时间 > 判死窗**，能真正看到 OPEN_TO，
而不是像 --wait 8 那样要拖到下一轮才显形。
"""
import sys
import time

sys.path.insert(0, "tools")
import bench

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

_KEYS = ["g_bt_sess", "g_bt_chunks", "g_bt_bytes", "g_bt_err", "g_bt_rc",
         "g_bt_fs_rc", "g_bt_ms", "g_bt_get_n", "g_bt_get_to", "g_cmd_btf_rs",
         "g_cmd_btf_rc", "g_cmd_tx", "g_spi_rx_bytes", "g_spi_healthy",
         "g_spi_alive_tx_n", "g_spi_tx_n", "g_spi_cmd_drop", "g_uart_rx_bytes",
         "g_net_btf_state", "g_bt_recv_req",
         # R11-05 板端采样对账：g_spi_tx_bytes = 入环命令字节（判断"命令有没有进环"），
         # degrade/recover = 链路是否降级过（失败期若降级则命令会走 UART 回退）
         # g_spi_cmd_tr_n = 带 tx[0]=0x01 真正上过线的事务数；g_cmd_fb_n = 走 UART8 回退的帧数
         "g_spi_tx_bytes", "g_spi_degrade_n", "g_spi_recover_n", "g_spi_miss_n",
         "g_spi_cmd_tr_n", "g_cmd_fb_n", "g_spi_err", "g_spi_heal_n"]

_ERR = {0: "NONE", 1: "OPEN(被拒)", 2: "OPEN_TO(没人应)", 3: "SINK", 4: "WRITE",
        5: "STALL", 6: "BADSEQ", 7: "PEER_ERR(ESP32报错)"}


def rd(k):
    try:
        return bench.rd(k)[0]
    except Exception:
        return None


def snap():
    return {k: rd(k) for k in _KEYS}


def s32(v):
    if v is None:
        return None
    return v - 0x100000000 if v >= 0x80000000 else v


def main():
    args = sys.argv[1:]
    rounds = int(args[args.index("--rounds") + 1]) if "--rounds" in args else 40
    wait = float(args[args.index("--wait") + 1]) if "--wait" in args else 13.0
    # ⚠ R11-05 方法论：默认**不在等待期内轮询 SWD**。
    #   probe-rs 每次 rd 都停核；每 0.5 s 读一次 = 每轮停核 ~24 次，
    #   会人为制造"SPI 主机静默 >1s"⇒ ESP32 帧输出切 UART0 ⇒ 假 OPEN_TO。
    #   需要抓"刚判死时刻"时才用 --poll（且已知它自带干扰）。
    poll = "--poll" in args
    w, h = 224, 152

    if rd("g_boot_magic") != 0x594D4731:
        print("[FAIL] 固件没在跑")
        return
    # 固定自测尺寸：前序脚本（bt_real_check / bt_failover_check）可能把 g_bt_recv_w/h
    # 留在别的值（如 128×96 ⇒ 只有 19 块），不改回 224×152 会让"块>=50"判据误报其它失败
    # （2026-12-26 实测踩中）。
    bench.wr("g_bt_recv_w", [w])
    bench.wr("g_bt_recv_h", [h])
    print("=" * 96)
    print("R11-05 定向复现（会话启动命令应答丢失）：%d 轮，每轮等 %.1f s" % (rounds, wait))
    print("SWD 轮询：%s（--poll 会停核干扰 SPI，判通断请用默认的等待期内不碰 SWD）"
          % ("开启" if poll else "关闭"))
    print("=" * 96)

    d0 = snap()
    stats = {"ok": 0, "open_to": 0, "stall": 0, "other": 0}
    for ri in range(1, rounds + 1):
        # 1) 触发会话启动（保持与 soak 相同的事务路径）
        bench.wr("g_bt_recv_req", [1])
        # 2) 等满判死窗。默认**不碰 SWD**（停核会制造假 OPEN_TO）；只在 --poll 时抓判死时刻。
        t0 = time.time()
        seen = None
        if poll:
            while (time.time() - t0) < wait:
                time.sleep(0.5)
                e = rd("g_bt_err")
                if e is not None and e != 0 and seen is None:
                    seen = e
        else:
            time.sleep(wait)
        d1 = snap()

        def d(k):
            return (d1[k] if d1[k] is not None else 0) - (d0[k] if d0[k] is not None else 0)

        chunks = d("g_bt_chunks")
        err = d1["g_bt_err"]
        rc = s32(d1["g_bt_rc"])
        fs = d1["g_bt_fs_rc"]
        ms = d1["g_bt_ms"]
        tag = ""
        if err == 2:
            stats["open_to"] += 1
            tag = "  ★ OPEN 超时（启动命令 12s 没人应）"
        elif err == 5:
            stats["stall"] += 1
            tag = "  ★ 卡死(STALL)"
        elif err == 0 and chunks >= 50:
            stats["ok"] += 1
        else:
            stats["other"] += 1
            tag = "  ★ 其它失败"

        print("[%2d] err=%-14s rc=%-4d fs=%d ms=%-5d 块=%d cmdTx=+%d txBytes=+%d cmdTr=+%d fb=+%d spierr=+%d heal=+%d "
              "sess=+%d aliveTx=+%d rxb=+%d cmdDrop=+%d deg=+%d rec=+%d miss=+%d spi_healthy=%d%s"
              % (ri, _ERR.get(err, err), rc, fs, ms, chunks, d("g_cmd_tx"),
                 d("g_spi_tx_bytes"), d("g_spi_cmd_tr_n"), d("g_cmd_fb_n"), d("g_spi_err"),
                 d("g_spi_heal_n"), d("g_bt_sess"), d("g_spi_alive_tx_n"),
                 d("g_spi_rx_bytes"), d("g_spi_cmd_drop"), d("g_spi_degrade_n"),
                 d("g_spi_recover_n"), d("g_spi_miss_n"), d1["g_spi_healthy"], tag))
        if seen is not None:
            print("      （等待期内先看到 err=%s，最终 err=%s）" % (_ERR.get(seen, seen),
                                                                    _ERR.get(err, err)))
        if err != 0 or chunks < 50:
            print("      对端态=%d 对端recv=%d get_n=+%d get_to=+%d btfrs=+%d"
                  % (d1["g_net_btf_state"], 0, d("g_bt_get_n"), d("g_bt_get_to"),
                     d("g_cmd_btf_rs")))

        # 3) 清干净：中止会话
        bench.wr("g_bt_recv_req", [2])
        time.sleep(0.2)
        d0 = snap()

    print("-" * 96)
    print("汇总：正常=%d  卡死=%d  OPEN超时=%d  其它=%d（共 %d 轮）"
          % (stats["ok"], stats["stall"], stats["open_to"], stats["other"], rounds))


if __name__ == "__main__":
    main()
