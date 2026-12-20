# R11 审计摘要（一页）— R11-04 / R11-05 排查结论（2026-12-20）

> 给远程 AI 审计团队的**可复核结论页**。细节见 `docs/ESP32_RADIO_BT_FILE_PLAN.md` §9、
> `docs/IMPROVEMENT_BACKLOG.md` R11-04/R11-05。
> **结论口径**：R11-04 已闭环；R11-05 的**卡死/坏块判死已修**，**残留 OPEN_TO 未闭环**（已排除 4 条假设，
> 收敛到"响应字节未到 MISO"段）。下文所有数字均为上板实测，不引用推测。

## 版本坐标（审计对象）

| 项 | 值 |
|---|---|
| commit（已推 origin/main） | `fa6bd64`（`fix(reliability): R11-04 D2 SRAM 跨复位残留 + R11-05 会话卡死/BADSEQ`） |
| STM32 固件 | `build/ymgui-h743.bin` sha256 `48d61c9d8593c73c27c06f83e4e43ed16d9ee608a7b8a4d11abdf1569c8cb20d`（1,736,376 B，FLASH 82.80%） |
| STM32 ELF | sha256 `45ce2dac62bc2fc8ef448b87e6925096e43ba7296ee3745f5b4548142c0a7ddf` |
| ESP32 固件 | `firmware/esp32_uplink/build/esp32_com8_wifi.bin`（ESP-IDF v6.1，app 分区余 37%） |
| 板上一致性 | `tools/verify_board_image.py --sampled 4096`：5 段全一致；`ci/check_firmware_hash.py` 2/2 |

## 一、R11-04 — D2 SRAM 跨复位未清零：**✅ 闭环**

- **根因**：`board_init_memory` 清 D2 段时 `RCC->AHB2ENR` 的 D2SRAM1/2/3 时钟位（bit29/30/31）恒 0
  （原 `SystemInit` 里那段被 `#if defined(DATA_IN_D2_SRAM)` 关掉，且全工程无其它使能点）
  ⇒ 清零写入**不可靠落到物理 SRAM**（CPU/volatile 回读为 0，但物理存储仍是旧值 ⇒ SWD 读到残留）。
- **修法**：`src/board_startup.c` 在 `board_init_memory` 开头先 `RCC->AHB2ENR |= (1<<29)|(1<<30)|(1<<31)`
  + 读回同步 + `dsb`，再清零。
- **验证**：复位后 SWD 直读 `.bss_sram2` 首字 `0xA5A5A5A5 → 0x00000000`；
  冷启动 `g_bd_bad_total / g_bt_crc_bad / g_bt_bad_hist / g_bd_bad_ring_err` 全 0；
  宿主自检 0 失败、BT 回归无退化。

## 二、R11-05 — 会话卡死 / 重开 OPEN 超时

### 2.1 已修（上板验证归零）

| # | 真因（实测锁定） | 修法（`src/bt_recv.c`） |
|---|---|---|
| ① | 发起相位重发太慢：原 `OPEN_ACK_MS=4000 × OPEN_TRY_MAX=3`，丢一条发起命令白等 4 s，连丢 3 条 → `OPEN_TO` | `OPEN_RESEND_MS=300` 自愈节奏重发，`OPEN_PHASE_MAX_MS=12000` 总时长封顶 |
| ② | GET 超时被计入判死预算：丢包是常态、重发是自愈，但旧实现 `s_retry++`，~2.7 s 停顿（9 笔 ×300 ms）就撞 `GET_TRY_MAX=8` 误判 `BADSEQ` 杀健康会话 | GET 超时**只重发**、不累加 `s_retry`；真断链交 `STALL_MS=12000` 无进展判据 |
| ③ | `finish_ok()` 的 `ABORT` 只发 1 遍（命令通道 6%~20% 整条丢包）→ 对端残留会话（实测 52 次开启 vs 47 次中止，**5 次丢**） | 收尾/失败统一 `ABORT_N=3` 连发（对端 `bt_file_abort()`/`bt_file_open()` 幂等） |

