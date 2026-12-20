# R11 审计摘要（一页）— R11-04 / R11-05（2026-12-20，二轮定稿）

> 给远程 AI 审计团队的**可复核结论页**。细节见 `docs/ESP32_RADIO_BT_FILE_PLAN.md` §9.5、
> `docs/IMPROVEMENT_BACKLOG.md` R11-04/R11-05。
> **结论口径**：R11-04 ✅ 闭环；R11-05 的**卡死/坏块判死已修**（一轮），**残留 OPEN_TO 已定位 + 固件自动自愈**
> （二轮）。所有数字为上板实测（可复跑命令在文末）。

## 版本坐标（审计对象）

| 项 | 值 |
|---|---|
| 上轮 commit（已推） | `fa6bd64`（R11-04/R11-05 一轮修复）、`3fec958`（本文件初版） |
| 本轮 commit | 见仓库 `HEAD`（提交信息：`fix(reliability): R11-05 命令通道 9 字节截断冻结 —— 取证 + 自动自愈`） |
| STM32 固件 | `build/ymgui-h743.bin` sha256 `c98830e9c10974801537bebc902d470000dd8740f0fbf9741f01533d07d45197`（1,736,832 B，FLASH 82.82%） |
| STM32 ELF | sha256 `6520c03bc12b9052ba50cee2058a77b409282e7953bac48a25062daa55bc4277` |
| ESP32 固件 | `firmware/esp32_uplink/build/esp32_com8_wifi.bin`（1,325,616 B，ESP-IDF v6.1；本轮给 `spi_link.c` 加了板端采样量） |
| 板上一致性 | STM32/ESP32 均已重新烧录；`ci/check_firmware_hash.py` 2/2 |

## 一、R11-04 — D2 SRAM 跨复位未清零：**✅ 闭环（一轮）**

`board_init_memory` 清 D2 段前先开 `AHB2ENR` 的 D2SRAM1/2/3 时钟 + 读回同步 + `dsb` 再清零；
实测复位后 `.bss_sram2` 首字 `0xA5A5A5A5 → 0`、冷启动坏块计数全 0、宿主自检 0 失败。

## 二、R11-05 — 会话卡死 / 重开 OPEN 超时

### 2.1 一轮已修（确定性归零）

| # | 真因 | 修法（`src/bt_recv.c`） |
|---|---|---|
| ① | 发起相位 4 s×3 重发太慢，命令通道有损 ⇒ 连丢 3 条即 `OPEN_TO` | `OPEN_RESEND_MS=300` 自愈重发 + `OPEN_PHASE_MAX_MS=12000` 总时长封顶 |
| ② | GET 超时被计入 `s_retry` 判死预算 ⇒ 2.7 s 停顿误判 `BADSEQ` | GET 超时只重发不累加；真断链交 `STALL_MS=12000` |
| ③ | 会话收尾 `ABORT` 只发 1 遍（丢 5/52） | `fail()`/`finish_ok()`/`bt_recv_abort()` 统一 `ABORT_N=3` 连发 |

**效果**：修前 40 轮定向压力复现 BADSEQ；修后 60 轮 = 48 正常 / 0 卡死 / 0 BADSEQ / 8 OPEN_TO / 4 部分收；
40 轮 soak 全绿。**卡死与 BADSEQ 归零**。

### 2.2 二轮：残留 `OPEN_TO` 的根因段定位（**新证据，推翻旧收敛点**）

旧结论（一轮）说"响应字节没到 MISO"——二轮板端采样证明**是从机只收到前 9 个字节**：

| 侧 | 冻结窗实读（`tools/r11_open_freeze_probe.py` 复现；1~35 轮命中） |
|---|---|
| ESP32 | 全部事务 `rcv_bits=512`（`无命令满` 每 512 笔采样 +512）；`收下命令` 每 8~10 s 只 +1；`出站剩余 0`、`有货` 冻结；`s_ring` 解码：每笔命令**只有前 6 个载荷字节**（4 位序号时 `"#2542$"`）；把 `g_cmd_seq` 写 12340 复验 5 位序号 ⇒ 收到 `"#12341"`（**无 `$`**）⇒ **截断在事务第 9 字节（72 bit）**，是字节位次截断 |
| STM32 | 取证量 `g_spi_dbg_*`（只在带命令事务刷新）：`g_spi_dbg_tx[64]` = **完整帧**（实读 `01 19 00 "#2542$?WEA,101270101*75\r\n"`）；`HAL_SPI_TransmitReceive` 返回 `HAL_OK`、`ErrorCode=0`、`TxXferCount=RxXferCount=0`、`SPI1->SR=0x10002`（与健康态相同）、`g_spi_err=0`、`g_cmd_fb_n` 不涨、`g_spi_cmd_tr_n` 照涨 |
| 同时刻反方向 | `rx[0]=0x02` 存活位照收（`aliveTx` 涨）⇒ ESP32→STM32 正常 |

