# R11 审计摘要（一页）— R11-04 / R11-05 + 后续修复 + 审计微调（2026-12-26，R16 交付基线）

> 给远程 AI 审计团队的**可复核结论页**。细节见 `docs/ESP32_RADIO_BT_FILE_PLAN.md` §9.5、
> `docs/IMPROVEMENT_BACKLOG.md` R11-04/R11-05/R12-01/R12-02、
> `firmware/esp32_uplink/README.md`（WiFi 凭据与「等待天气」排查）。
> **结论口径**：R11-04 ✅ 闭环；R11-05 的**卡死/坏块判死已修**（一轮），**残留 OPEN_TO 已定位 + 固件自动自愈**
> （二轮）；R12-01 天气卡片「等待天气」根因（ESP32 占位 WiFi 凭据）✅ 修复；
> R12-02 桌面 4° 度符号位置 ✅ 微调并上板；R13（2026-12-25 AI 审计 P1/P2/P3）✅ 已修复；
> R14 归属地重试 + HTTPS 主源 ✅；R15（2026-12-26 远程 AI 审计评估）✅ 除"真实手机 SPP 推文件"外的项均闭环；
> **R16（2026-12-26 交付冻结）：互斥量失败保护 + 文档基线修正 ✅，进入交付冻结阶段（见 3.7）；R16 后以测试工具/文档微调为主，DMA 台架重复运行假通过与 SD 恢复读回验证、未完成分支防复位及测试读写返回码判定均已闭环（2026-12-27 七/八审，见 3.7），SD 验收工具收敛为稳定模块；九审补上备份未知状态防复位与 IDMA 单扇区基线判据，十审修复 B 阶段失败分支未退出并补流程级 Mock 回归；十三审采纳警告清单与资源历史记录建议；十四审修复录音重命名协议/大小写/长度边界与 FatFs 自检 UB，十五审修正 31 字节边界、区分列表刷新失败并补重命名流程 Mock，十六审修复刷新返回值/目录读取错误/播放下标恢复并完成板级真实重命名往返，保持 R16 冻结（维护构建更新）**。
> 运行状态及动态资源数据来自板上实测，固件尺寸与哈希来自构建记录（可复跑命令在文末）。

## 版本坐标（审计对象）

| 项 | 值 |
|---|---|
| 上轮 commit（已推） | `fa6bd64`（R11-04/R11-05 一轮）、`3fec958`（本文件初版）、`c87c774`（R11-05 二轮 + 自愈） |
| 后续 commit（已推） | `6bc99b5`（ESP32 WiFi 凭据 / 天气「等待天气」）、`f82c6b9`（4° 度符号）、`37a91c1` + `ffeb9d7`（审计/基线文档）、`5eeddf1`（R13 审计微调）、`1445eb7`（R14 归属地重试 + HTTPS 主源）、`058d3b4`（R15 审计评估与修复）、`05c90a2`（R16 固件基线）、`b73e3bc`（交付文档冻结，tag `r16-freeze`） |
| STM32 固件 | `build/ymgui-h743.bin` sha256 `c7f4a282bc380a02f4a10172844bc4a9ae47e4578f442c898ac161e47a7230ed`（1,738,416 B，FLASH 82.89%，heap0 37,112 B；2026-12-28 二十审后维护构建，见 3.7） |
| STM32 ELF | sha256 `b52878da2333755d5f1869619e207d86c4c2c0a1b804e4a9b17d3fb792bac6fa`（1,907,400 B） |
| ESP32 固件 | `firmware/esp32_uplink/build/esp32_com8_wifi.bin`（**1,401,984 B**；本地用不入库的 `sdkconfig.defaults.local` 真实凭据构建并已重烧；含构建时间不入库，哈希不作 CI 比对基线；CI 的 `esp32-build` 用占位凭据仅验证可编译/预算） |
| 板上一致性 | 2026-12-26 双端重烧（R16）：STM32 probe-rs download + reset（`g_fault=0/g_shell_rc=0`，`ci/check_firmware_hash.py` 2/2 PASS）；ESP32 COM7 重烧并实测开机（NTP 校时 → 归属地门控 → 柳州 101300301）；2026-12-27 SD 恢复读回返回码固件重烧（`g_boot_magic=0x594D4731`、`g_shell_rc=0`，`g_sd_restore_read_rc=0xFFFFFFFF` 未执行哨兵），`sd_check` 单轮/`--repeat 2`、`sd_dma_check` `--repeat 1`/`--hs --repeat 1` 全 PASS（见 3.7）；2026-12-27 八审再次重烧（`g_boot_magic=0x594D4731`、`g_shell_rc=0`），上述四组回归全 PASS 且 B/C 阶段写读返回码分别可见；2026-12-27 十四审再次重烧（`g_boot_magic=0x594D4731`、`g_shell_rc=0`），`g_rec_scan_n=12/12`、`fs_check`、`sd_check`、`sd_dma_check --hs`、`wav_play_check` 均 PASS；2026-12-28 十七审再烧（`g_boot_magic=0x594D4731`、`g_shell_rc=0`、`g_rec_scan_busy=0`、`g_rec_rn_rc1/2=0` 零初始化），`rec_rename_check`（含新完成判据）`fs_check`、`sd_check`、`sd_dma_check --hs --repeat 1`、`wav_play_check` 全 PASS，且播放中触发钩子实测被拒 `rc1=-94`（文件未动）；2026-12-28 十八审再烧（`g_boot_magic=0x594D4731`、`g_shell_rc=0`），`rec_rename_check`、`fs_check`、`sd_check`、`sd_dma_check --hs --repeat 1`、`wav_play_check` 全 PASS；2026-12-28 十九审再烧（`g_boot_magic=0x594D4731`、`g_shell_rc=0`），同上全 PASS；2026-12-28 二十审再烧（`g_boot_magic=0x594D4731`、`g_shell_rc=0`），同上全 PASS |
| CI（Firmware build & reproducibility） | `50599503666`（c87c774）、`50603317914`（6bc99b5）、`50604999148`（f82c6b9）、`51772652308`（ffeb9d7）、`51778974099`（5eeddf1 / R13）、`51785523716`（1445eb7 / R14）、`51926657450`（058d3b4 / R15）、`51937938392`（05c90a2 / R16，Run #118）均 **success** |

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

### 3.4 R13 AI 审计微调（2026-12-25，P1/P2/P3）

依据远程 AI 源码审计的两处可靠性缺口与一处注释不符，只做针对性微调，**未新增业务功能、未动 QSPI 擦除机制**：

- **P1 — ESP32 蓝牙文件接收跨任务状态竞争**（`bt_spp.c` / `bt_file.c` / `bt_file.h` / `uplink_cmd.c`）：
  - 源码确认：Bluedroid 回调里的 `bt_file_push()` 会经 `header_feed()` 修改 `s_name`/`s_size`/`s_state`，
    回调还调 `bt_file_set_peer_connected()`；而 `s_mux` 只保护 16 KB 数据环的 `s_head`/`s_tail`，
    与 `uplink_cmd` 任务的 `open/abort/take/state` 构成跨核竞争（且注释称"名字只在会话开启时写"
    与 `header_feed()` 实际行为不符）。
  - 修法：新增 **2 KB SPP ingress 环 + 单字节连接事件**；回调只调 `bt_file_spp_push()`
    （仅拷贝原始字节）与 `bt_file_spp_peer_event()`（仅置位事件），不解析头、不碰会话状态；
    `uplink_cmd` 任务成为文件会话状态**唯一所有者**（⚠ R15 核对：此说法不成立——SPI 从机任务也进 bt_file，已由 R15 递归互斥纠正），在 `bt_file_poll()` 里消费 ingress、
    解析 `YMFILE` 头、推进 16 KB 数据环与 EOF 判定；`session_reset()` 同步清空 ingress 环；
    新增 `g_btf_spp_rx/drop/consume` 诊断量（2 KB 而非 4 KB 是因为 ESP32 DRAM 余量也紧）。
  - 验证：`bt_file_check --snap 0 --wait 40` B0–B6 全 PASS（102198 B / 6160 ms / 16.2 KB/s，
    CRC 重传兜住、导入图库 OK）；`bt_real_check` R0–R5 全 PASS（真实 OPEN/ABORT/重开/等待上限）；
    `bt_failover_check` PASS（BT 中途 SPI 失联降级 UART8 + 恢复，坏块重传 3 次、字节完整）。
    ⚠ 本轮无手机实际向 SPP 推字节，故"跨任务竞争消除"由**单所有者架构 + 现有 BT 回归**证明，
    非现场复现故障的修复；未额外改变 `$BT`/`$BS` 协议字段。
- **P2 — SPI 命令环满时可能发送半截命令**（`src/spi_link.c` / `src/uart_link.c` / `src/spi_link.h`）：
  - 源码确认：原 `spi_link_cmd_enqueue()` 遇环满 `break` 并返回已写入字节数；
    `uart_link_cmd_ex()` 忽略返回值、仍返回完整命令长度 ⇒ 上层误以为半截命令发送成功。
  - 修法：入队前一次性检查整条命令所需空间（预留 1 格区分满/空），不足则**整条拒绝**并返回 -1，
    同时累计 SRAM2 诊断量 `g_spi_ring_full_n`；`uart_link_cmd_ex()` 据此改走 UART8 回退通道。
  - 验证：UART8 回退路径由 `bt_failover_check` 故障注入实测（degrade+1 / recover+1 / 会话完成）；
    正常压力 `20/20 全绿（正常 20 / 卡死 0 / OPEN_TO 0 / 其它 0，heal=0、deg/rec/miss=0、fb=0）` 中 `g_spi_ring_full_n` 恒 0、无半截命令。⚠ 未用 SWD 强行制造环满
    （单次注入到触发命令之间的时间窗短于探针写入间隔），该路径由代码与回退实测共同保证。
- **P3 — 蓝牙配置注释**：`firmware/esp32_uplink/sdkconfig.defaults` 标题由「双模 + 经典 SPP」
  改为「经典蓝牙单模 + SPP」，与 `CONFIG_BTDM_CTRL_MODE_BR_EDR_ONLY=y`（BLE 禁用）一致。
