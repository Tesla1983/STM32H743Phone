# 尺寸预算闸门（Flash / RAM）

和 `ci/check_firmware_hash.py`（**编出来的是不是板上那份字节**）互补，本闸门回答第二个问题：
**这份固件有没有把某块内存吃超预算**。CI 的两个构建 job 每次都会跑：

- STM32 主固件：`python3 ci/check_size_budget.py stm32 build/ymgui-h743.elf build/ymgui-h743.bin`
- ESP32 上行固件：`python3 ci/check_size_budget.py esp32 firmware/esp32_uplink`
  （CI 里先用 `idf.py size --format json2 --output-file build/size.json` 产出用量报告）

阈值都在 [`ci/size_budget.json`](../ci/size_budget.json)，脚本只读 ELF 符号表 / `.bin` / `size.json`，
**不依赖 `arm-none-eabi-size` / `nm`**（内置最小 ELF32 解析），Windows 本机与 Linux CI 结果一致。
退出码：`0` = 全部在预算内（允许 WARN）；`1` = 有 FAIL。

> 本闸门只测**链接期静态占用**。heap0 / heap1 的运行时峰值来自板端诊断记录（见各表备注），
> 临界值已留出余量；动态峰值仍需上板用 `tools/perf_check.py` 一类脚本复核。

> **R16 交付冻结约束（2026-12-26）**：以下 DTCM heap0、ESP32 IRAM/DRAM 数值为本阶段硬约束，
> 阈值由 `ci/size_budget.json` + `ci/check_size_budget.py` 强制，**不得为通过检查而上调警戒线**；
> 新增全局变量必须先评估内存区域余量、DMA 可达性及缓存一致性：**普通状态量**优先使用合适的非 DTCM 区域（如 `.bss_sram2`），
> 不得挤占 DTCM `.bss`/heap0（曾实测仅 +104 B 即挤爆 heap0 ⇒ 开机 HardFault）；
> **DMA 缓冲区**必须遵循对应外设的专属内存布局与 MPU 属性（以 `third_party/BSP/MPU/mpu.c` 为准）：
> - SDMMC1 IDMA 缓冲区固定放 AXI SRAM 尾部 8 KB（`.bss_sd_dma`），对应 MPU Region 7 **非缓存**；
> - 普通 DMA 缓冲区按 DMA 控制器可达性在 SRAM1 / SRAM2 / SRAM3 间选择（DMA1/DMA2 不可访问 DTCM）；
> - 当前 MPU：**SRAM1 = Region 0 非缓存**；**SRAM2 = Region 3 可缓存**；**SRAM3 = Region 4 可缓存**。
>   可缓存区用作 DMA 缓冲必须做缓存一致性维护，且需区分方向：**CPU 写 → DMA 读**由 `SCB->CACR` 的
>   FORCEWT=1（写直达）保证；**DMA 写 → CPU 读**不能依赖 FORCEWT，必须 Invalidate 对应 cache line
>   （或把缓冲放 Region 0/7 非缓存区）。不能仅凭区域名称判断。

## 1. STM32H743VIT6（当前基线：2026-12-28，固件 bin `adbca832…` / 1,737,872 B）