⇒ **故障段 = 「STM32 TX FIFO → 线 → ESP32 从机 RX」**（再往下需逻辑分析仪）。
冻结时长数秒~275 s 不等；改 SPI1 分频（重走 `HAL_SPI_Init`）**不能恢复**；
`g_spi_sim_dead=1` 做一次「静默 → 探测 → 恢复」可恢复（完整帧重现）。

### 2.3 二轮修法：固件自动自愈（`src/spi_link.c`）

- **判据**：自上次收到任意 rx 字节（`g_spi_rx_bytes` 变化）以来，`g_spi_cmd_tr_n` ≥ +3 笔**且**
  静默 ≥1500 ms，且链路仍判 healthy（`g_spi_sim_dead=0`）。
- **动作**：`g_spi_heal_n++` → `spi_link_mark_dead()`（清命令环、healthy=0 ⇒ 期内命令走 UART8 回退，
  双向实测可用）→ **静默 2500 ms 不发任何 SPI 事务** → 原降级探测（100 ms/笔），连续 3 笔存活位恢复 SPI。
- **状态量**：`g_spi_heal_n` + 4 个静态量，全部 `__attribute__((section(".bss_sram2")))`。
- **⚠ heap0 红线（本轮实测踩中）**：DTCM `.bss` 与 heap0 同块内存；仅 +104 B 诊断量到 DTCM `.bss`
  ⇒ `_heap0_start` 后移 104 B ⇒ `build_ui()` 拿 NULL 写穿 ⇒ 开机 HardFault
  （`kind=1, CFSR=0x10400, HFSR=0x40000000 FORCED, g_shell_rc=99, g_loop_count=0`）。
  ⇒ 新增诊断/取证量一律放 `.bss_sram2`。

### 2.4 二轮验证

- 强制触发（probe，自愈固件）：heal 计数上涨（1→5），每次静默窗对应 ESP32 日志
  `SPI 主机静默 >1s → 帧输出切回 UART0 回退` + `恢复活动 → 切回 SPI`；窗内命令经 UART8 回退仍推进，
  静默后会话能继续收完（`文件收全`）。
- 自然压力 `r11_bt_open_stress.py --rounds 60 --wait 12`：60 轮 = 正常 58 / 卡死 0 / OPEN_TO 0 / 其它 2（第 35、51 轮——冻结窗内会话被切在 27/50 块）；两段自然冻结窗（34–35、50–51 轮）均被自愈截断（`heal` +2~+3、`deg/rec` +2、`fb` 回退 23/31/32 帧、该轮会话照常/下一轮恢复 50 块全绿），**未再出现 OPEN_TO 连轮**（无自愈固件时同类冻结 = stress9 连续 6 轮 OPEN_TO/275 s）。
- 一轮被否证的 4 条假设（A 通道切换漏翻 / B 响应双发 / C ABORT 丢失 / D SWD 干扰）保留为历史；
  新证据解释：失败窗里从机没解析出命令（9 字节截断），所以那些路径"没触发"。

## 三、回归证据（可复跑）

`bash host_check/ci_check_host.sh`（`phone_shell selftest: OK`，13/13 两遍逐字节同）；
`ci/check_build_inputs.py` 2/2；`ci/check_size_budget.py stm32 ...` PASS（FLASH 82.82%）；
`ci/check_firmware_hash.py build ci/firmware_reference.sha256` 2/2。

**诊断工具**：`tools/r11_open_freeze_probe.py`（离线复现器）、`tools/r11_bt_open_stress.py`（含新对账量
`cmdTr/txBytes/fb/spierr/heal`）、`tools/r11_bt_session_soak.py`、`tools/r11_wedge_evidence.py`、
`firmware/esp32_uplink/tools/esp_live_log.py`。
**方法论纪律**：先测量后定性；否证即回退；结论只用可数证据。
