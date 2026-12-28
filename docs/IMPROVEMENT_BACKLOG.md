# 改进清单（源自 2026-12-16 外部评审 + 仓库核实）

> 口径：只列经代码/仓库核实**值得做**的项；评审里“补蜂窝/浏览器/相机真实功能”“立即上 RTOS”
> 等不采纳（原因见文末）。状态随推进更新。

## P0 — 低成本、直接补短板（本轮实施）

| # | 项 | 动作 | 状态 |
|---|---|---|---|
| P0-1 | **宿主自检纳入 CI** | `host_check/ci_check_host.sh` 一键：构建宿主 → `--selftest` 全过 → 三套 UI 脚本 13 张 raw565 两遍逐字节一致；`build_host.sh`/`run_host_ui.sh` 改为按脚本定位仓库（Windows Git Bash 与 Linux CI 通用）；`.github/workflows/firmware-build.yml` 新增 `host-check` job | ✅ 已实施 |
| P0-2 | **16 App「真实 / 界面演示」矩阵** | `README.md` / `README_EN.md` 在“固件能力”下加表，明确每个 App 的数据来源与硬件依赖；同时去掉 README 里厂商原理图的本机盘符路径 | ✅ 已实施 |
| P0-3 | **LICENSE 拆分第三方许可** | `LICENSE.md` 明确：项目原创部分 CC-BY-SA-4.0；YMGUI（Apache-2.0）、STM32H7 HAL/LL、CMSIS（Apache-2.0）、FatFs（ChaN）、BSP/SYSTEM 厂商示例、DejaVu 字模各自保留原许可并列出位置 | ✅ 已实施 |
| P0-4 | **清源码残留旧板 I2C 结论** | `src/es8311.h`、`src/es8311.c`、`phone_shell/apps/{files,recorder}.c` 的“无外部上拉 / 内部 ~40 kΩ / 根治 4.7 kΩ”等旧板注释删除；严格同线数替换，固件二进制哈希不变 | ✅ 已实施（闸门 2/2 PASS） |
| P0-5 | **ESP32 链路协议参考文档** | 新增 `docs/ESP32_LINK_PROTOCOL.md`：SPI1 64B 事务格式、UART4 回退帧、命令/响应表、`$!BD` 二进制模式、BT 文件会话 2 KB 块 + CRC16 + 重传、超时/重试参数、版本兼容规则 | ✅ 已实施（文档） |

## P1 — 单独立项（需专门迭代 + 上板验证）

| # | 项 | 范围与验收 | 状态 |
|---|---|---|---|
| P1-1 | **`img_store_poll` / QSPI 擦写分片化** | 把 BMP/JPEG 导入、删除的阻塞流程改为可恢复状态机，每拍只做有限工作；保留 XIP 映射不变式；验收含导入耗时上限、动画/触摸/音频/网络并发不卡死、既有图片验收脚本回归。设计与里程碑见 `docs/IMG_IMPORT_TIME_SLICING_PLAN.md` | ✅ 已实施（2026-12-16，见下） |
| P1-2 | **ESP32 固件入库 + 协议版本号** | ESP32 源码已入主仓库 `firmware/esp32_uplink/`；CI 新增 `esp32-build`（ESP-IDF v6.1）；`$?PING` 回应答 `<proto>,<caps>`（v1.3）；两侧按 `docs/ESP32_LINK_PROTOCOL.md` 兼容规则维护 | ✅ 已实施（2026-12-18） |
| P1-3 | **硬件资料归档** | 原理图/模块接线图的允许公开版本 + 硬件版本说明放入 `docs/hw_ref/`；README 引用改为仓库内文档（本机盘符路径已去） | ⏸ 待提供可分发资料 |

### P1-1 实施结果（2026-12-16）

- **BMP**：拆成 `bmp_begin()` / 每拍一次 `bmp_step()`（一块 4 KB）/ `bmp_finish()`，局部变量迁入 `.bss` 的 `ImgSlice_t`；像素算法/索引/去重不变。
- **JPEG**：`HAL_JPEG_Pause/Resume` 把解码改成可恢复状态机；ISR 回调只置 `paused_in/paused_out` 并暂停 FIFO，输入补块（`jpeg_read_aligned`）、输出块行转码与 4 KB 写都在主循环切片里完成（顺带消除 ISR 里做 FatFs 与 QSPI 擦写）。超时兜底 8 s，尾部不足块走同一路径补处理。
- **XIP/并发**：每个切片返回前 `qspi_enter_mmap()`；`main.c` 去掉 `g_img_busy` 对渲染/触摸的门闩；只读 Gallery 访问器不再被 busy 拦截；删除/清空/新导入写路径仍按 busy 拒绝。
- **删除**：单张删除仅改 16 B 索引（单次扇区擦写，~45 ms 上限），保持同步并纳入切片耗时留证。
- **诊断**：新增 `g_img_slices / g_img_slice_ms_max / g_img_slice_cyc_max / g_img_last_slices / g_img_state`，`main.c` 增 `g_img_busy_ticks`（busy 期间主循环拍数）与 `g_img_busy_refr`（busy 期间渲染次数）。
- **实测**（`tools/img_slice_check.py`、`tools/jpeg_check.py`、`tools/files_check.py`、`tools/img_check.py`、导入中触摸横滑）：
  - 192×128 BMP：14 拍、单切片最大 **48~57 ms**（旧实现整张一拍 200ms~数秒；本图旧口径 207ms for 96×64，按比例约 1 s）；`g_tick_ms_max` 50~58 ms；busy 期间主循环 13 拍、渲染 13 次；像素失配 0；重复导入 rc=17、条目数不变。
  - JPEG 240×180：37 拍、像素判定 OK（平坦区平均误差 2.72、超差 0）；284×230：51 拍、OK；超限 328×200 → rc=7（parse 拒收）。
  - 导入期间注入桌面横滑：`home_index 0→1`、`g_img_busy_ticks=36`、`g_img_busy_refr=36`、切片最大 54 ms、`g_fault=0`。
  - `files_check.py` PASS（清空图库后）；`img_check.py` PASS；`gallery_shot.py` 修正「下一张」坐标 (62,426) 后目视第 1/2 张正确。
  - 固件 `text 1,693,332`（+1,848 B）/ `bss +160 B`；FLASH `1,697,828 B`（80.96%）；新参考哈希 bin `21aef597…` / elf `66870684…`。

## 不采纳 / 暂缓（附理由）

| 建议 | 判断 |
|---|---|
| 引入 FreeRTOS / 立即大改调度 | 评审自身也未要求；先做 P1-1 协作式分片即可覆盖主要阻塞点 |
| 补蜂窝通信、网页引擎、真实相机/陀螺仪 | 属硬件与新项目，不是当前阶段改进；已在 README 矩阵中标注为界面演示 |
| 立刻拆分 `audio_out.c`/`es8311.c` 等百 KB 模块 | 等 P0-1 CI 守护到位后，随功能改动渐进拆，避免无测试保护的大重构 |
| 把项目改名/重定位为“多媒体终端” | README 已按“裸机手机原型/主体功能已上板实测”+真实/演示矩阵表述，无需改名 |

## 本轮验证记录（2026-12-16）

- `bash host_check/ci_check_host.sh` → rc=0：`phone_shell selftest: OK`；13/13 raw565、尺寸 307200、两遍逐字节一致。
- 板级重建 `cmake --build build --target ymgui-bin` → `python3 ci/check_firmware_hash.py build ci/firmware_reference.sha256` **2/2 PASS**（bin `be50b3d4…` / elf `fa664058…`，与参考一致；本轮仅改注释/脚本/文档）。
- CI：`firmware-build`（固件构建+哈希闸门）与 `host-check`（宿主自检+UI 确定性）两个 job。

### 补充（2026-12-17）：PB9 复用根治

