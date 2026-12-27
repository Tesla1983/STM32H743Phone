#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""SD 验收脚本 --repeat 严格参数解析的宿主单元测试（无需开发板/探针）。

审计 P2（2026-12-27）：旧实现 `--repeat 0` / `--repeat -1` 会零轮执行却返回 0。
覆盖 tools/cli_args.parse_repeat_args：
  合法：默认 n=1；--repeat 1/5；--repeat 5 --hs；--hs（允许开关时）；
  非法：0、-1、abc、缺值、重复 --repeat、未知参数、不允许位置的开关。
"""
import sys
import unittest

sys.path.insert(0, "tools")
import cli_args as C


class TestRepeatArgs(unittest.TestCase):
    def test_default(self):
        n, sw = C.parse_repeat_args([])
        self.assertEqual(n, 1)
        self.assertEqual(sw, set())

    def test_repeat_valid(self):
        self.assertEqual(C.parse_repeat_args(["--repeat", "1"])[0], 1)
        self.assertEqual(C.parse_repeat_args(["--repeat", "5"])[0], 5)
        n, sw = C.parse_repeat_args(["--repeat", "3", "--hs"], allowed_switches=("--hs",))
        self.assertEqual(n, 3)
        self.assertEqual(sw, {"--hs"})

    def test_repeat_must_be_positive_int(self):
        for bad in ("0", "-1", "-5", "abc", "1.5", ""):
            with self.assertRaises(ValueError, msg="--repeat %r 必须被拒绝" % bad):
                C.parse_repeat_args(["--repeat", bad])

    def test_missing_value_and_duplicate(self):
        with self.assertRaises(ValueError):
            C.parse_repeat_args(["--repeat"])
        with self.assertRaises(ValueError):
            C.parse_repeat_args(["--repeat", "2", "--repeat", "3"])

    def test_unknown_args_rejected(self):
        with self.assertRaises(ValueError):
            C.parse_repeat_args(["--bogus"])
        with self.assertRaises(ValueError):
            C.parse_repeat_args(["--hs"])  # 未列入 allowed_switches
        with self.assertRaises(ValueError):
            C.parse_repeat_args(["5"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