- **资源纪律（持续保持）**：STM32 heap0 37,112 B（门槛 36,864，余 **248 B**）——本轮新增
  `g_spi_ring_full_n` 放 `.bss_sram2`，heap0 未变；ESP32 IRAM 92.99%（余 9,189 B）、
  DRAM 87.73%（余 15,285 B，本轮 ingress 环 +2 KB 后仍在 90% 黄线内）。不改 QSPI 擦除机制。

### 3.5 R15 — 2026-12-26 远程 AI 审计评估与修复（第五轮）

**审计结论逐条核对**（对源码/日志复核）：

| 审计项 | 判定 | 依据 |
|---|---|---|
| P1 ingress 只消费 256 B/拍、溢出风险 | ✅ **正确** | 原 `bt_file_consume_spp()` 每次调用只取 256 B；cmd 任务无 UART 命令时 `uart_read_bytes` 50 ms 超时 ⇒ 上限 5.12 KB/s，低于实测 SPP 管道 15~16 KB/s；溢出仅计 `g_btf_spp_drop`、会话仍继续 |
| 审计前提“R13 已把会话状态统一给 uplink_cmd 单任务” | ❌ **不成立** | SPI 命令路径 `spi_slave_task → uplink_cmd_feed_bytes → handle_line → cmd_btf` 在**从机任务**里执行 `bt_file_open/get_chunk/abort`；`bt_file_take()` 也从从机任务调 `bt_file_poll()` ⇒ 与命令任务的 `bt_file_poll()` 仍并发。R13 只移走了 SPP 回调这一路 |
| P2 GeoIP 调用仍可能早于 NTP 校时 | ✅ **正确** | 阶段 1 `geoip_resolve_once()` 在 `time_sync_once()` 失败（`time_ok=false`）时仍无条件调用；阶段 3 每秒循环里 geoip 也在 `if (!time_ok)` 重校之前 ⇒ 1970 时钟消耗第 1 次 HTTPS 重试 |
| P2 Yulin 歧义 / 子串匹配 | ✅ **正确** | `ascii_strcasestr(city, key)` 子串匹配；Yulin 仅映射广西玉林 `101300901`（陕西榆林同拼写被误判）；Fuzhou 同理（福州/抚州） |
| P2 HTTPS 主备链路未真机验证 | ✅ **正确** | R14 本板仅 HTTP 备份成功（`ipwho.is` Cloudflare 443 被网络拦），未观测 TLS 成功路径与栈水位 |
| P3 免费接口限流（429）未处理 | ✅ **合理** | 原实现非 200 仅按失败换源，无 429 专门处置/冷却 |
| P3 审计文档基线过期 | ✅ **正确** | 本文件旧版仍写 ESP32 1,325,984 B / CI `51772652308`，缺 R14 |
| 资源红线（heap0 余 248 B / ESP32 IRAM 92.99%） | ✅ 与 `SIZE_BUDGET.md` 一致 | — |

**本轮修复**：

1. **P1 会话并发 + ingress 排空**（`bt_file.c/.h`、`uplink_cmd.c`、`src/bt_recv.c`）：
   - 新增静态递归互斥 `s_lock`，全部对外 `bt_file_*` 入口与 `bt_file_poll()` 串行化（SPP 回调仍只走 `s_spp_mux` 无锁入环）；新增 `bt_file_snapshot()`，`$BT` 帧改用一次加锁快照；
   - `bt_file_consume_spp()` 一次调用连续排空 ingress（最多 192 批×256 B），数据环满时把字节留在 ingress 作背压（不再取出后丢弃）；
   - ingress 溢出置会话 `BT_FILE_ERROR`（新增 `g_btf_spp_hwm/fail`）；GET 返回 0 且 state=4 时主动推一帧 `$BT`；STM32 新增 `BTE_PEER=7`，收到 `$BT state=4` 立即 `fail(BTE_PEER)` 并 ABORT（不再干等 12 s STALL、不导入残缺文件）；
   - `$?BTF,TEST` 自测源改为经 `bt_file_spp_push → bt_file_consume_spp` 同一条 ingress 路径灌入 ⇒ 无手机也能在板验证该路径。
2. **P2 NTP 门控**（`time_weather.c`）：阶段 1/3 仅在 `time_ok == true` 时调用 `geoip_resolve_once()`；阶段 3 校时成功即补设周期立刻发帧并随后补查。
3. **P2 城市映射**（`time_weather.c`）：城市名规范化（ASCII 小写、去空格/撇号、去尾部“市”）后**整名相等**；同名跨省加省份线索 `region`：Yulin→广西玉林 `101300901` / 陕西榆林 `101110401`、Fuzhou→福建福州 `101230101` / 江西抚州 `101240401`（后两码经 sojson API 核对）；解析 `region`/`regionName` 校验，缺失宁可不猜。实测 `柳州/广西 → 101300301`。
4. **P3 429 冷却**：归属地 HTTP 429 时冷却 30 min 并告警，期间沿用当前/默认城市码。
5. **HTTPS 真机验证 + 栈收敛**：临时把 HTTPS 主源指到本网络可达的 `ipinfo.io`（未改入库配置）实测：NTP 4943 ms → DNS 5153 ms → **2.3 s 完成 TLS 握手+证书校验+JSON**：`公网 IP 归属地: Nanning/Guangxi → 天气城市 101300101（Nanning）`；`uxTaskGetStackHighWaterMark` 2028 B/6144（峰值 4116 B）⇒ 按"峰值×2 对齐 256"上调 `UPLINK_TASK_STACK_BYTES=8448`，实测余量 4284 B；`最小堆=48,712 B`、`最大连续=55,296 B`。正式固件保留 ipwho.is 主源（本板网络 443 被拦，DNS 正常）+ HTTP ip-api 备份（地级市「柳州」优于 ipinfo 省会级「Nanning」）。
6. **文档基线同步**：本文件、`SIZE_BUDGET.md`、`ci/size_budget.json`、`IMPROVEMENT_BACKLOG.md` R15、`firmware/esp32_uplink/README.md`。

**R15 验证**：
- `bt_file_check.py --snap 0 --wait 45` 经 ingress 路径两轮均 **B0–B6 全 PASS**：256×152（116,790 B / 7,539 ms / 15.1 KB/s，ESP32 日志 `spp_rx=116790 drop=0 consume=116790 hwm=1847/2047 fail=0`）、最终固件 272×152（124,086 B / 7,776 ms / 15.6 KB/s，GET 无应答 0）；
- `bt_real_check.py` R0–R5 全 PASS；`bt_failover_check.py` PASS（0 项失败）；
- `r11_bt_open_stress.py --rounds 20 --wait 12`：20/20 全绿（正常 20 / 卡死 0 / OPEN_TO 0 / 其它 0；每轮 50 块，heal/fb/deg/rec/miss/cmdDrop 全 0）；
- `check_size_budget.py` stm32 / esp32 均 PASS：STM32 bin 1,736,920 B（82.82%，heap0 37,112 B 不变）；ESP32 bin 1,401,984 B（66.85%）、IRAM 92.99%、DRAM 87.84%（余 15,149 B）。
- **仍未闭环的验证缺口（如实）**：无手机经真实 SPP 推 1 MB/3 MB 文件；当前由"自测源走 ingress 同路径 + 真机 OPEN/ABORT/重连/回退回归"近似，彻底关闭需手机串口 App 配合观察 `spp_rx/drop/hwm`。

### 3.6 R16 收尾（2026-12-26，审计三轮评估）

审计基准 `058d3b4`：除「真实手机 SPP 1 MB/3 MB 验收未做」外，逐条核对均准确。按用户决定跳过手机 SPP，其余处理如下：

- **P2**：`bt_file.c` 互斥量创建失败保护——`s_disabled` 初值 1，`bt_file_init()` 检查 `xSemaphoreCreateRecursiveMutexStatic()` 返回值，失败即 `ESP_LOGE` 并禁用全部文件会话入口（绝不静默无锁运行）；`bt_lock()` 改为 `configASSERT(s_lock != NULL)`；删除全仓无调用者的无锁 `bt_file_name()`。
- **P3**：`IMPROVEMENT_BACKLOG.md` 第 217 行 `1,736,824 B` → `1,736,920 B`。
- **最终复核**：ESP32 重编重烧（1,401,984 B / 66.85%，IRAM 92.99%、DRAM 87.84% 余 15,149 B）；STM32 固件未改，向量表 `0x08000441` 与参考 ELF 一致，哈希 2/2；启动日志 `bt_file 就绪（环 16384 字节，入口互斥已启用）`；`bt_file_check` B0–B6 全 PASS（124,086 B / 7,552 ms / 16.0 KB/s，`spp_rx=consume=124086 drop=0 hwm=2039/2047 fail=0`）、`bt_real_check` R0–R5、`bt_failover_check` PASS；归属地第 1 次 HTTPS 失败后 60 s HTTP 备份成功 `柳州/广西 → 101300301`；板上抓屏 `18:56 柳州市 8° 多云 高 13° 低 6°`；最小空闲堆 45,912 B / 最大连续块 49,152 B。

### 3.7 R16 交付冻结基线（2026-12-26）

**两端固件哈希（以 `05c90a2` / R16 为基线；交付 tag `r16-freeze` 指向文档冻结提交 `b73e3bc`）**

