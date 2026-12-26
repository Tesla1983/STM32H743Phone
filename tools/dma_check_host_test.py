#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""DMA 一致性台架判定逻辑的宿主单元测试（无需开发板 / 探针）。

覆盖 tools/dma_check.py 的纯函数 judge() / parse_args()：
  · 默认 R16 验收（严格模式）：①/②/③ 全 0 才返回 0；② 任何非零（1/17/64）
    必须返回 2 且打印 [FAIL]，防止缓存一致性回归被误判通过；
  · 方向① 失败返回 4、方向③ 失败返回 3；
  · --legacy-cache 历史对照：②=0 返回 2 [FAIL]，② 非零返回 2 [HIST]；
  · 未知参数返回 None（main 据此返回 1）。

用法：
    python tools/dma_check_host_test.py
    # 或由 host_check/ci_check_host.sh 自动调用
"""
import sys
import unittest

sys.path.insert(0, "tools")
import dma_check as D


class TestDmaVerdict(unittest.TestCase):
    WORDS = D.WORDS

    def test_default_expectation_is_zero(self):
        self.assertEqual(D.EXPECT_B, 0, "R16 默认验收必须要求 ②=0")
        self.assertEqual(self.WORDS, 64)

    def test_default_pass_only_all_zero(self):
        rc, lines = D.judge(0, 0, 0, False)
        self.assertEqual(rc, 0)
        self.assertTrue(any("[PASS]" in l for l in lines))

    def test_default_rejects_any_b_mismatch(self):
        # 0、1、17、64 中的非零值全部必须判失败（含部分失配）
        for b in (1, 17, self.WORDS):
            rc, lines = D.judge(0, b, 0, False)
            self.assertEqual(rc, 2, "b_mis=%d 不得返回 0" % b)
            self.assertTrue(any("[FAIL]" in l for l in lines), "b_mis=%d 必须 FAIL" % b)
            self.assertFalse(any("[PASS]" in l for l in lines), "b_mis=%d 不得打印 PASS" % b)

    def test_direction_a_and_c_failures(self):
        rc, lines = D.judge(1, 0, 0, False)
        self.assertEqual(rc, 4)
        self.assertTrue(any("[FAIL]" in l for l in lines))
        rc, lines = D.judge(0, 0, 3, False)
        self.assertEqual(rc, 3)
        self.assertTrue(any("[FAIL]" in l for l in lines))
        # ①/③ 优先于 ② 判定
        self.assertEqual(D.judge(1, 64, 0, False)[0], 4)
        self.assertEqual(D.judge(0, 64, 3, False)[0], 3)

    def test_legacy_mode_never_passes(self):
        rc, lines = D.judge(0, 0, 0, True)
        self.assertEqual(rc, 2)
        self.assertTrue(any("[FAIL]" in l for l in lines))
        for b in (1, 17, self.WORDS):
            rc, lines = D.judge(0, b, 0, True)
            self.assertEqual(rc, 2)
            self.assertTrue(any("[HIST]" in l for l in lines))
            self.assertFalse(any("[PASS]" in l for l in lines))

    def test_dcache_gate_requires_independent_read(self):
        """审计 P2：SCB->CCR 独立读取失败（None）必须判失败，不得退化为只信固件自报。"""
        self.assertEqual(D.dcache_gate(1, 1)[0], 0)
        rc, lines = D.dcache_gate(1, None)
        self.assertEqual(rc, 1, "CCR 读取失败不得通过")
        self.assertTrue(any("[FAIL]" in l and "未完成" in l for l in lines))
        self.assertEqual(D.dcache_gate(1, 0)[0], 1)
        self.assertEqual(D.dcache_gate(0, 1)[0], 1)
        self.assertEqual(D.dcache_gate(0, None)[0], 1)

    def test_forcewt_read_failure_reported(self):
        """审计 P2：SCB->CACR 读取失败仅 WARN（非通过条件），但须声明交叉检查未完成。"""
        self.assertEqual(D.forcewt_note(1), D.forcewt_note(1))
        warn_none = "\n".join(D.forcewt_note(None))
        self.assertIn("[WARN]", warn_none)
        self.assertIn("交叉检查未完成", warn_none)
        self.assertIn("[WARN]", "\n".join(D.forcewt_note(0)))
        ok_lines = "\n".join(D.forcewt_note(1))
        self.assertNotIn("[WARN]", ok_lines)

    def test_parse_args(self):
        self.assertIs(D.parse_args([]), False)
        self.assertIs(D.parse_args(["--legacy-cache"]), True)
        self.assertIsNone(D.parse_args(["--bogus"]))
        self.assertIsNone(D.parse_args(["--legacy-cache", "--bogus"]))

    def test_repeat_run_stale_result_never_passes(self):
        """审计 P1：第一轮成功、第二轮某个 DMA 用例传输失败时，绝不沿用第一轮 0 失配。"""
        # 第一轮：三用例全 0、case=2、HAL 返回码全 0 ⇒ PASS
        rc1, _ = D.judge(0, 0, 0, False, case=2, init_rc=0, xfer_rc=0, poll_rc=0)
        self.assertEqual(rc1, 0)

        # 第二轮：B 用例传输失败，导致 g_dma_case=3、xfer_rc!=0，
        # 且 B/C 的 mismatch 保持 0xFFFFFFFF 未完成哨兵；旧值 0 不得被沿用
        rc2, lines2 = D.judge(0, 0xFFFFFFFF, 0xFFFFFFFF, False,
                              case=3, init_rc=0, xfer_rc=1, poll_rc=0)
        self.assertEqual(rc2, 1, "第二轮传输失败不得返回 0")
        self.assertTrue(any("[FAIL]" in l for l in lines2))
        self.assertFalse(any("[PASS]" in l for l in lines2))

        # 极端情形：固件忘了重置 mismatch，第二轮 B 仍是上一轮的 0，
        # 但 case=3 / xfer_rc!=0 仍必须让本轮失败
        rc3, lines3 = D.judge(0, 0, 0, False,
                              case=3, init_rc=0, xfer_rc=1, poll_rc=0)
        self.assertEqual(rc3, 1, "case=3 时即便 mismatch 残留为 0 也必须失败")
        self.assertFalse(any("[PASS]" in l for l in lines3))

    def test_hal_rc_and_sentinel_always_fail(self):
        """任何 HAL 返回码非零、case 非 2、或 0xFFFFFFFF 哨兵，都返回 1。"""
        for kwargs in (
            dict(case=1, init_rc=1),
            dict(case=2, init_rc=0, xfer_rc=1, poll_rc=0),
            dict(case=2, init_rc=0, xfer_rc=0, poll_rc=1),
            dict(case=0),
            dict(a_mis=0xFFFFFFFF),
        ):
            args = dict(a_mis=0, b_mis=0, c_mis=0, legacy=False)
            args.update(kwargs)
            rc, lines = D.judge(**args)
            self.assertEqual(rc, 1, "异常状态 %s 必须返回 1" % kwargs)
            self.assertTrue(any("[FAIL]" in l for l in lines))


if __name__ == "__main__":
    unittest.main(verbosity=2)
