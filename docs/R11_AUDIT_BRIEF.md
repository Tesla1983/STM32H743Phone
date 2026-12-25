# R11 审计摘要（一页）— R11-04 / R11-05 + 后续修复（2026-12-20，三轮）

> 给远程 AI 审计团队的**可复核结论页**。细节见 `docs/ESP32_RADIO_BT_FILE_PLAN.md` §9.5、
> `docs/IMPROVEMENT_BACKLOG.md` R11-04/R11-05/R12-01/R12-02、
> `firmware/esp32_uplink/README.md`（WiFi 凭据与「等待天气」排查）。
> **结论口径**：R11-04 ✅ 闭环；R11-05 的**卡死/坏块判死已修**（一轮），**残留 OPEN_TO 已定位 + 固件自动自愈**
> （二轮）；R12-01 天气卡片「等待天气」根因（ESP32 占位 WiFi 凭据）✅ 修复；
> R12-02 桌面 4° 度符号位置 ✅ 微调并上板。所有数字为上板实测（可复跑命令在文末）。

## 版本坐标（审计对象）

| 项 | 值 |
|---|---|
| 上轮 commit（已推） | `fa6bd64`（R11-04/R11-05 一轮）、`3fec958`（本文件初版）、`c87c774`（R11-05 二轮 + 自愈） |
| 本轮 commit（已推） | `6bc99b5`（ESP32 WiFi 凭据 / 天气「等待天气」）、`f82c6b9`（4° 度符号 + 参考哈希） |
| STM32 固件 | `build/ymgui-h743.bin` sha256 `acaa8717430aa39046b14d032cb17cb2c1cba350a8c3e4ecd6af99718d69ff02`（1,736,864 B，FLASH 82.82%，heap0 37,112 B） |
| STM32 ELF | sha256 `54683da018f289e7ebcc22c2139947b976c7bd0aaf113974f037f5d686084931` |
| ESP32 固件 | `firmware/esp32_uplink/build/esp32_com8_wifi.bin`（1,325,616 B；本地用不入库的 `sdkconfig.defaults.local` 真实凭据构建并已重烧；含构建时间不入库，哈希不作 CI 比对基线；CI 的 `esp32-build` 用占位凭据仅验证可编译/预算） |
| 板上一致性 | 2026-12-25 双端复核并重烧：STM32 向量表 `0x08000004=0x08000441` 与当前 ELF 一致，`ci/check_firmware_hash.py` 2/2 PASS；ESP32 已重烧（COM7，`Hash of data verified`） |
| CI（Firmware build & reproducibility） | `50599503666`（c87c774）、`50603317914`（6bc99b5）、`50604999148`（f82c6b9）均 **success** |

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

## 三、R11 之后的修复（2026-12-20，R12）

### 3.1 R12-01 天气卡片一直「等待天气」→ ESP32 编进占位 WiFi 凭据（✅ 闭环，commit `6bc99b5`）

- **现象**：桌面天气卡片固定显示「等待天气」，时间未同步。
- **定位（实测证据）**：
  - ESP32 日志：开机扫描可见 `ChinaNet-RdU7`（ch=4、rssi=-60），但 `目标 SSID = "YOUR_WIFI_SSID"`；
    每 8 s `连接断开: reason=201 | NO_AP_FOUND`（已重连 780+ 次）；
    每次 `$?WEA` 都回 `收到天气请求，但 WiFi 未连接 → 不受理`。
  - STM32 侧 SWD：`g_cmd_tx=78 / g_cmd_rx=48`（命令通道正常），但 `g_net_wd_pkts=0`、
    `g_net_dt_pkts=0`、`g_net_code=-1` ⇒ 对端没联网，`$WD/$DT` 从未产生；不是 STM32 UI/解析 bug。
- **根因**：`sdkconfig` 是 gitignore 的生成物，某次重建后只按 `sdkconfig.defaults` 生成，
  WiFi SSID/密码为占位符 `YOUR_WIFI_SSID` / `YOUR_WIFI_PASSWORD`，构建无任何报错。
- **修法**：
  - 真实凭据放本地私有的 `firmware/esp32_uplink/sdkconfig.defaults.local`（已被 `.gitignore` 忽略）；
  - `tools/build.sh` / `tools/flash.sh` 自动设
    `SDKCONFIG_DEFAULTS="sdkconfig.defaults;sdkconfig.defaults.local"`（`cygpath -m` 转原生 Windows 路径）；
    `sdkconfig` 仍为占位凭据则自动挪到 `sdkconfig.old` 重新生成；
  - 构建产物 `build/config/sdkconfig.h` 仍是 `YOUR_WIFI_SSID` ⇒ **脚本退出码 2** 并打印原因；
  - 同步 `firmware/esp32_uplink/README.md`、`sdkconfig.defaults` 注释（含「等待天气」排查入口）。