| 项 | 值 |
|---|---|
| STM32 bin | `c7f4a282bc380a02f4a10172844bc4a9ae47e4578f442c898ac161e47a7230ed`（1,738,416 B，FLASH 82.89%，`ci/firmware_reference.sha256` CI 复现基线；较 `r16-freeze` 快照 +1,584 B：DMA 台架 +88、SD 读回 rc +32、8 扇区写 rc +16、录音重命名修复 +120+88、十六审刷新/读取/播放恢复与板测钩子 +464、十七审 +232、十八审 +128、十九审 +144、二十审接口层录音态保护与头文件错误码同步 +272） |
| STM32 ELF | `b52878da2333755d5f1869619e207d86c4c2c0a1b804e4a9b17d3fb792bac6fa`（1,907,400 B） |
| ESP32 bin | `261868ff142e9ecbac56d84c897d53b6f49032bf9f84d4ceebb2d50bd2ea5baf`（1,401,984 B，66.85%；本地 `sdkconfig.defaults.local` 真实凭据构建，含构建时间，仅记录板上实测值，不作 CI 复现基线；CI 用占位凭据仅验编译/预算） |
| 构建环境 | Arm GNU Toolchain 14.3.Rel1 (14.3.1)、ESP-IDF v6.1 (`E:\esp\.espressif\v6.1\esp-idf`)、probe-rs 0.29.1、CMake/Ninja；烧录 `probe-rs download`+`reset`（STM32）、`tools/flash.sh COM7`（ESP32） |

**内存硬约束（冻结，不抬阈值）**

- STM32 DTCM heap0 37,112 B / 最低门槛 36,864 B（仅余 248 B）；ESP32 IRAM 92.99%（余 9,189 B，距 94% 黄线 1,324 B）、DRAM 87.84%（余 15,149 B，距 90% 黄线 2,691 B）。阈值继续由 `ci/size_budget.json` + `ci/check_size_budget.py` 强制，冻结期间不得上调；新增全局变量必须先评估内存区域余量、DMA 可达性及缓存一致性：普通状态量优先使用合适的非 DTCM 区域（如 `.bss_sram2`），DMA 缓冲区按外设可达性与 MPU 属性放置：SDMMC1 IDMA 固定 AXI 尾部 8 KB（Region 7 非缓存）；SRAM1 Region 0 非缓存，SRAM2 Region 3 / SRAM3 Region 4 可缓存须做缓存一致性维护。
- ESP32 运行时低水位口径（采样时刻：2026-12-26 R16 全程 BT 回归期间，由 `uplink` 任务每 30 s 打点）：`堆=` 为 `esp_get_free_heap_size()` 瞬时值；`最小堆=` 为 `heap_caps_get_minimum_free_size(MALLOC_CAP_DEFAULT)` 自启动以来最低值（45,912 B）；`最大连续=` 为 `heap_caps_get_largest_free_block(MALLOC_CAP_DEFAULT)` 瞬时最大连续块（49,152 B）。任务栈 8,448 B 从运行时堆分配，不计入静态 DRAM 表；uplink 任务栈余量：4,284 B / 8,448 B（`uxTaskGetStackHighWaterMark(NULL)` 实测，参数 `NULL` 表示当前任务）。

**正常使用路径复核（R16 板上，全 PASS）**

| 路径 | 脚本 / 证据 | 结果 |
|---|---|---|
| 屏幕与触摸 | `tools/caret_check.py` + 抓屏 `build/wx_review/board_r16.png` | PASS（触摸进笔记、光标渲染；桌面 `18:56 柳州市 8° 多云`） |
| QSPI | `tools/qspi_write_mode_check.py`、`tools/r9_qspi_isolation_check.py` | PASS（写模式 5 项；故障锁存+受控复位） |
| TF 卡 | `tools/sd_check.py` | PASS（单/8 扇区逐字节一致，原内容无损） |
| 存储服务 | `tools/storage_service_check.py` | PASS（冷复位后数据可读） |
| 音频 | `tools/wav_play_check.py` | PASS（WAV 播流，underrun=0） |
| WiFi/NTP/天气 | `tools/weather_shot.py --data-only` + ESP32 开机日志 | PASS（NTP 校时、归属地 HTTP 备份柳州、城市 3/3） |
| SPI/UART 链路 | `tools/cmd_link_check.py`、`tools/uart_check.py` | PASS（命令方向 + 推送方向） |
| 蓝牙文件 | `bt_file_check` / `bt_real_check` / `bt_failover_check` / 20 轮 OPEN 压力 | PASS（见 3.5/3.6） |
| DMA 一致性 | `tools/dma_check.py`（默认 R16 严格模式） | PASS（①/②/③ 均 0 失配，rc=0）；故障注入见下表 |

**DMA 一致性台架验收与故障注入记录（2026-12-26，提交 `4682047`）**：
CI 不执行板级 `tools/dma_check.py`，以下为板上实测（默认模式严格要求 `g_dma_b_mismatch == 0`，非零返回 2，
历史对照需显式 `--legacy-cache` 且退出码恒 2；`src/dma_bench.c` 仅用例 B 注释同步，STM32 固件哈希不变）：

| 场景 | 退出码 | 判定 |
|---|---:|---|
| 默认模式，上板真实 ② 失配 = 0（①/③ 亦 0） | 0 | PASS（L3 非缓存生效） |
| 默认模式，注入 ② 失配 = 64（全部陈旧/MPU 回归） | 2 | FAIL（正确拒绝） |
| 默认模式，注入 ② 失配 = 17（部分失配） | 2 | FAIL（正确拒绝，不留半对半放行） |
| `--legacy-cache` 历史对照，真实 ② = 0 | 2 | FAIL（无历史风险可复现，不作验收） |
| 未知参数 | 1 | FAIL（正确拒绝） |

宿主侧轻量判定单元测试 `tools/dma_check_host_test.py`（`judge()`/`parse_args()` 纯函数，无需开发板，
已接入 CI `host-check` job）：**10 项**覆盖 0/1/17/64 失配、①/③ 失败、历史模式永不 PASS、参数解析，
「首轮成功、次轮 DMA 传输失败（case=3/rc 非零/0xFFFFFFFF 哨兵）绝不沿用旧值」，以及
「SCB->CCR 独立读取失败一律判 rc=1」「SCB->CACR 读取失败仅 WARN 且声明未完成交叉检查」。
**2026-12-27 P2 闭环**：`rd_ppb()` 增 `timeout=12 s` + 返回码检查（探针瞬态失败返回 None 不再崩溃/卡死）；
`dcache_gate()` 在 `hw_dc is None` 时返回 1（不得退化为只信固件自报），`forcewt_note()` 在 CACR 读取失败时
打印 `[WARN] …交叉检查未完成` 而非崩溃（原 `寄存器读出` 的 `%d` 格式化在 CACR 为 None 时会 TypeError，已修）。
**2026-12-27 P1 闭环**：`run_dma_bench()` 每轮重置三路 mismatch / 位图 / HAL 返回码，
任一用例 DMA 传输失败即 `g_dma_case=3` 并返回；`judge()` 前置校验 case/rc/哨兵，
`dma_bench_init()` 就绪快路径同步刷新 `g_dma_init_rc=HAL_OK`（上板连续 3 轮实测抓出并修正）。
测试：连续 3 轮 PASS rc=0；板端注入旧状态（b=123/case=3/xfer_rc=1）后下一轮仍重新计算得 0；
模拟第二轮 case=3/xfer_rc=1、哨兵 → rc=1，b_mis=64/17 → rc=2。
**P2 FORCEWT 口径**：本台架缓冲区在 SRAM1（Region 0 非缓存），方向① 失配 0 证明的是
SRAM1 非缓存 DMA 区一致性，不能单独证明 FORCEWT 生效；FORCEWT 仅独立读 SCB->CACR 检查，
不作为台架通过条件（其效果需可缓存内存上的单独测试证明）。实测：真实板 CCR=0x00070200、
CACR=0x00000005，rc=0；注入 CCR 读取失败 → rc=1 [FAIL]；注入 CACR 读取失败 → rc=0 且
[WARN] 无法读取 SCB->CACR，不崩溃。
2026-12-27 二轮统一：三处旧表述（`dma_check.py` 文件头/退出码 4、`src/dma_bench.c` 用例 A、`src/dma_bench.h` 方向①与用例表）改为「SRAM1 非缓存区 CPU 写→DMA 读一致性，不检验 FORCEWT 效果」；方向①失败诊断改为先查 DMA 传输/地址落点/MPU 数据通路、不先归因 FORCEWT；单测修正无效自比较断言（改为断言含「独立寄存器检查」且无 `[WARN]`）；退出码 1 说明去重。上板 rc=0，注入 `a_mis=1` → rc=4 且提示新口径。
2026-12-27 三审 P3：`src/dma_bench.h` 顶部「下一步要接 TF 卡」改为「DMA 缓存一致性回归台架」定位（SDMMC/TF 卡通路已接入：`src/sd_card.c` / `src/wav_play.c`、SD IDMA 8 KB 在 AXI 尾部）；不新增 FORCEWT 专项测试（当前 DMA 缓冲均在非缓存区，无需为暂不依赖的机制扩张台架）。
2026-12-27 四审 P3：`src/dma_bench.h` 历史语气统一为已完成叙述（接入前实测 → 方向②陈旧值成立 → 采用 L3 非缓存 DMA 区）；「稳定运行」改为可核验表述：IDMA 通路 `tools/sd_dma_check.py` 连跑 5 轮 PASS（`docs/TF_CARD_CACHE_ROADMAP.md` / `DEVELOPMENT_LOG.md`），R16 正常使用路径 `tools/sd_check.py` 单/8 扇区逐字节一致。仅注释，STM32 哈希不变；未改分支保护等外部流程设置。
2026-12-27 五审 P2：`tools/sd_check.py` 与 `tools/sd_dma_check.py` 的 `--repeat` 原为裸 `int(sys.argv[...])`，`--repeat 0`/负数会零轮执行仍返回 0（假通过）；已抽出纯函数 `tools/cli_args.parse_repeat_args()` 严格解析（`--repeat` 须为 >=1 整数，缺值/非数字/重复/未知参数一律 rc=1），新增宿主单测 `tools/sd_args_host_test.py`（5 项）并接入 CI `host-check`；实测坏参数全部 rc=1，板上 `sd_check.py` 单轮/`--repeat 2` 与 `sd_dma_check.py --repeat 1`/`--hs --repeat 1` 全 PASS。仅测试脚本，STM32/ESP32 固件与哈希未动。
2026-12-27 六审 P1：`sd_check.py`/`sd_dma_check.py` 原恢复失败判定排在数据失配之后（被 return 2 掩盖），`--repeat` 遇失败仍继续下一轮（下一步会重读已损坏扇区覆盖 s_bak），`sd_dma_check.py` 基线阶段的 `base_mis/base_rest` 读而未判即进入 IDMA；另发现固件 `run_bench()` 备份失败提前 `state=2` 返回时不重置 `mis/restore` 诊断量，脚本未查 `bak_rc` 可能误读旧 0 判 PASS。修：新增 `tools/sd_safety.py`（`verdict_rc` 恢复失败优先于数据失配、`run_repeat` 遇恢复/前置失败立即中止）；两脚本改用之，基线阶段先判再进 IDMA，高速组恢复失败归 4，新增 `bak_rc`/`0xFFFFFFFF` 哨兵判定，恢复失败提示明确「不要复位、不要续测、先 SWD 导出 s_bak」；`tools/sd_safety_host_test.py`（11 项）接入 CI host-check。验证：宿主 11/11；故障注入恢复失败首轮即停（rc=3/4）、数据失配继续 3 轮（rc=5）、前置失败即停（rc=1）；板上 `sd_check.py` 单轮/`--repeat 2`、`sd_dma_check.py --repeat 1`/`--hs --repeat 1` 全 PASS。仅测试脚本，固件与哈希未动。

