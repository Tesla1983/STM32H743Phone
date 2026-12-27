#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""SD 数据保护判定的宿主单元测试（无探针/开发板依赖）。

审计 P1（2026-12-27 六审）：恢复失败必须优先于数据失配；恢复/前置失败后必须立即
中止 --repeat 后续轮次（防止重读损坏扇区覆盖 s_bak）；备份失败或 0xFFFFFFFF
未完成哨兵不得判通过。

审计 P1（2026-12-27 七审）：固件 run_restore() 丢弃读回返回码 —— s_bak 恰为全 0
（格式化过的卡尾部扇区常见）且读回失败时，s_rd 仍是 memset 后的全 0 ⇒ mis==0
假通过。本轮新增 g_sd_restore_read_rc 并把恢复判定统一为 stage_verdict
（写回 rc / 读回 rc / 失配 三者全查），三个测试阶段（轮询基线 / IDMA / 高速组）
共用同一条规则；这里覆盖「读回失败但 restore_mis=0」的假通过边界，以及恢复
验证失败后立即停止重复测试的故障注入。

审计 P1 + P2（2026-12-27 八审）：
  · P1：备份成功但恢复未执行时，脚本不得建议 probe-rs reset（会清掉 SRAM 中
    唯一的 s_bak）—— reset_allowed()/reset_advice() 统一安全处置；
  · P2：测试自身的写/读返回码非 0 而数据失配为 0 时，stage_verdict 必须失败。

审计 P1 + P2（2026-12-27 九审）：
  · P1：备份状态三态（ok/failed/unknown）；SWD 读取异常与 0xFFFFFFFF 哨兵
    一律 unknown 禁止复位，只有明确备份失败且 g_sd_step 证明未写入才可复位；
  · P2：IDMA 轮询基线同时检查单扇区 g_sd_mis1 与 8 扇区 g_sd_mis2。
