#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""SD 验收脚本**流程级** Mock 宿主测试（无探针/开发板依赖）。

十审 P1：纯函数单测（sd_safety_host_test.py）只能证明判定函数正确，
无法覆盖 sd_dma_check.run_once() 内部分支缩进/提前返回。本测试注入假
bench 模块，完整驱动 A(轮询基线) → B(IDMA 25MHz) → C(--hs 50MHz) 控制流，
断言 B 阶段任一失败分支都**立即退出**、绝不触发 g_sd_test=5、绝不打印 [PASS]。
十一审 P2：补齐 B 阶段 `bv==1` 内最后一条分支（诊断量 0xFFFFFFFF 哨兵）的
直接测试，使三条内部分支逐条覆盖；并修正带 --hs 用例的命名。
"""
import contextlib
import io
import sys
import time
import types
import unittest

NAMES = [
    "g_sd_test", "g_sd_state", "g_sd_init_rc", "g_sd_clk_div", "g_sd_sector",
    "g_sd_card_type", "g_sd_block_nbr", "g_sd_block_size", "g_sd_cap_mb",
    "g_sd_mis1", "g_sd_mis2", "g_sd_bak_rc", "g_sd_write_rc", "g_sd_read_rc",
    "g_sd_restore_rc", "g_sd_restore_read_rc", "g_sd_restore_mis",
    "g_sd_wr_cyc", "g_sd_rd_cyc", "g_sd_hwfc", "g_sd_retry", "g_sd_step",
    "g_sd_buf_addr", "g_sd_card_state",
    "g_sd_wr_addr", "g_sd_rd_addr", "g_sd_bak_addr",
    "g_sd_hal_rc", "g_sd_errcode", "g_sd_sta", "g_sd_dma_stale",
    "g_sd_dma_wr_cyc", "g_sd_dma_rd_cyc", "g_sd_dma_mis",
    "g_sd_dma_stale_base", "g_sd_dma_hal_rc", "g_sd_dma_sta", "g_sd_dma_errcode",
    "g_sd_dma_irq", "g_sd_dma_wrcplt", "g_sd_dma_rdcplt", "g_sd_dma_errcb",
    "g_sd_speed_mode", "g_sd_dma_buf_addr", "g_sd_dma_clkdiv",
    "g_sd_dma_snap_pre", "g_sd_dma_snap_post", "g_sd_dma_w_rc", "g_sd_dma_r_rc",
    "g_sd_dma_w_errcode", "g_sd_dma_r_errcode", "g_sd_dma_w_sta", "g_sd_dma_r_sta",
    "g_loop_count",
]

DEFAULTS = {
    "g_sd_wr_cyc": 800, "g_sd_rd_cyc": 300,
    "g_sd_dma_wr_cyc": 700, "g_sd_dma_rd_cyc": 250,
    "g_sd_dma_stale": 15, "g_sd_dma_stale_base": 15,
    "g_sd_dma_irq": 2, "g_sd_dma_wrcplt": 1, "g_sd_dma_rdcplt": 1,
    "g_sd_dma_buf_addr": 0x2407E000, "g_sd_sector": 61067264,
    "g_sd_cap_mb": 29819, "g_sd_block_nbr": 61069312, "g_sd_block_size": 512,
    "g_sd_dma_clkdiv": 4, "g_sd_hwfc": 1,
    "g_sd_dma_snap_pre": [0] * 8, "g_sd_dma_snap_post": [0] * 8,
}


class FakeBench:
    """最小 bench 桩：T/rd/wr 与真板同接口，状态由用例注入。"""

    def __init__(self):
        self.T = {n: [0x20000000 + i * 4] for i, n in enumerate(NAMES)}
        self.state = {}
        self.log = []
        self.loop = [0]
        self.modes = {}
        self.hang_state = False
        self.fail_read = set()

    def reset(self, modes=None, fail_read=(), hang_state=False):
        self.state = {n: 0 for n in NAMES}
        self.state.update(DEFAULTS)
        self.log = []
        self.loop = [0]
        self.modes = dict(modes or {})
        self.fail_read = set(fail_read)
        self.hang_state = hang_state

    def rd(self, name, n=1):
        if name in self.fail_read:
            raise RuntimeError("SWD read failed: " + name)
        if name == "g_loop_count":
            self.loop[0] += 10
            return [self.loop[0]] * n
        v = self.state[name]
        return v[:n] if isinstance(v, list) else [v] * n

    def wr(self, name, vals):
        self.log.append((name, list(vals)))
        self.state[name] = vals[0]
        if name == "g_sd_test" and vals[0] in (1, 4, 5) and not self.hang_state:
            self.state["g_sd_state"] = 2
            # 每个阶段开始时的默认诊断量（模拟固件进入 run_* 后的正常值）
            self.state.update({
                "g_sd_dma_irq": 2, "g_sd_dma_wrcplt": 1, "g_sd_dma_rdcplt": 1,
                "g_sd_dma_errcb": 0, "g_sd_dma_w_rc": 0, "g_sd_dma_r_rc": 0,
                "g_sd_dma_w_errcode": 0, "g_sd_dma_r_errcode": 0,
                "g_sd_dma_w_sta": 0, "g_sd_dma_r_sta": 0,
                "g_sd_restore_rc": 0, "g_sd_restore_read_rc": 0,
                "g_sd_restore_mis": 0, "g_sd_bak_rc": 0,
                "g_sd_mis1": 0, "g_sd_mis2": 0, "g_sd_dma_mis": 0,
                "g_sd_dma_stale": 15, "g_sd_dma_stale_base": 15,
                "g_sd_speed_mode": 0, "g_sd_dma_clkdiv": 4, "g_sd_step": 0,
            })
            self.state.update(self.modes.get(vals[0], {}))


FAKE = FakeBench()
sys.modules["bench"] = FAKE
sys.path.insert(0, "tools")
import sd_dma_check as D   # noqa: E402
import sd_check as C       # noqa: E402


class TestDmaFlowGuard(unittest.TestCase):
    """B 阶段任一失败分支必须立即退出，绝不进入 C(--hs) 或误判 PASS。"""

    def setUp(self):
        FAKE.reset()

    def _run(self, with_hs, modes=None, fail_read=()):
        FAKE.reset(modes=modes, fail_read=fail_read)
        buf = io.StringIO()
        sleep0 = time.sleep
        time.sleep = lambda s: None
        try:
            with contextlib.redirect_stdout(buf):
                rc = D.run_once(with_hs)
        finally:
            time.sleep = sleep0
        out = buf.getvalue()
        triggered = [v[0] for k, v in FAKE.log if k == "g_sd_test"]
        hs_calls = triggered.count(5)
        return rc, out, triggered, hs_calls

    def test_b_backup_failed_never_enters_hs(self):
        modes = {4: {"g_sd_bak_rc": 2, "g_sd_step": 0,
                     "g_sd_mis1": 0xFFFFFFFF, "g_sd_mis2": 0xFFFFFFFF}}
        rc, out, trig, hs_calls = self._run(True, modes)
        self.assertEqual(rc, 1)
        self.assertEqual(trig, [1, 4], "B 阶段备份失败绝不能触发 C")
        self.assertEqual(hs_calls, 0)
        self.assertNotIn("[PASS]", out)
        self.assertIn("probe-rs reset 后重跑", out)

    def test_b_restore_pending_never_enters_hs(self):
        # 十审 P1 核心：B 写入已发生但恢复未执行 —— 触发 C 会重读并覆盖 s_bak
        modes = {4: {"g_sd_restore_rc": 0xFFFFFFFF,
                     "g_sd_restore_read_rc": 0xFFFFFFFF,
                     "g_sd_restore_mis": 0xFFFFFFFF, "g_sd_step": 7}}
        rc, out, trig, hs_calls = self._run(True, modes)
        self.assertEqual(rc, 1)
        self.assertEqual(trig, [1, 4])
        self.assertEqual(hs_calls, 0, "trigger(5) 调用次数必须为 0")
        self.assertNotIn("[PASS]", out)
        self.assertIn("不得复位", out)
        self.assertIn("s_bak", out)

    def test_b_restore_pending_without_hs_never_pass(self):
        # 十审 P1：不带 --hs 时，B 未完成也不得落到最终判定打印 [PASS]
        modes = {4: {"g_sd_restore_rc": 0xFFFFFFFF,
                     "g_sd_restore_read_rc": 0xFFFFFFFF,
                     "g_sd_restore_mis": 0xFFFFFFFF, "g_sd_step": 7}}
        rc, out, trig, hs_calls = self._run(False, modes)
        self.assertEqual(rc, 1)
        self.assertEqual(trig, [1, 4])
        self.assertEqual(hs_calls, 0)
        self.assertNotIn("[PASS]", out)

    def test_b_restore_failed_exits_4(self):
        modes = {4: {"g_sd_restore_read_rc": 1, "g_sd_restore_mis": 0}}
        rc, out, trig, hs_calls = self._run(True, modes)
        self.assertEqual(rc, 4)
        self.assertEqual(trig, [1, 4])
        self.assertEqual(hs_calls, 0)
        self.assertNotIn("[PASS]", out)

    def test_b_data_sentinel_exits_1_with_hs(self):
        # 十一审 P2：bv==1 第三条内部分支 —— bak_rc=0、恢复三项正常，
        # 仅 g_sd_dma_mis 仍为 0xFFFFFFFF 未完成哨兵 ⇒ 必须 rc=1 立即退出
        modes = {4: {"g_sd_dma_mis": 0xFFFFFFFF, "g_sd_step": 8}}
        rc, out, trig, hs_calls = self._run(True, modes)
        self.assertEqual(rc, 1)
        self.assertEqual(trig, [1, 4])
        self.assertEqual(hs_calls, 0, "trigger(5) 调用次数必须为 0")
        self.assertNotIn("[PASS]", out)
        self.assertIn("不得复位", out)
        self.assertIn("s_bak", out)

    def test_b_unknown_backup_forbids_reset_with_hs(self):
        modes = {4: {"g_sd_bak_rc": 0xFFFFFFFF, "g_sd_step": 0xFFFFFFFF,
                     "g_sd_mis1": 0xFFFFFFFF, "g_sd_mis2": 0xFFFFFFFF}}
        rc, out, trig, hs_calls = self._run(True, modes)
        self.assertEqual(rc, 1)
        self.assertEqual(trig, [1, 4])
        self.assertEqual(hs_calls, 0)
        self.assertIn("不得复位", out)
        self.assertNotIn("probe-rs reset 后重跑", out)

    def test_b_ok_enters_hs_and_passes(self):
        rc, out, trig, hs_calls = self._run(True)
        self.assertEqual(rc, 0)
        self.assertEqual(trig, [1, 4, 5], "B 阶段全部通过才允许进入 C")
        self.assertEqual(hs_calls, 1)
        self.assertIn("[PASS]", out)

    def test_a_single_sector_mismatch_blocks_all(self):
        rc, out, trig, hs_calls = self._run(True, {1: {"g_sd_mis1": 7}})
        self.assertEqual(rc, 2)
        self.assertEqual(trig, [1])
        self.assertEqual(hs_calls, 0)
        self.assertIn("单扇区 7 / 8 扇区 0", out)

    def test_sd_check_timeout_prints_safe_advice(self):
        FAKE.reset(hang_state=True)
        buf = io.StringIO()
        sleep0 = time.sleep
        time.sleep = lambda s: None
        try:
            with contextlib.redirect_stdout(buf):
                rc = C.run_once()
        finally:
            time.sleep = sleep0
        out = buf.getvalue()
        self.assertEqual(rc, 1)
        self.assertIn("15 秒内没跑完", out)
        self.assertIn("不得复位", out)
        self.assertIn("s_bak", out)
        self.assertNotIn("[PASS]", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