2026-12-27 七审 P1：核对 `src/sd_card.c` `run_restore()` 确认 `(void)sd_op_retry(0, …, s_rd)` 丢弃读回返回码，且 `s_rd` 先被 `memset` 清 0 —— 若 `s_bak` 恰为全 0（格式化后的 TF 卡尾部扇区常见）且读回失败，`count_diff()` 得 0 会把"完全没验证"判成恢复成功；`sd_dma_check.py` 高速组（`--hs`）只读 `g_sd_restore_mis` 未读 `g_sd_restore_rc`，且三个脚本都未单独检查读回 rc（与普通 IDMA 组口径不一致）。另核对出相邻缺口：高速组未查 `g_sd_bak_rc`（备份失败 early-return 时可能读到上一组残留值）、`xstale` 在 `stale/base` 含哨兵时算出 0、IDMA 阶段恢复失败时仍继续进入高速组（会重读损坏扇区覆盖 s_bak）、`sd_restore.py` 同样只判 `mis/rc`。修（固件最小改动 + 测试脚本统一）：
- **固件**（`src/sd_card.c/.h`）：新增 `g_sd_restore_read_rc`（放 `.bss_sram2`，不占 DTCM heap0；`sd_card_init()` 显式置 `0xFFFFFFFF` 未执行哨兵，因该段 NOLOAD）；`run_restore()` 记录读回返回码，读回失败时 `g_sd_restore_mis` 记 `0xFFFFFFFF` 哨兵（即使旧读法只判 `mis==0` 也不会假通过）。
- **判定统一**（`tools/sd_safety.py`）：新增 `restore_pending()`（写回或读回 rc 仍为哨兵=未执行→rc=1）、`restore_bad()`（写回 rc≠0 或 读回 rc≠0 或 失配≠0）、`stage_verdict()`（单阶段统一判定，写回/读回/失配全查、恢复失败优先于数据失配）；`sd_check.py`、`sd_dma_check.py` 三个测试阶段（A 轮询基线 / B IDMA / C 高速 `--hs`）、`sd_restore.py` 全部改用；B 阶段恢复/备份/未完成失败在读值后立即中止、不再进入 C 阶段；C 阶段补齐 `g_sd_restore_rc`/`g_sd_restore_read_rc`/`g_sd_bak_rc` 读取与判定，`xstale` 含哨兵时记哨兵；`sd_dma_check.py` 退出码 4 覆盖"读回失败"。
- **测试**（`tools/sd_safety_host_test.py` 11→33 项，CI `host-check` 自动跑）：覆盖核心边界「读回失败但 `restore_mis=0`」不得通过（轮询 3 / IDMA·高速 4）、写回 rc 失败、恢复未执行哨兵、备份失败优先、三阶段（A/B/C）同规则、故障注入读回失败后 `--repeat` 只跑 1 轮即停（rc=4）、以及脚本契约（三脚本读 `g_sd_restore_read_rc`、三段走 `stage_verdict`）。
- **验证**：宿主 `sd_safety` 33/33、`sd_args` 5/5、`dma_check` 10/10；STM32 重建 `build/ymgui-h743.bin` 1,736,952 B（+32 B），`check_size_budget stm32` PASS（FLASH 82.82%，heap0 37,112 B / 余 248 B 不变，SRAM2 80.63% +8 B）；烧录后 `g_boot_magic=0x594D4731`、`g_shell_rc=0`、`g_sd_restore_read_rc=0xFFFFFFFF`（未执行哨兵），板上 `sd_check.py` 单轮/`--repeat 2`、`sd_dma_check.py --repeat 1`/`--hs --repeat 1` 全 PASS（`写回rc=0 读回rc=0 失配 0` 三段一致）。⚠ 验证边界：本板 TF 卡尾部扇区当前内容非全 0，无法在该卡上自然复现"全 0 备份 + 读回失败"，该假通过边界由宿主单测与纯函数故障注入覆盖；未做真实读回失败的硬件注入（避免人为破坏卡状态）。r16-freeze 仍指向 `b73e3bc`，不移动；本次为冻结后固件维护构建（哈希已更新至 `ci/firmware_reference.sha256`）。

2026-12-27 八审 P1 + P2（SD 验收工具收敛）：核对两条结论均属实——
- **P1（必须修）**：`sd_check.py` 在 `bak_rc==0` 且恢复未执行（返回码仍 `0xFFFFFFFF`）时输出「先 probe-rs reset 后重跑」，`sd_dma_check.py` B/C 未完成分支同样如此；备份成功意味着 SRAM 的 `s_bak` 是卡上原始内容的唯一副本，卡可能已被图案改写，复位会清掉它。另核对出主循环停摆与 `trigger()` 超时分支也有同类隐患。
- **P2（建议补）**：`src/sd_card.c` `run_bench()` 用例② 的 8 扇区写返回码被 `(void)` 丢弃（而 `g_sd_write_rc` 本就按「低 8 位=①、高 8 位=②」展示）；`sd_check.py` 未把写/读返回码纳入最终判定，`sd_dma_check.py` 虽读 `g_sd_dma_w_rc/g_sd_dma_r_rc` 却只用于打印，且 `--hs` 执行后报告重读全局量会把 C 阶段值错当 B 阶段。
修：
- `tools/sd_safety.py` 新增 `reset_allowed()` / `reset_advice()`（唯一处置文案：`bak_rc != 0` 才允许在确认未进入写入后复位；`bak_rc == 0` 一律「不得复位、不得续测，先 SWD 导出 s_bak 再 sd_restore.py」），`sd_check.py`、`sd_dma_check.py` 的 `v==1 / bv==1 / hv==1`、主循环停摆与 `trigger()` 超时分支统一调用，脚本内不再散落硬编码复位建议；
- `tools/sd_safety.py` 新增 `test_io_bad()` 并把 `test_write_rc/test_read_rc` 并入 `stage_verdict()`（失配为 0 但测试写/读返回码非 0 一律 data_rc=2，恢复失败/备份失败仍优先）；`src/sd_card.c` 把用例② 写返回码并入 `g_sd_write_rc` 高 8 位（与 `g_sd_read_rc` 同口径，零新增 RAM）；`sd_dma_check.py` 在 B 阶段立即快照 `g_sd_dma_w_rc/r_rc` 及 ErrorCode/STA（避免被 C 覆盖），A/B/C 三段全纳入判定并分列 B/C 失败现场；`sd_safety_host_test.py` 33→43 项。
验证：宿主 `sd_safety` 43/43、`sd_args` 5/5、`dma_check` 10/10；mock bench 驱动 `sd_dma_check.run_once` 8 场景（正常 / A 写 rc 失败 / B 写 rc 失败且 B/C 快照分离 / C 读 rc 失败 / B·C 恢复未执行安全提示 / 备份失败允许复位 / 恢复读回失败仍优先）全符合预期；STM32 重建 bin `9a39bf84…` 1,736,968 B（82.83%，+16 B）/ ELF `12606d69…` 1,902,736 B，heap0 37,112 B 与 SRAM2 105,680 B 均不变，`check_size_budget` PASS；烧录后 `g_boot_magic=0x594D4731`、`g_shell_rc=0`，板上 `sd_check` 单轮/`--repeat 2`、`sd_dma_check --repeat 1`/`--hs --repeat 1` 全 PASS（② 写/读 rc=0，B/C 写读 rc 均 0/0 且分列），坏参数 `--repeat 0`/`--bogus` 仍 rc=1。SD 验收工具至此收敛为稳定模块；`r16-freeze` 仍指向 `b73e3bc`，未启动 R17。

