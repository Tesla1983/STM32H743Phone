#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""录音重命名板级往返验收（十六审）。

通过固件测试钩子（写 g_rec_scan_req=2）对录音列表第 0 条执行一次**真实**
往返重命名（原名 → REC_RNT.WAV → 原名），覆盖：
    名称收敛 → FatFs f_rename → rec_list_build()（成功返回数量 n>=0）
    → 新下标找回 → 列表恢复原状
逐步结果由固件写回 g_rec_rn_step / g_rec_rn_rc1 / g_rec_rn_rc2 / g_rec_rn_refound。

用法：python tools/rec_rename_check.py
退出码：0 全过；1 前置/超时/列表异常；2 重命名链路失败
"""
import sys
import time

sys.path.insert(0, "tools")
import bench


def rd1(name):
    return bench.rd(name, 1)[0]


def wait_zero(name, timeout_s=10.0):
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        if rd1(name) == 0:
            return True
        time.sleep(0.1)
    return False


def scan():
    bench.wr("g_rec_scan_req", [1])
    if not wait_zero("g_rec_scan_req"):
        return None
    time.sleep(0.4)                      # 主循环同步扫完 12 条再读结果
    return dict(rc=rd1("g_rec_scan_rc"), entries=rd1("g_rec_scan_entries"),
                wav=rd1("g_rec_scan_wav"), n=rd1("g_rec_scan_n"),
                bad=rd1("g_rec_scan_bad"))


def main():
    a = rd1("g_loop_count")
    time.sleep(1.0)
    b = rd1("g_loop_count")
    if a == b:
        print("[FAIL] 主循环没在跑（g_loop_count %d 两次不变）" % a)
        return 1

    before = scan()
    if before is None:
        print("[FAIL] 扫描请求超时（g_rec_scan_req 未清 0）")
        return 1
    print("重命名前扫描：rc=%d entries=%d wav=%d n=%d bad=%d"
          % (before["rc"], before["entries"], before["wav"],
             before["n"], before["bad"]))
    if before["rc"] != 0 or before["n"] == 0:
        print("[FAIL] 录音列表为空或扫描失败，无法做重命名往返")
        return 1

    # 清结果并触发往返（写 2）
    bench.wr("g_rec_rn_step", [0])
    bench.wr("g_rec_rn_rc1", [-99])
    bench.wr("g_rec_rn_rc2", [-99])
    bench.wr("g_rec_rn_refound", [0])
    bench.wr("g_rec_scan_req", [2])

    t0 = time.time()
    while time.time() - t0 < 20.0:
        if rd1("g_rec_rn_step") == 2:
            break
        time.sleep(0.1)

    step = rd1("g_rec_rn_step")
    rc1 = rd1("g_rec_rn_rc1")
    rc2 = rd1("g_rec_rn_rc2")
    refound = rd1("g_rec_rn_refound")
    if rc1 >= 0x80000000:
        rc1 -= 0x100000000
    if rc2 >= 0x80000000:
        rc2 -= 0x100000000
    print("重命名往返：step=%d rc1=%d rc2=%d refound=%d"
          % (step, rc1, rc2, refound))

    after = scan()
    if after is None:
        print("[FAIL] 重命名后扫描超时")
        return 1
    print("重命名后扫描：rc=%d entries=%d wav=%d n=%d bad=%d"
          % (after["rc"], after["entries"], after["wav"],
             after["n"], after["bad"]))

    ok = (step == 2 and rc1 >= 0 and rc2 >= 0 and refound == 2
          and after["rc"] == 0 and after["n"] == before["n"]
          and after["entries"] == before["entries"])
    if not ok:
        print("[FAIL] 重命名链路未闭环（需 step=2、rc1/rc2>=0、refound=2、列表恢复）")
        if rc1 == -96:
            print("       ⚠ 上一次往返停在临时名 REC_RNT.WAV，请手工改回原名后重试")
        return 2

    print("[PASS] 录音重命名业务链闭环：f_rename → 刷新（正数数量）→ 新下标 → 原名恢复")
    return 0


if __name__ == "__main__":
    sys.exit(main())
