#!/usr/bin/env python3
"""实时落盘抓 ESP32 日志（monitor.py 是"抓完最后一次写"，抓不到现场）。

为什么需要它（2026-12-19 R11-05 定位）：
  楔死只持续十几秒，而 monitor.py 在 --seconds 走完才写文件 ⇒ 读不到"正在楔死"
  的现场。本工具每收到一块就 append+flush，于是在楔死发生时就能直接 tail。

用法:
    python tools/esp_live_log.py --port COM7 --out /tmp/esp_live.log
    （--no-reset 语义同 monitor.py：不额外发复位脉冲，能保住运行现场）
"""
import argparse
import sys
import time

try:
    import serial
except ImportError:
    sys.exit("需要 pyserial。请用 IDF 自带 python 运行。")

APP_BAUD = 921600


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM7")
    ap.add_argument("--baud", type=int, default=APP_BAUD)
    ap.add_argument("--out", default="/tmp/esp_live.log")
    ap.add_argument("--no-reset", action="store_true",
                    help="不发显式复位脉冲（保住运行现场）")
    args = ap.parse_args()

    try:
        ser = serial.Serial(args.port, args.baud, timeout=0.1)
    except Exception as e:
        print(f"打开 {args.port} 失败: {e}", file=sys.stderr)
        return 1

    if args.no_reset:
        ser.dtr = False
        ser.rts = False
    else:
        ser.dtr = False
        ser.rts = True
        time.sleep(0.15)
        ser.rts = False
        time.sleep(0.05)

    print(f">>> 实时落盘抓 {args.port} → {args.out}（Ctrl-C 结束）", flush=True)
    t0 = time.time()
    total = 0
    with open(args.out, "w", encoding="utf-8") as f:
        try:
            while True:
                chunk = ser.read(8192)
                if not chunk:
                    continue
                piece = chunk.decode("utf-8", errors="replace")
                f.write(piece)
                f.flush()                     # ← 关键：每块都落盘，楔死时 tail 得到
                total += len(piece)
                if int(time.time() - t0) % 30 == 0:
                    print("[%4ds] %d 字节已落盘" % (int(time.time() - t0), total),
                          flush=True)
        except KeyboardInterrupt:
            pass
        finally:
            ser.close()
    print(f"<<< 结束，共 {total} 字节 → {args.out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