- **验证**：重烧 COM7 后 4.7 s 连上 `ChinaNet-RdU7`（IP 192.168.1.5），NTP 校时成功，
  推送「柳州 4.6℃ 晴 / 高 11℃ / 低 3℃ / 湿度 67%」；
  STM32：`g_net_dt_pkts 0→3→21`、`g_net_wd_pkts 0→1→4`、`g_net_code=0`、`g_city_ok=3`、`g_spi_heal_n=0`；
  抓屏确认卡片真实数据。

### 3.2 R12-02 桌面天气卡片 `4°` 度符号位置微调（✅ 上板，commit `f82c6b9`）

- **问题**：`°`（U+00B0）不在 ASCII 字模内，`PhoneUI_draw_text` 用 16px `YMGUI_Font_Default`
  按 `(行高-16)/2` 垂直居中；display 大字模（66px 行高）下圆圈落在数字腰部
  （板上实测：大「4」墨迹 y 181..218，圆圈 y 194..197，水平墨迹间距 3px）。
- **修法（`third_party/YMGUI/project_Demo/phone_shell/phone_ui.c`）**：非 ASCII 回退字形里
  `cp==0xB0 && large==1` 时 `fy-=9 / fx-=1` ⇒ 圆圈 y 185..188（数字顶下 4px）、与数字墨迹间距 2px；
  其它字号（底部「高 11° 低 3°」）与其它非 ASCII 字形不动；天气 App 大温度同步受益。
- **宿主预览开关**：`host_check/host_board_stub.c` 加 `HOST_WX_PREVIEW=1`（默认不设 = 原空态，
  CI 的 13 张确定性截图不受影响）——改 UI 先宿主渲染审核、再上板。
- **验证**：宿主 `ci_check_host.sh`：`selftest OK`、13/13 raw565 两遍逐字节一致；probe-rs 烧录 +
  复位：`g_fault=0 / g_shell_rc=0`、SPI healthy、heal 0；板上抓屏：时间 17:00、12月20日 星期日、
  柳州市 更新 16:59、`4°` 圆圈位于数字右上角、晴 高 11° 低 3°。参考哈希随之更新（规则 a）。

### 3.3 板上状态复核（2026-12-25 18:41，复烧 `acaa8717` 后）

复核前发现板上内核被 SWD 停在 halt（`DHCSR=0x00010001`、`g_loop_count` 不涨），且 Flash 向量表
`0x08000004=0x08000ea5` 与当前参考 ELF（`0x08000441`）不一致 ⇒ 板上跑的并非当前参考固件。
重新 `probe-rs download` + `reset` 后实测：

| 项 | 读数 | 判定 |
|---|---|---|
| 启动 | `g_boot_magic=0x594D4731`、`g_fault=0`、`g_shell_rc=0`、`g_loop_count` 持续涨（74 拍/s） | ✅ |
| 链路 | `g_spi_healthy=1`、`g_spi_heal_n=0`、`g_spi_tx_n` 涨、`g_cmd_tx/g_cmd_rx` 均涨 | ✅ |
| 时间/天气 | NTP `g_net_epoch=1798195280`（2026-12-25 18:41:20）、`g_net_dt_pkts`、`g_net_wd_pkts` 在涨、`g_net_code=1`、`g_net_temp_x10=91`、`g_city_ok=3` | ✅ |
| 屏幕抓拍 | `18:41` / `12月25日 星期五` / `柳州市 9° 多云 高 13° 低 8°`，`9°` 圆圈在数字右上角 | ✅ |

## 四、回归证据（可复跑）

`bash host_check/ci_check_host.sh`（`phone_shell selftest: OK`，13/13 两遍逐字节同，最新 3.2 后复跑通过）；
`ci/check_build_inputs.py` 2/2；`ci/check_size_budget.py stm32 build/ymgui-h743.elf build/ymgui-h743.bin`
PASS（FLASH 82.82%）；`ci/check_firmware_hash.py build ci/firmware_reference.sha256` 2/2（`acaa8717… / 54683da0…`）。

**诊断工具**：`tools/r11_open_freeze_probe.py`（离线复现器）、`tools/r11_bt_open_stress.py`（含新对账量
`cmdTr/txBytes/fb/spierr/heal`）、`tools/r11_bt_session_soak.py`、`tools/r11_wedge_evidence.py`、
`firmware/esp32_uplink/tools/esp_live_log.py`；`firmware/esp32_uplink/tools/build.sh|flash.sh`（凭据叠加/占位闸门）。
**方法论纪律**：先测量后定性；否证即回退；结论只用可数证据。