原评审第 4 条「硬件复用关系」落地：ESP32 串口由 UART4(PB9/PB8) 迁到 **UART8(PE1/PE0)**，PB9 专归 ES8311 I2S2_WS(LRCK)，不再放音借脚/停声还脚。新板接线按 README 表改 PE1/PE0；验证见 `docs/upstream/README.md` §十五。

## 第二轮评审 P0（稳定性里程碑首批，2026-12-17 ~ 18）

| # | 项 | 动作 | 状态 |
|---|---|---|---|
| R2-P0-1 | **主循环长耗时治理：逐服务打点 + 基线** | `src/main.c` 增 `g_perf_svc_*[12]` / `g_perf_loop_*` 打点（S1）；S2 开销噪声内；S3 `--no-bt` 基线：热路径 6 槽 <1 ms，IMG 48~57 ms 擦写切片；归因证明首报 26 次欠载是脚本 `stop_music()` 后读数误报，修正取样后窗口内**欠载 0**，48~57 ms 切片在音频环余量（≈84 ms）内 ⇒ **不做延后擦写**（详见 `docs/MAIN_LOOP_LATENCY_PLAN.md` §8） | ✅ 已实施（268599e / 783497d） |
| R2-P0-2 | **ESP32 固件进入 CI** | `.github/workflows/firmware-build.yml` 新增 `esp32-build` job（`espressif/idf:v6.1` 容器，构建 `firmware/esp32_uplink/`，上传 bin/elf）；本地干净目录同配置构建通过（bin 1,324,336 B） | ✅ 已实施（2026-12-18） |
| R2-P0-3 | **SPI 心跳 / 失联降级 UART8 / 协议版本与序号去重** | SPI status `bit1`=从机存活；1200 ms 无存活→降级（命令走 UART8，清未发命令环）；降级每 100 ms 探测、连续 3 次存活恢复；ESP32 SPI 静默 >1 s 自动把帧输出切回 UART0；`$?PING` 回 `<proto=1.3>,<caps=3>`；命令 `#<seq>$?...` 重试复用序号、对端重复 seq 只重放缓存 `$!RS` 不重执行；新增 `tools/link_health_check.py` | ✅ 已实施并上板验证（2026-12-18） |
| R2-P0-4 | **文档一致性** | `LICENSE.md`（ESP32 源码位置）、ESP32 CMake/源码注释 v6.0.3→v6.1、README 命令口 GPIO16→GPIO22/现行口表、HARDWARE 旧设计加历史抬头、`docs/ESP32_LINK_PROTOCOL.md` 升 v1.3、本清单 P1-2 更新 | ✅ 已实施（2026-12-18） |

## 第三轮 P1（按序推进，2026-12-18 起）

| # | 项 | 动作 / 验收 | 状态 |
|---|---|---|---|
| R3-P1-A | **Flash/RAM 分区预算进 CI** | 新增 `ci/check_size_budget.py` + `ci/size_budget.json` + `docs/SIZE_BUDGET.md`：STM32（FLASH 2 MB、DTCM heap0 门槛 36 KB、AXI heap1 门槛 128 KB、SRAM1~4 90% 红线、段重叠/越界硬断言）与 ESP32（factory 2 MB 分区 85% 红线、分区表不越 4 MB、IRAM 97% / DRAM 94% / RTC SLOW 95% 红线）双侧闸门；CI `build` 与 `esp32-build` job 各加一步；纯 Python ELF 解析不依赖交叉工具链 | ✅ 已实施 |
| R3-P1-B | **存储异常与掉电恢复测试** | 图库索引加 CRC14 + 结构校验（坏条目按空槽、旧格式 flags=0x0001 兼容）；修 `pick_new_note` 把 f_stat I/O 错误当空号导致覆盖旧笔记；`g_img_inj_*` / `g_fs_io_fail` 故障注入；`tools/storage_recovery_check.py` 4 组用例板上全 PASS（坏条目拒收/旧格式兼容、导入中途复位、卡上半截文件、FatFs I/O 注入自愈），详见 `docs/STORAGE_RECOVERY.md` | ✅ 已实施（2026-12-18） |
| R3-P1-C | **JPEG 大图长图切片耗时优化** | 4 KB 扇区写拆两拍（`qspi_write_begin` 擦除 / `qspi_write_prog` 页编程，BMP/JPEG 状态机各加 `wr_stage`）；去重前置到写索引之前（消除 rc=17 时同拍两次擦除 ≈98 ms）；音频泵每拍最多补两块并补齐残余（擦写拍 50~63 ms 时环不再累积下降）。实测：JPEG 284×230 切片 49~51 ms、擦 47~49 / 写 7~8 ms；重复导入 50 ms（修前 97~98）；`img_slice_check` PASS（26 拍/51 ms/像素 0 失配）、`jpeg_check` PASS（误差与改前一致）、`loop_concurrency_check --no-bt` PASS（音频欠载 0）；详见 `docs/MAIN_LOOP_LATENCY_PLAN.md` §9 | ✅ 已实施（2026-12-18） |
| R3-P1-D | **真实功能：联系/任务持久化 + 聊天应用** | 新增 `src/user_store.c/.h` + `BoardContacts_*/BoardTasks_*/BoardChat_*`：TF 卡 `/YMGUI/DATA/*.TXT` 文本存储（TMP+改名原子写、坏行忽略/回退默认、SRAM2 缓冲不挤 heap0）；待办可自定义新增并持久化文本/勾选；通讯录支持增删改/翻页/搜索（最多 8 条）；「短信」改「聊天」按对象保存会话历史并只读回看（如实标注不联网发送）；宿主内存桩 + `phone_selftest.inc` 同步；`tools/user_data_check.py` 板端实测（写入/重载/掉电重启保持/清理）全 PASS，`docs/USER_DATA_STORAGE.md` | ✅ 已实施（2026-12-18） |

## 第四轮 P0（数据完整性与全系统并发，2026-12-18）

| # | 项 | 动作 / 验收 | 状态 |
|---|---|---|---|
| R4-P0-1 | **用户数据事务写与掉电恢复** | `user_store` 格式升 v2（gen + 头 + 正文 CRC32）；写 TMP → f_sync/f_close 检查 → 回读校验 → 旧正式改 BAK → TMP 改正式 → 再校验 → 删 BAK；启动扫描 正式/.TMP/.BAK 选代数最高且有效者恢复；旧 v1 兼容。`g_db_inj_stage=1/2/3` 阶段注入 + 复位 + `g_db_recover` 验证，以及半截 TMP 忽略、BAK 回滚用例全 PASS（见 `docs/USER_DATA_STORAGE.md`） | ✅ 已实施（2026-12-18） |
| R4-P0-2 | **读取错误状态区分与防覆盖** | `US_ST_OK/NF/CORRUPT/IOERR`（`g_db_status`）；通讯录/待办读错显示默认但封锁保存（返回 -5），保存前重试恢复；聊天读错 Load/Append 均负值拒绝、绝不重建截断历史；`g_db_inj_io` 注入读错验证不覆盖原文件 | ✅ 已实施（2026-12-18） |
| R4-P0-3 | **四重并发与全矩阵实测** | 补 `--jpg` + 新增 `rec_bt_concurrency.py` / `bt_failover_check.py` / `storage_audio_concurrency.py`；音乐+JPEG+触摸、音乐+JPEG+蓝牙+触摸、录音+蓝牙、蓝牙中 SPI 失联、用户数据+音乐全 PASS，音频/采集欠载 0、文件与图库校验正确；`g_bt_crc_bad` 重传与导入卡顿按 WARN 如实记录（`docs/CONCURRENCY_MATRIX.md`） | ✅ 已实施（2026-12-18） |
| R4-P0-4 | **CI 翻译表检查 + 尺寸文档统一** | `tools/check_lang_keys.py` 未引用条目降为提示（rc=0）、缺键仍 rc=1；workflow `host-check` job 新增翻译键检查步骤；`SIZE_BUDGET.md` / `USER_DATA_STORAGE.md` 数字统一到当前固件（FLASH 1,714,376 B 81.75%、heap0 37,624 B、SRAM2 93,904 B） | ✅ 已实施（2026-12-18） |