2026-12-27 九审 P1 + P2（仅测试脚本，固件与哈希未动）：核对两条结论均属实——
- **P1（必须修）**：`reset_allowed(backup_rc)` 原为 `backup_rc != 0`，把 `0xFFFFFFFF` 未执行哨兵与 SWD 读取异常伪装值（`except Exception: _bak = 0xFFFFFFFF`）判成"允许复位"，并写进宿主测试固定下来；`sd_check.py` 的 15 秒超时分支也漏了 `reset_advice()`。
- **P2（建议补）**：`sd_dma_check.py` 的 A 阶段执行 `trigger(1)` 完整轮询自检（① 单扇区 + ② 8 扇区），但 `VARS` 与判定只含 `g_sd_mis2`，漏了 `g_sd_mis1`。
修：
- `tools/sd_safety.py` 备份状态改三态 `backup_state()`（`ok` / `failed` / `unknown`）：`0xFFFFFFFF` 哨兵、`None`、SWD 读取失败一律 `unknown`；新增 `read_backup_status()` 统一安全读取 `g_sd_bak_rc` + `g_sd_step`（异常返 `None`，绝不伪装哨兵）；`reset_allowed(backup_rc, step=None, read_ok=True)` 仅在**明确备份失败且 `g_sd_step` 处于写入前（0=IDLE / 1=BAK_READ）**时允许建议复位，备份成功/未知/已进入写入恢复阶段（2..9）一律禁止复位、保持设备上电并先尝试 SWD 导出 `s_bak`；`reset_advice()` 同步三态文案。
- 三个脚本（`sd_check.py`、`sd_dma_check.py`、`sd_restore.py`）主循环停摆、`trigger()`/15 秒超时及 `state==1` 初始化失败分支全部改走 `read_backup_status()` + `reset_advice()`；`v==1 / bv==1 / hv==1` 分支把 `g_sd_step` 一并传入；SWD 读写异常不再裸抛或伪装哨兵；脚本内不再有任何硬编码复位建议。
- `tools/sd_dma_check.py`：`VARS` 增加 `g_sd_mis1`，A 阶段 `data_bad=(base_mis1 != 0 or base_mis2 != 0)`、`data_sentinel=(base_mis1 == 0xFFFFFFFF or base_mis2 == 0xFFFFFFFF)`，阻断单扇区失配进入 IDMA。
- `tools/sd_safety_host_test.py` 43→49 项：覆盖三态备份状态、SWD 读取异常故障注入、明确失败+写入前才允许复位、未知/哨兵/写入阶段禁止复位、单扇区失配阻断 IDMA、单扇区哨兵判未完成、脚本契约（三脚本不得硬编码复位或伪装哨兵、DMA 基线必须查 `g_sd_mis1`）。
验证：宿主 `sd_safety` 49/49、`sd_args` 5/5、`dma_check` 10/10；mock bench 驱动 `sd_dma_check.run_once` 8 场景（正常 / 单扇区失配阻断 / 单扇区哨兵 / SWD 读取异常 / 未知哨兵 / 明确失败且写入前允许复位 / 失败但已进入写阶段禁止复位 / 恢复读回失败仍优先）全符合预期；板上 `sd_check` 单轮、`sd_dma_check --hs --repeat 1` 全 PASS，坏参数 rc=1。STM32 固件与哈希 `9a39bf84…` / `12606d69…` 未变，`check_firmware_hash` 2/2、`check_size_budget` PASS（heap0 37,112 B、SRAM2 105,680 B 不变）；九审 CI #139（Run 52101532552）三 job success；`r16-freeze` 仍指 `b73e3bc`，未启动 R17。

2026-12-27 十审 P1（仅测试脚本 + CI 流程测试，固件与哈希未动）：核对属实——`tools/sd_dma_check.py` B 阶段 `if bv == 1:` 内 `print(sd_safety.reset_advice(...))` 与 `return 1` 被误缩进在最后一个 `else` 里，导致「B 阶段备份失败」和「B 阶段恢复写/读仍为未执行哨兵」两条分支只打印 FAIL 却继续往下走：带 `--hs` 时会触发 `g_sd_test=5` 重读可能已改写的扇区覆盖 `s_bak`；不带 `--hs` 时若其它 IDMA 指标恰为 0，最终判定不再检查 `bv`，存在打印 `[PASS]` 的路径。另核对：49 项现有宿主单测只覆盖纯函数与脚本契约，未覆盖 `run_once()` 的流程控制，上轮 8 场景 Mock 未纳入 CI。
修：
- `tools/sd_dma_check.py` 把 `reset_advice()` 与 `return 1` 提到整个 `if bv == 1:` 末尾，`bv==1` 所有分支无条件退出、绝不进入 C 或最终判定（A 阶段与 C 阶段结构已正确）。
- 新增 **`tools/sd_flow_host_test.py`（8 项流程级 Mock，注入假 `bench` 完整驱动 `run_once()`，接入 CI `host-check`）**：覆盖 B 备份失败 / B 恢复未执行（带与不带 `--hs`）/ B 恢复失败 / B 备份状态未知 / B 全部通过才进入 C / A 单扇区失配阻断 / `sd_check` 15 秒超时安全处置；明确断言故障分支 `trigger(5)` 调用次数为 0 且绝不打印 `[PASS]`。
验证：宿主 `sd_safety` 49/49、`sd_flow` 8/8、`sd_args` 5/5、`dma_check` 10/10 全 OK；板上 `sd_check` 单轮、`sd_dma_check --hs --repeat 1` 全 PASS（正常路径未受影响）。STM32 固件与哈希 `9a39bf84…` / `12606d69…` 未变，`check_firmware_hash` 2/2、`check_size_budget` PASS（heap0 37,112 B、SRAM2 105,680 B）；十审 CI #140（Run 52103273558）三 job success，流程 Mock 8/8；`r16-freeze` 仍指 `b73e3bc`，未启动 R17，SD 验收模块收敛。

2026-12-27 十一审 P2（仅测试与文档，固件与哈希未动）：核对两条均属实——① `tools/sd_flow_host_test.py` 尚未直接命中 B 阶段 `bv==1` 内第三条分支（`g_sd_bak_rc==0`、恢复三项正常、仅 `g_sd_dma_mis==0xFFFFFFFF`）；② `test_b_unknown_backup_forbids_reset_no_hs()` 名称写 `no_hs` 但实际调用 `_run(True, ...)`；另九审段落末尾 `check_size_budget PASSCI Run 52101532552` 粘连，且 52101532552 属九审 #139 而非十审 #140。修：新增第 9 项流程 Mock `test_b_data_sentinel_exits_1_with_hs()`（注入 `g_sd_dma_mis=0xFFFFFFFF`，断言 rc=1、`trigger(5)` 次数 0、无 `[PASS]`、输出「不得复位」与 `s_bak`），使 `bv==1` 三条内部分支逐条覆盖；测试改名 `test_b_unknown_backup_forbids_reset_with_hs()`；CI 摘要改 9/9；本文件九审段落明确标「九审 CI #139（Run 52101532552）」、十审段落补「十审 CI #140（Run 52103273558）三 job success，流程 Mock 8/8」。验证：宿主 `sd_safety` 49/49、`sd_flow` 9/9、`sd_args` 5/5、`dma_check` 10/10 全 OK；STM32 固件与哈希 `9a39bf84…` / `12606d69…` 未变，`r16-freeze` 仍指 `b73e3bc`，不启动 R17，不扩大 SD 验收模块范围。

2026-12-27 十二审（无新增 P1/P2，仅记录交付收敛与维护纪律）：核对上轮 `79f333f` 三项改动（第 9 项流程 Mock、测试改名、文档 CI 记录修正）均属实，CI #141（Run 52111072673）三 job success，宿主 `sd_safety` 49/49、`sd_flow` 9/9、`sd_args` 5/5、`dma_check` 10/10；STM32 固件与哈希 `9a39bf84…` / `12606d69…` 未变，资源基线不变（heap0 37,112 B / 余 248 B、SRAM2 105,680 B）。本轮不做代码改动，SD 验收模块收敛。维护纪律：① 凡修改 `tools/sd_dma_check.py` 的阶段切换、退出码或数据恢复处理，必须同步更新 `tools/sd_flow_host_test.py` 流程级 Mock，不得只改纯函数测试；② CI 既有编译警告（YMGUI 第三方代码/音乐模块，非本轮引入）另立清理记录，不与 SD 验收提交混合，仅在确认影响实际运行时才修复。保持 `r16-freeze` 指向 `b73e3bc`，不启动 R17；后续仅在实际固件功能/可靠性变化或资源预算触发时重建固件基线。

2026-12-27 十三审（仅文档，固件与哈希未动）：核对审计建议逐条评估——
- **P1 保持 DTCM 堆预算闸门：已采用（既有机制）**。`ci/size_budget.json` 的 `dtcm_heap0_min=36864`、FLASH/SRAM 红线由 `ci/check_size_budget.py` 在 CI `Build firmware` job 强制，当前 heap0 37,112 B / 余 248 B，本轮未上调任何阈值。
- **P2 建立编译警告清单：采用**。全量重建实测 115 行警告 / 约 27 个唯一位置，按「未定义行为/内存安全 → 格式截断 → 注释/pragma → 未使用 → 类型限定符」记入 `docs/CI_REPRODUCIBILITY.md` §7；其中 `src/fatfs_port.c:175`（-Wsequence-point，`n` 自增与读取同表达式）与 `src/user_store.c:292`（-Wrestrict）标记为需在后续固件基线单独评估，本轮不动冻结基线、不改第三方代码。
- **P2 保持 SD 流程 Mock 与实际流程同步：已采用（十二审纪律）**；本轮未改 `sd_dma_check.run_once()`，无需补测。
- **P3 GitHub Actions Node.js 24 迁移评估：采用「评估并记录，暂不迁移」**。`actions/checkout@v4`/`cache@v4`/`upload-artifact@v4` 均为 Node 20 运行时，与弃用告警一致；迁移列为独立 CI 专项提交，避免影响冻结验收。
- **P3 维护资源基线历史记录：采用**。`docs/SIZE_BUDGET.md` §1.1 新增 STM32/ESP32 基线历史表（R16 冻结 1,736,832 B → 1,736,920 → 1,736,952 → 1,736,968 B，heap0 恒 37,112 B）。
验证：全量干净重建后 `check_firmware_hash` 2/2、`check_size_budget` PASS，固件哈希 `9a39bf84…` / `12606d69…` 未变；SD 验收模块保持收敛，不启动 R17，`r16-freeze` 仍指 `b73e3bc`。