| 区域 | 总量 | 当前占用 | 余量 | 黄线 / 红线 | 口径与依据 |
|---|---:|---:|---:|---|---|
| **FLASH** | 2,097,152 B (2 MB) | **1,737,872 B（82.87%）** | 359,280 B | 85% / **90%** | `.bin` 字节数即烧录占用。红线 90% 留 210 KB 给后续功能/字库 |
| **DTCM heap0** | 131,072 B (128 KB) | **37,112 B（28.31%）** | 门槛外 248 B | 最低 **36,864 B (36 KB)** | DTCM = 静态 44,800 + sbrk 16,384 + 栈 32,768 + heap0 37,112。新增栈哨兵只占少量静态字节；水位实测最小剩余 27,920 B，无溢出。实测 heap0 峰值 31,920 B；曾掉到 26.6 KB 时 `build_ui()` 分配失败直接 HardFault（CFSR=0x400）。低于 36 KB 必须把大静态缓冲挪去 SRAM2/3。⚠ 余量已很紧，新缓冲优先 SRAM2/SRAM3 或 heap1 |
| **AXI heap1** | 524,288 B (512 KB) | **208,896 B（39.8%）** | 门槛外 77,824 B | 最低 **131,072 B (128 KB)** | AXI = 帧镜像 307,200（320×480×2，强制校验）+ heap1 208,896 + SD IDMA 缓冲 8,192（尾部，SDMMC1 IDMA 只能访问 AXI）。heap1 实测峰值约 87 KB |
| **SRAM1** | 131,072 B (128 KB) | **101,728 B（77.61%）** | 29,344 B | 85% / **90%** | `.bss_dma` 512 + `.bss_prov` 0 + `.bss_sd` 4,096 + `.bss_img` 27,488 + `.bss_audio` 69,632（NOLOAD，不占 flash） |
| **SRAM2** | 131,072 B (128 KB) | **105,728 B（80.66%）** | 25,344 B | 85% / **90%** | `.bss_ime` 62,000 + `.bss_sram2` 43,728（+16 B 十七审扫描完成计数 `g_rec_scan_busy/done`；含 +8 B `g_sd_restore_read_rc`、+32 B 录音重命名板测结果变量，2026-12-27；含 Storage Service 4 槽作业结构/FIL/结果环/直方图/路径代数缓存 + R10-09 蓝牙坏块环 + R10-10 帧耗时细分） |
| **SRAM3** | 32,768 B (32 KB) | **20,480 B（62.50%）** | 12,288 B | 85% / **90%** | `.bss_sram3`（第二块 band 缓冲） |
| **SRAM4** | 65,536 B (64 KB) | **0 B（0%）** | 65,536 B | 85% / **90%** | 空闲 |

脚本另外做的**硬断言**（不看比例，违反即 FAIL）：

- DTCM 区间顺序 `_sdata ≤ _edata ≤ _sbss ≤ _ebss ≤ _sbrk ≤ _heap0 ≤ _estack`，sbrk ≥ 16 KB、栈 ≥ 32 KB；
- AXI 帧镜像正好 307,200 B、三段互不重叠且不越界；
- SRAM1/2/3 各 NOLOAD 段互不重叠、不越出所属区域。

## 2. ESP32-D0WD-V3 上行固件（当前基线：2026-12-26，bin 1,401,984 B；CI 用占位凭据构建，哈希不入库；`uplink` 任务栈 8448 B 由运行时堆分配，不计入下表静态 DRAM——运行时低水位（2026-12-26 R16 全程 BT 回归期间由 `uplink` 每 30 s 打点）：`esp_get_free_heap_size()` 瞬时 `堆=`；`heap_caps_get_minimum_free_size(MALLOC_CAP_DEFAULT)` 自启动最低 `最小堆=` 45,912 B；`heap_caps_get_largest_free_block(MALLOC_CAP_DEFAULT)` 瞬时 `最大连续=` 49,152 B；栈余量 4,284 B/8,448）

| 区域 | 总量 | 当前占用 | 余量 | 黄线 / 红线 | 口径与依据 |
|---|---:|---:|---:|---|---|
| **app / factory 分区** | 2,097,152 B (2 MB) | **1,401,984 B（66.85%）** | 695,168 B | 75% / **85%** | `partitions.csv` 的 `factory` 分区；表内 3 个分区最大结束 0x210000 ≤ 4 MB flash，物理剩余 2,068,480 B 预留 OTA/文件系统 |
| **IRAM** | 131,072 B (128 KB) | **121,883 B（92.99%）** | 9,189 B | 94% / **97%** | `idf.py size --format json2` 的 `IRAM.used`；BT + WiFi + SPI 从机都在这里，余量最紧，新增代码优先放 flash（不加 IRAM_ATTR） |
| **DRAM** | 124,580 B | **109,431 B（87.84%）** | 15,149 B | 90% / **94%** | 同上 `DRAM.used`；大缓冲尽量 `static` 进 .bss 预算内，或改小队列深度 |
| **RTC SLOW** | 8,192 B | **64 B（0.78%）** | 8,128 B | 90% / **95%** | RTC 保留区 |

### 1.1 资源基线历史（用于发现 Flash / RAM 持续增长）

