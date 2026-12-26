#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""DMA ↔ D-Cache 一致性双向台架 —— 一键验收。

它回答三个问题（都在真机上、都是整数结论，不靠肉眼）：

  ① 方向①：CPU 写 → DMA 读          预期失配 0      （SRAM1 非缓存区；不检验 FORCEWT 效果）
  ② 方向②：DMA 写 → CPU 读（不维护） **判据随 MPU 配置而变，见下**
  ③ 方向②：DMA 写 → CPU 读（invalidate）预期失配 0  （证明补救办法有效）

★ 用例② 的验收口径（2026-12-26 R16 交付基线）：
    · **默认模式**严格要求 `g_dma_b_mismatch == 0`（SRAM1 由 region0 配成
      NOT_CACHEABLE，DMA 写对 CPU 立即可见 ⇒ 一致性由 MPU 保证）。
      任何非零失配都视为 L3 非缓存配置回归，返回非零退出码，**绝不放行**。
    · **历史对照模式**（`--legacy-cache`）仅用于复现 L3 之前（SRAM1 由
      region3 配成 CACHEABLE）"DMA 写后 CPU 读到陈旧值"的风险；该模式
      退出码恒为 2，只作诊断，不作交付验收。
    · ⚠ 优先级方向（2026-10-08 更正）：ARMv7-M 是**编号越大优先级越高**
      （DDI0403 "highest region number takes priority"），不是"编号小优先"。
      SRAM1 用 region0 也生效，是因为它不与其它 region 重叠；
      真要"压住"某个大 region，编号必须比它大（L2-4 的 AXI 8 KB 用的就是 region7）。

★ FORCEWT 证明范围（2026-12-27 审计 P2）：
    本台架缓冲区在 SRAM1（MPU Region 0 非缓存），方向① 失配 0 证明的是
    **SRAM1 非缓存 DMA 区的一致性**，不能单独证明 FORCEWT 生效。
    FORCEWT 只作为独立寄存器状态打印/检查（SCB->CACR bit2），不作为本台架
    通过条件；若需验证 FORCEWT 对可缓存内存的实际效果，须另设对应测试。

用法
----
    python tools/dma_check.py              # 默认 R16 验收：② 必须 0
    python tools/dma_check.py --legacy-cache  # 历史对照（仅诊断，退出码 2）

判定与退出码
------------
    0  本轮传输全部成功（case=2、init/xfer/poll_rc=0、无 0xFFFFFFFF 哨兵）
       且三个用例符合当前 MPU 配置（默认模式：①=0、②=0、③=0）
    1  前置/本轮执行失败（内核没跑 / D-Cache 没开 / 独立 CCR 读取失败 /
       DMA 初始化或传输失败 / case=3 或超时 / 未完成哨兵 / 符号重名 / 参数错误）
    2  ② 失配非零（默认模式 = L3 非缓存配置回归；历史模式 = 历史对照结果）
    3  ③ 失败（补救无效 —— 严重，架构结论要改写）
    4  ① 失败（方向① 出乎意料：CPU 写 → DMA 读 数据通路异常）