2026-12-27 十四审 P2（录音文件管理 + FatFs UB，四项均属实；`-Wrestrict` 修正亦属实）：
- **P2-1 返回码冲突**：`BoardRec_Rename()` 原返回正数 1/2/3 表示失败，而 `audio_rec.h`/`phone_shell_board.h` 注释与 `files.c:rec_rn_ok()` 均按「成功返回新下标 >=0、失败 <0」判定，`else if (rc == 3)` 永不可达。修：错误码统一为 `REC_RN_ERR_RENAME=-1` / `REC_RN_ERR_INDEX=-2` / `REC_RN_ERR_NAME=-3`，`rec_rn_ok()` 按负码细分提示。
- **P2-2 扩展名大小写拼写**：`audio_rec.c` 与 `files.c` 两处把 `.WAV` 末位小写 `v` 误写成 `e`，且点号条件重复。修：统一走 `src/rec_name.h:rec_is_wav_ext()`（大小写不敏感、单一点号判断），`test.WAV`/`test.wav`/`test.Wav` 均识别、无后缀自动补 `.WAV`，不再出现 `test.wav.WAV`。
- **P2-3 路径缓冲截断 / 超长文件名**：`REC_DIR="/YMGUI/RECORD"` + `/` + 用户最多 31 字符 + `.WAV` 可截断 `full[48]` 并丢后缀；`rec_list_entry_t` 的 `name[32]`/`path[48]` 也无法容纳 FatFs 长文件名。修：明确 `REC_NAME_MAX=32`（含 `\0`，文件名最多 31 字符含 `.WAV`）、`REC_PATH_MAX=48`；`rec_sanitize_name()` 超长直接拒绝（不静默截断）；`rec_list_build()` 用 `rec_path_fits(fi.fname)` 过滤卡上超长文件名（不把截断路径交给 `f_open`/`f_rename`）；`BoardRec_Share()` 补 `snprintf` 长度检查；零新增 RAM。
- **P2-4 FatFs 自检 UB**：`src/fatfs_port.c:175` `s_wtext[n++] = …(n * 7u…)` 同一表达式对 `n` 自增又读取（-Wsequence-point）。修：先算 `uint8_t c` 再 `s_wtext[n++] = c`，干净重建该告警消失。
- **`-Wrestrict` 口径修正**：核实 `UsSvcJob` 中 `name[16]` 与 `hdr[US_HDR_MAX]` 为独立成员，`us_make_hdr(j->hdr, …, j->name, …)` 未见实际重叠；`docs/CI_REPRODUCIBILITY.md` §7 改标「待确认，保守告警，不重写存储事务」。
- **宿主 C 单测**：新增 `src/rec_name.h` 由固件与 UI 共用，`host_check/rec_name_host_test.c` 直接包含该头文件，由 `host_check/ci_check_host.sh` 编译运行，覆盖大小写、非法字符、31/32 字符边界、路径容量与负错误码 5 组断言；`build_host.sh` 补 `-I src`。
验证：宿主 `rec_name_host_test: OK`、`ci_check_host.sh` selftest OK + 13/13 raw565 两遍一致；STM32 重建 bin `74191ec4…` 1,737,088 B（82.83%，+120 B）/ ELF `150a9079…` 1,902,704 B，heap0 37,112 B（余 248 B）、SRAM2 105,680 B 不变，`check_size_budget` PASS；烧录后 `g_boot_magic=0x594D4731`、`g_shell_rc=0`，录音扫描 `g_rec_scan_entries=12 / wav=12 / n=12 / bad=0`，板上 `fs_check`、`sd_check`、`sd_dma_check --hs --repeat 1`、`wav_play_check` 全 PASS（`tools/files_check.py` 因本机 Python 缺 `PIL` 未跑，如实记录）。⚠ 未做真实 UI 手工输入超长/非法文件名及板级 `f_rename` 失败注入，该路径由宿主 C 单测与正文字节核对保证。`r16-freeze` 仍指 `b73e3bc`（未移动），本次维护构建哈希已更新至 `ci/firmware_reference.sha256`，不启动 R17。

2026-12-27 十五审 P3 + 流程 Mock（固件维护构建更新）：核对三条均属实——
- **P3-1 31 字节带扩展名合法名被误拒**：`rec_sanitize_name()` 原固定 `max_body=cap-5`，27 字符主体 + `.wav`（共 31 字节 + `\0` = 32）被拒；已改为先按 `cap-1` 复制，已有 `.WAV` 后缀即接受，缺后缀再判断能否容下 `.WAV`+`\0`，超长一律拒绝不截断；宿主 C 测试旧断言（27 主体 + `.wav` rejected）已改为 accepted，并补 28 主体 + `.wav` / 32 字符拒绝用例。
- **P3-2 重命名成功后列表刷新失败被忽略**：原 `(void)rec_list_build();` 失败仍返回 0（UI 当成新下标 0 并提示已重命名）。修：新增 `REC_RN_ERR_REFRESH(-4)`；`rec_list_build()` 非 0 或重建后找不到新名字均返回 -4；`files.c` 收到 -4 时关闭重命名面板、触发异步重扫，并提示「已重命名，但列表刷新失败」（映射集中在 `rec_rename_result_hint()`）。
- **P2 验证补强（重命名流程 Mock）**：新增 `rec_rename_flow()`（名称收敛 → 组 `REC_DIR/name` 并校验 → 注入的 `f_rename` 回调 → 注入的刷新回调），`BoardRec_Rename()` 与宿主测试共用同一实现；`host_check/rec_name_host_test.c` 增补流程 Mock：成功（含路径/新名核对）、保留 `.wav` 大小写、31 字节名、`f_rename` 失败不调刷新、刷新失败/刷新无匹配返回 -4、非法名/超长不调任何回调，以及 UI 提示映射全分支。
验证：`rec_name_host_test: OK`；`ci_check_host.sh` selftest OK + 13/13 raw565 两遍一致；STM32 重建 bin `e9175c4a…` 1,737,176 B（82.84%，+88 B）/ ELF `197fef3a…` 1,906,800 B，heap0 37,112 B（余 248 B）、SRAM2 105,680 B 不变，`check_size_budget` PASS、无新增编译警告（`-Wsequence-point` 保持消失）；重烧后 `g_boot_magic=0x594D4731`、`g_shell_rc=0`，板上 `fs_check`、`sd_check`、`sd_dma_check --hs --repeat 1`、`wav_play_check` 与录音扫描（12/12）复跑通过。⚠ 验证边界：板端未做真实 UI 手工输入重命名（IME 交互非自动化），重命名协议/失败/刷新分支由宿主流程 Mock 覆盖，板上只验录音扫描与播放链路。`r16-freeze` 仍指 `b73e3bc`，不启动 R17。

2026-12-27 十六审 P1/P2/P3（固件维护构建更新 + 板级真实重命名往返）：核对三条均属实——
- **P1（先修）**：`rec_list_build()` 成功返回录音数量 `n>=0`（挂载失败 -2 / 打开失败 -1），而 `rec_rename_op_refresh()` 用 `!= 0` 判失败 ⇒ 有 1~12 条录音时正常重命名都会被判刷新失败(-4)。修：改用 `rec_refresh_status_from_scan()`（仅负值算失败，数量 `n>=0` 均为成功）；新增 `rec_rename_flow` 宿主测试覆盖 scan=0/1/12 成功与 -1/-2/-3 失败。
- **P2 目录读取中途错误**：`rec_list_build()` 把 `f_readdir()!=FR_OK` 与 EOF 同样 `break` 后返回已扫数量；已改为 `read_err` 标记，出错时 `s_rec_scan_rc=-3`、`g_rec_scan_rc=0xFFFFFFFD`、列表清空并返回 `-3`，不冒充成功扫描。
- **P3 播放下标按路径恢复**：重命名前把 `s_rec_list[s_rec_play_idx].path` 记入 `RecRenameCtx`，刷新后按路径找回播放下标（重命名非播放项目录重排时不再错位）。
- **P3 中文/UTF-8 边界测试**：`rec_name_host_test.c` 增 9 汉字(27B)+`.wav`=31B 接受、9 汉字自动补 `.WAV`=31B 接受、10 汉字(30B)+`.wav`=34B 拒绝、混合名与路径容量用例（按字节计长）。
- **板级业务链闭环**：新增固件钩子 `g_rec_scan_req=2`（结果在 `.bss_sram2`：`g_rec_rn_step/rc1/rc2/refound`，不占 DTCM）与 `tools/rec_rename_check.py`，对列表第 0 条执行真实往返（原名→`REC_RNT.WAV`→原名）：板上实测 `step=2, rc1=10, rc2=0, refound=2`，前后扫描 `entries=12/wav=12/n=12/bad=0` 一致，证明 FatFs `f_rename`→列表刷新（正数数量）→新下标→原名恢复整链有效。
验证：`rec_name_host_test: OK`；`ci_check_host.sh` selftest OK + 13/13 raw565 两遍一致；STM32 重建 bin `78453934…` 1,737,640 B（82.86%，+464 B 含板测钩子）/ ELF `33f37e40…` 1,907,008 B，heap0 37,112 B（余 248 B）不变、SRAM2 105,712 B（80.65%，+32 B 板测结果），`check_size_budget` PASS；烧录后 `g_boot_magic=0x594D4731`、`g_shell_rc=0`，`rec_rename_check`、`fs_check`、`sd_check`、`sd_dma_check --hs --repeat 1`、`wav_play_check` 全 PASS。⚠ 边界：UI 输入/IME 提示分支未做人工点击（`rec_rename_result_hint` 全分支由宿主 C 测试覆盖），板级验证走 SWD 测试钩子而非触摸 UI。`r16-freeze` 仍指 `b73e3bc`，不启动 R17。