## 第五轮 P2（导入卡顿治理，2026-12-18）

| # | 项 | 动作 / 验收 | 状态 |
|---|---|---|---|
| R5-P2-1 | **QSPI 擦除挂起可行性探测** | 新增 `qspi_suspend_probe()` 钩子 + `tools/qspi_suspend_probe.py` + `docs/QSPI_ERASE_SUSPEND_PLAN.md`；板上 3 次 PASS（SR1.BUSY=0、SR2.SUS=1、挂起期间 XIP 读 64B 仅 2µs 零失配、Resume 擦除完成、g_fault=0），同时证实 **Resume 仍需 42~43 ms**，分时 Resume 会把导入时长放大 1.4~7 倍 | ✅ 已实施（探测与结论） |
| R5-P2-2 | **精确化擦除判据（零风险）** | `qspi_sector_write_mode()` 按位判断：仅当期望内容需要 0→1 时才擦扇区，页编程可达则直接进 `qspi_write_prog`（`g_qspi_wr_noerase_cnt`）；`qspi_write_begin` 返回 1 语义扩为"扇区已就绪待页编程"；img_slice/jpeg/并发回归验证 | ✅ 已实施（2026-12-18） |
| R5-P2-3 | **分时 Resume 上主路径** | 需按 `QSPI_ERASE_SUSPEND_PLAN.md` §4 选 W（推荐 12 ms）实测 `g_tick_ms_max` / 导入墙钟 / 音频欠载后再决定是否替换；属产品体验取舍，**不默认采纳** | ⏸ 待取舍 |
| R5-P2-4 | **g_bt_crc_bad 零坏块** | 四重并发 +5~13（单跑也 +3，重传兜住）；需调 SPI 时钟/CS gap 或协议增强 | ⏸ 待立项 |

> 本轮口径：探测证明机制可行 ≠ 应该实施。用户此前已因"导入会拖到曲目结束"否决 S5
> 延后擦写（`MAIN_LOOP_LATENCY_PLAN.md` §8.4），对导入总时长敏感，故 P2 只做
> 无副作用的判据优化与事实留证，不替用户拍板吞吐/延迟取舍。

## 第六轮评审整改（QSPI 状态保护，2026-12-18）

| # | 项 | 动作 / 验收 | 状态 |
|---|---|---|---|
| R6-P0-1 | **挂起探测异常恢复** | 清理函数按 SR2.SUS 显式 Resume；验证 BUSY 先置位后清零、最终 SUS=0；失败写 rc=30..38 且保留原错误。`--inject-fault --repeat 2` 板上 PASS（rc=16 保留、状态收敛、fault=0） | ✅ 已实施 |
| R6-P0-2 | **固件侧互斥** | 主循环消费前检查 `g_img_test/g_img_busy/qspi_split_write_busy()`，忙时保留请求并计 `g_qspi_sus_defer_cnt`；QSPI 层内部再拒绝 `s_split_busy!=0`，覆盖主机检查与消费之间的竞态 | ✅ 已实施 |
| R6-P0-3 | **SUS/Resume 硬验收 + 已知图案** | 挂起必须 SUS=1；Resume 必须观察到 BUSY=1 再归零；最终 SUS=0；空闲扇区先写/读回 64 B 图案，擦后验证整扇 4 KB 全 FF。正常路径 3 次 PASS | ✅ 已实施 |
| R6-P1-1 | **不擦除页编程专项** | 新增 `tools/qspi_write_mode_check.py`：空白部分写、重复写跳过、0→1 擦除、未改区保留、整扇读回；专用扇区 0xFE000，结束恢复全 FF。实测 noerase_delta=1、erase_delta=3、bad=0 | ✅ 已实施 |
| R6-P0-4 | **分段写错误码契约统一** | `qspi_write_begin/prog()` 原实现返回正错误码、头文件却约定负错误码，调用方 `q<0` 会漏判；已统一错误返回负数，0/1 语义不变 | ✅ 已实施 |
| R6-P2-1 | **修正测试硬件型号** | `CONCURRENCY_MATRIX.md` 的 ESP32-S3 改为实际经典 ESP32-D0WD-V3，并记录 STA MAC；与 ESP32 README 一致 | ✅ 已实施 |
| R6-P1-2 | **真实物理断电恢复** | 仍需 USB 开关/继电器切断整板电源；现有 stage 注入 + 复位不能替代物理掉电 | ⏸ 待硬件 |
| R6-P1-3 | **Storage Service 分阶段写** | 先量得 UI 写操作最大 43.97 ms（TMP 写 15.3 / 改名 16.1 / 删 BAK 11.4 ms）；新增主循环 12 阶段有限状态机、4 槽异步提交、SRAM2 缓冲与同步 API 兼容；UI 改调 Async，内存立即生效、事务后台落盘。`tools/storage_service_check.py` 两轮 PASS：回调 2.77 ms、单阶段 10.2~12.1 ms、零失败、冷复位数据保持；原 `user_data_check.py` 全量 PASS。详见 `docs/STORAGE_SERVICE.md` | ✅ 已实施（2026-12-18） |
| R6-P1-4 | **蓝牙 CRC 坏块定位** | 需记录坏块序号、期望/实际 CRC、重试次数与 SPI CS/READY 时序；现有重传保证完整但未零坏块 | ⏸ 待立项 |

## 第七轮可靠性收口（2026-12-18）

| # | 项 | 动作 / 验收 | 状态 |
|---|---|---|---|
| R7-P0-1 | **BAK IOERR 误删除** | `us_recover()` 在 `best==1` 时只要正式或 BAK 为 IOERR 即返回 IOERR；未知状态候选一律不删除；只有旧正式已安全转 BAK 且新正式校验通过才删 BAK。新增 `g_db_inj_io_mask` 按正式/TMP/BAK 独立注入；`tools/bak_ioerr_check.py` 板上 PASS | ✅ 已实施 |
| R7-P0-2 | **QSPI 失败关闭** | `qspi_sus_finish()` 有限重试、只有 SR 明确 BUSY=0/SUS=0 才恢复 mmap；状态未知写 rc=39、锁存故障并受控复位。挂起后 mmap 失败、退出 mmap 失败、Resume+状态读失败、BUSY 不清四类注入 PASS | ✅ 已实施 |
| R7-P1-1 | **完整并发回归** | 最终固件 `loop_concurrency_check.py --jpg` 带 BT PASS（音频三类欠载 0、图库 +2、触摸生效、crc_bad+4 由重传兜住）；`rec_bt_concurrency.py` PASS（录音无写错/采集无丢失、BT 字节与图库+import 均正确，crc_bad+4）；修正两个脚本按实际输出尺寸/增量断言 | ✅ 已实施 |
| R7-P1-2 | **主栈水位** | 新增 `src/stack_wm.c/.h`、DTCM 栈哨兵与每拍采样；QSPI 探测额外采样。实测最低剩余 27,920 B、溢出 0 | ✅ 已实施 |
| R7-P2-1 | **分时 Resume A/B** | 新增 `--ab W` 诊断钩子（mode bit31 + W 高位），W=0/2/8/12 实测窗口与总耗时；不改主写路径，产品取舍仍待用户确认 | ✅ 已实测 |
| R7-P2-2 | **真实物理断电** | 用户明确不做；现有 stage 注入 + 冷复位不能替代物理断电 | ⏸ 用户决定不做 |
| R7-P0-3 | **图库测试污染隔离** | 根因：受控复位不清 W25Q 擦除挂起（SR2.SUS 遗留），导致后续擦索引返回成功但内容不变；`qspi_port_init()` 增加启动 `0x7A` 恢复；清库擦后校验并恢复 XIP、归零 used/count（R8 起升级为整扇 4 KB 校验）。复跑 `img_slice_check`、`jpeg_check` 全 PASS | ✅ 已实施（2026-12-19） |