"""
import sys
import time

# 注意：bench 延迟到 main() 内导入 —— bench 模块加载时会执行 symtab()，
# 依赖本机 Windows 路径的 arm-none-eabi-nm.exe；宿主单元测试只导入纯函数
# judge()/parse_args()，不得触发探针环境初始化。

# 台架参数，必须与 src/dma_bench.c 的 DMA_BENCH_WORDS 一致
WORDS = 64
EXPECT_B = 0              # R16 默认验收：SRAM1 非缓存，方向② 必须 0 失配

# 诊断量符号名（全部在 DTCM；若重名则 rd() 会取错地址，故下面显式校验）
VARS = [
    "g_dma_test", "g_dma_case",
    "g_dma_init_rc", "g_dma_xfer_rc", "g_dma_poll_rc",
    "g_dma_dcache_on", "g_dma_forcewt",
    "g_dma_a_mismatch", "g_dma_b_mismatch", "g_dma_c_mismatch",
    "g_dma_a_fresh_lo", "g_dma_a_fresh_hi",
    "g_dma_b_fresh_lo", "g_dma_b_fresh_hi",
    "g_dma_c_fresh_lo", "g_dma_c_fresh_hi",
    "g_dma_src_addr", "g_dma_dst_addr", "g_dma_words", "g_dma_bytes", "g_dma_cyc",
]


def bitmask_desc(lo, hi, words):
    """把"读到新值"位图按 cache line（8 字 = 32 B）渲染。
    注意措辞：位只表示"该字读到的是内存里的新值"，不推断原因
    （①③ 本来就该读到新值；② 里出现"新值"段才意味着那条 line 没有陈旧副本）。"""
    bits = lo | (hi << 32)
    segs = []
    for ln in range(words // 8):
        seg = (bits >> (ln * 8)) & 0xFF
        if seg == 0xFF:
            segs.append("L%d新" % ln)
        elif seg == 0x00:
            segs.append("L%d陈旧" % ln)
        else:
            segs.append("L%d部分新(0x%02X)" % (ln, seg))
    return " ".join(segs)


def parse_args(args):
    """参数解析（纯函数）：返回 legacy 布尔；未知参数返回 None。"""
    if any(a not in ("--legacy-cache",) for a in args):
        return None
    return "--legacy-cache" in args


def judge(a_mis, b_mis, c_mis, legacy, words=WORDS,
          case=2, init_rc=0, xfer_rc=0, poll_rc=0):
    """纯判定：输入三条用例的失配字数、本轮执行状态与模式，返回 (退出码, 结论文本行列表)。

    先校验本轮执行状态（case / HAL 返回码 / 未完成哨兵），任何异常一律返回 1，
    绝不沿用上一轮残留的 0 失配；再校验三条用例失配：
    R16 默认验收严格要求 0/0/0；② 非零一律返回 2（不留半对半放行）。
    --legacy-cache 仅作历史对照，退出码恒为 2，不作交付验收。
    宿主测试 tools/dma_check_host_test.py 直接调用本函数，无需开发板。
    """
    out = []
    if case != 2 or init_rc != 0 or xfer_rc != 0 or poll_rc != 0:
        out.append("[FAIL] 本轮台架执行失败（不得沿用旧结果）：g_dma_case=%d "
                   "init_rc=%d xfer_rc=%d poll_rc=%d（0=HAL_OK，3=某用例 DMA 传输失败）"
                   % (case, init_rc, xfer_rc, poll_rc))
        return 1, out

    if 0xFFFFFFFF in (a_mis, b_mis, c_mis):
        out.append("[FAIL] 存在未完成用例（0xFFFFFFFF 哨兵）：A=%d B=%d C=%d —— "
                   "本轮结果无效，检查 run_dma_bench() 是否在 DMA 失败时提前返回"
                   % (a_mis, b_mis, c_mis))
        return 1, out

    if a_mis != 0:
        out.append("[FAIL] 方向① 失败：CPU 写 → DMA 读 数据不一致。")
        out.append("       排查顺序：① DMA 传输状态（init/xfer/poll_rc）→ ② 源/目标地址与 .bss_dma 落点（SRAM1）")
        out.append("       → ③ MPU 区域属性与数据通路。本台架缓冲区在 SRAM1 非缓存区，")
        out.append("       不要把故障先归因于 FORCEWT（它仅独立读 SCB->CACR 检查，不作本台架通过条件）。")
        return 4, out

    if c_mis != 0:
        out.append("[FAIL] 方向③ 失败：invalidate 之后 CPU 仍读到陈旧值。补救办法无效，")
        out.append("       架构结论必须改写（不能靠手工 cache 维护，只能划非缓存 DMA 区）。")
        return 3, out

    out.append("方向①、③ 都符合预期（0 失配）；方向② 见下方判定。")
    out.append("")

    if b_mis == 0:
        if legacy:
            out.append("[FAIL] 历史对照模式：② 失配 0 —— SRAM1 已是非缓存区，无陈旧风险可复现。")
            return 2, out
        out.append("[PASS] ★ L3 已生效 ★ 方向② 失配 0 —— DMA 缓冲所在的 SRAM1 已经是**非缓存**区：")
        out.append("   · DMA 写完，CPU 不需任何 invalidate 就能读到新值；")
        out.append("   · 一致性由 **MPU 保证**（region0：SRAM1 非缓存），不是靠调用方记得做；")
        out.append("   · 这是接 SDMMC **IDMA 高速模式**（L2-4）的前置条件。")
        out.append("")
        out.append("   若想复现 L3 前「失配 64」的缓存不一致风险，请显式加 --legacy-cache（仅诊断）。")
        return 0, out

    # ② 非零：默认模式一律判失败；历史对照模式只输出诊断信息且退出码 2
    if not legacy:
        out.append("[FAIL] ★ L3 非缓存配置回归 ★ 方向② 失配 %d/%d —— 默认 R16 验收要求 0："
                   % (b_mis, words))
        out.append("       DMA 写后 CPU 读到陈旧值 ⇒ SRAM1 不再是可靠的非缓存 DMA 区，")
        out.append("       静默数据损坏风险真实存在（甚至部分字失配也不可接受）。")
        out.append("       排查：① mpu.c Region 0 是否为 Normal 非缓存（TEX=001,C=0/B=0）；")
        out.append("             ② ARMv7-M 重叠规则为编号越大优先级越高，是否有更高编号 region 覆盖 SRAM1；")
        out.append("             ③ MPU 是否在 Cache 使能前配置（src/main.c）；")
        out.append("             ④ .bss_dma 是否落在 SRAM1 且 32 B 对齐。")
        out.append("       若确实需要复现 L3 前可缓存风险，请显式加 --legacy-cache（退出码 2，不作验收）。")
        return 2, out

    out.append("[HIST] 历史对照模式（--legacy-cache）：结论成立，三条同时为真（退出码 2，不作交付验收）：")
    out.append("   · 历史对照前提：L3 前 SRAM1 可缓存，依赖 FORCEWT=1 写直达使 CPU 写对 DMA 可见；")
    out.append("     L3 后非缓存区改由 MPU 保证（本模式仅复现历史风险，退出码 2）。")
    if b_mis == words:
        out.append("   · DMA 写后 CPU 读到陈旧值（%d/%d 个字全部陈旧）⇒ 风险**真实存在**；" % (b_mis, words))
    else:
        out.append("   · DMA 写后 CPU 读到陈旧值（%d/%d 个字）⇒ 风险**真实存在**；" % (b_mis, words))
        out.append("     为何不是「全部字数」：见上方逐字位图 —— 有整数条 32 B cache line")
        out.append("     未持有陈旧副本（被换出或从未填充）。这不改变结论：")
        out.append("     **只要有一个字读到陈旧值，静默数据损坏就已经发生**，")
        out.append("     而且它与 cache line 粒度绑定（所以 DMA 缓冲区必须按 32 B 对齐）。")
    out.append("   · invalidate 能完整补救（失配 0）⇒ 但代价是「调用方必须记得做」。")
    out.append("")
    out.append("⇒ 当前仍是**非缓存 DMA 区未生效**的状态（SRAM1 可缓存 ⇒ 风险真实存在）。")
    out.append("   ARMv7-M MPU 重叠规则：**编号越大优先级越高**（DDI0403 highest region number takes priority）；")
    out.append("   当前 Region 0 能把 SRAM1 配成非缓存，是因为它不与更高编号 region 重叠。")
    out.append("   若需压住覆盖更大范围的原 region，必须使用**更大编号**的新 region")
    out.append("   （如 AXI 尾 8 KB 用 region7 压住覆盖整块 AXI 的 region2，见 mpu.c）。")
    return 2, out


def check_symbols():
    """符号必须唯一 —— 重名会让 bench.rd() 静默取到另一个变量的地址。"""
    dup = {n: bench.T[n] for n in VARS if len(bench.T.get(n, [])) != 1}
    if dup:
        print("[FAIL] 以下符号缺失或重名，读数会取错地址：%s" % dup)
        return False
    return True


def rd1(n):
    return bench.rd(n, 1)[0]


def rd_ppb(addr, timeout_s=12.0):
    """直接读内核私有外设总线（PPB）上的一个 32 位寄存器。

    这是**独立于固件自报**的地面真值：固件里的 g_dma_dcache_on 万一忘了填，
    这里读到的仍是硬件真实状态。
    2026-12-27 审计 P2：增加子进程超时与返回码检查，探针异常/卡住时返回 None，
    不无限等待；调用方必须区分 None（独立读取失败）与读到 0。"""
    import re
    import subprocess
    try:
        r = subprocess.run("probe-rs read %s --chip %s b32 0x%08X 1"
                           % (bench.PROBE, bench.CHIP, addr),
                           shell=True, capture_output=True, text=True,
                           encoding="utf-8", errors="ignore",
                           timeout=timeout_s)
    except (subprocess.TimeoutExpired, OSError):
        return None
    if r.returncode != 0:
        return None
    m = re.findall(r"\b[0-9a-fA-F]{8}\b", r.stdout)
    return int(m[0], 16) if m else None


def dcache_gate(dcache, hw_dc):
    """D-Cache 前置判定（纯函数）：固件自报与独立读 SCB->CCR 必须同时为 1。

    hw_dc is None = 独立读取失败 ⇒ 交叉检查未完成，一律判失败（rc=1），
    不得退化为只信固件自报。"""
    if dcache != 1:
        return 1, [
            "[FAIL] D-Cache 没开（固件自报=0）—— 本台架考察的正是 cache 一致性，前提不成立。",
            "       检查 main() 里 sys_cache_enable() 是否还在 MPU 之后被调用。",
        ]
    if hw_dc is None:
        return 1, [
            "[FAIL] 无法独立读取 SCB->CCR：D-Cache 硬件交叉检查未完成（结果不确定）。",
            "       独立硬件证据缺失时不得以固件自报替代验收通过；先查探针/SWD 通路后重跑。",
        ]
    if hw_dc != 1:
        return 1, [
            "[FAIL] SCB->CCR.DC=0（与固件自报不一致）—— D-Cache 实际未开，前提不成立。",
        ]
    return 0, []


def forcewt_note(hw_forcewt):
    """FORCEWT 独立检查说明行（纯函数，非通过条件）：None = 未完成交叉检查。"""
    if hw_forcewt is None:
        return [
            "  [WARN] 无法读取 SCB->CACR：FORCEWT 寄存器独立交叉检查未完成；",
            "         本台架不以 FORCEWT 为通过条件，但不得宣称已完成该项独立检查。",
        ]
    if hw_forcewt != 1:
        return [
            "  [WARN] FORCEWT=0：本台架缓冲区在 SRAM1 非缓存区，故不作为通过条件；",
            "         但系统设定若要求 FORCEWT=1，需独立检查 SCB->CACR 与写直达路径。",
        ]
    return [
        "  说明：本台架证明 SRAM1 非缓存 DMA 区一致性；FORCEWT 仅独立寄存器检查，",
        "        不作为本台架通过条件（其效果需可缓存内存上的单独测试证明）。",
    ]


def main():
    global bench
    sys.path.insert(0, "tools")
    import bench

    args = sys.argv[1:]
    legacy = parse_args(args)
    if legacy is None:
        print("[FAIL] 未知参数：%s（仅支持 --legacy-cache 历史对照模式）" % args)
        return 1
    exp_b = WORDS if legacy else EXPECT_B

    if not check_symbols():
        return 1

    # ---- 前置 1：内核必须在跑（probe-rs download 之后内核仍 halt，必须 reset）----
    a = rd1("g_loop_count")
    time.sleep(1.5)
    b = rd1("g_loop_count")
    if a == b:
        print("[FAIL] 主循环没在跑（g_loop_count %d 两次不变）→ 先 probe-rs reset" % a)
        return 1
    print("主循环在跑：g_loop_count %d → %d" % (a, b))

    # ---- 触发 ----
    bench.wr("g_dma_case", [0])
    bench.wr("g_dma_test", [1])

    # ---- 等跑完（轮询 g_dma_case，最多 3 秒；2=全部成功 3=某用例传输失败）----
    case = 0
    for _ in range(60):
        time.sleep(0.05)
        case = rd1("g_dma_case")
        if case in (2, 3):
            break
    if case != 2:
        print("[FAIL] 台架本轮未通过（g_dma_case = %d，1=初始化失败 3=某用例 DMA 传输失败）" % case)
        print("       init_rc=%d xfer_rc=%d poll_rc=%d"
              % (rd1("g_dma_init_rc"), rd1("g_dma_xfer_rc"), rd1("g_dma_poll_rc")))
        return 1

    # ---- 收集结果 ----
    init_rc = rd1("g_dma_init_rc")
    xfer_rc = rd1("g_dma_xfer_rc")
    poll_rc = rd1("g_dma_poll_rc")
    dcache  = rd1("g_dma_dcache_on")
    forcewt = rd1("g_dma_forcewt")
    a_mis   = rd1("g_dma_a_mismatch")
    b_mis   = rd1("g_dma_b_mismatch")
    c_mis   = rd1("g_dma_c_mismatch")
    src     = rd1("g_dma_src_addr")
    dst     = rd1("g_dma_dst_addr")
    words   = rd1("g_dma_words")
    byts    = rd1("g_dma_bytes")
    cyc     = rd1("g_dma_cyc")

    # ---- 独立地面真值：直接读 SCB->CCR / SCB->CACR ----
    ccr  = rd_ppb(0xE000ED14)
    cacr = rd_ppb(0xE000ED94)
    hw_dc     = None if ccr  is None else ((ccr  >> 16) & 1)
    hw_forcewt = None if cacr is None else ((cacr >> 2) & 1)

    print("")
    print("DMA 通路：init_rc=%d xfer_rc=%d poll_rc=%d（0 = HAL_OK）" % (init_rc, xfer_rc, poll_rc))
    print("缓冲区  ：src=0x%08X dst=0x%08X  %d 字 / %d 字节" % (src, dst, words, byts))
    print("传输耗时：%d cycles @400MHz = %.2f us（%d B ⇒ %.1f MB/s）"
          % (cyc, cyc / 400.0, byts, (byts / 1e6) / (cyc / 400e6) if cyc else 0.0))
    print("")
    print("D-Cache / FORCEWT（固件自报 vs 直接读 SCB 寄存器）")
    print("  固件自报 ：D-Cache=%d  FORCEWT=%d" % (dcache, forcewt))
    print("  SCB->CCR = 0x%s  SCB->CACR = 0x%s"
          % ("%08X" % ccr if ccr is not None else "读取失败",
             "%08X" % cacr if cacr is not None else "读取失败"))
    if hw_dc is not None:
        print("  寄存器读出：D-Cache=%d  FORCEWT=%s"
              % (hw_dc, ("%d" % hw_forcewt) if hw_forcewt is not None else "读取失败"))
    elif hw_forcewt is not None:
        print("  寄存器读出：D-Cache=读取失败  FORCEWT=%d" % hw_forcewt)
    for line in forcewt_note(hw_forcewt):
        print(line)
    print("")
    print("① 方向① CPU写 → DMA读         失配 %d / %d   预期 0        %s"
          % (a_mis, words, "OK" if a_mis == 0 else "FAIL"))
    print("② 方向② DMA写 → CPU读(不维护) 失配 %d / %d   预期 %d      %s"
          % (b_mis, words, exp_b,
             ("OK(已复现历史风险)" if legacy else "OK(非缓存生效)") if b_mis == exp_b
             else ("见下方判定" if not legacy else "无历史风险可复现")))
    print("③ 方向② DMA写 → CPU读(invalid) 失配 %d / %d   预期 0        %s"
          % (c_mis, words, "OK" if c_mis == 0 else "FAIL"))
    print("")
    print("逐字位图（1 = 该字读到**新值** ⇒ 该处没有陈旧副本；每 8 字 = 一条 32 B cache line）")
    print("  ① %s" % bitmask_desc(rd1("g_dma_a_fresh_lo"), rd1("g_dma_a_fresh_hi"), words))
    print("  ② %s" % bitmask_desc(rd1("g_dma_b_fresh_lo"), rd1("g_dma_b_fresh_hi"), words))
    print("  ③ %s" % bitmask_desc(rd1("g_dma_c_fresh_lo"), rd1("g_dma_c_fresh_hi"), words))

    # ---- 前置 2：D-Cache 必须真的开着，且独立 CCR 读取必须成功 ----
    gate_rc, gate_lines = dcache_gate(dcache, hw_dc)
    if gate_rc != 0:
        print("")
        for line in gate_lines:
            print(line)
        return gate_rc

    # 缓冲区必须在 D2 SRAM1（0x3000_0000 ~ 0x3002_0000），否则说明链接脚本没生效
    in_sram1 = 0x30000000 <= src < 0x30020000 and 0x30000000 <= dst < 0x30020000
    if not in_sram1:
        print("")
        print("[FAIL] 缓冲区不在 D2 SRAM1（src=0x%08X）—— 检查 .bss_dma 是否被 '*(.bss*)' 吃掉" % src)
        return 1

    print("")

    # ---- 判定（纯函数 judge，宿主测试直接覆盖）----
    rc, lines = judge(a_mis, b_mis, c_mis, legacy, words,
                      case=case, init_rc=init_rc, xfer_rc=xfer_rc, poll_rc=poll_rc)
    for line in lines:
        print(line)
    return rc


if __name__ == "__main__":
    sys.exit(main())