2026-12-27 十七审 P2/P3（录音重命名测试安全与验证加固，三条均属实）：
- **P2-1 板测钩子缺运行状态保护**：`rec_rename_selftest()` 仅查扫表/空表/临时名残留，未查录音、播放与否，也不查 `REC_RNT.WAV` 是否已被别的录音占用（原先靠 `f_rename` 返回 FR_EXIST 兜底）。修：执行前先判 `g_rec_state != 0`（-95）、`wav_play_busy() || wav_play_paused()`（-94）、列表中已存在 `REC_RNT.WAV`（-93），拒绝即 `step=2` 返回原因码、不动任何文件。
- **P2-2 板测脚本完成判据是时间假设**：固件在真正扫描**之前**就清 `g_rec_scan_req`，脚本等其归零再固定 `sleep 0.4` 只能证明"请求被取走"。修：新增 `.bss_sram2` 诊断量 `g_rec_scan_busy` + 单调完成计数 `g_rec_scan_done`（`audio_rec_scan_poll()` 处理完 +1）；`tools/rec_rename_check.py` 改为等 `done` 变化且 `busy==0`，去掉固定延时，并对拒绝码（-93/-94/-95/-96/-97/-98）输出原因。
- **P3-1 播放下标恢复的失败/边界路径**：`rec_list_build()` 失败分支（挂载/开目录/读到中途出错）清 `s_rec_play_idx=-1`；成功时统一按"在播文件名"用 `rec_resolve_play_index()` 重定位（不再保留下标身份），无播放会话清 -1；`BoardRec_PlayIndex()` 增范围校验（`>= s_rec_list_n` 一律作废返回 -1）；正在播的文件本身被改名时由 `RecRenameCtx.renaming_play` 让下标跟到新位置（原按旧路径找回会误清）；`RecRenameCtx` 由 56 B 缩为 4 B。宿主 C 测试新增 9 项断言覆盖重排换下标、找不到、空名/空表、改名在播文件、越界。
- **P3-2 NOLOAD 非零初值**：`.bss_sram2` 是 NOLOAD（启动由 `board_init_memory()` 清零），`g_rec_rn_rc1/rc2 = -99` 的初值实际会丢（调试器看到 0 与源码不一致）；改为零初始化，测试开始时再显式写 -99。
验证：宿主 `rec_name_host_test: OK`；`ci_check_host.sh` selftest OK + 13/13 raw565 两遍一致；SD 宿主 49/49、9/9、5/5、10/10；STM32 重建 bin `adbca832…` 1,737,872 B（82.87%，+232 B）/ ELF `b9a832d0…` 1,907,104 B，heap0 37,112 B（余 248 B）不变、SRAM2 105,728 B（80.66%，+16 B），`check_size_budget` PASS、无新增编译警告；烧录后 `g_boot_magic=0x594D4731`、`g_shell_rc=0`、`g_rec_scan_busy=0`、`g_rec_rn_rc1/2=0`；板上 `rec_rename_check`（`step=2 rc1=10 rc2=0 refound=2`，前后 `entries=12/wav=12/n=12`）、`fs_check`、`sd_check`、`sd_dma_check --hs --repeat 1`、`wav_play_check` 全 PASS；并实测播放中触发钩子被拒 `rc1=-94`（`g_rec_play_n` 0→1、文件未改动），停止播放后往返恢复正常。⚠ 边界：-95（录音中）与 -93（临时名被占）由代码检查保证、未在板上注入（避免产生/残留测试文件）；扫描脚本对硅上超时/回绕仅做代码级处理，未做慢卡注入。`r16-freeze` 仍指 `b73e3bc`，不移动；不启动 R17。

2026-12-28 十八审 P2/P3（录音重命名测试与播放身份加固，三条均属实）：
- **P2 钩子未覆盖录音准备态**：`audio_rec_start()` 返回 `REC_AGAIN`（等放音淡出 / ES8311 ADC 隔拍重试）时 `g_rec_pending=1` 而 `g_rec_state` 仍为 0，且播放可能已停（`wav_play_busy/paused` 均 0）⇒ 原两条件全部放行，钩子会改卡上文件。修：抽出纯函数 `rec_rename_hook_guard(rec_state, rec_pending, wav_playing)`（`src/rec_name.h`，宿主单测覆盖），`g_rec_pending != 0` 与录音/收尾统一拒 **-95**，播放/暂停拒 -94；`rec_rename_selftest()` 改用之。
- **P3 播放身份按 basename 匹配有跨目录同名风险**：`wav_play_current_name()` 只返回路径末段，音乐 `/YMGUI/MUSIC/REC_0001.WAV` 与录音 `/YMGUI/RECORD/REC_0001.WAV` 同名不同文件，扫描后可能把录音卡误标为在播。修：`wav_play.c/.h` 新增 `wav_play_current_path()` 返回起播完整路径；`rec_list_build()` 改用完整路径与 `s_rec_list[k].path` 匹配（`rec_resolve_play_index` 身份键语义改为完整路径）。
- **P3 临时名冲突预检查只扫列表（上限 64 条）**：目录 >64 条时旧文件不在列表会漏报。修：改用 `f_stat(REC_DIR "/REC_RNT.WAV")` 直接查卡（`FR_OK` 即拒 -93）。
- **验证**：宿主 `rec_name_host_test: OK`（新增跨目录同名路径断言 + 钩子保护 6 项）；`ci_check_host.sh` selftest OK + 13/13 raw565 两遍一致；STM32 重建 bin `65890cb7…` 1,738,000 B（82.87%，+128 B）/ ELF `31ceba5e…` 1,907,244 B，heap0 37,112 B（余 248 B）、SRAM2 105,728 B（80.66%）均不变，`check_size_budget` PASS、无新增编译警告；烧录后 `g_boot_magic=0x594D4731`、`g_shell_rc=0`，`rec_rename_check`（`step=2 rc1=10 rc2=0 refound=2`）、`fs_check`、`sd_check`、`sd_dma_check --hs --repeat 1`、`wav_play_check` 全 PASS。⚠ 边界：录音准备态（-95）与临时名占用（-93）未在板上注入（避免产生录音文件/残留测试文件），由纯函数与 `f_stat` 路径保证；未做跨目录同名文件在板上的实际播放复现（由宿主路径断言覆盖）。`r16-freeze` 仍指 `b73e3bc`，不移动；不启动 R17。

2026-12-28 十九审 P3（录音重命名最后两项加固，两条均属实；十八审三项修复确认成立）：
- **P3-1 `f_stat()` 查重失败关闭**：原实现仅 `f_stat(...) == FR_OK` 拒绝（-93），`FR_DISK_ERR` / `FR_NOT_READY` / `FR_NO_PATH` 等查询失败被当成「目标不存在」继续执行会修改存储卡的测试。修：`src/rec_name.h` 新增纯函数 `rec_temp_name_stat_verdict(fr, FR_OK, FR_NO_FILE)` 与常量 `REC_HOOK_ERR_STAT_FAIL(-92)` / `REC_HOOK_ERR_TMP_EXISTS(-93)` 等；仅 `FR_NO_FILE` 返回 0 允许继续，`FR_OK` 返 -93，其余全部返 -92 失败关闭；`tools/rec_rename_check.py` 对 -92 输出「临时文件名查询失败（f_stat 非 FR_NO_FILE），请检查存储卡」。
- **P3-2 `BoardRec_Rename()` 接口层播放保护**：`third_party/FatFs/source/ffconf.h:271` 为 `FF_FS_LOCK 0`，FatFs 不阻止重命名仍被 `wav_play` 打开的文件；原 UI 路径 `files.c` 在调用前已 `BoardRec_PlayStop()`，但接口自身无防御。修：`BoardRec_Rename()` 入口在 `wav_play_busy() || wav_play_paused()` 时用 `wav_play_current_path()` 完整路径与 `s_rec_list[i].path` 比较，命中即返回 `REC_RN_ERR_PLAYING(-5)` 并把提示映射到 `rec_rename_result_hint()`；现有 UI 停播路径不受影响。
- **宿主测试**：`rec_name_host_test.c` 新增 `f_stat` 三态 6 项断言（FR_OK / FR_NO_FILE / FR_DISK_ERR / FR_NOT_READY / FR_NO_PATH / FR_INVALID_NAME）与 `REC_RN_ERR_PLAYING` 提示断言。
验证：宿主 `rec_name_host_test: OK`；`ci_check_host.sh` selftest OK + 13/13 raw565 两遍一致；STM32 重建 bin `a2c975e8…` 1,738,144 B（82.88%，+144 B）/ ELF `d316e8a8…` 1,907,284 B，heap0 37,112 B（余 248 B）、SRAM2 105,728 B（80.66%）均不变，`check_size_budget` PASS、无新增编译警告；烧录后 `g_boot_magic=0x594D4731`、`g_shell_rc=0`，`rec_rename_check`、`fs_check`、`sd_check`、`sd_dma_check --hs --repeat 1`、`wav_play_check` 全 PASS。⚠ 边界：-92 查重失败与 `BoardRec_Rename()` 在播拒绝（-5）未在板上人工故障注入，由宿主三态纯函数断言与代码路径保证；触摸屏完整重命名输入交互尚未人工验收。`r16-freeze` 仍指 `b73e3bc`，不移动；不启动 R17。按审计建议，录音重命名模块至此收敛，不再继续打补丁。

2026-12-28 二十审 P3（公共接口边界补齐，两条均属实；十九审 f_stat 失败关闭与在播保护确认成立）：
- **P3-1 公开头文件错误码遗漏**：`src/rec_name.h` 已定义 `REC_RN_ERR_PLAYING(-5)`，但 `src/audio_rec.h:139` 与 `third_party/YMGUI/project_Demo/phone_shell/phone_shell_board.h:348` 的函数注释仍只列出 -1..-4。修：两处注释统一补齐 `-5 目标文件正在播放或暂停` / `-6 正在录音或准备中`，`BoardRec_Delete()` 注释同步标明 `<0 = 在播/录音中拒绝`。
- **P3-2 公共接口未覆盖录音中/准备中的 FIL**：`g_rec_state != 0` 或 `g_rec_pending != 0` 时录音引擎持有打开的 `s_f`，且 `rec_list_build()` 会枚举正在写入的录音 .WAV；`FF_FS_LOCK=0` 下 `BoardRec_Rename()` / `BoardRec_Delete()` 缺少录音态防御。修：`src/rec_name.h` 新增 `REC_RN_ERR_RECORDING(-6)` 与纯函数 `rec_rename_record_guard()`；`src/audio_rec.c` 抽出 `rec_file_open_busy()` 统一给 `BoardRec_Rename()` 与 `BoardRec_Delete()` 做「录音/准备态优先拒绝(-6) → 在播完整路径拒绝(-5)」；`files.c` 删除失败分支补 -5/-6 提示，`rec_rename_result_hint()` 同步。
- **宿主测试**：新增 `rec_rename_record_guard()` 4 项断言（idle / 录音中 / 准备中 / 收尾中）及 -6 提示断言。
验证：宿主 `rec_name_host_test: OK`；`ci_check_host.sh` selftest OK + 13/13 raw565 两遍一致；STM32 重建 bin `c7f4a282…` 1,738,416 B（82.89%，+272 B）/ ELF `b52878da…` 1,907,400 B，heap0 37,112 B（余 248 B）、SRAM2 105,728 B（80.66%）均不变，`check_size_budget` PASS、无新增编译警告；烧录后 `g_boot_magic=0x594D4731`、`g_shell_rc=0`，`rec_rename_check`、`fs_check`、`sd_check`、`sd_dma_check --hs --repeat 1`、`wav_play_check` 全 PASS。⚠ 边界：录音中/准备中接口拒绝（-6）与 -5/-6 提示未在板上注入，由宿主纯函数断言与代码路径保证；触摸屏完整重命名/删除输入交互仍待人工验收。`r16-freeze` 仍指 `b73e3bc`，不移动；不启动 R17。按审计建议，公共接口边界已补齐，录音文件管理维护任务收敛，不再继续给该模块加测试钩子。

