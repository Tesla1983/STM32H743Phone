#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""R11-05 复现：连续多轮触发，抓"卡死 / 重开 OPEN 超时"的失败指纹。

每轮读一次（增量法）：块数、g_bt_err、g_bt_rc、g_bt_fs_rc、g_bt_ms、
g_bt_get_n（发了多少 GET）、g_bt_get_to（GET 超时次数）、g_bt_sess、
g_cmd_btf_rs、g_spi_rx_bytes、g_net_bt_pkts。
"""
import subprocess
import sys
import time

sys.path.insert(0, "tools")
import bench

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

_KEYS = ["g_bt_sess", "g_bt_chunks", "g_bt_bytes", "g_bt_crc_bad", "g_bt_retx",
         "g_bt_get_n", "g_bt_get_to", "g_bt_done", "g_bt_rc", "g_bt_err",
         "g_bt_fs_rc", "g_bt_ms", "g_cmd_btf_rs", "g_cmd_btf_rc",
         "g_spi_rx_bytes", "g_net_bt_pkts", "g_bt_recv_req", "g_loop_count",
         "g_spi_healthy", "g_spi_err", "g_cmd_bd_done",
         # 解析层失步诊断（二进制模式 $!BD 负载少发 ⇒ 吞掉后续帧）
         "g_cmd_bd_pkts", "g_cmd_bd_timeout", "g_cmd_bd_want", "g_cmd_bd_got",
         "g_net_bad_pkts", "g_uart_rx_drop", "g_net_btf_state",
         "g_net_btf_recv", "g_net_btf_size", "g_cmd_rx", "g_net_rx_bytes",
         # 2026-12-19 楔死现场取证（见 r11_wedge_evidence.py 的说明）：
         #   frames=UART8 上成行数（含无 '$' 的日志噪声）；uartrx=UART8 专属字节
         "g_uart_frames", "g_uart_rx_bytes", "g_net_xor_fail", "g_cmd_xor_fail",
         "g_net_proto_seen", "g_net_esp_uptime_ms", "g_cmd_bd_toobig",
         # SPI 链路健康/降级计数——区分"链路降级"与"从机命令处理器卡死"
         "g_spi_degrade_n", "g_spi_recover_n", "g_spi_miss_n",
         "g_spi_alive_tx_n", "g_spi_cmd_drop", "g_cmd_tx", "g_spi_tx_n"]


def hex_ascii(words, n):
    """把一串 32 位字（低字节在前？不——SWD 读的是每个字的原始值）转成 hex+ascii。

    ⚠ g_uart_line 是 uint8_t 数组，probe-rs 按 b32 逐字读会把每 4 个字节打进一个
    32 位字里（小端：字 0 的 bit0-7 = 第 0 字节）。这里按小端还原。"""
    bs = []
    for w in words:
        for sh in (0, 8, 16, 24):
            bs.append((w >> sh) & 0xFF)
        if len(bs) >= n:
            break
    bs = bs[:n]
    hx = " ".join("%02X" % b for b in bs)
    asc = "".join(chr(b) if 32 <= b < 127 else "." for b in bs)
    return hx, asc


def dump_scene(label):
    """楔死现场：把 STM32 侧"最后一整行原文"等第一手证据打出来。"""
    try:
        ll = rd("g_uart_line_len")
    except Exception:
        ll = None
    try:
        words = bench.rd("g_uart_line", 50)      # 200 字节 = 50 字
    except Exception as e:
        print("      [!] 读 g_uart_line 失败：%s" % e)
        return
    n = ll if (ll is not None and 0 < ll <= 200) else 64
    hx, asc = hex_ascii(words, n)
    print("      ┌─ %s 现场原文 ─ g_uart_line_len=%s" % (label, ll))
    print("      │  hex = %s" % hx)
    print("      │  asc = %s" % asc)
    has_dollar = "$" in asc
    print("      │  含 '$' = %s  ⇒ %s" %
          ("是" if has_dollar else "否",
           "是帧/带帧的日志行" if has_dollar else "纯日志噪声行（无帧）"))

_BT_ERR = {0: "NONE", 1: "OPEN(被拒)", 2: "OPEN_TO(没人应)", 3: "SINK",
           4: "WRITE", 5: "STALL", 6: "BADSEQ", 7: "PEER_ERR"}


def rd(key):
    try:
        return bench.rd(key)[0]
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
    rounds = int(args[args.index("--rounds") + 1]) if "--rounds" in args else 20
    wait = float(args[args.index("--wait") + 1]) if "--wait" in args else 9.0
    w, h = 224, 152

    b = snap()
    if rd("g_boot_magic") != 0x594D4731:
        print("[FAIL] 固件没在跑"); return
    print("=" * 96)
    print("R11-05 连续触发复现：%d 轮，每轮等 %.0f s" % (rounds, wait))
    print("=" * 96)
    d0 = snap()
    stats = {"ok": 0, "stall": 0, "open_to": 0, "other": 0}
    for ri in range(1, rounds + 1):
        bench.wr("g_bt_recv_w", [w])
        bench.wr("g_bt_recv_h", [h])
        bench.wr("g_bt_recv_req", [1])
        time.sleep(wait)
        d1 = snap()

        def d(k):
            return (d1[k] if d1[k] is not None else 0) - (d0[k] if d0[k] is not None else 0)

        chunks = d("g_bt_chunks")
        err = d1["g_bt_err"]
        rc = s32(d1["g_bt_rc"])
        fs = d1["g_bt_fs_rc"]
        ms = d1["g_bt_ms"]
        getn = d("g_bt_get_n")
        geto = d("g_bt_get_to")
        sess = d("g_bt_sess")
        rxb = d("g_spi_rx_bytes")
        btfrs = d("g_cmd_btf_rs")
        tag = ""
        if chunks >= 50 and err == 0:
            stats["ok"] += 1
        elif err == 2:
            stats["open_to"] += 1
            tag = "  ★ OPEN 超时"
        elif err == 5:
            stats["stall"] += 1
            tag = "  ★ 卡死(STALL)"
        else:
            stats["other"] += 1
            tag = "  ★ 其它失败"
        print("[%2d] 块=%d%s 字节=%d GET=%d(超时%d) err=%s rc=%d fs_rc=%d sess=%d rxb=%d btfrs=%d ms=%d%s"
              % (ri, chunks, "" if chunks >= 50 else "☆",
                 d("g_bt_bytes"), getn, geto, _BT_ERR.get(err, err), rc, fs, sess, rxb, btfrs, ms, tag))
        # 每轮都打解析层失步指纹（失步是本轮失败最可能的旁证）：
        #   bdst=BD头帧增量  tmo=负载超时增量  bad=坏帧增量  drop=环溢出增量
        #   nstate=对端报告的会话态(0/1=idle 2=recv 3=done)  nrecv=对端已交付字节
        print("      解析: bdst=+%d tmo=+%d bad=+%d drop=+%d | 对端态=%d 对端recv=%d size=%d | rx帧=+%d netrx=+%d"
              % (d("g_cmd_bd_pkts"), d("g_cmd_bd_timeout"), d("g_net_bad_pkts"),
                 d("g_uart_rx_drop"), d1["g_net_btf_state"], d1["g_net_btf_recv"],
                 d1["g_net_btf_size"], d("g_cmd_rx"), d("g_net_rx_bytes")))
        # 2026-12-19 关键分流：楔死期 netrx 在涨而 spi 字节为 0 ⇒ 字节全来自 UART8。
        #   uartrx = UART8 专属字节增量（SPI 的不计这里，见 uart_link.c:1462）。
        #   frames = UART8 上成行的条数增量（含无 '$' 的日志噪声行）。
        print("      UART8分流: uartrx=+%d frames=+%d | badpkt=+%d xor(推送)=+%d xor(命令)=+%d proto=+%d espUp=%d"
              % (d("g_uart_rx_bytes"), d("g_uart_frames"), d("g_net_bad_pkts"),
                 d("g_net_xor_fail"), d("g_cmd_xor_fail"),
                 d("g_net_proto_seen"), d1["g_net_esp_uptime_ms"]))
        # 链路健康指纹：降级/恢复/丢存活/角色计数。
        #   判"从机命令处理器卡死"（链路仍健康但零响应）靠 degrade=+0 且 alive 在涨。
        print("      链路: degrade=+%d recover=+%d miss=+%d aliveTx=+%d cmdDrop=+%d | cmdTx=+%d spiTx=+%d"
              % (d("g_spi_degrade_n"), d("g_spi_recover_n"), d("g_spi_miss_n"),
                 d("g_spi_alive_tx_n"), d("g_spi_cmd_drop"),
                 d("g_cmd_tx"), d("g_spi_tx_n")))
        if err != 0 or chunks < 50:
            print("      ↑ 失败详情：req=%d loop=%d spi_healthy=%d spi_err=%d bd_done=+%d "
                  "bd_want=%d bd_got=%d"
                  % (d1["g_bt_recv_req"], d1["g_loop_count"], d1["g_spi_healthy"],
                     d1["g_spi_err"], d("g_cmd_bd_done"),
                     d1["g_cmd_bd_want"], d1["g_cmd_bd_got"]))
            dump_scene("失败轮 %d" % ri)
        d0 = d1
    print("-" * 96)
    print("汇总：收全=%d  卡死=%d  OPEN超时=%d  其它=%d（共 %d 轮）"
          % (stats["ok"], stats["stall"], stats["open_to"], stats["other"], rounds))


if __name__ == "__main__":
    main()