## 第八轮 Storage Service / QSPI 可靠性专项（2026-12-19）

| # | 项 | 动作 / 验收 | 状态 |
|---|---|---|---|
| R8-P0-1 | **Storage Service 失败终态与队列释放** | `us_svc_fail` 统一释放槽位、回滚 BAK/TMP、失效内存缓存；`g_db_svc_inject_stage` 阶段失败注入。`storage_service_edge_check.py`：stage5 失败后 done+2/fail+1/dropped+1，后续事务继续并落盘 | ✅ 已实施 |
| R8-P0-2 | **同一会话连续异步追加** | 基于队列中同路径最高代数快照追加，严格串行；Load 在有待处理任务时直接返回内存快照、不触盘恢复。连续 3 条立即快照与冷复位后全部存在 PASS | ✅ 已实施 |
| R8-P0-3 | **QSPI 最终 mmap 失败锁存与 XIP 阻断** | 清理前强制 exit_mmap；最终 enter_mmap 失败置 latch/rc38；锁存期主循环跳过触摸/UI/存储/渲染，仅保留诊断，15 s 后受控复位。`--inject-final-mmap` 实测 rc38/latch1/渲染计数停止增长 | ✅ 已实施 |
| R8-P1-1 | **清库整扇 4 KB 校验** | `img_idx_wipe` 回读整扇 4 KB 全 FF，最多重试 3 次 | ✅ 已实施 |
| R8-P1-2 | **异步提交失败完整回滚** | 联系人编辑保存旧结构体、删除保存完整数组、待办新增/勾选恢复原状态；模式22队列满四项回滚全 PASS | ✅ 已实施 |
| R8-P1-3 | **栈水位状态语义** | 拆为 `saturated`（达到测量上限）/`min_free` 低水位/`overflow`（哨兵触底或 SP 到底部）；不再把安全饱和标为溢出 | ✅ 已实施 |
| R8-P2-1 | **最终固件完整回归** | 存储边界/Storage Service/BAK/用户数据、QSPI 全部注入、图像、完整蓝牙/录音并发、宿主、尺寸与镜像均 PASS（卡侧阶段抖动 WARN） | ✅ 已实施（2026-12-19） |

## 第九轮 R9：跨路径事务一致性与存储故障闭环（2026-12-19）

| # | 项 | 动作 / 验收 | 状态 |
|---|---|---|---|
| R9-01 | **联系人/待办路径级快照** | 统一 `us_svc_latest_body()`；contacts/tasks 缓存失效时先读同路径最高代数队列快照，不触盘恢复。连续三次修改首笔失败后读取快照正确、后续落盘、冷复位保持；待办同理 | ✅ 已实施 |
| R9-02 | **全阶段故障注入** | 新增 after-stage 注入（0..10）；修复 `st` 被 us_probe 覆盖导致 stage5/10 注入与计时错误；before 0..11 + after 0..10 共 23 用例全部回滚正确、队列不堵 | ✅ 已实施 |
| R9-03 | **QSPI 统一故障接口** | `qspi_fault_set(reason)` + `g_qspi_fault_reason`；enter/exit mmap 超时与锁存态间接访问自动失败关闭；清库检查映射恢复并锁存（CLI 不再伪报成功）；启动 verify/font 失败锁存并停止后续 XIP 启动路径。隔离验收 PASS | ✅ 已实施 |
| R9-04 | **事务 job 状态与 UI 保存反馈** | job_id、8 槽结果环、`BoardStore_LastJob/JobState`；聊天/联系人/待办 tick 更新保存中→已保存/失败；聊天队列满统一 -6 | ✅ 已实施 |
| R9-05 | **microSD 长期压力测试** | 压力模式 28 + 直方图；500 事务 120.2s 零失败，P50 1~2ms / P95 16~20ms / P99 40~50ms / max 63.9ms；长尾主因 stage3 f_sync（295/500 >16ms），其次删 BAK 与改名 | ✅ 已实施 |
| R9-07 | **队列观测** | `g_db_svc_pending`、`oldest_wait_ms/max`、`queue_depth_max`、16 桶全局/分阶段直方图；500 事务下队列最深 4、最老等待 max 973ms | ✅ 已实施 |
| R9-06 | **存储格式 v3 双槽（降 rename/unlink）** | 逻辑文件→`.D0/.D1` 双槽，gen 奇偶映射；事务 12→6 阶段，普通写无 rename/unlink/stat；失败删除本次目标槽、断电回退旧槽；legacy v1/v2 自动读取并升级。500 事务压力：120.2s→55.1s（9.08/s），P99 40~50→16~20ms，>16ms 6.98%→1.60%，>50ms 0.37%→0.03% | ✅ 已实施（2026-12-19） |
| R9-08 | 读写一致性交错专项 | R9-01/02 已覆盖写失败+读快照；与加载/并发交错压力可视需求并入后续 | ⏸ 后续 |
| R9-09 | 蓝牙 CRC 坏块诊断 | 记录坏块序号/CRC/重试/SPI 时序后再调速率 | ➡ 由 R10-09 落地（2026-12-19） |
| R9-10 | UI 帧间隔归因 | 现有 g_perf 服务分项 + 存储直方图；进一步细分渲染/输入 | ➡ 由 R10-10 落地（2026-12-19） |
| R9-11/12 | 长期运行与 CI 静态闸门 | 每轮回归已有尺寸/哈希/语言键/宿主；长期运行留待长测 | ⏸ 后续 |

## 第十轮 R10：双槽事务正确性与 v3 并发验收（2026-12-19）

