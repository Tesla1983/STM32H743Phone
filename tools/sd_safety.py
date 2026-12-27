#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""SD 验收脚本的数据保护判定纯函数（无探针/硬件依赖，供宿主单测直接导入）。

2026-12-27 审计 P1：原脚本先判数据失配、后判原内容恢复失败，且 --repeat
遇失败仍继续下一轮 —— 一旦恢复失败，下一轮会把已损坏的扇区重新读进 s_bak
覆盖原始备份。另外固件 run_bench() 备份失败会提前 state=2 返回而残留旧诊断量，
脚本若不检查 bak_rc/哨兵就可能把旧值 0 当成 PASS。

规则（唯一真相）：
  1. 备份失败（bak_rc!=0）或关键诊断量仍为 0xFFFFFFFF 哨兵 → rc=1（不可判通过）；
  2. 原内容恢复失败 → 优先于数据失配返回恢复失败码（3=轮询 / 4=IDMA），
     且该轮之后绝不继续（禁止覆盖 s_bak）；
  3. 仅数据失配 → data_rc（2）；
  4. 全 0 → 0。
"""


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
