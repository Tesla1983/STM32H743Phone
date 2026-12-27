#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""SD 验收脚本的数据保护判定纯函数（无探针/硬件依赖，供宿主单测直接导入）。

2026-12-27 审计 P1（六审）：原脚本先判数据失配、后判原内容恢复失败，且 --repeat
遇失败仍继续下一轮 —— 一旦恢复失败，下一轮会把已损坏的扇区重新读进 s_bak
覆盖原始备份。另外固件 run_bench() 备份失败会提前 state=2 返回而残留旧诊断量，
脚本若不检查 bak_rc/哨兵就可能把旧值 0 当成 PASS。

2026-12-27 审计 P1（七审）：固件 run_restore() 丢弃了**读回**操作的返回码，
若 s_bak 恰为全 0（格式化过的卡尾部扇区常见）且读回失败，s_rd 仍是 memset
后的全 0 ⇒ 失配数 0 ⇒ 假通过。恢复判定必须同时看三个量：
  · 写回返回码 g_sd_restore_rc
  · 读回返回码 g_sd_restore_read_rc（固件读回失败时把 g_sd_restore_mis 记哨兵）
  · 失配字节数 g_sd_restore_mis
且轮询基线 / IDMA / 高速(--hs) 三个阶段都必须用同一条规则。

2026-12-27 审计 P1 + P2（八审）：
  · P1：备份成功（bak_rc==0）但台架未完成（恢复仍未执行/卡在半途）时，
    原脚本建议「probe-rs reset 后重跑」⇒ 复位会清掉 SRAM 中唯一的原始备份
    s_bak，而卡可能已被测试图案改写。安全规则：只有 bak_rc != 0（备份失败
    或从未备份成功，固件不会进入写入）才允许建议复位；bak_rc == 0 一律
    禁止复位/续测，先 SWD 导出 s_bak。
  · P2：测试过程自身的写入/读取返回码也必须纳入 PASS 判定（失配为 0 但
    读写操作返回非 0 时不得通过）。

2026-12-27 审计 P1 + P2（九审）：
  · P1：把备份状态收窄为三态（ok / failed / unknown）——SWD 读取异常与
    0xFFFFFFFF 未执行哨兵一律 unknown，且只有明确 failed + g_sd_step 证明
    处于写入前（0/1）才允许建议复位；未知状态禁止复位、先尝试导出 s_bak。
  · P2：IDMA 验收的轮询基线同时检查 g_sd_mis1（单扇区）与 g_sd_mis2（8 扇区）。

规则（唯一真相）：
  1. 备份失败（bak_rc!=0）、数据诊断量仍为 0xFFFFFFFF 哨兵、或恢复步骤根本没执行
     （恢复写/读返回码仍为 0xFFFFFFFF）→ rc=1（不可判通过）；
  2. 原内容恢复失败（写回 rc != 0 或 读回 rc != 0 或 失配 != 0）→ 优先于数据失配
     返回恢复失败码（3=轮询 / 4=IDMA），且该轮之后绝不继续（禁止覆盖 s_bak）；
  3. 测试数据失配或测试写/读返回码非 0 → data_rc（2）；
  4. 全 0 → 0。
