#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""TF 卡（SDMMC1 轮询通路）一键验收 —— 路线图 L2-1 / L2-2 的判据。

它回答的问题是整数、不是肉眼：

  ① 卡能不能识别            g_sd_init_rc == 0，容量 > 0
  ② 写→读逐字节比对（单扇区） g_sd_mis1 == 0
  ③ 写→读逐字节比对（8 扇区） g_sd_mis2 == 0
  ④ 原内容恢复是否成功       g_sd_restore_rc == 0 且 g_sd_restore_read_rc == 0
                             且 g_sd_restore_mis == 0（对卡做到无损）
  ★2026-12-27 审计 P1：读回返回码必须单独判 —— 读回失败时 s_rd 仍是 memset 后的
   全 0，若 s_bak 恰为全 0 会得到 mis==0 的假通过（固件此时把 mis 记 0xFFFFFFFF 哨兵）。

为什么必须有 ④：卡是用户自己的 32 GB FAT 卡，上面可能有数据。
自检选在卡**尾部**扇区，且"先备份 → 写图案 → 比对 → 写回原内容 → 再验证"。
④ 不过就说明卡内容被改动了，必须当场报告，不能当作测试通过。

用法
----
    python tools/sd_check.py                  # 单轮
    python tools/sd_check.py --repeat 5       # 连跑 5 轮（抓间歇失败）

退出码
------
    0   四项全过（--repeat N 时要求 N 轮全过）
    1   前置不满足 / 备份失败（g_sd_bak_rc!=0）/ 诊断量 0xFFFFFFFF 哨兵 / 参数错误
    2   数据通路失配（② 或 ③ 非 0，或测试写/读返回码非 0）—— SDMMC 配置有问题
    3   原内容恢复失败（写回/读回返回码非 0，或读回失配非 0）—— **最优先判定**
       （不再被 2 掩盖）；卡内容可能已被改写，立即中止 --repeat 后续轮次
       （禁止重读损坏扇区覆盖 s_bak）