2026-12-28 二十一审 P3（录音公共接口最后一个缺口，属实）：`BoardRec_Share()` 是仍暴露在 `src/audio_rec.h` / `phone_shell_board.h` 的公共接口（`files.c` 当前已改为调用音乐播放器，未再调用它），但它是唯一未调用 `rec_file_open_busy()` 的录音文件操作接口——`FF_FS_LOCK=0` 且 `FF_FS_REENTRANT=0`，若在录音中复制正在写入的 WAV（头未回填、可能不完整）或在播放中双句柄读同一文件，且同步 512 B 块复制会拖慢主循环、加剧录音环积压。修：`BoardRec_Share()` 入口调用 `rec_file_open_busy()`，录音/准备态返回 `-6`、在播完整路径返回 `-5`；两个公开头文件同步补齐 `0=成功 / 2=下标或路径非法 / 1=复制失败 / <0=在播或录音中拒绝(-5/-6)` 注释。
验证：宿主 `rec_name_host_test: OK`、`ci_check_host.sh` selftest OK + 13/13 raw565 两遍一致；STM32 重建 bin `c7f4a282…` **1,738,416 B（82.89%）/ ELF `b52878da…` 1,907,400 B，与二十审逐字节一致**（`BoardRec_Share()` 当前无调用方，`--gc-sections` 回收，故零 FLASH/SRAM 增量、参考哈希不变）；heap0 37,112 B（余 248 B）、SRAM2 105,728 B（80.66%）均不变，`check_firmware_hash` 2/2；板上 `rec_rename_check`、`fs_check` 复跑 PASS。⚠ 边界：`-5/-6` 公开接口拒绝分支均未做板上故障注入（Share 无调用方、录音中注入会生成测试录音文件），由宿主纯函数与代码路径保证；触摸屏完整重命名/删除输入交互仍待人工验收。`r16-freeze` 仍指 `b73e3bc`，不移动；不启动 R17。按审计建议，录音文件管理模块到此暂时冻结，不再增加测试钩子。

2026-12-28 二十二审（802b804，无 P1/P2，两项 P3 均属实但按审计建议仅记录、不改固件）：
- **P3-1 `BoardRec_Share()` 同步复制可能拖垮播放**：`rec_file_open_busy()` 仅按完整路径拒绝「同文件」在播，若正在播放 `/YMGUI/MUSIC/A.WAV` 同时复制 `/YMGUI/RECORD/B.WAV` 会被放行；而 `src/main.c:1391` 明确 `wav_play_tick()` 必须每拍调用（半缓冲仅 42 ms，漏一拍即卡顿），`BoardRec_Share()` 是单次调用内 512 B 同步整文件读写循环，长文件会阻塞主循环。后续改进点：播放任意文件时拒绝启动同步复制，或将复制改造成分批状态机让主循环继续补数。
- **P3-2 `f_close()` 返回值被忽略**：`BoardRec_Share()` 末尾 `(void)f_close(&sf); (void)f_close(&df);`；`third_party/FatFs/source/ff.c:4159` 的 `f_close()` 内部调用 `f_sync()` 刷新缓存，若最终写回失败仍会返回 `rc=0` 假成功。后续改进点：至少检查 `f_close(&df)` 返回值并置 `rc=1`，失败时可删除目标端不完整文件。
- **处置**：`files.c` 当前无 `BoardRec_Share()` 调用方、固件经 `--gc-sections` 未链接该函数（二十一审字节与二十审一致），两项均非当前交付阻塞；按审计「不为此重新扩展板级测试、保留录音模块冻结」的建议**不改代码、不增测试钩子**，仅记入 `docs/IMPROVEMENT_BACKLOG.md` 维护期后续项。STM32 bin `c7f4a282…` 1,738,416 B（82.89%）/ ELF `b52878da…` 1,907,400 B 不变，heap0 37,112 B（余 248 B）、SRAM2 105,728 B（80.66%）不变；`r16-freeze` 仍指 `b73e3bc`，不启动 R17。

2026-12-28 README 文档审计（基准 `8440dad`，无 P1/P2，全部建议采纳，仅文档微调）：
- **引脚资料冲突（优先处理）**：`README.md` 的 GT9xxx 接线 `PB11=SCL / PB14=SDA / PB12=RST / PB13=INT` 与 `gt9xxx.h`、`touch_port.c` 一致，但 `docs/HEADER_PINOUT.md:56-59` 的厂商原始网络表写 `PB11=CTP-SCL_RTP-SCK / PB12=CTP-SDA_RTP-MOSI / PB13=CTP-RST_RTP-CS / PB14=RTP_MISO`。修：**不覆盖厂商原始标注**，新增「触摸屏接线：厂商原始标注 vs 本工程实测」一节并列两层资料，说明本机 V1.1 板产品 ID `"1158"` 判据与厂商资料包 `RST=PB13/INT=PC4` 的差异。
- **文件管理器措辞收紧**：`README.md` / `README_EN.md` 原「TF 卡目录浏览 / 选择 / 排序 / 删除」改为「固定分类目录浏览 / 选择 / 排序 / 删除（非通用多级目录树，无搜索/复制/移动）；录音支持播放与重命名」，与 `files.c` 头部范围一致。
- **输入法与 QSPI 说明**：限定「零 RAM 占用」指字模与词组词典**数据本身** XIP（候选池/索引仍占 RAM），并明确默认 `YMGUI_IME_PHRASES_XIP=ON` 不代表新板首次烧录已有词组词典，须先 `tools/qspi_provision.py` 灌库。
- **raw565 对拍前提**：补明真机逐帧比对需开启 `YMGUI_PORT_FRAME_MIRROR`（CMake option 默认 OFF，不执行每帧 300 KB 镜像复制）。
- **新增「资源预算与验收边界」**：两版 README 同步当前资源表（Flash 82.89%、heap0 37,112 B / 余 248 B、SRAM1 77.61%、SRAM2 80.66%、ESP32 IRAM 92.99% / DRAM 87.84%）并链接 `docs/SIZE_BUDGET.md`；写明宿主/CI 通过≠全部触摸交互真机验收、≠无线环境必可用、演示应用≠硬件已接入，以及录音文件管理保护与 `docs/IMPROVEMENT_BACKLOG.md` 后续项。
- 固件、参考哈希、CI 配置与冻结标签均未动；`r16-freeze` 仍指 `b73e3bc`，不启动 R17。

2026-12-28 README 措辞勘误（基准 `c2c0ba9`，无 P1/P2，1 项 P3 属实）：`README.md` / `README_EN.md` 资源预算表中「新增全局/大栈缓冲必须放 SRAM1/2/3，绝不进 DTCM `.bss`」易被误读为局部栈变量也能迁出 DTCM —— 当前链接布局中主栈固定在 DTCM（32 KB），局部大数组仍消耗 DTCM；仅全局/静态缓冲可显式指定 SRAM1/2/3 段，DMA 缓冲还须满足可达性与 MPU 缓存属性。两版 README 已改为「新增大尺寸全局/静态缓冲区优先放入合适的 SRAM1/2/3 专用段，避免挤占 DTCM `.bss` 和 heap0；局部栈变量仍需严格控制栈占用（主栈位于 DTCM），DMA 缓冲区必须遵守 DMA 可达性和 MPU 缓存一致性要求」。固件、参考哈希与冻结标签均未动。

**标签策略**：`r16-freeze` 保持指向交付冻结提交 `b73e3bc`；后续文档勘误留在 `main`，不移动冻结标签；仅在固件实际变更时建立新版本基线。

**唯一未闭环（按用户决定不做）**：手机经真实 SPP 推 1 MB / 3 MB 文件验收。

## 四、回归证据（可复跑）

`bash host_check/ci_check_host.sh`（`phone_shell selftest: OK`，13/13 两遍逐字节同）；
`ci/check_build_inputs.py` 2/2；`ci/check_size_budget.py stm32 build/ymgui-h743.elf build/ymgui-h743.bin`
PASS（FLASH 82.82%，heap0 37,112 B）；`ci/check_firmware_hash.py build ci/firmware_reference.sha256` 2/2
（`520faa13… / a6e310c7…`）；`ci/check_size_budget.py esp32 firmware/esp32_uplink` PASS（66.85% / DRAM 87.84%）；
R15 BT 回归：`bt_file_check` B0–B6、`bt_real_check` R0–R5、`bt_failover_check` PASS、20 轮 stress 20/20 全绿（正常 20 / 卡死 0 / OPEN_TO 0 / 其它 0；每轮 50 块，heal/fb/deg/rec/miss/cmdDrop 全 0）。

**诊断工具**：`tools/r11_open_freeze_probe.py`（离线复现器）、`tools/r11_bt_open_stress.py`（含新对账量
`cmdTr/txBytes/fb/spierr/heal`）、`tools/r11_bt_session_soak.py`、`tools/r11_wedge_evidence.py`、
`firmware/esp32_uplink/tools/esp_live_log.py`；`firmware/esp32_uplink/tools/build.sh|flash.sh`（凭据叠加/占位闸门）。
**方法论纪律**：先测量后定性；否证即回退；结论只用可数证据。