"""

SENTINEL = 0xFFFFFFFF


def restore_pending(write_rc, read_rc):
    """恢复步骤是否根本没执行（写回或读回返回码仍是"未执行"哨兵 0xFFFFFFFF）。"""
    return write_rc == SENTINEL or read_rc == SENTINEL


def restore_bad(write_rc, read_rc, mis):
    """原内容恢复是否失败：写回失败 / 读回失败 / 读回内容失配 任一成立即失败。

    ★关键边界（七审 P1）：读回失败时 mis 可能为 0（s_bak 全 0 且 s_rd 被 memset），
      因此绝不能只用 mis 判定 —— 必须独立检查 read_rc。
    """
    return write_rc != 0 or read_rc != 0 or mis != 0


def test_io_bad(write_rc, read_rc):
    """测试过程自身的写/读返回码是否非 0（八审 P2：失配为 0 也不得 PASS）。"""
    return write_rc != 0 or read_rc != 0


# 固件 src/sd_card.c 的 STEP_*（与脚本展示一致）：
#   0=IDLE 1=BAK_READ 2=1_WRITE 3=1_READ 4=8_WRITE 5=8_READ
#   6=RESTORE_W 7=RESTORE_R 8=DMA_WRITE 9=DMA_READ
# 只有 step 明确处于写入前的 0/1 两步，才可能证明"尚未写入测试图案"。
PRE_WRITE_STEPS = frozenset((0, 1))


def backup_state(backup_rc, read_ok=True):
    """备份状态三态（九审 P1）：'ok' 明确成功 / 'failed' 明确失败 / 'unknown' 未知。

    ★0xFFFFFFFF 是未执行哨兵，也可能来自 SWD 读取失败被伪装后的值，
      **不能**当作"备份失败"；读取异常（read_ok=False 或 None）一律 unknown。
    """
    if not read_ok or backup_rc is None or backup_rc == SENTINEL:
        return "unknown"
    if backup_rc == 0:
        return "ok"
    return "failed"


def read_backup_status(rd1, names=("g_sd_bak_rc", "g_sd_step")):
    """经 SWD 安全读取备份状态与当前步骤；任一读取异常返回 None（未知），绝不伪装哨兵。"""
    out = {}
    for name in names:
        try:
            out[name] = rd1(name)
        except Exception:
            out[name] = None
    return out


def reset_allowed(backup_rc, step=None, read_ok=True):
    """是否可**证明**尚未写入测试图案、允许建议 probe-rs reset（纯函数，九审 P1）。

    只有同时满足：
      1) 备份明确失败（bak_rc 为非 0 且非 0xFFFFFFFF 的明确返回码），且
      2) g_sd_step 明确可读且处于写入前（0=IDLE / 1=BAK_READ），
    才允许复位。备份成功（0）、状态未知（读取异常/None/0xFFFFFFFF）、
    或步骤未知/已进入写入恢复阶段（2..9）一律禁止复位。
    """
    if backup_state(backup_rc, read_ok) != "failed":
        return False
    return step in PRE_WRITE_STEPS


def reset_advice(backup_rc, step=None, read_ok=True):
    """前置/未完成分支的安全处置文案（所有脚本统一调用，禁止散落复位建议）。"""
    if reset_allowed(backup_rc, step, read_ok):
        return ("备份明确失败（g_sd_bak_rc=%d，g_sd_step=%d）——"
                "确认固件未进入写入测试、且卡状态/供电/接触正常后，"
                "可 probe-rs reset 后重跑。" % (backup_rc, step))
    if backup_state(backup_rc, read_ok) == "ok":
        return ("⚠ 原内容备份成功（g_sd_bak_rc=0），s_bak 是原始扇区的唯一副本；"
                "**不得复位、不得续测**（复位会清除 SRAM 中的 s_bak）；"
                "立即用 SWD 把 s_bak（g_sd_bak_addr 指向区）导出到电脑，"
                "再执行 python tools/sd_restore.py。")
    return ("⚠ 备份状态未知（g_sd_bak_rc=%s、g_sd_step=%s，SWD 读取失败或未执行哨兵），"
            "无法证明尚未写入测试图案；**不得复位、不得续测、保持设备上电状态**，"
            "先尝试用 SWD 把 s_bak（g_sd_bak_addr 指向区）导出到电脑，"
            "再执行 python tools/sd_restore.py。"
            % ("读取失败" if backup_rc is None else hex(backup_rc),
               "读取失败" if step is None else str(step)))


def verdict_rc(backup_rc=0, sentinel=False, restore_bad=False, data_bad=False,
               restore_rc=3, data_rc=2):
    """单轮判定优先级（纯函数）。"""
    if backup_rc != 0 or sentinel:
        return 1
    if restore_bad:
        return restore_rc
    if data_bad:
        return data_rc
    return 0


def stage_verdict(backup_rc, restore_write_rc, restore_read_rc, restore_mis,
                  data_bad=False, data_sentinel=False,
                  test_write_rc=0, test_read_rc=0,
                  restore_rc=3, data_rc=2):
    """单个测试阶段（轮询基线 / IDMA / 高速组）的统一判定（纯函数）。

    把固件恢复三元组映射为退出码：1=备份失败或未完成；restore_rc=恢复失败
    （写回/读回/失配任一非 0，优先于数据失配）；data_rc=测试数据失配或
    测试写/读返回码非 0；0=通过。
    data_sentinel 只表示**数据**诊断量是否仍为 0xFFFFFFFF（恢复的未执行由
    restore_pending 单独判断，读回失败时 mis=0xFFFFFFFF 属"失败"而非"未完成"）。
    """
    return verdict_rc(
        backup_rc=backup_rc,
        sentinel=(data_sentinel or restore_pending(restore_write_rc, restore_read_rc)),
        restore_bad=restore_bad(restore_write_rc, restore_read_rc, restore_mis),
        data_bad=(data_bad or test_io_bad(test_write_rc, test_read_rc)),
        restore_rc=restore_rc, data_rc=data_rc)


def run_repeat(n, run_once, stop_codes=(1, 3)):
    """执行 n 轮（n>=1）；返回 (退出码, 实际执行轮数, 失败轮数)。

    - 任一轮 rc != 0 计入失败；若 rc 属于 stop_codes（前置失败/恢复失败）
      立即中止后续轮次并返回该 rc（保护 s_bak）。
    - 否则全部通过返回 0；有失败但均非停止码返回 5（存在间歇失败）。
    - n < 1 抛 ValueError（参数层已保证 >=1，防误用）。
    """
    if n < 1:
        raise ValueError("n 必须 >= 1")
    fails = 0
    done = 0
    for i in range(n):
        done += 1
        rc = run_once(i)
        if rc != 0:
            fails += 1
            if rc in stop_codes:
                return rc, done, fails
    return (0 if fails == 0 else 5), done, fails