| 日期 / 基线 | STM32 bin | FLASH | heap0（余量） | SRAM2 | 说明 |
|---|---:|---:|---:|---:|---|
| 2026-12-26 `r16-freeze` 快照（`b73e3bc`） | 1,736,832 B（`520faa13…`） | 82.82% | 37,112 B（248 B） | 105,672 B（80.62%） | R16 交付冻结基线 |
| 2026-12-27 DMA 台架每轮重置（`849999c4…`） | 1,736,920 B | 82.82% | 37,112 B（248 B） | 105,672 B（80.62%） | +88 B；仅 DMA 诊断台架，业务固件未变 |
| 2026-12-27 SD 恢复读回 rc（`e85d051a…`） | 1,736,952 B | 82.82% | 37,112 B（248 B） | 105,680 B（80.63%） | +32 B；`g_sd_restore_read_rc` 放 `.bss_sram2` |
| 2026-12-27 8 扇区写 rc 并入（`9a39bf84…`） | 1,736,968 B | 82.83% | 37,112 B（248 B） | 105,680 B（80.63%） | +16 B；SD 验收工具收敛时的维护构建 |
| 2026-12-27 录音重命名修复 + FatFs UB（`74191ec4…`） | 1,737,088 B | 82.83% | 37,112 B（248 B） | 105,680 B（80.63%） | +120 B；十四审维护构建 |
| 2026-12-27 重命名边界 + 刷新错误区分（`e9175c4a…`） | 1,737,176 B | 82.84% | 37,112 B（248 B） | 105,680 B（80.63%） | +88 B；十五审维护构建 |
| 2026-12-27 刷新返回值/读取错误/播放恢复（`78453934…`） | 1,737,640 B | 82.86% | 37,112 B（248 B） | 105,712 B（80.65%） | +464 B（含板测钩子）；SRAM2 +32 B |
| 2026-12-28 钩子运行保护/扫描完成计数/播放下标重定位（`adbca832…`） | 1,737,872 B | 82.87% | 37,112 B（248 B） | 105,728 B（80.66%） | +232 B；SRAM2 +16 B；当前维护构建 |

ESP32 参考：2026-12-26 R15 bin 1,401,424 B（66.83%）、IRAM 92.99%（余 9,189 B）、DRAM 87.83%（余 15,165 B）；
R16 重编重烧 1,401,984 B（66.85%）、IRAM 92.99%、DRAM 87.84%（余 15,149 B），此后未变。
⚠ 任何新增全局量仍须先评估 DMA 可达性与缓存一致性；普通诊断量优先 `.bss_sram2`，绝不挤 DTCM heap0。

## 3. 超预算时怎么办

**不要直接改高 `ci/size_budget.json`。** 先看是哪一类：

1. **DTCM heap0 低于门槛**：把新增大缓冲移出 DTCM —— 本工程 DMA/音频/IME/图库的 NOLOAD 段都已有归属
   （见 `linker/stm32h743vit6.ld` 注释）；临时数组/小对象才留 `.bss`。
2. **SRAM1/2/3 超 90%**：按域归属挪位（DMA1/2 可访问 SRAM1/2/3，SDMMC1 IDMA 只能访问 AXI 尾部），
   或减小缓冲尺寸；改完同步更新 `linker/stm32h743vit6.ld` 的区间符号与说明。
3. **FLASH 超 90% / ESP32 app 超 85%**：先删未用的表/字符串/日志，或评估是否真的需要新资源
   （字模/词组词典等只读资源应放外部 QSPI，不要内嵌进内部 flash）。
4. **ESP32 IRAM/DRAM 超线**：检查是否误给大函数加了 `IRAM_ATTR`、是否新开了 WiFi/BT 缓冲；
   `CONFIG_ESP_WIFI_*` 缓冲数、日志等级都是可调项。
5. **确属合理增长、且已无搬迁空间**：才允许调整阈值，同时在本文件与 `ci/size_budget.json` 的
   `_comment` 里更新当前基线数字，并在 commit message 写明原因。

## 4. 调整预算时的纪律

- 阈值以**实测峰值 + 可解释余量**为准（heap0/heap1 的实测峰值来自板端日志与本文档记录），不拍脑袋。
- 每次有意改代码导致固件字节变化时，按 `docs/CI_REPRODUCIBILITY.md` §5 同步参考哈希；
  预算脚本本身不改固件，两者互不影响。
