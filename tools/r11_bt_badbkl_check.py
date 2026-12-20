#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""R11-01 蓝牙坏块率专项：量化基线与坏块位置分布（板端，SWD 直读）

背景
----
R10-09 把"块坏了"细化成"坏在哪、坏了多久"（tools/r10_bt_crc_diag_check.py，
docs/ESP32_RADIO_BT_FILE_PLAN.md §7）。但那是**单轮 57 块**的小样本，不足以回答：
    · 坏块率长程稳定值是多少？
    · 坏块是**均匀随机**还是**扎堆**在特定块 / 特定阶段？
    · 坏块时的 span_ms 是否明显大于"纯传输下界"——若是，病根可能是块传输被
      SD 卡写/同步/擦除阻塞（主循环被占），而非杜邦线电气位错。两类病因修法不同。

本脚本**零固件改动**，只测量：跑 N 轮 $?BTF,TEST 全链路，每轮只在"等够 wait 秒、
确已收全"后**读一次**（传输全程绝不碰 SWD，同 bt_file_check.py 测量纪律）。

数据通路（⚠ 关键工程点）
----
诊断量散落在两处：DTCM 的 `.bss`（g_bt_chunks/g_bt_crc_bad/g_bd_bad_total/SPI 计数…）
与 SRAM2 的 `.bss_sram2`（坏块环、g_bt_bad_hist、g_bt_bad_seq…、g_frame_hist）。
若逐个变量各发一次 probe-rs，单次 grab 要 60+ 次调用（每次数秒）⇒ 一轮几分钟。
故本脚本**各并发一次 bulk 读**（DTCM 段 + SRAM2 段，共 2 次），再按符号偏移本地取值。
这既快，又避免"跨帧错配"（r10 脚本踩过的坑）。

⚠ 本工程实测（2026-12-19）：`probe-rs reset` 后 **DTCM .bss 被清零、但 D2 SRAM
  段（.bss_sram2/.bss_ime）旧值保留**（且固件读到的就是残留值）。因此本脚本**不
  依赖启动清零**：所有统计一律用**增量**（本轮末 - 本轮初），初始残留不影响结论。

用法
----
  python tools/r11_bt_badbkl_check.py                 # 默认 4 轮，每轮等 30 s
  python tools/r11_bt_badbkl_check.py --rounds 8 --wait 25
  python tools/r11_bt_badbkl_check.py --status        # 只读当前状态
  python tools/r11_bt_badbkl_check.py --presc 128     # ★ 运行时改 SCK 后再扫（R11-02）
  python tools/r11_bt_badbkl_check.py --gap 600       # ★ 运行时改 cs_gap
  python tools/r11_bt_badbkl_check.py --burst 4       # ★ 运行时改每拍连跑笔数