"""
import sys
import unittest

sys.path.insert(0, "tools")
import sd_safety as S


class TestVerdict(unittest.TestCase):
    def test_all_ok(self):
        self.assertEqual(S.verdict_rc(), 0)

    def test_restore_beats_data_mismatch(self):
        # 恢复失败 + 数据失配 → 必须返回恢复失败码（轮询 3 / IDMA 4）
        for rrc in (3, 4):
            rc = S.verdict_rc(restore_bad=True, data_bad=True,
                              restore_rc=rrc, data_rc=2)
            self.assertEqual(rc, rrc, "恢复失败必须优先于数据失配")

    def test_data_mismatch_only(self):
        self.assertEqual(S.verdict_rc(data_bad=True, data_rc=2), 2)

    def test_backup_or_sentinel_never_pass(self):
        self.assertEqual(S.verdict_rc(backup_rc=1), 1)
        self.assertEqual(S.verdict_rc(backup_rc=0xFFFFFFFF), 1)
        self.assertEqual(S.verdict_rc(sentinel=True), 1)
        # 即使 data/restore 都 0，备份失败也不得判通过
        self.assertEqual(S.verdict_rc(backup_rc=2, sentinel=False), 1)
        # 备份失败优先于恢复失败
        self.assertEqual(S.verdict_rc(backup_rc=1, restore_bad=True), 1)


class TestRestoreRules(unittest.TestCase):
    """七审 P1 核心：恢复三元组（写回 rc / 读回 rc / 失配）的判定规则。"""

    def test_ok_triplet(self):
        self.assertFalse(S.restore_bad(0, 0, 0))
        self.assertFalse(S.restore_pending(0, 0))

    def test_read_back_fail_with_zero_mis_is_bad(self):
        # ★审计场景：s_bak 全 0 + 读回失败（s_rd 仍全 0）⇒ mis 算出来是 0。
        # 只看 mis 会假通过；restore_bad 必须因读回 rc 非 0 判失败。
        self.assertTrue(S.restore_bad(0, 1, 0))
        self.assertTrue(S.restore_bad(0, 2, 0))
        self.assertTrue(S.restore_bad(0, 1, 0xFFFFFFFF))

    def test_write_fail_is_bad(self):
        self.assertTrue(S.restore_bad(2, 0, 0))
        self.assertTrue(S.restore_bad(2, 1, 4096))

    def test_mis_is_bad(self):
        self.assertTrue(S.restore_bad(0, 0, 1))
        self.assertTrue(S.restore_bad(0, 0, 4096))

    def test_pending_sentinel(self):
        # 恢复步骤根本没跑：写回或读回仍是 0xFFFFFFFF 初值哨兵
        self.assertTrue(S.restore_pending(0xFFFFFFFF, 0))
        self.assertTrue(S.restore_pending(0, 0xFFFFFFFF))
        self.assertTrue(S.restore_pending(0xFFFFFFFF, 0xFFFFFFFF))
        self.assertFalse(S.restore_pending(0, 1))
        self.assertFalse(S.restore_pending(2, 0))


class TestStageVerdict(unittest.TestCase):
    """单阶段统一判定：所有测试阶段（基线 / IDMA / 高速）必须共用。"""

    def test_stage_pass(self):
        self.assertEqual(S.stage_verdict(0, 0, 0, 0), 0)

    def test_stage_restore_read_fail_never_pass(self):
        # 读回失败但 mis==0（假通过边界）—— 轮询(3) / IDMA/高速(4) 都不得 PASS
        self.assertEqual(S.stage_verdict(0, 0, 1, 0, restore_rc=3), 3)
        self.assertEqual(S.stage_verdict(0, 0, 1, 0, restore_rc=4), 4)
        # 读回 rc 仍是 0xFFFFFFFF 初值 = 恢复步骤根本没执行 → 未完成 rc=1（同样不得 PASS）
        self.assertEqual(S.stage_verdict(0, 0, 0xFFFFFFFF, 0, restore_rc=4), 1)

    def test_stage_backup_fail_beats_restore(self):
        self.assertEqual(S.stage_verdict(2, 0, 1, 0), 1)
        self.assertEqual(S.stage_verdict(2, 1, 0, 0), 1)

    def test_stage_pending(self):
        # 恢复没执行（返回码仍为哨兵）→ 未完成 rc=1，不误报恢复失败
        self.assertEqual(S.stage_verdict(0, 0xFFFFFFFF, 0, 0), 1)
        self.assertEqual(S.stage_verdict(0, 0, 0xFFFFFFFF, 0), 1)

    def test_stage_data_sentinel(self):
        self.assertEqual(S.stage_verdict(0, 0, 0, 0, data_sentinel=True), 1)

    def test_stage_restore_beats_data_mismatch(self):
        # 恢复读回失败 + 数据失配 → 仍是恢复失败（3/4），不被 data_rc 掩盖
        self.assertEqual(S.stage_verdict(0, 0, 1, 0, data_bad=True,
                                         restore_rc=3, data_rc=2), 3)
        self.assertEqual(S.stage_verdict(0, 1, 0, 0, data_bad=True,
                                         restore_rc=4, data_rc=2), 4)

    def test_stage_data_mismatch_only(self):
        self.assertEqual(S.stage_verdict(0, 0, 0, 0, data_bad=True,
                                         restore_rc=4, data_rc=2), 2)


class TestThreeStages(unittest.TestCase):
    """七审 P2：轮询基线(A) / IDMA(B) / 高速组(C) 三个阶段都必须检查写回+读回 rc。"""

    def test_polling_stage_read_fail(self):
        # A 阶段：读回失败、失配 0（s_bak 全 0）→ 4（sd_dma_check 约定）
        self.assertEqual(S.stage_verdict(0, 0, 1, 0, restore_rc=4, data_rc=2), 4)

    def test_idma_stage_read_fail(self):
        # B 阶段：IDMA 数据失配 0、写回成功、读回失败 → 必须 4，不能因数据 0 放行
        self.assertEqual(
            S.stage_verdict(0, 0, 2, 0, data_bad=False, data_sentinel=False,
                            restore_rc=4, data_rc=2), 4)

    def test_hs_stage_read_fail(self):
        # C 阶段（--hs）：原实现只读 g_sd_restore_mis 不读 rc —— 读回失败+mis=0 会
        # 被判成"高速组全过"；统一规则后必须 4。
        self.assertEqual(
            S.stage_verdict(0, 0, 1, 0, data_bad=False, data_sentinel=False,
                            restore_rc=4, data_rc=2), 4)

    def test_hs_stage_write_rc_fail(self):
        # C 阶段：写回 rc!=0 但读回失配 0 也不得 PASS
        self.assertEqual(
            S.stage_verdict(0, 3, 0, 0, restore_rc=4, data_rc=2), 4)

    def test_hs_stage_backup_fail(self):
        # C 阶段：备份失败提前返回，restore 三元组残留上一阶段 0 —— 不能当成通过
        self.assertEqual(
            S.stage_verdict(2, 0, 0, 0, restore_rc=4, data_rc=2), 1)

    def test_idma_baseline_single_sector_mismatch_blocks_idma(self):
        # 九审 P2：A 阶段执行完整轮询自检（① 单扇区 + ② 8 扇区）；
        # 单扇区失配但 8 扇区正常、读写 rc 全 0 ⇒ 必须阻止进入 IDMA。
        mis1, mis2 = 7, 0
        v = S.stage_verdict(
            0, 0, 0, 0,
            data_bad=(mis1 != 0 or mis2 != 0),
            data_sentinel=(mis1 == S.SENTINEL or mis2 == S.SENTINEL),
            test_write_rc=0, test_read_rc=0,
            restore_rc=4, data_rc=2)
        self.assertEqual(v, 2, "单扇区失配必须阻断 IDMA 基线")

    def test_idma_baseline_single_sector_sentinel_is_pending(self):
        # 单扇区诊断量仍为 0xFFFFFFFF 哨兵 ⇒ 未完成 rc=1，不得进入 IDMA
        mis1, mis2 = S.SENTINEL, 0
        v = S.stage_verdict(
            0, 0, 0, 0,
            data_bad=(mis1 != 0 or mis2 != 0),
            data_sentinel=(mis1 == S.SENTINEL or mis2 == S.SENTINEL),
            restore_rc=4, data_rc=2)
        self.assertEqual(v, 1)


class TestFaultInjection(unittest.TestCase):
    """P2：恢复验证失败（含读回失败）后必须立即停止重复测试。"""

    def test_read_back_failure_stops_repeat_immediately(self):
        calls = []

        def once(i):
            calls.append(i)
            # 模拟第 1 轮的恢复读回失败但 mis=0（s_bak 全 0）的固件结果
            return S.stage_verdict(0, 0, 1, 0, data_bad=False, data_sentinel=False,
                                   restore_rc=4, data_rc=2)
        rc, done, fails = S.run_repeat(5, once, stop_codes=(1, 4))
        self.assertEqual((rc, done, fails), (4, 1, 1))
        self.assertEqual(calls, [0], "恢复读回失败后绝不能跑下一轮（会覆盖 s_bak）")

    def test_hs_read_back_failure_stops_repeat(self):
        state = {"round": 0}

        def once(i):
            state["round"] += 1
            return 4  # 高速组恢复失败（sd_dma_check）
        rc, done, fails = S.run_repeat(3, once, stop_codes=(1, 4))
        self.assertEqual((rc, done, fails), (4, 1, 1))
        self.assertEqual(state["round"], 1)


class TestScriptContract(unittest.TestCase):
    """防回归契约：三个验收/还原脚本必须读取读回返回码并统一走 sd_safety。"""

    def _src(self, name):
        with open("tools/" + name, "r", encoding="utf-8") as f:
            return f.read()

    def test_all_scripts_read_restore_read_rc(self):
        for name in ("sd_check.py", "sd_dma_check.py", "sd_restore.py"):
            self.assertIn('g_sd_restore_read_rc', self._src(name),
                          "%s 未读取恢复读回返回码" % name)

    def test_dma_check_three_stages_use_stage_verdict(self):
        src = self._src("sd_dma_check.py")
        self.assertGreaterEqual(src.count("sd_safety.stage_verdict("), 3,
                                "轮询基线/IDMA/高速组三段必须都走 stage_verdict")
        self.assertIn('restr=rd1("g_sd_restore_rc")', src)
        self.assertIn('restread=rd1("g_sd_restore_read_rc")', src)

    def test_check_uses_stage_verdict(self):
        self.assertIn("sd_safety.stage_verdict(", self._src("sd_check.py"))

    def test_all_scripts_use_safe_reset_advice(self):
        # 八/九审 P1：复位/未完成处置文案必须集中在 sd_safety.reset_advice，
        # 所有脚本（含 sd_restore.py）不得再散落硬编码复位建议；
        # 停机/超时分支必须经 read_backup_status 取三态，不得把异常伪装成哨兵。
        for name in ("sd_check.py", "sd_dma_check.py", "sd_restore.py"):
            src = self._src(name)
            self.assertIn("sd_safety.reset_advice(", src,
                          "%s 未走统一安全处置文案" % name)
            self.assertIn("sd_safety.read_backup_status(", src,
                          "%s 未走三态安全读取" % name)
            self.assertNotIn("probe-rs reset 后重跑", src,
                             "%s 仍有硬编码复位建议" % name)
            self.assertNotIn("_bak = 0xFFFFFFFF", src,
                             "%s 仍把 SWD 读取异常伪装成 0xFFFFFFFF" % name)

    def test_dma_check_baseline_checks_single_sector_mismatch(self):
        src = self._src("sd_dma_check.py")
        self.assertIn('"g_sd_mis1"', src, "VARS 未包含 g_sd_mis1")
        self.assertIn('base_mis1, base_mis2 = rd1("g_sd_mis1"), rd1("g_sd_mis2")', src)
        self.assertIn("data_bad=(base_mis1 != 0 or base_mis2 != 0)", src)

    def test_scripts_include_test_io_rc_in_verdict(self):
        for name in ("sd_check.py", "sd_dma_check.py"):
            src = self._src(name)
            self.assertIn("test_write_rc=", src,
                          "%s 未把测试写返回码纳入判定" % name)
            self.assertIn("test_read_rc=", src,
                          "%s 未把测试读返回码纳入判定" % name)
        self.assertIn('g_sd_dma_w_rc', self._src("sd_dma_check.py"))
        self.assertIn('g_sd_dma_r_rc', self._src("sd_dma_check.py"))


class TestResetAdvice(unittest.TestCase):
    """八/九审 P1：三态备份状态，只有明确失败且证明未写入才允许复位。"""

    def test_backup_state_three_way(self):
        self.assertEqual(S.backup_state(0), "ok")
        self.assertEqual(S.backup_state(2), "failed")
        self.assertEqual(S.backup_state(0xFFFFFFFF), "unknown",
                         "0xFFFFFFFF 哨兵不是明确的备份失败")
        self.assertEqual(S.backup_state(None), "unknown")
        self.assertEqual(S.backup_state(2, read_ok=False), "unknown")

    def test_reset_only_on_definite_failed_prewrite(self):
        self.assertFalse(S.reset_allowed(0, 0), "备份成功时绝不可建议复位")
        self.assertFalse(S.reset_allowed(0xFFFFFFFF, 0),
                         "未执行哨兵/伪装读取失败不得判为可复位")
        self.assertFalse(S.reset_allowed(None, 0))
        self.assertFalse(S.reset_allowed(2, None), "step 未知 ⇒ 无法证明未写入")
        for write_or_restore_step in (2, 3, 4, 5, 6, 7, 8, 9):
            self.assertFalse(S.reset_allowed(2, write_or_restore_step),
                             "已进入写/恢复阶段不得复位")
        self.assertTrue(S.reset_allowed(2, 0))   # IDLE 且明确备份失败
        self.assertTrue(S.reset_allowed(2, 1))   # BAK_READ 且明确备份失败

    def test_read_backup_status_swd_exception_is_unknown(self):
        def fake_rd1(name):
            if name == "g_sd_bak_rc":
                raise RuntimeError("probe-rs SWD read failed")
            return 7  # 已进入恢复读步骤
        st = S.read_backup_status(fake_rd1)
        self.assertIsNone(st["g_sd_bak_rc"])
        self.assertEqual(st["g_sd_step"], 7)
        self.assertFalse(S.reset_allowed(st["g_sd_bak_rc"], st["g_sd_step"]))
        msg = S.reset_advice(st["g_sd_bak_rc"], st["g_sd_step"])
        self.assertIn("不得复位", msg)
        self.assertIn("未知", msg)
        self.assertNotIn("probe-rs reset 后重跑", msg)

    def test_advice_when_backup_succeeded_forbids_reset(self):
        msg = S.reset_advice(0, 0)
        self.assertIn("不得复位", msg)
        self.assertIn("s_bak", msg)
        self.assertIn("sd_restore.py", msg)
        self.assertNotIn("probe-rs reset 后重跑", msg)

    def test_advice_when_unknown_forbids_reset(self):
        for bak, step in ((0xFFFFFFFF, 0), (None, 0), (None, None), (2, 9)):
            msg = S.reset_advice(bak, step)
            self.assertIn("不得复位", msg, "bak=%s step=%s" % (bak, step))
            self.assertIn("s_bak", msg)
            self.assertNotIn("probe-rs reset 后重跑", msg)

    def test_advice_when_backup_failed_prewrite_allows_reset(self):
        msg = S.reset_advice(2, 0)
        self.assertIn("probe-rs reset 后重跑", msg)
        self.assertIn("确认固件未进入写入测试", msg)


class TestTestIoVerdict(unittest.TestCase):
    """八审 P2：数据失配为 0 但测试写/读返回码非 0，必须判失败。"""

    def test_test_io_bad(self):
        self.assertFalse(S.test_io_bad(0, 0))
        self.assertTrue(S.test_io_bad(2, 0))
        self.assertTrue(S.test_io_bad(0, 3))
        self.assertTrue(S.test_io_bad(0xFFFFFFFF, 0))

    def test_write_rc_fail_with_zero_mismatch_never_pass(self):
        self.assertEqual(S.stage_verdict(0, 0, 0, 0, data_bad=False,
                                         test_write_rc=2, test_read_rc=0), 2)
        self.assertEqual(S.stage_verdict(0, 0, 0, 0, data_bad=False,
                                         test_write_rc=0, test_read_rc=4), 2)
        # 低速轮询(3) / IDMA(4) 均按 data_rc 参数返回非零
        self.assertEqual(S.stage_verdict(0, 0, 0, 0, test_write_rc=1,
                                         restore_rc=3, data_rc=2), 2)

    def test_io_fail_high_16bits_polling(self):
        # 固件 g_sd_write_rc / g_sd_read_rc 低 8 位=用例①、高 8 位=用例②
        self.assertEqual(S.stage_verdict(0, 0, 0, 0, test_write_rc=0x0200), 2)
        self.assertEqual(S.stage_verdict(0, 0, 0, 0, test_read_rc=0x0400), 2)
        self.assertEqual(S.stage_verdict(0, 0, 0, 0,
                                         test_write_rc=0x0001, test_read_rc=0x0200), 2)

    def test_priority_backup_and_restore_beat_test_io(self):
        # 备份失败(1) / 恢复失败(3/4) 仍优先于测试写读返回码失败(2)
        self.assertEqual(S.stage_verdict(2, 0, 0, 0, test_write_rc=2), 1)
        self.assertEqual(S.stage_verdict(0, 0, 1, 0, test_write_rc=2,
                                         restore_rc=3), 3)
        self.assertEqual(S.stage_verdict(0, 1, 0, 0, test_read_rc=3,
                                         restore_rc=4), 4)

    def test_all_zero_passes(self):
        self.assertEqual(S.stage_verdict(0, 0, 0, 0,
                                         test_write_rc=0, test_read_rc=0), 0)


class TestRunRepeat(unittest.TestCase):
    def test_all_pass(self):
        calls = []

        def once(i):
            calls.append(i)
            return 0
        rc, done, fails = S.run_repeat(3, once)
        self.assertEqual((rc, done, fails), (0, 3, 0))
        self.assertEqual(calls, [0, 1, 2])

    def test_data_fail_continues(self):
        seq = [0, 2, 0]

        def once(i):
            return seq[i]
        rc, done, fails = S.run_repeat(3, once, stop_codes=(1, 3))
        self.assertEqual((rc, done, fails), (5, 3, 1), "数据失配可继续跑以抓间歇")

    def test_restore_fail_stops_immediately(self):
        calls = []

        def once(i):
            calls.append(i)
            return 3
        rc, done, fails = S.run_repeat(3, once, stop_codes=(1, 3))
        self.assertEqual((rc, done, fails), (3, 1, 1))
        self.assertEqual(len(calls), 1, "恢复失败后绝不能再跑下一轮（会覆盖 s_bak）")

    def test_idma_restore_fail_stops(self):
        calls = []

        def once(i):
            calls.append(i)
            return 4
        rc, done, fails = S.run_repeat(4, once, stop_codes=(1, 4))
        self.assertEqual((rc, done, fails), (4, 1, 1))
        self.assertEqual(len(calls), 1)

    def test_prereq_fail_stops(self):
        calls = []

        def once(i):
            calls.append(i)
            return 1
        rc, done, fails = S.run_repeat(3, once, stop_codes=(1, 3))
        self.assertEqual((rc, done, fails), (1, 1, 1))
        self.assertEqual(len(calls), 1)

    def test_single_round_fail_returns_5(self):
        rc, done, fails = S.run_repeat(1, lambda i: 2, stop_codes=(1, 3))
        self.assertEqual((rc, done, fails), (5, 1, 1))

    def test_zero_round_rejected(self):
        with self.assertRaises(ValueError):
            S.run_repeat(0, lambda i: 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