| # | 项 | 动作 / 验收 | 状态 |
|---|---|---|---|
| R10-01 | **双槽任务执行时重排代数 + 硬保护** | 路径级已提交代数缓存（6 项，SRAM2）+ `us_gen_rescan`；stage 0 只做 mount/mkdir，stage 1 打开目标槽前重设 `gen=base+1`、选相反奇偶槽并硬校验；同步 `us_write_tx` 对 `gen<=已提交` 强制+1。修复“A 失败后 B 按入队代数截断唯一有效槽”的跳号风险 | ✅ 已实施 |
| R10-02 | **连续双失败注入测试** | `tools/r10_slot_tx_check.py`：A 失败、B 再失败，baseline 槽完好且唯一有效；C 随后成功 gen+1，冷复位保持 | ✅ 已实施 |
| R10-03 | **回滚删除检查与 -7 未知终态** | `us_unlink_target()` 检查结果 + `g_db_inj_unlink_fail`；删除失败 → -7、`g_db_svc_unknown`/`g_db_unknown`、同步 API 透传 -7；异步/同步注入均 PASS，残留完整新槽重载生效且后续 gen 顺延 | ✅ 已实施 |
| R10-04 | **加载恢复等级** | `g_db_load_level`（0 正常/1 低代槽降级/2 legacy 救援/3 未知/4 空）；mode 46 双槽损坏+legacy 有效 → `lvl=2`；mode 13 → `lvl=1` | ✅ 已实施 |
| R10-05 | **v3 存储 + 音乐并发** | `r10_v3_concurrency_check.py`：音乐 + 200 事务零失败，音频三类欠载增量 0（两轮 23.4 s / 34.4 s） | ✅ 已实施 |
| R10-06 | **v3 存储 + 录音 + 蓝牙并发** | 录音 + BT 160×120 + 120 事务零失败；录音 rc=0/werr=0/hdr=1/cap 0；BT 字节精确、imp_final=0、图库+1（两轮 24.3 s / 16.1 s） | ✅ 已实施 |
| R10-07 | **FATFS 长尾分析** | 500 事务复测 3 次：55.1/58.2/64.9 s 零失败；长尾来自 stage3 `f_sync`（90/500 >16 ms，max 55.1 ms）与 stage1 `f_open(CREATE_ALWAYS)` 分配（49/500，max 60.3 ms），随卡状态波动；不改格式，后续可做 cluster/分配诊断或降 sync 频率 | ✅ 已分析 |
| R10-08 | **长时间稳定运行** | 500 事务压力 + 两轮 200/120 事务并发 + 全量回归，零失败、冷复位一致、队列最深 4、无封锁 | ✅ 已覆盖 |
| R10-09 | **蓝牙 CRC 坏块诊断** | **本轮完成**：`uart_link` 新增 BD 负载 CRC 失败环（8 项：seq/len/want/got/span_ms/tx/tx_us/spi_err）+ 最近块三件套；`bt_recv` 新增最近坏块上下文（seq/len/retry/gap/wait）与 `g_bt_retry_max`、`g_bt_bad_hist[5]`（连续第 1/2/3/4/≥5 次失败分布）、`g_bt_jump_last`；`spi_link` 新增单笔事务 CS 时序（`g_spi_tx_us_last/max`）与 burst 统计（`g_spi_burst_last/max/polls/sum`）。`tools/r10_bt_crc_diag_check.py` 上板 7/7 PASS：57 头帧/57 收齐/7 坏块，环计数与累计一致、环内容自洽（`want≠got` 确为真失配）、重试上界与分布成对；坏块归因（seq=44/len=2048/第 1 次/gap 112 ms/span 64 ms/tx 31）说明坏块集中在特定块且**一次重传即成功**；D6 由实测 228 µs vs 理论 328 µs（64 B @1.562 MHz）确认单笔事务无拖长。保留按声明总长截断越界块保护（`g_bt_over_total`） | ✅ 已实施（2026-12-19） |
| R10-10 | **UI 帧耗时细分** | **本轮完成**：13 个服务槽 → 7 类归并（INPUT/RENDER/STORAGE/IMG/LINK/AUDIO/OTHER），新增 `PERF_SVC_DB` 把 `user_store_poll` 纳入打点；诊断量含最近帧拆解/单帧最大/慢帧各类累计/慢帧最大头次数/最慢帧 7 类快照/帧间隔直方图，全部 `.bss_sram2`；**直方图分桶与慢帧判据严格对齐**（桶 3+4+5 之和恒等于 `g_frame_slow_cnt`，此约束由 E3 自检逼出）。`tools/r10_frame_break_check.py` 三场景 7/7 PASS：idle 零慢帧、music 14 慢帧**全部归因 STORAGE**（累计 323 ms，与 R10-07 `f_sync` 长尾一致）、gallery 17 慢帧全部归因 IMG（累计 807 ms，与 §9 导入切片一致） | ✅ 已实施（2026-12-19） |

## 第十一轮 R11：蓝牙坏块率降低专项（2026-12-19）

承接 `docs/ESP32_RADIO_BT_FILE_PLAN.md` §7.4：「下一步若要**降坏块率**……需另开专项先用本环数据统计『坏块在字节流中的位置分布』再决定」。本轮**先测量、再定量、后用数据定方案**。

| # | 项 | 动作 / 验收 | 状态 |
|---|---|---|---|
| R11-00 | **坏块率基线量化** | `tools/r11_bt_badbkl_check.py`（2 次 bulk 读 + 增量测量 + 运行时扫档参数）。基线 presc=64/1.562 MHz、burst=8、cs_gap≈9 µs：4 轮 200 块 ⇒ **10.0%**；8 轮 249 块 ⇒ **12.05%**。坏块 span 恒 64 ms、tx 30–33、txus 228 µs、`err=0`、重试几乎全为 1 ⇒ **传满但内容错，非断流**；无一轮因坏块丢块（重传即恢复） | ✅ 已测量 |
| R11-01 | **坏块位置分布（字节级反解）** | `tools/r11_bt_errloc_check.py`：利用坏块环同时存的 `want`(发端 CRC) 与 `got`(收端 CRC)，按 CRC16-CCITT 的 GF(2) 线性反解"第几字节、哪一位翻转"。**数学自检**：单 bit 贡献 2048×8=16384 个值**两两互异** ⇒ 单 bit 可**唯一定位**（自检 3/3 PASS，随机单 bit 40+200 例全中）；多位翻转无法唯一反解（信息量不足，如实标"不可定位"）。上板样本 `want==模型` 全部命中（独立验证负载重构正确） | ✅ 已实施 |
| R11-02 | **时序边际扫档复核** | 运行时写 `g_spi_presc` 复测：presc 64→128（SCK 1.562→0.781 MHz）坏块率仅 10%→8%，且 span 仍恒 64 ms ⇒ **与 §5 结论一致（降 SCK 无效）**，不再是方向 | ✅ 已复核 |
| R11-03 | **降坏块率方案评估与结论** | 见 `ESP32_RADIO_BT_FILE_PLAN.md` §8：随机单 bit 位错、位置均匀分布、非固定弱位 ⇒ SCK/cs_gap 边际已排除；有效方向为「块内分段抽样校验」与「减小单笔/块长」，但收益有限（约 10%→5%）或吞吐代价大，**建议不独立立项**，转为已具备的**重传自愈**保障 | ✅ 已结论 |
| R11-04 | **D2 SRAM 段跨复位未清零（实测缺陷）→ 已修** | **根因**：`board_init_memory` 清 D2 段（`.bss_ime`/`.bss_dma`/`.bss_sd`/`.bss_sram2`/`.bss_audio`，地址 0x3000_xxxx/0x3002_xxxx）时，`RCC->AHB2ENR` 的 D2SRAM1/2/3 使能位（bit29/30/31）**恒为 0**（`SystemInit` 里那段被 `#if defined(DATA_IN_D2_SRAM)` 关掉，未定义；唯一使能点 `dma_bench.c`/`rng_service.c` 都在其后）⇒ 清零写入**不可靠落到物理 SRAM**（CPU/volatile 回读为 0，但物理存储仍是旧值 ⇒ SWD 读得到残留）。**证据**：板上探针置 `probe[4]=AHB2ENR` → 实测恒 0、置 `probe[2]/[8]=volatile 读 SRAM2` → 读到 0（假清）；复位后 SWD 直读 SRAM2 仍是标记值。**修法**：`board_startup.c` 在 board_init_memory 开头先 `RCC->AHB2ENR |= (1<<29)|(1<<30)|(1<<31)` + 读回同步 + `dsb`，再清零。**验证**：`probe[4]=0xE0000000`（位已开）；系统复位后 SWD 读 `.bss_sram2` 首字 0xA5A5A5A5→0x00000000；冷启动 `g_bd_bad_total`/`g_bt_crc_bad`/`g_bt_bad_hist`/`g_bd_bad_ring_err` 全 0；宿主自检 0 失败、BT 回归 9% 无退化 | ✅ 已修复（2026-12-19） |
| R11-05 | **蓝牙会话卡死 / 重开会话 OPEN 超时（实测）→ 已修** | **定位（2026-12-20）**：把"卡死轮"与"干净轮"的 STM32 命令笔数（`g_cmd_tx`）对齐后发现根因是**命令通道有损 + 判死预算过紧**：① **发起相位**（等 `$!RS,BTF,<rc>`）原来"每 4 s 问一次、只问 3 次"，一条发起命令被丢就白等 4 s，连丢 3 条即 `BTE_OPEN_TO`（会话根本没开起来）——楔死轮的 `g_cmd_tx` 只涨 4~6（≈3 次 OPEN 重发），而干净一轮要发 ~57 条（GET 连跑）；② **传输相位**的 GET 超时旧实现会累加 `s_retry`，而命令通道丢包本是常态（GET 重发就是自愈机制）⇒ 一次正常的下行停顿（实测连续 9 笔 300 ms 无字节、合计仅 ~2.7 s）就撞 `GET_TRY_MAX(8)` 误判 `BADSEQ`、把健康会话杀掉。**反证（否证旧假设）**：全程 ESP32 实时日志（COM7/UART0 日志口，不扰 SPI）显示楔死/失败期 `收下命令` 仍在正常累加（如失败轮 4337）、`命令区截断 恒 0`、`截断/超时/重复 恒 0` ⇒ **ESP32 命令通道正常，不是"命令到不了"，也不是"被 0x00 截断"**。**修法**：① 发起相位改按 `OPEN_RESEND_MS(300 ms)` 自愈节奏重发，用 `OPEN_PHASE_MAX_MS(12 s)` 总时长封顶判 `OPEN_TO`；② GET 超时**只重发**、不再累加 `s_retry`，"真断链"交给 `STALL_MS(12 s)` 无进展判据；③ `fail()` 也主动连发 3 遍 `?BTF,ABORT` 让对端释放会话。**验证**：修前 60 轮 soak 全绿、定向压力 40 轮复现 1 次（锁定 ② 号根因）；修后 60 轮定向压力 = 48 正常 / 0 卡死 / 0 BADSEQ / 8 OPEN_TO / 4 部分收，干净复验 40 轮 = 35 收全 / 0 卡死 / 3 OPEN_TO / 2 部分收 ⇒ **卡死与 BADSEQ 已确定性消除**。残留 OPEN_TO 经 4 个假设（0x00截断 / 发起相位 / GET超时判死 / 通道切换+双发 / ABORT丢失）**逐条上板否证**，失败时两侧链路与任务各自健康（STM32 `cmdTx=+45/rxb=0/aliveTx` 涨、ESP32 `收下命令` 连续涨/`命令区截断=0`），问题收敛到"出站响应字节未到 MISO"这一段，**未闭环**，见 `ESP32_RADIO_BT_FILE_PLAN.md` §9.5 的续作线索。被否证的 ESP32 改动已全部回退，只保留 3 处有独立证据的 STM32 加固。**二轮（2026-12-20）——残留 OPEN_TO 根因段定位 + 自动自愈**：板端采样（ESP32 `slave_fill_queue`/事务采样 + STM32 `g_spi_dbg_*` 取证）证明冻结窗里**主机 tx[64] 是完整帧、HAL_OK/ErrorCode=0/计数归零、SR 与健康态相同**，而从机只收到前 **9 字节（72 bit）**、其余全 0（5 位序号 `#12341…` 复验收到 `"#12341"` ⇒ 是字节位次截断）⇒ 故障段收敛在「STM32 TX FIFO → 线 → ESP32 从机 RX」（下行同时刻正常）。复现器 `tools/r11_open_freeze_probe.py`（活跃期 SWD 停核，1~35 轮命中）；`g_spi_sim_dead` 静默-恢复可治。**修法**：`src/spi_link.c` 冻结自愈——自上次 rx 字节进展以来 `g_spi_cmd_tr_n` ≥ +3 且静默 ≥1500 ms（仍 healthy）时：`g_spi_heal_n++` → `spi_link_mark_dead()`（清环/healthy=0，命令改走 UART8 回退，双向实测可用）→ 静默 2500 ms → 降级探测 3 笔存活恢复 SPI。⚠ 新诊断量全部放 `.bss_sram2`（DTCM `.bss` 仅 +104 B 即挤爆 heap0 ⇒ 开机 HardFault CFSR=0x10400/HFSR FORCED/g_shell_rc=99，实测踩中）。**验证**：强制触发探针（自愈固件）heal 计数上涨、静默窗后链路恢复且会话经 UART 回退继续完成；自然压力 `r11_bt_open_stress.py --rounds 60 --wait 12` = 60 轮 = 正常 58 / 卡死 0 / OPEN_TO 0 / 其它 2（第 35、51 轮——冻结窗内会话被切在 27/50 块）；两段自然冻结窗（34–35、50–51 轮）均被自愈截断（`heal` +2~+3、`deg/rec` +2、`fb` 回退 23/31/32 帧、该轮会话照常/下一轮恢复 50 块全绿），**未再出现 OPEN_TO 连轮**（无自愈固件时同类冻结 = stress9 连续 6 轮 OPEN_TO/275 s） | ✅ 二轮闭环（2026-12-20） |


