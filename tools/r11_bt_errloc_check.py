#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""R11 坏块位置定位：用 want^got 的 CRC 差反解"哪个字节坏、坏成什么"

背景
----
R10-09 的坏块环（`src/uart_link.c`）里每个条目存了两件事：
    · `want`：ESP32 组块时算的 CRC16（发出去的字节流）
    · `got` ：STM32 收齐后重算的 CRC16（收到的字节流）
CRC16-CCITT（poly 0x1021，初值 0xFFFF，MSB-first）是 **GF(2) 上的仿射变换**：
    CRC(m ^ e) ^ CRC(m) = f(e)        （与初值无关，只跟误差 bit 的位置有关）
反过来 ⇒ 已知 `diff = want ^ got`，就能在**不改一个字节固件**的前提下，
反推出"第几字节、哪几个 bit 翻了"——这正是计划 §7.4 要的"坏块在字节流中的位置分布"。

方法
----
对长度 n 的块，第 i 字节（0 起）任意 8 位调整 delta 对 CRC 差的贡献是一个定值：
    U(i, delta) = XOR_{j: delta 的 bit j 为 1}  T[j][n-i]
    T[j][k]     = L^{8k}(1 << (8+j))，L 是 CRC 的 16 位反馈线性算子
所以只要遍历 i∈[0,n)、delta∈[1,255] 找 U(i,delta)==diff，即得"单字节坏"的精确位置；
若单字节无解，再退一步报"多字节坏 / 结构性错位"。

调用
----
  python tools/r11_bt_errloc_check.py --selftest   # 纯本地数学自检（不碰板，先跑这个）
  python tools/r11_bt_errloc_check.py              # 读板上坏块环并定位
  python tools/r11_bt_errloc_check.py --w 224 --h 152 --chunk 2048
