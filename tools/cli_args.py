#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""命令行参数严格解析（纯函数、无探针/硬件依赖，供宿主单测直接导入）。

背景：sd_check.py / sd_dma_check.py 旧写法 `n = int(argv[argv.index("--repeat")+1])`
在 `--repeat 0` / `--repeat -1` 时 for 循环零次执行、fails==0 仍返回 0 —— 验收工具
在"没执行任何测试"时给出 PASS。本模块统一拒绝：
  · --repeat 缺值、非整数、<=0、重复出现；
  · 任何未列入 allowed_switches 的参数（不再静默忽略）。
合法时返回 (repeat_n, used_switches)。
"""
import sys


def parse_repeat_args(argv, allowed_switches=()):
    """解析 argv[1:]（即不含脚本名的参数列表）。

    返回 (n, switches)，n >= 1；参数非法抛 ValueError（消息可直接打印）。
    """
    n = 1
    seen_repeat = False
    switches = set()
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--repeat":
            if seen_repeat:
                raise ValueError("--repeat 重复出现")
            if i + 1 >= len(argv):
                raise ValueError("--repeat 缺少轮数参数")
            raw = argv[i + 1]
            try:
                v = int(raw)
            except ValueError:
                raise ValueError("--repeat 需要 >=1 的整数，得到 %r" % raw)
            if v < 1:
                raise ValueError("--repeat 必须 >= 1，得到 %d" % v)
            n = v
            seen_repeat = True
            i += 2
            continue
        if a in allowed_switches:
            switches.add(a)
            i += 1
            continue
        raise ValueError("未知参数：%s" % a)
    return n, switches


if __name__ == "__main__":
    # 手工自检：python tools/cli_args.py --repeat 3 --hs
    try:
        print(parse_repeat_args(sys.argv[1:], allowed_switches=("--hs",)))
    except ValueError as e:
        print("参数错误：%s" % e)
        sys.exit(1)