**效果（干净复验，等待期不碰 SWD）**：修前 40 轮定向压力复现 `BADSEQ`；修后 60 轮 = **48 正常 / 0 卡死 /
0 BADSEQ** / 8 `OPEN_TO` / 4 部分收；60 轮 soak（`--wait 8`）60/60 全绿。**卡死与 BADSEQ 已确定性消除。**

### 2.2 残留 `OPEN_TO`：**未闭环**，连续 4 条假设逐条上板否证

| 假设 | 修法（已上板） | 实测 | 处置 |
|---|---|---|---|
| A. 帧输出卡 UART0 翻不回 SPI | ISR `post_trans_cb` 见事务即翻回 | 日志 `ISR 切回 SPI = 0 次`；OPEN_TO 8/60（修前 3/40） | **否证 → 已回退** |
| B. 响应走错通道 | `$!RS` SPI+UART 双发 | 无改善；`btfrs` 2→4，纯副作用 | **否证 → 已回退** |
| C. ABORT 丢失致残留会话 | `finish_ok()` 改连发 3 遍 | 14 轮仍 5 次 OPEN_TO；此窗 ESP32 `收下命令` 连续涨、无冻结 | **非根因；仅保留加固** |
| D. SWD 轮询干扰（测量假象） | 去掉中途轮询复验 | 干净复验仍复现 | **否证** |

**失败时的"两侧各自健康"（关键排除证据）**：
- STM32：`cmdTx=+45`（≈40 次重发全发出）、`rxb=+0`、`aliveTx=+2967`（主机收到从机存活位）、
  `spi_healthy=1`、`degrade/recover/miss/cmdDrop=0`、`spi_err=0`；
- ESP32 实时日志（COM7，UART0 日志口，不扰 SPI）：`收下命令 453→561` 连续增长、
  `命令区截断=0`、`空事务=0`、`补排失败=0`、会话正常开/停、`截断/超时/重复=0`。
- ⇒ 排除：命令通道、通道切换、SWD 干扰、从机任务冻结、ABORT 丢失、
  0x00 截断（早前假设，`截断/超时/重复恒 0` 已否证）。
- ⇒ **收敛到**："ESP32 出站环/从机 tx buffer → STM32 MISO"这一段。

### 2.3 续作（本轮最后一步，采样闭环 OPEN_TO）

在 ESP32 `spi_link.c` 的 `slave_fill_queue()` 加 **per-transaction 采样**（`tx[0..2]` 的
`data_len`/`has_cmd` 十六进制，环形缓冲 + SWD 可读导出），在失败窗口比对：
**失败事务的 `data_len` 是否非 0 却读到 0**，以及从机 tx buffer 的 `tx[0..2]` 与主机 `rx[0..2]` 是否一致。
判据：同一窗口内 ESP32 `data_len>0` 而 STM32 `dlen==0` ⇒ 物理层/MISO 丢字节；
若 `data_len==0` ⇒ 出站环/补排时机问题。定位后修对应环节。

## 三、回归证据（可复跑）

`bash host_check/ci_check_host.sh`（13/13 两遍逐字节同）；`ci/check_build_inputs.py` 2/2；
`ci/check_size_budget.py stm32 build/ymgui-h743.elf build/ymgui-h743.bin` PASS；
`ci/check_firmware_hash.py build ci/firmware_reference.sha256` 2/2；
`tools/verify_board_image.py build/ymgui-h743.bin --sampled 4096` 5 段一致。

**诊断工具**：`tools/r11_bt_session_soak.py`、`tools/r11_bt_open_stress.py`（含 `--poll`）、
`tools/r11_wedge_evidence.py`、`tools/r11_bt_badbkl_check.py`、`tools/r11_bt_errloc_check.py`、
`firmware/esp32_uplink/tools/esp_live_log.py`。
**方法论纪律**：判"通不通"用 `--snap 0`（传输期不碰 SWD）；否证即回退，不留无效复杂度；
结论只用可数证据（命令笔数、会话开启/中止计数、事务计数）。