"""
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, "tools")
import bench  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

RING = 8
CHUNK = 2048

_DTCM_BASE = 0x20000000
_DTCM_LEN = 0x9200
_SRAM2_BASE = 0x3002F230
_SRAM2_LEN = 0x30039C00 - 0x3002F230

_SCALARS = ["g_bd_bad_total", "g_bt_crc_bad", "g_bt_retry_max",
            "g_cmd_bd_crc_bad", "g_cmd_bd_last_id",
            "g_cmd_bd_last_want_crc", "g_cmd_bd_last_got_crc", "g_cmd_bd_last_ok"]
_ARRAYS = [("ring_seq", "g_bd_bad_ring_seq"),
           ("ring_len", "g_bd_bad_ring_len"),
           ("ring_want", "g_bd_bad_ring_want"),
           ("ring_got", "g_bd_bad_ring_got"),
           ("ring_span", "g_bd_bad_ring_span_ms"),
           ("ring_tx", "g_bd_bad_ring_tx")]

_WIN = {}
for _k in _SCALARS + [a[1] for a in _ARRAYS]:
    _a = bench.T[_k][0]
    if _DTCM_BASE <= _a < _DTCM_BASE + _DTCM_LEN:
        _WIN[_k] = ("dtcm", _a - _DTCM_BASE)
    elif _SRAM2_BASE <= _a < _SRAM2_BASE + _SRAM2_LEN:
        _WIN[_k] = ("sram2", _a - _SRAM2_BASE)
    else:
        print("[FAIL] 符号 %s @ 0x%08X 不在 bulk 窗口内" % (_k, _a))
        sys.exit(1)


# ============================ CRC 线性代数 ============================

def L(c):
    """CRC16-CCITT 的一步反馈（16 位线性算子）。"""
    c &= 0xFFFF
    return ((c << 1) ^ 0x1021) & 0xFFFF if (c & 0x8000) else (c << 1) & 0xFFFF


def crc16(data):
    """与 src/uart_link.c::crc16 逐位相同。"""
    c = 0xFFFF
    for x in data:
        c ^= (x << 8) & 0xFFFF
        for _ in range(8):
            c = L(c)
    return c


def _apply8(x, p8):
    """把 L^8 作用到 16 位值 x（p8[b] = L^8(1<<b)）。"""
    r = 0
    b = 0
    while x:
        if x & 1:
            r ^= p8[b]
        x >>= 1
        b += 1
    return r


def _build_p8():
    """L^8 对 16 个基向量的像。"""
    imgs = [1 << k for k in range(16)]
    for _ in range(8):
        imgs = [L(v) for v in imgs]
    return imgs


def contrib_table(n):
    """T[j][k] = L^{8k}(1 << (8+j))，j=0..7，k=0..n；并预建**单 bit 反表**。

    返回 (T, p8, rev)：rev[contribution] = (i, bit)，bit 取 0..7 对应
    字节内的 bit8..bit15（即 0 为最低位）。

    ⚠ 可定位性（本地实测，n=2048）：
      单 bit 贡献 2048×8 = 16384 个值**两两互异**（L^8 可逆 ⇒ 注入），
      故 diff 一旦命中反表，位置与翻位是**唯一确定的**——这是本方法的核心价值。
      但**单字节多位翻转无法唯一反解**（CRC 只有 16 位，信息量不够：任意 diff
      平均有 ~8 个候选位置）⇒ 命中不了单 bit 反表时，只能报"多位/错位，不可定位"。
    """
    p8 = _build_p8()
    T = []
    rev = {}
    for j in range(8):
        v = 1 << (8 + j)
        arr = [0] * (n + 1)
        arr[0] = v
        for k in range(1, n + 1):
            v = _apply8(v, p8)
            arr[k] = v
        T.append(arr)
    for i in range(n):
        for j in range(8):
            rev[T[j][n - i]] = (i, j)
    return T, p8, rev


def contrib(T, n, i, delta):
    """单字节 i 处、调整量 delta（8 位）对 CRC 差的贡献。"""
    v = 0
    j = 0
    while delta:
        if delta & 1:
            v ^= T[j][n - i]
        delta >>= 1
        j += 1
    return v


def locate(diff, n, rev=None):
    """反解 diff：命中单 bit 反表 ⇒ 精确位置；否则返回 None（多位/错位）。

    返回 (i, bit) —— i 为字节下标，bit 为字节内位号（0=LSB..7=MSB）。
    """
    diff &= 0xFFFF
    if diff == 0:
        return None
    if rev is None:
        _, _, rev = contrib_table(n)
    return rev.get(diff)


# ============================ 测试图像（对照用） ============================
# 与 firmware/esp32_uplink/main/bt_file.c 的 bmp_header()/bmp_row() 逐字节一致。

def bmp_row_bytes(w):
    return ((w * 3 + 3) // 4) * 4


def bmp_file_bytes(w, h):
    return 54 + bmp_row_bytes(w) * h


def gen_bmp(w, h):
    stride = bmp_row_bytes(w)
    total = bmp_file_bytes(w, h)
    b = bytearray(total)

    def le32(p, v):
        b[p] = v & 0xFF
        b[p + 1] = (v >> 8) & 0xFF
        b[p + 2] = (v >> 16) & 0xFF
        b[p + 3] = (v >> 24) & 0xFF

    def le16(p, v):
        b[p] = v & 0xFF
        b[p + 1] = (v >> 8) & 0xFF

    b[0] = ord('B')
    b[1] = ord('M')
    le32(2, total)
    le32(10, 54)
    le32(14, 40)
    le32(18, w)
    le32(22, h)
    le16(26, 1)
    le16(28, 24)
    le32(34, stride * h)
    for y in range(h):
        base = 54 + y * stride
        for x in range(w):
            p = base + x * 3
            b[p] = x & 0xFF
            b[p + 1] = y & 0xFF
            b[p + 2] = ((x >> 3) ^ (y >> 3)) & 0xFF
    return bytes(b)


def chunk_of(w, h, seq, chunk=CHUNK):
    f = gen_bmp(w, h)
    off = seq * chunk
    return f[off:off + chunk]


# ============================ 板端读取 ============================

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
            raise RuntimeError("bulk 读 0x%08X 得 %d 字节（期望 %d）" % (addr, len(d), ln))
        return d
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def read_board():
    dtcm = _bulk(_DTCM_BASE, _DTCM_LEN)
    s2 = _bulk(_SRAM2_BASE, _SRAM2_LEN)
    d = {}
    for k, (w, o) in _WIN.items():
        src = dtcm if w == "dtcm" else s2
        d[k] = [int.from_bytes(src[o + 4 * i:o + 4 * i + 4], "little") for i in range(RING)]
    for alias, sym in _ARRAYS:          # 别名键（供本地消费端使用）
        d[alias] = d[sym]
    return d


# ============================ 自检 ============================

def selftest():
    """纯本地：验证"线性贡献表 + 单 bit 反表"数学正确。"""
    import random
    random.seed(20261219)
    ok = True
    n = 2048
    T, _p8, _rev = contrib_table(n)
    T_and_rev = (T, _p8, _rev)
    payload = chunk_of(224, 152, 3)

    # ① L 算子 / crc16 自洽：单 bit 翻转的 diff == 表贡献
    for _ in range(60):
        i = random.randrange(n)
        bit = random.randrange(8)
        delta = 1 << bit
        mutated = bytearray(payload)
        mutated[i] ^= delta
        diff = crc16(payload) ^ crc16(bytes(mutated))
        if contrib(T, n, i, delta) != diff:
            print("[FAIL] 单 bit 位置 %d bit %d 贡献不符" % (i, bit))
            ok = False
            break
    if ok:
        print("[PASS] 单 bit 贡献表与实测 CRC 差一致（60 例随机）")

    # ② 反解：任意单 bit 翻转都能被 locate 唯一找回
    for _ in range(40):
        i = random.randrange(n)
        bit = random.randrange(8)
        mutated = bytearray(payload)
        mutated[i] ^= (1 << bit)
        diff = crc16(payload) ^ crc16(bytes(mutated))
        got = locate(diff, n, T_and_rev[2])
        if got is None or got[0] != i or got[1] != bit:
            print("[FAIL] 单 bit %d@bit%d 反解得 %s（期望 i=%d bit=%d）"
                  % (i, bit, got, i, bit))
            ok = False
            break
    if ok:
        print("[PASS] 单 bit 翻转都能唯一反解回原位置（40 例随机）")

    # ③ 多 bit 坏时单 bit 反解应（大概率）无解 ⇒ 不会被误判为单 bit
    bad = bytearray(payload)
    bad[100] ^= 0x11
    diff1 = crc16(payload) ^ crc16(bytes(bad))
    got = locate(diff1, n, T_and_rev[2])
    print("[%s] 双 bit 同字节（第 100 字节 ^0x11）单 bit 反解 = %s"
          % ("PASS" if got is None else "WARN", got))

    # ④ CRC 线性：diff 与 payload 内容无关（换块后同样位置仍旧同贡献）
    p2 = chunk_of(224, 152, 7)
    i = 512
    mutated = bytearray(p2)
    mutated[i] ^= 0x80
    diff2 = crc16(p2) ^ crc16(bytes(mutated))
    if contrib(T_and_rev[0], n, i, 0x80) == diff2:
        print("[PASS] 贡献只与位置有关，与块内容无关（跨块验证）")
    else:
        print("[FAIL] 跨块贡献不一致")
        ok = False
    return ok


# ============================ 主流程 ============================

def main():
    args = sys.argv[1:]
    if "--selftest" in args:
        sys.exit(0 if selftest() else 1)

    w, h, chunk = 224, 152, CHUNK
    if "--w" in args:
        w = int(args[args.index("--w") + 1])
    if "--h" in args:
        h = int(args[args.index("--h") + 1])
    if "--chunk" in args:
        chunk = int(args[args.index("--chunk") + 1])

    d = read_board()
    total = d["g_bd_bad_total"][0]
    print("=" * 74)
    print("R11 坏块位置定位（CRC 差反解）")
    print("  累计坏块 total=%d   累计 CRC 坏=%d   最大重试=%d"
          % (total, d["g_cmd_bd_crc_bad"][0], d["g_bt_retry_max"][0]))

    cache = {}
    rows = []
    n_ring = min(total, RING)
    for tot in range(total - n_ring, total):
        i = tot % RING
        seq = d["ring_seq"][i]
        ln = d["ring_len"][i]
        want = d["ring_want"][i] & 0xFFFF
        got = d["ring_got"][i] & 0xFFFF
        diff = want ^ got
        if ln not in cache:
            cache[ln] = contrib_table(ln)[2]      # 只要反表
        tup = locate(diff, ln, cache[ln])
        exp = chunk_of(w, h, seq, chunk) if seq * chunk < bmp_file_bytes(w, h) else b""
        expcrc = crc16(exp) if exp else None
        rows.append(dict(tot=tot, seq=seq, ln=ln, want=want, got=got, diff=diff,
                         loc=tup, expcrc=expcrc, span=d["ring_span"][i],
                         tx=d["ring_tx"][i]))

    for r in rows:
        tag = ""
        if r["expcrc"] is not None:
            tag = "(want%s模型)" % ("==" if r["expcrc"] == r["want"] else "!=")
        if r["loc"] is not None:
            i, bit = r["loc"]
            extra = ""
            if r["expcrc"] is not None and i < len(chunk_of(w, h, r["seq"], chunk)):
                eb = chunk_of(w, h, r["seq"], chunk)[i]
                extra = "  期望字节 0x%02X（bit%d）→ 收到 0x%02X" % (eb, bit, eb ^ (1 << bit))
            print("  seq=%-4d len=%-5d want=%04X got=%04X diff=%04X ⇒ "
                  "**第 %d 字节 bit%d 翻转**%s  %s"
                  % (r["seq"], r["ln"], r["want"], r["got"], r["diff"], i, bit, extra, tag))
        else:
            print("  seq=%-4d len=%-5d want=%04X got=%04X diff=%04X ⇒ "
                  "非单 bit（多位翻转/错位，不可唯一定位）  %s"
                  % (r["seq"], r["ln"], r["want"], r["got"], r["diff"], tag))

    if not rows:
        print("  环里没有坏块样本。")
        return

    # ---- 位置分布 ----
    print("-" * 74)
    loc = [r["loc"] for r in rows if r["loc"] is not None]
    n_one = len(loc)
    print("[分布] 可唯一定位 %d/%d 条（单 bit 错）；其余 %d 条为多位/错位"
          % (n_one, len(rows), len(rows) - n_one))
    if loc:
        idxs = sorted(i for i, _ in loc)
        print("       字节下标（升序）：%s" % idxs)
        print("       块内位置分段：前1/4=%d 中1/2=%d 后1/4=%d"
              % (sum(1 for i in idxs if i < 512),
                 sum(1 for i in idxs if 512 <= i < 1536),
                 sum(1 for i in idxs if i >= 1536)))
        bpos = {}
        for _, bit in loc:
            bpos[bit] = bpos.get(bit, 0) + 1
        print("       翻转位（0=LSB..7=MSB）：%s" % bpos)


if __name__ == "__main__":
    main()
