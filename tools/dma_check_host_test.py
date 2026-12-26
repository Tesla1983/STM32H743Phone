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

    def test_parse_args(self):
        self.assertIs(D.parse_args([]), False)
        self.assertIs(D.parse_args(["--legacy-cache"]), True)
        self.assertIsNone(D.parse_args(["--bogus"]))
        self.assertIsNone(D.parse_args(["--legacy-cache", "--bogus"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