"""
import sys
import time

sys.path.insert(0, "tools")
import bench
import sd_safety

# 与 src/sd_card.c 的 SD_BENCH_NSEC 保持一致
NSEC = 8
SECTOR_BYTES = 512
MULTI_BYTES = NSEC * SECTOR_BYTES

VARS = [
    "g_sd_test", "g_sd_state", "g_sd_init_rc",
    "g_sd_card_type", "g_sd_block_nbr", "g_sd_block_size", "g_sd_cap_mb",
    "g_sd_clk_div", "g_sd_sector",
    "g_sd_bak_rc", "g_sd_write_rc", "g_sd_read_rc",
    "g_sd_mis1", "g_sd_mis2", "g_sd_restore_rc", "g_sd_restore_read_rc",
    "g_sd_restore_mis",
    "g_sd_wr_cyc", "g_sd_rd_cyc", "g_sd_buf_addr", "g_sd_card_state",
    # 第二轮新增：用于定位"间歇失败"的寄存器级证据
    "g_sd_wr_addr", "g_sd_rd_addr", "g_sd_bak_addr",
    "g_sd_hal_rc", "g_sd_errcode", "g_sd_sta", "g_sd_retry", "g_sd_step",
    "g_sd_hwfc",
]

STEP_NAME = {0: "空闲", 1: "备份读", 2: "①写", 3: "①读",
             4: "②写", 5: "②读", 6: "恢复写", 7: "恢复读"}

# SDMMC->STA 里我们关心的位（RM0433）
STA_BITS = [
    (1 << 21, "RXFIFOE 接收 FIFO 空"),
    (1 << 20, "TXFIFOE 发送 FIFO 空"),
    (1 << 19, "RXFIFOF 接收 FIFO 满"),
    (1 << 18, "TXFIFOF 发送 FIFO 满"),
    (1 << 17, "RXFIFOHF 接收 FIFO 半满"),
    (1 << 15, "RXACT 正在接收"),
    (1 << 12, "TXACT 正在发送"),
    (1 << 11, "CMDACT 命令正在传输"),
    (1 << 8,  "RXOVER 接收 FIFO 上溢 ★"),
    (1 << 7,  "DCRCFAIL 数据 CRC 失败 ★"),
    (1 << 5,  "DTIMEOUT 数据超时 ★"),
    (1 << 4,  "TXUNDERR 发送 FIFO 下溢 ★"),
    (1 << 3,  "DATAEND 数据结束"),
    (1 << 2,  "DBCKEND 数据块结束"),
]


def sta_desc(sta):
    if sta == 0:
        return "无异常标志"
    hit = [d for m, d in STA_BITS if sta & m]
    return " / ".join(hit) if hit else "0x%08X（无已知位命中）" % sta

# 枚举值取自 stm32h7xx_hal_sd.h:377-379（不是猜的）：
#   0=CARD_SDSC(<2GB)  1=CARD_SDHC_SDXC(<32GB / SDXC<2TB)  3=CARD_SECURED
# 第一次写错成 {1: SDSC}，把 29 GB 的卡显示成 "SDSC(<=2GB)" —— 读数是 1，
# 按 HAL 的定义 1 正是 SDHC/SDXC。
CARD_TYPE = {0: "SDSC(<2GB)", 1: "SDHC/SDXC", 3: "SECURED"}


def rd1(n):
    return bench.rd(n, 1)[0]


def check_symbols():
    dup = {n: bench.T[n] for n in VARS if len(bench.T.get(n, [])) != 1}
    if dup:
        print("[FAIL] 以下符号缺失或重名，读数会取错地址：%s" % dup)
        return False
    return True


def run_once():
    if not check_symbols():
        return 1

    # ---- 前置：内核必须在跑（probe-rs download 之后内核仍 halt，必须 reset）----
    a = rd1("g_loop_count")
    time.sleep(1.0)
    b = rd1("g_loop_count")
    if a == b:
        # 八/九审 P1：主循环停摆可能是上一次测试中途挂死；备份成功或状态未知
        # 时 s_bak 可能是原始内容的唯一副本，绝不能建议直接复位。
        st = sd_safety.read_backup_status(rd1)
        print("[FAIL] 主循环没在跑（g_loop_count %d 两次不变）" % a)
        print("       " + sd_safety.reset_advice(st["g_sd_bak_rc"], st["g_sd_step"]))
        return 1
    print("主循环在跑：g_loop_count %d → %d" % (a, b))

    # ---- 触发自检 ----
    try:
        bench.wr("g_sd_state", [0])
        bench.wr("g_sd_test", [1])
    except Exception as e:
        print("[FAIL] SWD 触发自检失败：%s" % e)
        st = sd_safety.read_backup_status(rd1)
        print("       " + sd_safety.reset_advice(st["g_sd_bak_rc"], st["g_sd_step"]))
        return 1

    # ---- 等跑完：轮询模式下 4KB 写 + 读 + 恢复，几百毫秒量级，给 15 秒 ----
    state = 0
    try:
        for _ in range(150):
            time.sleep(0.1)
            state = rd1("g_sd_state")
            if state != 0:
                break
    except Exception as e:
        print("[FAIL] SWD 读取 g_sd_state 失败：%s" % e)
        st = sd_safety.read_backup_status(rd1)
        print("       " + sd_safety.reset_advice(st["g_sd_bak_rc"], st["g_sd_step"]))
        return 1
    if state == 0:
        # 九审 P1：15 秒超时与卡初始化失败分支同样统一走安全处置，
        # 不因"还没跑完"就默认可以复位。
        print("[FAIL] 自检 15 秒内没跑完（g_sd_state 仍为 0）—— 卡可能卡在忙状态")
        st = sd_safety.read_backup_status(rd1)
        print("       " + sd_safety.reset_advice(st["g_sd_bak_rc"], st["g_sd_step"]))
        return 1
    if state == 1:
        rc = rd1("g_sd_init_rc")
        print("[FAIL] 卡初始化失败：g_sd_init_rc = %d（0=HAL_OK）" % rc)
        print("       常见原因：卡没插到底 / 引脚虚焊 / ClockDiv 太小 / 卡槽供电")
        st = sd_safety.read_backup_status(rd1)
        print("       " + sd_safety.reset_advice(st["g_sd_bak_rc"], st["g_sd_step"]))
        return 1

    init_rc   = rd1("g_sd_init_rc")
    ctype     = rd1("g_sd_card_type")
    blocks    = rd1("g_sd_block_nbr")
    bsize     = rd1("g_sd_block_size")
    cap_mb    = rd1("g_sd_cap_mb")
    clkdiv    = rd1("g_sd_clk_div")
    sector    = rd1("g_sd_sector")
    bak_rc    = rd1("g_sd_bak_rc")
    write_rc  = rd1("g_sd_write_rc")
    read_rc   = rd1("g_sd_read_rc")
    mis1      = rd1("g_sd_mis1")
    mis2      = rd1("g_sd_mis2")
    rest_rc   = rd1("g_sd_restore_rc")
    rest_rrc  = rd1("g_sd_restore_read_rc")   # 恢复后读回返回码（0=OK；0xFFFFFFFF=未执行）
    rest_mis  = rd1("g_sd_restore_mis")
    wr_cyc    = rd1("g_sd_wr_cyc")
    rd_cyc    = rd1("g_sd_rd_cyc")
    buf_addr  = rd1("g_sd_buf_addr")
    card_st   = rd1("g_sd_card_state")
    hal_rc    = rd1("g_sd_hal_rc")
    errcode   = rd1("g_sd_errcode")
    sta       = rd1("g_sd_sta")
    retry     = rd1("g_sd_retry")
    step      = rd1("g_sd_step")
    hwfc      = rd1("g_sd_hwfc")

    print("")
    print("缓冲地址：wr=0x%08X rd=0x%08X bak=0x%08X（固件自报，不猜段布局）"
          % (rd1("g_sd_wr_addr"), rd1("g_sd_rd_addr"), rd1("g_sd_bak_addr")))
    print("硬件流控：%d（1=已启用，FIFO 满/空时 SDMMC 自动暂停时钟）" % hwfc)
    print("卡识别：init_rc=%d  类型=%s  块 %d × %d B = %d MB（%.2f GB）"
          % (init_rc, CARD_TYPE.get(ctype, "未知(%d)" % ctype), blocks, bsize,
             cap_mb, cap_mb / 1024.0))
    print("SDMMC_CK：sdmmc_ker_ck(200MHz) / (2 × ClockDiv=%d) = %.1f MHz"
          % (clkdiv, 200.0 / (2.0 * clkdiv) if clkdiv else 0.0))
    print("测试扇区：%d（卡尾部，避开 MBR 与 FAT 前部）；缓冲地址 0x%08X"
          % (sector, buf_addr))
    print("卡状态：HAL_SD_GetCardState = %d（4 = TRANSFER 就绪）" % card_st)
    print("")
    print("① 单扇区 512 B   备份rc=%d 写rc=%d 读rc=%d   失配 %d 字节   判据 0   %s"
          % (bak_rc, write_rc & 0xFF, read_rc & 0xFF, mis1,
             "OK" if mis1 == 0 else "FAIL"))
    print("② 8 扇区 %d B   写rc=%d 读rc=%d            失配 %d 字节   判据 0   %s"
          % (MULTI_BYTES, (write_rc >> 8) & 0xFF, (read_rc >> 8) & 0xFF, mis2,
             "OK" if mis2 == 0 else "FAIL"))
    print("③ 原内容恢复      写回rc=%d 读回rc=%d           失配 %d 字节   判据 全0   %s"
          % (rest_rc, rest_rrc, rest_mis,
             "OK" if not sd_safety.restore_bad(rest_rc, rest_rrc, rest_mis) else "FAIL"))
    print("")
    print("失败现场（成功时全为 0 / OK）：")
    print("  HAL 返回码=%s  ErrorCode=0x%08X  重试 %d 次  停在步骤：%s"
          % ({0: "OK", 1: "ERROR", 2: "BUSY", 3: "TIMEOUT"}.get(hal_rc, "0x%08X" % hal_rc),
             errcode, retry, STEP_NAME.get(step, "未知(%d)" % step)))
    print("  SDMMC->STA = 0x%08X  ⇒ %s" % (sta, sta_desc(sta)))
    if wr_cyc:
        print("吞吐：写 %d B = %.2f ms（%.2f MB/s）   读 %d B = %.2f ms（%.2f MB/s）"
              % (MULTI_BYTES, wr_cyc / 400000.0,
                 (MULTI_BYTES / 1e6) / (wr_cyc / 400e6),
                 MULTI_BYTES, rd_cyc / 400000.0,
                 (MULTI_BYTES / 1e6) / (rd_cyc / 400e6)))
        print("      （25 MHz 4-bit 理论上限约 12.5 MB/s；轮询模式 CPU 搬 FIFO，会低于此值）")

    # ---- 判定 ----
    if init_rc != 0 or cap_mb == 0:
        print("")
        print("[FAIL] 卡没识别（init_rc=%d，容量 %d MB）" % (init_rc, cap_mb))
        return 1

    # 2026-12-27 审计 P1（六审）：恢复失败优先于数据失配；备份失败/哨兵不得判通过。
    # 2026-12-27 审计 P1（七审）：恢复判定统一走 sd_safety.stage_verdict，写回/读回/
    # 失配三者全查；0xFFFFFFFF 哨兵仅用于"数据未完成"或"恢复未执行"，读回失败
    # （mis 被固件记哨兵）按恢复失败判，不再被误归为"未完成"。
    # 八审 P2：测试自身的 ①/② 写、读返回码（g_sd_write_rc / g_sd_read_rc
    # 低 8 位=①、高 8 位=②）全部纳入判定；失配为 0 但操作失败也不得 PASS。
    v = sd_safety.stage_verdict(
        backup_rc=bak_rc,
        restore_write_rc=rest_rc, restore_read_rc=rest_rrc, restore_mis=rest_mis,
        data_bad=(mis1 != 0 or mis2 != 0),
        data_sentinel=(mis1 == 0xFFFFFFFF or mis2 == 0xFFFFFFFF),
        test_write_rc=write_rc, test_read_rc=read_rc,
        restore_rc=3, data_rc=2)

    if v == 3:
        print("")
        print("[FAIL] 原内容恢复失败（写回 rc=%d，读回 rc=%d，失配 %d 字节）"
              % (rest_rc, rest_rrc, rest_mis))
        print("       ⚠ 扇区 %d 起的 %d 个扇区内容可能已被改写！" % (sector, NSEC))
        print("       ⚠ 不要复位、不要继续执行任何测试（下一轮会把损坏内容读进 s_bak 覆盖原始备份）；")
        print("       ⚠ 立即用 SWD 把 SRAM 中的 s_bak（g_sd_bak_addr 指向区）导出到电脑，")
        print("         再执行 python tools/sd_restore.py 恢复。")
        return 3

    if v == 1:
        print("")
        if bak_rc != 0:
            print("[FAIL] 备份原内容失败（g_sd_bak_rc=%d）：本轮未做写读测试，旧诊断量不可信。" % bak_rc)
        elif sd_safety.restore_pending(rest_rc, rest_rrc):
            print("[FAIL] 台架未完成（恢复写回/读回返回码仍为 0xFFFFFFFF 哨兵）。")
        else:
            print("[FAIL] 台架未完成（数据诊断量仍为 0xFFFFFFFF 哨兵）。")
        print("       " + sd_safety.reset_advice(bak_rc, step))
        return 1

    if v == 2:
        print("")
        print("[FAIL] 写→读比对失配（单扇区 %d 字节 / 多扇区 %d 字节）或测试读写返回码非 0"
              "（写rc=0x%08X 读rc=0x%08X）"
              % (mis1, mis2, write_rc, read_rc))
        print("       数据通路有问题。下一步按下列顺序排查：")
        print("       1. 失配是否成片且按 512 B 对齐 ⇒ 多块传输地址没递增；")
        print("       2. 失配恒为某固定值 ⇒ 卡没真写进去（写保护 / 状态未等 TRANSFER）；")
        print("       3. 先跑 python tools/dma_check.py 确认内存侧没问题，再怀疑 SDMMC。")
        return 2

    print("")
    print("[PASS] TF 卡数据通路打通，四项判据全过：")
    print("   · 卡识别为 %s、%d MB；" % (CARD_TYPE.get(ctype, "未知"), cap_mb))
    print("   · 单扇区写→读 512/512 字节一致；")
    print("   · 连续 %d 扇区写→读 %d/%d 字节一致（每个扇区图案不同 ⇒ 地址递增正确）；" %
          (NSEC, MULTI_BYTES, MULTI_BYTES))
    print("   · 原内容已完整写回并验证 ⇒ **卡上数据无损**。")
    print("")
    print("（L2-3 FatFs 已接入；L2-4 IDMA 高速模式已完成并上板验收，判据见 tools/sd_dma_check.py）")
    return 0


def main():
    """--repeat N：连跑 N 轮。

    为什么要连跑：第一轮四项全过、第二轮却翻车过一次 —— 单次通过不能证明通路稳，
    间歇失败正是本工程最警惕的东西。所以验收要看"连续 N 轮全过"，
    任何一轮失败都要把失败现场（STA / ErrorCode / 步骤号）打出来。

    ⚠ 2026-12-27 审计 P2：参数严格解析（tools/cli_args.py）——--repeat 必须
    是 >=1 的整数；`--repeat 0` / 负数 / 非数字 / 缺值 / 未知参数一律 rc=1，
    绝不允许"零轮执行却返回 0"。"""
    import cli_args
    try:
        n, _ = cli_args.parse_repeat_args(sys.argv[1:], allowed_switches=())
    except ValueError as e:
        print("[FAIL] 参数错误：%s" % e)
        print("       用法：python tools/sd_check.py [--repeat N]（N 为 >=1 的整数）")
        return 1

    def _one(i):
        if n > 1:
            print("")
            print("===================== 第 %d / %d 轮 =====================" % (i + 1, n))
        r = run_once()
        if r != 0:
            print("       → 本轮退出码 %d" % r)
        return r

    # 恢复失败(3)/前置失败(1) 立即中止后续轮次 —— 防止下一轮覆盖 s_bak
    rc, done, fails = sd_safety.run_repeat(n, _one, stop_codes=(1, 3))
    if n > 1 or done > 1:
        print("")
        print("===================== 汇总 =====================")
        print("共 %d 轮，失败 %d 轮 ⇒ %s"
              % (done, fails, "全部通过" if fails == 0 else "存在间歇失败，见上方失败现场"))
        if done < n:
            print("⚠ 已提前中止（第 %d 轮退出码 %d）——不得继续下一轮，先处理原数据/前置问题" % (done, rc))
    return rc


if __name__ == "__main__":
    sys.exit(main())
