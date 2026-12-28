#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""录音重命名板级往返验收（十六审 / 十七审加固）。

通过固件测试钩子（写 g_rec_scan_req=2）对录音列表第 0 条执行一次**真实**
往返重命名（原名 → REC_RNT.WAV → 原名），覆盖：
    名称收敛 → FatFs f_rename → rec_list_build()（成功返回数量 n>=0）
    → 新下标找回 → 列表恢复原状
逐步结果由固件写回 g_rec_rn_step / g_rec_rn_rc1 / g_rec_rn_rc2 / g_rec_rn_refound。

十七审加固：
  · 扫描完成判据改为固件单调计数 g_rec_scan_done 变化 + g_rec_scan_busy==0，
    去掉固定 400 ms 延时（固件在扫描**之前**就清 g_rec_scan_req，原判据只证明
    "请求被取走"）；
  · 钩子运行状态拒绝码（-93 临时名被占 / -92 临时名查询失败 / -94 正在播放 /
    -95 正在录音）给出明确原因，不干扰录音与播放会话。

用法：python tools/rec_rename_check.py
退出码：0 全过；1 前置/超时/列表异常；2 重命名链路失败（含钩子运行状态拒绝）
"""
import sys
import time

sys.path.insert(0, "tools")
import bench


def rd1(name):
    return bench.rd(name, 1)[0]


def scan(timeout_s=10.0):
    """触发一次真实扫描并等**完成**（g_rec_scan_done 变化 + busy==0）。"""
    before = rd1("g_rec_scan_done")
    bench.wr("g_rec_scan_req", [1])
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        done = rd1("g_rec_scan_done")
        if rd1("g_rec_scan_busy") == 0 and ((done - before) & 0xFFFFFFFF) != 0:
            return dict(rc=rd1("g_rec_scan_rc"), entries=rd1("g_rec_scan_entries"),
                        wav=rd1("g_rec_scan_wav"), n=rd1("g_rec_scan_n"),
                        bad=rd1("g_rec_scan_bad"))
        time.sleep(0.05)
    return None


def main():
    a = rd1("g_loop_count")
    time.sleep(1.0)
    b = rd1("g_loop_count")
    if a == b:
        print("[FAIL] 主循环没在跑（g_loop_count %d 两次不变）" % a)
        return 1

    before = scan()
    if before is None:
        print("[FAIL] 扫描请求超时（g_rec_scan_done 未变化）")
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
        if rd1("g_rec_rn_step") == 2 and rd1("g_rec_scan_busy") == 0:
            break
        time.sleep(0.05)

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
        guard = {
            -98: "扫描失败（rec_list_build<0）",
            -97: "录音列表为空，无法做往返",
            -96: "上一次往返停在临时名 REC_RNT.WAV，请手工改回原名后重试",
            -95: "正在录音/准备/收尾中，钩子拒绝执行（等录音完全停止后再试）",
            -94: "正在播放/暂停录音，钩子拒绝执行（先停止播放）",
            -93: "临时名 REC_RNT.WAV 已被其他录音占用，钩子拒绝执行",
            -92: "临时文件名查询失败（f_stat 非 FR_NO_FILE），请检查存储卡",
        }
        if rc1 in guard:
            print("       ⚠ rc1=%d：%s" % (rc1, guard[rc1]))
        return 2

    print("[PASS] 录音重命名业务链闭环：f_rename → 刷新（正数数量）→ 新下标 → 原名恢复")
    return 0


if __name__ == "__main__":
    sys.exit(main())