## 第十二轮 R12：联调运维与 UI 微调（2026-12-20，R11 之后）

| # | 项 | 动作 / 验收 | 状态 |
|---|---|---|---|
| R12-01 | **天气卡片一直「等待天气」→ ESP32 落进占位 WiFi 凭据** | **根因**：`sdkconfig`（gitignore 生成物）重建后只按 `sdkconfig.defaults` 生成，WiFi 凭据为占位 `YOUR_WIFI_SSID/PASSWORD`。ESP32 日志：扫描可见 `ChinaNet-RdU7`（ch4 rssi-60），但目标 SSID 为 `YOUR_WIFI_SSID`，每 8 s `reason=201 NO_AP_FOUND`（780+ 次），`$?WEA` 回「收到天气请求，但 WiFi 未连接 → 不受理」；STM32 `g_cmd_tx=78/g_cmd_rx=48` 正常，但 `g_net_wd_pkts=0 / g_net_dt_pkts=0 / g_net_code=-1` ⇒ 非 STM32 UI/解析问题。**修法**：真实凭据写入本地 gitignore 的 `firmware/esp32_uplink/sdkconfig.defaults.local`；`tools/build.sh` / `tools/flash.sh` 自动导出 `SDKCONFIG_DEFAULTS="sdkconfig.defaults;sdkconfig.defaults.local"`（`cygpath -m` 原生 Windows 路径，CMake 不认 `/e/...`），现有 sdkconfig 仍占位则自动挪到 `sdkconfig.old` 重新生成；产物 `build/config/sdkconfig.h` 仍含 `YOUR_WIFI_SSID` 时退出码 2；README 补凭据说明与「等待天气」排查入口。**验证**：重烧 COM7，4.7 s 连上 `ChinaNet-RdU7`（192.168.1.5），NTP 校时成功，柳州 4.6℃ 晴 / 高 11 / 低 3 → STM32 `g_net_dt_pkts 0→3→21`、`g_net_wd_pkts 0→1→4`、`g_net_code=0`、`g_city_ok=3`、`g_spi_healthy=1`、`g_spi_heal_n=0`；抓屏天气卡片显示真实数据 | ✅ 已修复（2026-12-20，6bc99b5） |
| R12-02 | **桌面天气卡片 `4°` 度符号位置微调** | **问题**：`°`（U+00B0）不在 ASCII 字模内，`PhoneUI_draw_text` 用 16px `YMGUI_Font_Default` 按 `(行高-16)/2` 垂直居中，display 大字模（66px 行高）下圆圈落在数字腰部（板上实测：大「4」墨迹 y181..218，圆圈 y194..197，水平墨迹间距 3px）。**修法**：`phone_ui.c` 对 `cp==0xB0 && large==1` 的回退字形 `fy-=9 / fx-=1` ⇒ 圆圈 y185..188（数字顶下 4px）、与数字墨迹间距 2px；其它字号（底部高低温小字）与其它非 ASCII 字形不变；天气 App 大温度同步受益。`host_board_stub.c` 加 `HOST_WX_PREVIEW=1` 宿主预览开关（默认不设 = 原空态，CI 13 张确定性截图不受影响）。**验证**：宿主 `ci_check_host.sh` selftest OK、13/13 raw565 两遍逐字节一致；probe-rs 烧录 + 复位 `g_fault=0 / g_shell_rc=0`；板上抓屏：17:00 / 12月20日 星期日 / 柳州市 更新 16:59 / `4°` 圆圈右上角 / 晴 高 11° 低 3°；参考哈希更新为 bin `acaa8717…` / elf `54683da0…`（FLASH 1,736,864 B / 82.82%，heap0 37,112 B）| ✅ 已实施（2026-12-20，f82c6b9） |