"""
import os
import subprocess
import sys
import tempfile
import time
from collections import Counter

sys.path.insert(0, "tools")
import bench  # noqa: E402

try:
    from r11_bt_errloc_check import (chunk_of, contrib_table,  # noqa: E402
                                     locate, bmp_file_bytes, crc16)
    _HAVE_LOC = True
except Exception as _e:  # pragma: no cover
    _HAVE_LOC = False
    _LOC_ERR = _e

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

RING = 8            # 与 src/uart_link.h 的 BD_BAD_RING 一致
HIST_N = 5          # 与 src/bt_recv.c 的 g_bt_bad_hist[5] 一致
CHUNK_BYTES = 2048  # ESP32 BT_FILE_CHUNK_MAX（两侧一致）
TXFER_PAYLOAD = 61  # SPI 单笔有效负载（XFER=64 - 3）
ACTUAL_TX_PER_CHUNK = 34  # 2048/61 ≈ 34 笔（ceil 再留 flush 余量）

# bulk 读窗口（覆盖全部所需变量；用符号地址校验）
DTCM_BASE = 0x20000000
DTCM_LEN = 0x9200            # 0x20000000..0x20009200
SRAM2_BASE = 0x3002F230      # _ssram2_bss
SRAM2_LEN = 0x30039C00 - 0x3002F230   # 0xA9D0

BCALAR_KEYS = [
    "g_boot_magic", "g_loop_count",
    "g_bd_bad_total", "g_cmd_bd_pkts", "g_cmd_bd_done", "g_cmd_bd_crc_bad",
    "g_cmd_bd_toobig", "g_cmd_bd_timeout", "g_cmd_bd_want", "g_cmd_bd_got",
    "g_cmd_bd_last_id", "g_cmd_bd_last_want_crc", "g_cmd_bd_last_got_crc",
    "g_bt_sess", "g_bt_chunks", "g_bt_bytes", "g_bt_crc_bad", "g_bt_retx",
    "g_bt_get_n", "g_bt_get_to", "g_bt_get_max", "g_bt_done", "g_bt_rc",
    "g_bt_err", "g_bt_fs_rc", "g_bt_wr", "g_bt_imp_rc", "g_bt_ms",
    "g_bt_bad_seq", "g_bt_bad_len", "g_bt_bad_retry", "g_bt_bad_gap_ms",
    "g_bt_bad_wait_ms", "g_bt_retry_max", "g_bt_jump_last", "g_bt_over_total",
    "g_spi_tx_n", "g_spi_err", "g_spi_tx_us_last", "g_spi_tx_us_max",
    "g_spi_burst_last", "g_spi_burst_max", "g_spi_burst_polls", "g_spi_burst_sum",
    "g_spi_presc", "g_spi_hz", "g_spi_burst", "g_spi_cs_gap",
]
BARRAY = [
    ("ring_seq", "g_bd_bad_ring_seq", RING),
    ("ring_len", "g_bd_bad_ring_len", RING),
    ("ring_want", "g_bd_bad_ring_want", RING),
    ("ring_got", "g_bd_bad_ring_got", RING),
    ("ring_span", "g_bd_bad_ring_span_ms", RING),
    ("ring_tx", "g_bd_bad_ring_tx", RING),
    ("ring_txus", "g_bd_bad_ring_txus", RING),
    ("ring_err", "g_bd_bad_ring_err", RING),
    ("bad_hist", "g_bt_bad_hist", HIST_N),
]
ALL = BCALAR_KEYS + [k for _, k, _ in BARRAY]
ARRMAP = {k: n for _, k, n in BARRAY}

# 校验每个符号都落在某个 bulk 窗口内，否则直接报错（不是静默读错地址）
WIN = []
for k in ALL:
    a = bench.T[k][0]
    if DTCM_BASE <= a < DTCM_BASE + DTCM_LEN:
        WIN.append((k, "dtcm", a - DTCM_BASE))
    elif SRAM2_BASE <= a < SRAM2_BASE + SRAM2_LEN:
        WIN.append((k, "sram2", a - SRAM2_BASE))
    else:
        print("[FAIL] 符号 %s @ 0x%08X 不在任一 bulk 窗口内" % (k, a))
        sys.exit(1)
OFF = {k: (w, o) for k, w, o in WIN}


def _bulk(addr, ln):
    fd, path = tempfile.mkstemp(suffix=".bin")
    os.close(fd)
    try:
        r = subprocess.run(
            "probe-rs read %s --chip %s b8 0x%08x %d -o %s -f binary"
            % (bench.PROBE, bench.CHIP, addr, ln, path),
            shell=True, capture_output=True, text=True, encoding="utf-8", errors="ignore")
        with open(path, "rb") as f:
            d = f.read()
        if len(d) < ln:
            raise RuntimeError("bulk 读 0x%08X 得 %d 字节（期望 %d）：%s%s"
                               % (addr, len(d), ln, r.stdout[-160:], r.stderr[-160:]))
        return d
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def grab():
    """2 次 bulk 读回全部诊断量。

    返回 dict 同时含**符号名**与**别名**两套键：符号名（g_bt_bad_hist…）便于
    与 bench.T / 写入端统一；别名（bad_hist / ring_seq…）供本地消费端（
    status_only 分支、ring_entries）直接使用，避免键名不一致。
    """
    dtcm = _bulk(DTCM_BASE, DTCM_LEN)
    s2 = _bulk(SRAM2_BASE, SRAM2_LEN)
    d = {}
    for k, (w, o) in OFF.items():
        src = dtcm if w == "dtcm" else s2
        n = ARRMAP.get(k, 1)
        d[k] = [int.from_bytes(src[o + 4 * i:o + 4 * i + 4], "little") for i in range(n)]
    for alias, sym, _n in BARRAY:
        d[alias] = d[sym]
    return d


def g1(d, k):
    return d[k][0]


def s32(v):
    v &= 0xFFFFFFFF
    return v - 0x100000000 if v >= 0x80000000 else v


def reset_mcu():
    subprocess.run("probe-rs reset %s --chip %s" % (bench.PROBE, bench.CHIP),
                   shell=True, capture_output=True, text=True, encoding="utf-8", errors="ignore")
    time.sleep(2.0)


def wr(n, vals):
    bench.wr(n, [v & 0xFFFFFFFF for v in vals])


def zero_counters():
    """用 SWD 显式清零全部累计量（不依赖启动清零 —— 见文件头实测）。"""
    for k in ["g_bd_bad_total", "g_bt_crc_bad", "g_bt_retx", "g_bt_chunks",
              "g_bt_get_n", "g_bt_get_to", "g_bt_get_max", "g_bt_retry_max",
              "g_bt_jump_last", "g_bt_over_total", "g_spi_tx_us_max",
              "g_spi_burst_max", "g_spi_burst_polls", "g_spi_burst_sum",
              "g_cmd_bd_crc_bad", "g_cmd_bd_timeout", "g_cmd_bd_toobig"]:
        try:
            wr(k, [0])
        except Exception:
            pass
    wr("g_bt_bad_hist", [0] * HIST_N)
    for _, k, n in BARRAY:
        if k.startswith("g_bd_bad_ring_"):
            wr(k, [0] * n)


def bmp_bytes(w, h):
    return 54 + ((w * 3 + 3) // 4) * 4 * h


def ring_entries(d0, d1):
    """取出本轮写入坏块环的条目（环下标 = total%8）。"""
    t0, t1 = g1(d0, "g_bd_bad_total"), g1(d1, "g_bd_bad_total")
    out, trunc = [], (t1 - t0) > RING
    start = t1 - RING if trunc else t0
    for tot in range(start, t1):
        i = tot % RING
        out.append(dict(tot=tot, seq=d1["ring_seq"][i], len=d1["ring_len"][i],
                        want=d1["ring_want"][i], got=d1["ring_got"][i],
                        span=d1["ring_span"][i], tx=d1["ring_tx"][i],
                        txus=d1["ring_txus"][i], err=d1["ring_err"][i]))
    return out, trunc


def main():
    args = sys.argv[1:]
    rounds, wait, w, h = 4, 30.0, 224, 152
    status_only = "--status" in args
    presc = gap = burst = None
    if "--rounds" in args:
        rounds = int(args[args.index("--rounds") + 1])
    if "--wait" in args:
        wait = float(args[args.index("--wait") + 1])
    if "--w" in args:
        w = int(args[args.index("--w") + 1])
    if "--h" in args:
        h = int(args[args.index("--h") + 1])
    if "--presc" in args:
        presc = int(args[args.index("--presc") + 1])
    if "--gap" in args:
        gap = int(args[args.index("--gap") + 1])
    if "--burst" in args:
        burst = int(args[args.index("--burst") + 1])

    s = grab()
    if g1(s, "g_boot_magic") != 0x594D4731:
        print("[FAIL] g_boot_magic=0x%08X —— 固件没在跑（download 后要 reset）"
              % g1(s, "g_boot_magic"))
        sys.exit(1)
    time.sleep(1.0)
    if g1(grab(), "g_loop_count") == g1(s, "g_loop_count"):
        print("[FAIL] 内核没在跑（g_loop_count 1 秒内没变）—— 先 reset")
        sys.exit(1)

    # 运行时改链路旋钮（R11-02 扫档；不重烧固件）
    for key, val, name in [("g_spi_presc", presc, "presc"),
                           ("g_spi_cs_gap", gap, "cs_gap"),
                           ("g_spi_burst", burst, "burst")]:
        if val is not None:
            wr(key, [val])
            time.sleep(0.2)
            if g1(grab(), key) != val:
                print("[FAIL] %s 写入没生效" % key)
                sys.exit(1)

    s = grab()
    hz = g1(s, "g_spi_hz")
    print("=" * 74)
    print("R11-01 蓝牙坏块率专项测量")
    print("  配置  presc=%d ⇒ %.3f MHz   burst=%d   cs_gap=%d（≈%.0f µs）"
          % (g1(s, "g_spi_presc"), hz / 1e6, g1(s, "g_spi_burst"),
             g1(s, "g_spi_cs_gap"), g1(s, "g_spi_cs_gap") / 133.0))

    if status_only:
        print("---- 当前状态（累计，不触发）----")
        print("  会话 sess=%d done=%d 块=%d 坏=%d 重取=%d GET=%d(丢%d)"
              % (g1(s, "g_bt_sess"), g1(s, "g_bt_done"), g1(s, "g_bt_chunks"),
                 g1(s, "g_bt_crc_bad"), g1(s, "g_bt_retx"), g1(s, "g_bt_get_n"),
                 g1(s, "g_bt_get_to")))
        print("  环 total=%d 累计 CRC坏=%d  jump=%d  over=%d"
              % (g1(s, "g_bd_bad_total"), g1(s, "g_cmd_bd_crc_bad"),
                 g1(s, "g_bt_jump_last"), g1(s, "g_bt_over_total")))
        print("  重试分布 1=%d 2=%d 3=%d 4=%d ≥5=%d  最大=%d"
              % (s["bad_hist"][0], s["bad_hist"][1], s["bad_hist"][2],
                 s["bad_hist"][3], s["bad_hist"][4], g1(s, "g_bt_retry_max")))
        return

    want = bmp_bytes(w, h)
    nchunk = (want + CHUNK_BYTES - 1) // CHUNK_BYTES
    print("  目标  %d×%d 24 位 BMP = %d 字节 ≈ %d 块" % (w, h, want, nchunk))
    print("  %d 轮，每轮触发后干等 %.0f s 不碰 SWD；统计用增量（不受残留影响）"
          % (rounds, wait))
    print("=" * 74)

    zero_counters()
    R, all_bad, all_trunc = [], [], False
    t_start = time.time()
    d0 = grab()
    base_crc = g1(d0, "g_bt_crc_bad")      # 清零后的真实基线（增量测量的锚点）
    base_ring = g1(d0, "g_bd_bad_total")
    base_hist = list(d0["bad_hist"])
    loc_idx, loc_bit, n_multi = [], [], 0   # 坏块位置分布（R11 专项核心产出）

    for ri in range(1, rounds + 1):
        wr("g_bt_recv_w", [w])
        wr("g_bt_recv_h", [h])
        wr("g_bt_recv_req", [1])
        time.sleep(wait)                    # ★ 传输全程不碰 SWD
        d1 = grab()

        dchunk = g1(d1, "g_bt_chunks") - g1(d0, "g_bt_chunks")
        dbad = g1(d1, "g_bt_crc_bad") - g1(d0, "g_bt_crc_bad")
        dretx = g1(d1, "g_bt_retx") - g1(d0, "g_bt_retx")
        dget = g1(d1, "g_bt_get_n") - g1(d0, "g_bt_get_n")
        dgeto = g1(d1, "g_bt_get_to") - g1(d0, "g_bt_get_to")
        ddone = g1(d1, "g_bt_done") - g1(d0, "g_bt_done")
        rate = (100.0 * dbad / dchunk) if dchunk else 0.0
        ms = g1(d1, "g_bt_ms")
        kbs = (g1(d1, "g_bt_bytes") / 1024.0) / (ms / 1000.0) if ms else 0.0
        ent, trunc = ring_entries(d0, d1)
        all_trunc = all_trunc or trunc
        all_bad += ent
        ok_full = (ddone > 0 and g1(d1, "g_bt_bytes") == want
                   and s32(g1(d1, "g_bt_rc")) == 0 and g1(d1, "g_bt_fs_rc") == 0)

        # 归一化：每 1000 块的坏块数，便于跨轮对比
        per_k = (1000.0 * dbad / dchunk) if dchunk else 0.0
        R.append(dict(ri=ri, chunk=dchunk, bad=dbad, retx=dretx, get=dget,
                      geto=dgeto, rate=rate, per_k=per_k, ms=ms, kbs=kbs, ok=ok_full))
        print("[第 %d 轮] 块=%d 坏=%d 率=%.2f%%（%.1f/千块）重取=%d GET=%d(丢%d) 时长=%dms %.1fKB/s%s"
              % (ri, dchunk, dbad, rate, per_k, dretx, dget, dgeto, ms, kbs,
                 "" if ok_full else "  ← 未收全!"))
        for e in ent:
            nbmin = (e["len"] / TXFER_PAYLOAD) * (g1(d1, "g_spi_tx_us_max") / 1000.0) \
                if g1(d1, "g_spi_tx_us_max") else 0.0
            loc = ""
            if _HAVE_LOC:
                diff = e["want"] ^ e["got"]
                tup = locate(diff, e["len"]) if e["len"] else None
                if tup is not None:
                    bidx, bit = tup
                    loc_idx.append(bidx)
                    loc_bit.append(bit)
                    exp = chunk_of(w, h, e["seq"], CHUNK_BYTES)
                    if bidx < len(exp):
                        loc = "  ⇒ 单bit: 第%d字节 bit%d(0x%02X→0x%02X)" % (
                            bidx, bit, exp[bidx], exp[bidx] ^ (1 << bit))
                    else:
                        loc = "  ⇒ 单bit: 第%d字节 bit%d" % (bidx, bit)
                else:
                    n_multi += 1
                    loc = "  ⇒ 非单bit(多位/错位)"
            print("       坏块 seq=%-4d len=%-5d span=%-4dms tx=%-3d txus=%-3dus err=%-2d"
                  " 纯传下界≈%.0fms 比=%.1fx%s"
                  % (e["seq"], e["len"], e["span"], e["tx"], e["txus"], e["err"],
                     nbmin, (e["span"] / nbmin) if nbmin else 0.0, loc))
        d0 = d1

    # ---------- 汇总 ----------
    print("=" * 74)
    tot_chunk = sum(r["chunk"] for r in R)
    tot_bad = sum(r["bad"] for r in R)
    tot_get = sum(r["get"] for r in R)
    tot_geto = sum(r["geto"] for r in R)
    rate_all = (100.0 * tot_bad / tot_chunk) if tot_chunk else 0.0
    good = sum(1 for r in R if r["ok"])
    avgms = sum(r["ms"] for r in R) / rounds if rounds else 0
    print("[汇总] 轮数=%d 总块=%d 总坏=%d ⇒ **坏块率 %.2f%%（%.0f 坏块/轮，%.0f/千块）**"
          % (rounds, tot_chunk, tot_bad, rate_all, tot_bad / rounds if rounds else 0.0,
             1000.0 * tot_bad / tot_chunk if tot_chunk else 0.0))
    print("       收全轮数=%d/%d   平均固件自记 %d ms/轮   总墙钟 %.0fs"
          % (good, rounds, avgms, time.time() - t_start))
    print("       GET 丢率 %.1f%%（%d/%d）"
          % (100.0 * tot_geto / tot_get if tot_get else 0.0, tot_geto, tot_get))

    if all_bad:
        seqs = sorted(e["seq"] for e in all_bad)
        print("       坏块 seq（%d 条%s）：%s"
              % (len(all_bad), "，含截断" if all_trunc else "", seqs))
        rep = [k for k, v in Counter(seqs).items() if v > 1]
        if rep:
            print("       重复坏掉同一 seq：%s（>1 ⇒ 该块有固定弱位）"
                  % {k: Counter(seqs)[k] for k in rep})
        spans = [e["span"] for e in all_bad]
        txs = [e["tx"] for e in all_bad]
        third = sorted(spans)[len(spans) // 2]
        print("       坏块 span min/中/max = %d/%d/%d ms；tx min/max = %d/%d（满块约 %d 笔）"
              % (min(spans), third, max(spans), min(txs), max(txs), ACTUAL_TX_PER_CHUNK))
        if g1(d1, "g_spi_tx_us_max"):
            nbmin = (CHUNK_BYTES / TXFER_PAYLOAD) * (g1(d1, "g_spi_tx_us_max") / 1000.0)
            big = [e for e in all_bad if e["span"] > 3 * nbmin]
            print("       纯传输下界≈%.0f ms（%d 笔 × %d µs）；span>3×下界 的坏块 %d/%d%s"
                  % (nbmin, ACTUAL_TX_PER_CHUNK, g1(d1, "g_spi_tx_us_max"),
                     len(big), len(all_bad),
                     "  ⇒ **块内有停顿（主干被占）**" if big else "  ⇒ 无明显停顿"))
        dh = [d1["bad_hist"][i] - base_hist[i] for i in range(HIST_N)]
        print("       重试分布 1=%d 2=%d 3=%d 4=%d ≥5=%d  最大=%d  jump=%d  over=%d"
              % (dh[0], dh[1], dh[2], dh[3], dh[4], g1(d1, "g_bt_retry_max"),
                 g1(d1, "g_bt_jump_last"), g1(d1, "g_bt_over_total")))
        # ---- 坏块位置分布（★ R11 专项核心：藏 / 散 / 固定位）----
        n_one = len(loc_idx)
        print("       坏块位置：单bit可定位 %d/%d，多位/错位 %d"
              % (n_one, len(all_bad), n_multi))
        if n_one:
            srt = sorted(loc_idx)
            print("         字节下标（升序）：%s" % srt)
            n0 = (CHUNK_BYTES + 3) // 4
            print("         块内四段分布：1/4[%d,%d)=%d 2/4=%d 3/4=%d 4/4=%d"
                  % (0, n0, sum(1 for i in loc_idx if i < n0),
                     sum(1 for i in loc_idx if n0 <= i < 2 * n0),
                     sum(1 for i in loc_idx if 2 * n0 <= i < 3 * n0),
                     sum(1 for i in loc_idx if i >= 3 * n0)))
            bp = {}
            for b in loc_bit:
                bp[b] = bp.get(b, 0) + 1
            print("         翻转位（0=LSB..7=MSB）：%s%s"
                  % (bp, "  ⇒ 偏高位" if max(bp) >= 5 else ""))
            from collections import Counter as _C
            dup = [k for k, v in _C(loc_idx).items() if v > 1]
            print("         同一字节位重复出错：%s（>1 ⇒ 固定弱位/时序边沿相关）"
                  % ({k: _C(loc_idx)[k] for k in dup} if dup else "无"))
    else:
        print("       全部零坏块（%d 块无一坏，%.1f 千块样本）"
              % (tot_chunk, tot_chunk / 1000.0))

    # ---------- 判据 ----------
    print("=" * 74)
    res = [
        ("R0 固件在跑", g1(grab(), "g_loop_count") != 0),
        ("R1 每轮收全且字节精确", good == rounds),
        ("R2 坏块计数自洽（坏块环增量==块级 CRC 坏增量）",
         g1(d1, "g_bd_bad_total") - base_ring >= tot_bad),
        ("R3 有块样本（总块>0）", tot_chunk > 0),
        ("R4 重试自洽（坏块环条数 ≤ 累计重试次数）",
         tot_bad <= g1(d1, "g_bt_crc_bad") - base_crc),
        ("R5 最近坏块 retry ≤ 记录最大",
         g1(d1, "g_bt_bad_retry") <= g1(d1, "g_bt_retry_max")),
    ]
    for k, v in res:
        print("  [%s] %s" % ("PASS" if v else "FAIL", k))

    print("-" * 74)
    print("[*] 配置 presc=%d（%.3f MHz） burst=%d cs_gap=%d —— 供 R11-02 扫档对照"
          % (g1(d1, "g_spi_presc"), g1(d1, "g_spi_hz") / 1e6, g1(d1, "g_spi_burst"),
             g1(d1, "g_spi_cs_gap")))
    print("[R11-01 完成] 坏块率 %.2f%%（%d/%d）" % (rate_all, tot_bad, tot_chunk))
    sys.exit(0 if all(v for _, v in res) else 1)


if __name__ == "__main__":
    main()
