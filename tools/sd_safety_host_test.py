#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""SD 数据保护判定的宿主单元测试（无探针/开发板依赖）。

审计 P1（2026-12-27）：恢复失败必须优先于数据失配；恢复/前置失败后必须立即
中止 --repeat 后续轮次（防止重读损坏扇区覆盖 s_bak）；备份失败或 0xFFFFFFFF
未完成哨兵不得判通过。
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