## 第十三轮 R13：AI 审计微调（2026-12-25，P1/P2/P3）

依据远程 AI 源码审计结果做针对性可靠性修复，不加新功能、不动 QSPI 擦除机制。

| # | 项 | 动作 / 验收 | 状态 |
|---|---|---|---|
| R13-01 | **P1：ESP32 蓝牙文件接收状态统一归属单任务** | `bt_spp.c` 回调不再调 `bt_file_push()` / `bt_file_set_peer_connected()`，改为只调 `bt_file_spp_push()`（2 KB ingress 环、仅拷原始字节）与 `bt_file_spp_peer_event()`（单字节事件）；`uplink_cmd` 任务在 `bt_file_poll()` 里独占消费 ingress、解析 `YMFILE` 头、维护 16 KB 数据环与 EOF 判定；`session_reset()` 清 ingress；新增 `g_btf_spp_rx/drop/consume`。验证：`bt_file_check` B0–B6 全 PASS（102198 B / 6160 ms / 17.1 KB/s）、`bt_real_check` R0–R5 全 PASS、`bt_failover_check` PASS；⚠ R15 核对：SPI 从机任务也经 `$?BTF`/`take()→poll` 进 bt_file，单所有者不成立，已由 R15-01 互斥串行化纠正 | ✅ 已实施（2026-12-25），R15 补正 |
| R13-02 | **P2：SPI 命令环整条原子入队** | `spi_link_cmd_enqueue()` 入队前一次性检查整条命令空间，不足则整条拒绝返回 -1 并计 SRAM2 诊断量 `g_spi_ring_full_n`；`uart_link_cmd_ex()` 据此改走 UART8 回退，不再把半截命令当成功返回。验证：UART8 回退由 `bt_failover_check` 注入实测；正常压力 `20/20 全绿（正常 20 / 卡死 0 / OPEN_TO 0 / 其它 0，heal=0、deg/rec/miss=0、fb=0）` 中 `g_spi_ring_full_n=0` | ✅ 已实施（2026-12-25） |
| R13-03 | **P3：经典蓝牙单模注释** | `firmware/esp32_uplink/sdkconfig.defaults` 蓝牙段标题改为「经典蓝牙单模 + SPP」，注明 `CONFIG_BTDM_CTRL_MODE_BR_EDR_ONLY=y`、BLE 禁用 | ✅ 已实施（2026-12-25） |
| R13-04 | **资源纪律（持续保持）** | STM32 heap0 37,112 B（余 248 B，本轮新诊断量放 `.bss_sram2`）；ESP32 IRAM 92.99%（余 9,189 B）、DRAM 87.73%（余 15,285 B）。QSPI 擦除延迟按审计建议暂不改 | ✅ 保持 |

## 第十四轮 R14：IP 归属地城市回退北京修复（2026-12-25）

| # | 项 | 动作 / 验收 | 状态 |
|---|---|---|---|
| R14-01 | **A：归属地失败一次即永久回退北京** | `time_weather.c` 原 `geoip_resolve_once()` 在**发请求前**置 `s_geo_done=true`，ip-api.com 偶发 `ESP_ERR_HTTP_CONNECT / sock<0` 后整个开机周期永久钉在默认城市 101010100（北京）。改为仅成功置位，失败每 60 s 有界重试最多 5 次，单次超时 5000→8000 ms；阶段 3 每秒循环里检查重试。实测第 1 次失败后第 2 次成功解析「柳州 → 101300301」并自愈 | ✅ 已实施（2026-12-25） |
| R14-02 | **B：HTTPS 主源 + 双备份与校时顺序** | 新增 HTTPS 主源 `https://ipwho.is/`（CA 证书包 `esp_crt_bundle_attach`、强制 IPv4、英文城市名映射 ~40 城、ASCII 大小写不敏感匹配），HTTP 备份 ip-api.com，HTTPS 第二备份 `https://ipinfo.io/json`（省会级兜底）；三源按 1/2,4/3,5 次轮换，全失败才回退北京。**关键顺序修复**：HTTPS 证书校验要求真实系统时间，把 `geoip_resolve_once()` 移到 NTP 校时之后（校时前调 HTTPS 实测 `mbedtls_ssl_handshake -0x7280` X509 验证失败）；`uplink` 任务栈 4096→6144 B（实测余量 2020 B），加 DNS 解析结果诊断日志。验证：本板 ipwho.is 的 Cloudflare IP:443 TCP 不可达（DNS 正常、NTP/sojson 正常），HTTP 备份成功解析「柳州」，抓屏 `柳州市 更新 20:30 9° 多云 高 13° 低 8°`；ESP32 bin 1,398,944 B（66.71%）、IRAM 92.99%、DRAM 87.75%，尺寸预算 PASS | ✅ 已实施（2026-12-25） |


## 第十五轮 R15：远程 AI 审计评估 + 修复（2026-12-26，P1/P2/P3 二轮）

先逐条对源码/日志核对审计结论：**除一项前提外全部成立**——审计称"R13 已把文件会话状态统一给 uplink_cmd 任务、跨任务缺口已修复"**不成立**：SPI 命令经 `spi_slave_task → uplink_cmd_feed_bytes → handle_line → cmd_btf` 在**从机任务**里执行 `bt_file_open/get_chunk/abort`，且 `bt_file_take()` 也从从机任务调 `bt_file_poll()`，与命令任务的 `bt_file_poll()` 仍并发。其余各条（ingress 消费 256 B/拍仅 5.12 KB/s、溢出丢弃不置失败；GeoIP 早于 NTP 校时；Yulin/Fuzhou 子串匹配歧义；HTTPS 未真机验通；429 未处理；审计文档基线过期）均属实。

| # | 项 | 动作 / 验收 | 状态 |
|---|---|---|---|
| R15-01 | **P1 文件会话并发 + ingress 排空** | `bt_file.c/.h`：静态递归互斥 `s_lock` 串行化全部对外入口与 `bt_file_poll()`（SPP 回调仍只走 `s_spp_mux` 无锁入环）；`bt_file_consume_spp()` 一次调用连续排空 ingress（上限 192 批×256 B，数据环满则背压留在 ingress，不再取出丢弃）；ingress 溢出置会话 `BT_FILE_ERROR` 并新增 `g_btf_spp_hwm/fail`；`bt_file_snapshot()` 供 `$BT` 一次加锁取齐。`uplink_cmd.c`：GET 返 0 且 state=4 时主动推一帧 `$BT`。`src/bt_recv.c`：新增 `BTE_PEER=7`，收到 `$BT state=4` 立即 `fail(BTE_PEER)`（不再等 12 s STALL、不导残缺文件）。自测源改为经 `bt_file_spp_push→consume_spp` 同一条 ingress 路径灌入 ⇒ 无手机也能在板覆盖该路径 | ✅ 已实施（2026-12-26） |
| R15-02 | **P2 GeoIP 早于 NTP 校时** | `time_weather.c`：阶段 1/3 仅 `time_ok == true` 时调用 `geoip_resolve_once()`；阶段 3 校时成功那刻补设周期立刻发帧，随后补查归属地。开机实测日志顺序 `NTP 校时成功 → 归属地查询第 1/5 次` | ✅ 已实施（2026-12-26） |
| R15-03 | **P2 城市映射歧义** | `time_weather.c`：城市名规范化（ASCII 小写、去空格/撇号/尾部“市”）后**整名相等**（不再 `strstr` 子串）；同名跨省加 `region` 线索：Yulin→广西玉林 `101300901` / 陕西榆林 `101110401`，Fuzhou→福建福州 `101230101` / 江西抚州 `101240401`（榆林/抚州码经 sojson API 核对）；解析 `region`/`regionName` 校验，缺失时不猜。实测 `柳州/广西 → 101300301` | ✅ 已实施（2026-12-26） |
| R15-04 | **P2 HTTPS 真机验证 + 栈收敛** | 临时将 HTTPS 主源指到本网络可达的 `ipinfo.io` 实测：NTP 4943 ms → 归属地 DNS 5153 ms → 2.3 s 完成 TLS 握手+证书校验+JSON：`公网 IP 归属地: Nanning/Guangxi → 101300101`；`uxTaskGetStackHighWaterMark` 2028 B/6144（峰值 4116 B）⇒ 按"峰值×2 对齐 256"上调 `UPLINK_TASK_STACK_BYTES` 6144→8448，实测余量 4284 B；最小空闲堆 48,712 B、最大连续块 55,296 B。正式固件保留 ipwho.is 主源（本板网络 443 被拦，DNS 正常）+ HTTP ip-api 备份（给出地级市「柳州」，优于 ipinfo 的省会级「Nanning」） | ✅ 已验证（2026-12-26） |
| R15-05 | **P3 接口限流处理** | 归属地 HTTP 429 时冷却 30 min 再试并日志告警，期间沿用当前/默认城市码；免费源配额属使用边界，记录在 README | ✅ 已实施（2026-12-26） |
| R15-06 | **P3 文档基线同步** | `R11_AUDIT_BRIEF.md`（版本坐标+3.5 R15+回归证据）、`SIZE_BUDGET.md`、`ci/size_budget.json` 口径、本文件更新；STM32 bin 1,736,832 B（heap0 37,112 B 不变）、ESP32 bin 1,401,424 B（66.83%）、DRAM 109,415 B（87.83%） | ✅ 已实施（2026-12-26） |
| R15-07 | **回归证据** | `bt_file_check --snap 0 --wait 45` 经 ingress 路径两轮均 B0–B6 全 PASS：256×152（116,790 B / 7,539 ms / 15.1 KB/s，ESP32 `spp_rx=consume=116790 drop=0 hwm=1847/2047 fail=0`）、最终固件 272×152（124,086 B / 7,776 ms / 15.6 KB/s，GET 无应答 0）；`bt_real_check` R0–R5 全 PASS；`bt_failover_check` PASS；`r11_bt_open_stress.py --rounds 20 --wait 12`：20/20 全绿（正常 20 / 卡死 0 / OPEN_TO 0 / 其它 0；每轮 50 块，heal/fb/deg/rec/miss/cmdDrop 全 0）。⚠ 未闭环缺口：无手机经真实 SPP 推 1 MB/3 MB 文件 | ⚠ 真实手机 SPP 验收待补 |

## 第十六轮 R16（2026-12-26，审计三轮评估 + 收尾）

审计基准 `058d3b4`（R15）。逐条核对结论：R15 方向正确、ingress 连续排空与 GeoIP 校时门控/城市消歧属实、内存红线属实、真实手机 SPP 未验收属实；P2「互斥量创建失败静默跳过加锁」与「`bt_file_name()` 不持锁」、P3「第 217 行 1,736,824 B」均准确。按用户要求跳过真实手机 SPP 推送，其余全部处理。

| 编号 | 事项 | 内容 | 状态 |
|---|---|---|---|
| R16-01 | **P2 互斥量失败保护 + 删除无锁旧接口** | `bt_file.c/.h`：新增 `s_disabled`（初值 1）；`bt_file_init()` 检查 `xSemaphoreCreateRecursiveMutexStatic()` 返回值，失败则 `ESP_LOGE` 并保持 disabled，绝不静默退回无锁运行；`bt_lock()/bt_unlock()` 改为 `configASSERT(s_lock != NULL)` 直接取/给；全部对外 `bt_file_*` 入口与 SPP 回调在 disabled 时早退（open/test_open/get_chunk 返失败、status 返 IDLE、snapshot 清零）；删除全仓无调用者的无锁 `bt_file_name()` | ✅ 已实施（2026-12-26） |
| R16-02 | **P3 文档数字修正** | 本文件第 217 行 `1,736,824 B` → `1,736,832 B`（与 `SIZE_BUDGET.md` / `R11_AUDIT_BRIEF.md` / `ci/firmware_reference.sha256` 一致） | ✅ 已实施（2026-12-26） |
| R16-03 | **最终构建/预算/哈希/板上复核** | ESP32 重编重烧（1,401,984 B / 66.85%、IRAM 92.99%、DRAM 87.84% 余 15,149 B，预算 PASS）；STM32 固件未改，向量表 `0x08000441` 与参考 ELF 一致、`check_firmware_hash` 2/2；`bt_file_check --snap 0 --wait 45 --w 272 --h 152` B0–B6 全 PASS（124,086 B / 7,552 ms / 16.0 KB/s，`spp_rx=consume=124086 drop=0 hwm=2039/2047 fail=0`）、`bt_real_check` R0–R5、`bt_failover_check` PASS；宿主 `ci_check_host.sh` 13/13 两遍一致；板上抓屏 `18:56 柳州市 8° 多云 高 13° 低 6°` | ✅ 已验证（2026-12-26） |

⚠ 仍未闭环（按用户决定不做）：手机经真实 SPP 推 1 MB / 3 MB 文件验收。当前以「自测源走 ingress 同路径 + 真机 OPEN/ABORT/重连/回退回归 + 20 轮 OPEN 压力」近似。

## 维护期后续项（2026-12-28，R16 冻结后录音文件管理模块；均非当前交付阻塞）

`802b804` 完成 Rename / Delete / Share 三个公共接口的 `rec_file_open_busy()` 统一保护（`REC_RN_ERR_PLAYING=-5` 在播完整路径、`REC_RN_ERR_RECORDING=-6` 录音/准备态），录音模块暂时冻结、不再增加测试钩子。二十二审对 `802b804` 确认无 P1/P2，保留以下两项 P3 作为后续维护记录：

| # | 项 | 位置 / 风险 | 后续改进方向 | 状态 |
|---|---|---|---|---|
| M-01 | **P3 `BoardRec_Share()` 同步复制阻塞主循环** | `src/audio_rec.c:BoardRec_Share()` 单次调用内 512 B 整文件读写循环；`rec_file_open_busy()` 只拒「同文件」在播，若播放 `/YMGUI/MUSIC/A.WAV` 时复制 `/YMGUI/RECORD/B.WAV` 会放行。`src/main.c:1391` 要求 `wav_play_tick()` 每拍调用（半缓冲 42 ms，漏拍即卡顿），长文件复制可能造成音频欠载 | 播放**任意文件**时拒绝启动同步复制；或把复制改造成分批状态机，让主循环继续驱动音频/录音服务 | 📝 已记录（当前 `files.c` 无调用方、`--gc-sections` 未链接，不阻塞） |
| M-02 | **P3 `BoardRec_Share()` 忽略 `f_close()` 返回值** | `(void)f_close(&sf); (void)f_close(&df);`；`third_party/FatFs/source/ff.c:4159` 的 `f_close()` 内部调 `f_sync()`，末尾刷新失败时 `rc` 仍为 0，可能把不完整导出文件当成功 | 至少检查 `f_close(&df)` 并置 `rc=1`；失败时可 `f_unlink(dst)` 清理不完整目标文件 | 📝 已记录（同上，不阻塞） |
| M-03 | **UI 实物验收待办** | 触摸屏完整重命名/删除输入交互、录音中触发删除时 UI 提示与文件未被操作，尚未人工验收 | 人工在板上走一遍文件管理器重命名/删除流程（含录音中场景） | ⏳ 待人工验收 |
