/*
 * bt_file.c —— 蓝牙文件接收会话（P3，2026-10-10）
 * 设计说明 / 协议 / 对端格式约定见 bt_file.h 顶部。
 */
#include "bt_file.h"

#include <string.h>

#include "esp_log.h"
#include "esp_timer.h"        /* esp_timer_get_time()：裸流 EOF 的空闲计时 */
#include "freertos/FreeRTOS.h"
#include "freertos/portmacro.h"
#include "freertos/semphr.h"

static const char *TAG = "bt_file";

/* ---------------------------------------------------------------------------
 * 环形缓冲
 * ---------------------------------------------------------------------------
 * 16 KB：SPP 一块最多 ~990 字节，STM32 一次取 2048 字节。
 * 之所以要这么大 —— STM32 那边还在渲染、写卡（两次取块之间隔几十 ms），
 * 期间手机可能又推进来几 KB；缓冲太小就会溢出丢数据。
 */
#define BF_RING_CAP   16384u
#define BF_RING_MASK  (BF_RING_CAP - 1u)
#define BF_NAME_MAX   48u
#define BF_MAX_W      1024u
#define BF_MAX_H      1024u

/* 裸流（无 YMFILE 头）判定"文件发完了"的空闲时长：连续这么久没有新字节即判收全。
 *
 * ⚠ 为什么需要它（2026-10-10 实测：用通用蓝牙串口助手发 .txt/.bmp 一律"发送失败"）：
 *   通用助手只发裸字节流，没有本工程的 `YMFILE,<名>,<大小>` 头 ⇒ s_size 恒为 0；
 *   而"收全"判据原本是 `s_size>0 && s_recv>=s_size` ⇒ **永远不成立** ⇒ 会话一直挂着，
 *   直到 STM32 侧 12 s STALL 超时判死。
 *
 * ⚠ 为什么用"空闲超时"而不是"对端断连"（用户确认 2026-10-10）：
 *   手机端的蓝牙串口助手发完文件后**保持连接**，不会断开 ⇒ 收不到 ESP_SPP_CLOSE_EVT，
 *   只能靠"一段时间没有新字节"判文件发完了。
 *
 * 为什么 2 s 够安全：SPP 一包最多 ~990 B，连续发送时包间隔是毫秒级；而 STM32 把
 * 缓冲拉满会让手机被流控卡住——那时缓冲是**满**的，下面的"环已排空"判据不成立，
 * 不会误判。⇒ 只有在"缓冲空 + 2 s 没新字节"时才判收全，两个条件互相兜底。 */
#define BF_EOF_IDLE_MS   2000u

/* ---- SPP ingress 环（Bluedroid 回调 → bt_file 持有 s_lock 的消费方）---------
 * 回调只把原始字节拷进来，不解析头、不碰会话状态（2026-12-25 审计 P1）：
 *   s_spp_head 仅回调写，s_spp_tail 仅在 s_lock 内消费方写，双方同在 s_spp_mux 下访问。
 * 2048 B：2026-12-26 审计 P1 复核实测瓶颈不在容量而在消费速率——旧实现每次
 * bt_file_poll() 只取 256 B，命令任务无 UART 命令时 50 ms 才一拍 ⇒ 消费上限
 * 5.12 KB/s，低于 SPP 入流（自测管道实测 ~16 KB/s），ingress 必然溢出。
 * 现在 bt_file_poll() 一次调用连续排空（数据环满即停，背压留在 ingress），
 * 消费随数据环容量走。ingress 仍保留 2 KB（DRAM 紧，见 SIZE_BUDGET.md），
 * 真溢出丢字节时计 g_btf_spp_drop 并把会话置 BT_FILE_ERROR（不再静默继续）。 */
#define BF_SPP_CAP   2048u
#define BF_SPP_MASK  (BF_SPP_CAP - 1u)
static uint8_t           s_spp_ring[BF_SPP_CAP];
static volatile uint32_t s_spp_head;
static volatile uint32_t s_spp_tail;
static portMUX_TYPE      s_spp_mux = portMUX_INITIALIZER_UNLOCKED;
static volatile uint8_t  s_peer_evt;       /* 0=无事件 1=已连接 2=断开；回调单写 */
static volatile uint8_t  s_spp_drop_evt;   /* 回调侧置 1：本会话 ingress 溢出丢过字节 */

static uint8_t           s_ring[BF_RING_CAP];
static volatile uint32_t s_head;          /* 写（命令任务：consume_spp / 自测源） */
static volatile uint32_t s_tail;          /* 读（命令任务：bt_file_take） */
static portMUX_TYPE      s_mux = portMUX_INITIALIZER_UNLOCKED;

/* 会话状态：**所有对外入口都在递归互斥量 s_lock 下串行访问**（2026-12-26 修正）。
 *   · Bluedroid SPP 回调：只碰 s_spp_ring/s_spp_head/s_spp_tail/s_peer_evt/
 *     s_spp_drop_evt（均在 s_spp_mux 下），不读写下列任何会话状态，也不取 s_lock；
 *   · SPI 从机任务：经 uplink_cmd 的 $?BTF,OPEN/GET/ABORT 与 bt_file_take()
 *     （其内部也调 poll）直接进 bt_file；
 *   · uplink_cmd 命令任务：UART 回退命令 + 每拍 bt_file_poll()。
 *   ⇒ SPI 路径与命令任务会并发进入 bt_file（旧注释"单所有者"不成立），
 *     故用 s_lock 统一串行化；s_mux 仍只护 16 KB 数据环 head/tail 的拷贝。 */
static volatile int      s_state;
static char              s_name[BF_NAME_MAX];
static volatile uint32_t s_size;
/* 最近一次从手机收到正文字节的时刻（ms）。**只用于裸流的空闲 EOF 判定**，
 * 有 YMFILE 头声明总长的会话不看它（那种按长度收全）。 */
static volatile uint32_t s_last_rx_ms;
static volatile uint32_t s_recv;
static volatile uint32_t s_taken;
static volatile uint32_t s_seq;
static volatile bool     s_peer;

/* 文件头解析：in_header=1 表示正文还没开始（字节都算头） */
static int  s_in_header;
static int  s_hdr_len;
static char s_hdr[64];

/* 自测数据源 */
static int      s_test_on;
static uint32_t s_test_w;
static uint32_t s_test_h;
static uint32_t s_test_row;
static int      s_test_hdr_sent;
/* 最大一行 = 1024 px × 3 B = 3072（行已 4 字节对齐，无需额外余量） */
static uint8_t  s_rowbuf[BF_MAX_W * 3u];

volatile uint32_t g_btf_spp_rx;
volatile uint32_t g_btf_spp_drop;
volatile uint32_t g_btf_spp_consume;
volatile uint32_t g_btf_spp_hwm;     /* ingress 环历史最高占用（字节） */
volatile uint32_t g_btf_spp_fail;    /* 因 ingress 溢出把会话置 ERROR 的次数 */
volatile uint32_t g_btf_rx_bytes;
volatile uint32_t g_btf_tx_bytes;
volatile uint32_t g_btf_overrun;
volatile uint32_t g_btf_sessions;
volatile uint32_t g_btf_done;
volatile uint32_t g_btf_chunks;
volatile uint32_t g_btf_retx;
volatile uint32_t g_btf_badseq;

/* 裸流 EOF 判定的"否决原因"计数（2026-10-11）。
 * 为什么需要：实测出现"手机已发完 8 s 以上、环已排空、state 仍卡在 RECV"，
 * 光看结果分不清卡在哪一条判据上。逐条记数后，经 $BS 帧回送到 STM32，
 * 用 SWD 一读就知道是哪条在挡（读本端串口日志会复位、计数清零，抓不到现场）。 */
volatile uint32_t g_eof_run;      /* eof_check 被调用的次数（心跳是否还在） */
volatile uint32_t g_eof_v_state;  /* 否决：状态不是 RECV */
volatile uint32_t g_eof_v_size;   /* 否决：已声明总长（非裸流） */
volatile uint32_t g_eof_v_recv;   /* 否决：一个字节都还没收到 */
volatile uint32_t g_eof_v_ring;   /* 否决：环里还有字节没被取走 */
volatile uint32_t g_eof_v_time;   /* 否决：空闲时长还不够 */
volatile uint32_t g_eof_idle;     /* 最近一次算出的空闲时长（ms） */
volatile uint32_t g_eof_fired;    /* 成功判定收全的次数 */

/* 重传缓存：最后发出去的那一块的原样副本（见 bt_file.h 的说明）。
 * 只在 bt_file_get_chunk 里碰它，而那个函数只被命令任务调用（单写者）⇒ 无锁。 */
static uint8_t  s_last[BT_FILE_CHUNK_MAX];
static uint32_t s_last_len;
static int      s_has_last;

/* ---------------------------------------------------------------------------
 * 会话互斥（递归：get_chunk → take → poll 存在嵌套）
 * ------------------------------------------------------------------------- */
static StaticSemaphore_t s_lock_buf;
static SemaphoreHandle_t s_lock;
/* 2026-12-26 审计 P2：互斥量创建失败时禁用整个文件会话功能，
 * 绝不退回"无锁继续跑"；所有对外入口在 s_disabled 时直接失败返回。 */
static volatile uint8_t s_disabled = 1u;

static void bt_lock(void)
{
    configASSERT(s_lock != NULL);
    (void)xSemaphoreTakeRecursive(s_lock, portMAX_DELAY);
}

static void bt_unlock(void)
{
    configASSERT(s_lock != NULL);
    (void)xSemaphoreGiveRecursive(s_lock);
}

/* ---------------------------------------------------------------------------
 * 环形缓冲
 * ------------------------------------------------------------------------- */
static uint32_t ring_free(void)
{
    uint32_t h = s_head, t = s_tail;
    return BF_RING_CAP - 1u - ((h - t) & BF_RING_MASK);
}

static size_t ring_push_locked(const uint8_t *d, size_t n)
{
    size_t w = 0;
    portENTER_CRITICAL(&s_mux);
    for (; w < n; w++) {
        uint32_t next = (s_head + 1u) & BF_RING_MASK;
        if (next == s_tail) {
            break;                       /* 满 */
        }
        s_ring[s_head] = d[w];
        s_head = next;
    }
    portEXIT_CRITICAL(&s_mux);
    return w;
}

/* ---------------------------------------------------------------------------
 * BMP 合成（自测源）
 * ---------------------------------------------------------------------------
 * 确定性图案：列渐变(B) + 行号(G) + 棋盘(R)。STM32 侧只需比对长度与 CRC；
 * 需要更强校验时可按同一算法在主机上重算。
 */
static uint32_t bmp_row_bytes(uint32_t w) { return ((w * 3u + 3u) / 4u) * 4u; }
static uint32_t bmp_file_bytes(uint32_t w, uint32_t h) { return 54u + bmp_row_bytes(w) * h; }

static void put_le32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)(v & 0xFFu); p[1] = (uint8_t)((v >> 8) & 0xFFu);
    p[2] = (uint8_t)((v >> 16) & 0xFFu); p[3] = (uint8_t)((v >> 24) & 0xFFu);
}
static void put_le16(uint8_t *p, uint16_t v)
{
    p[0] = (uint8_t)(v & 0xFFu); p[1] = (uint8_t)((v >> 8) & 0xFFu);
}

static void bmp_header(uint8_t *h, uint32_t w, uint32_t hh)
{
    memset(h, 0, 54u);
    h[0] = 'B'; h[1] = 'M';
    put_le32(h + 2,  bmp_file_bytes(w, hh));
    put_le32(h + 10, 54u);
    put_le32(h + 14, 40u);               /* BITMAPINFOHEADER */
    put_le32(h + 18, w);
    put_le32(h + 22, hh);
    put_le16(h + 26, 1u);
    put_le16(h + 28, 24u);               /* 24bpp */
    put_le32(h + 34, bmp_row_bytes(w) * hh);
}

static void bmp_row(uint8_t *row, uint32_t w, uint32_t y)
{
    uint32_t stride = bmp_row_bytes(w);
    memset(row, 0, stride);
    for (uint32_t x = 0; x < w; x++) {
        uint8_t *p = row + x * 3u;
        p[0] = (uint8_t)(x & 0xFFu);                       /* B */
        p[1] = (uint8_t)(y & 0xFFu);                       /* G */
        p[2] = (uint8_t)(((x >> 3) ^ (y >> 3)) & 0xFFu);   /* R：棋盘 */
    }
}

/* 文件名净化：$BT 帧是逗号分隔的，名字里若混进逗号会把字段切错。
 * 统一把 ',' 换成 '_'（其余原样）。 */
static void sanitize_name(char *s)
{
    if (s == NULL) {
        return;
    }
    for (; *s != '\0'; s++) {
        if (*s == ',') {
            *s = '_';
        }
    }
}

/* ---------------------------------------------------------------------------
 * 文件头解析
 * ---------------------------------------------------------------------------
 * 只在正文开始前逐字节看。头形如 `YMFILE,<name>,<size>\n`。
 * 首字节不是 'Y' ⇒ 判为裸流，头解析立即结束（那个字节算正文，由调用方处理）。
 * 返回 1 = 这个字节被头吃掉了；0 = 头已结束，该字节属于正文。
 */
static int header_feed(uint8_t c)
{
    if (!s_in_header) {
        return 0;
    }
    if (s_hdr_len == 0 && c != (uint8_t)'Y') {
        s_in_header = 0;
        strncpy(s_name, "btrecv.bin", sizeof(s_name) - 1);
        s_size  = 0u;
        s_state = BT_FILE_RECV;
        ESP_LOGI(TAG, "无文件头 ⇒ 按裸流接收（名字 btrecv.bin，总长未知）");
        return 0;                        /* 这一字节是正文 */
    }
    if (s_hdr_len < (int)sizeof(s_hdr) - 1) {
        s_hdr[s_hdr_len] = (char)c;
    }
    s_hdr_len++;

    if (c != (uint8_t)'\n') {
        if (s_hdr_len >= (int)sizeof(s_hdr) - 1) {
            s_in_header = 0;             /* 头过长：放弃，转裸流 */
            strncpy(s_name, "btrecv.bin", sizeof(s_name) - 1);
            s_size  = 0u;
            s_state = BT_FILE_RECV;
            ESP_LOGW(TAG, "文件头过长 ⇒ 转裸流");
        }
        return 1;
    }

    /* 收到 '\n'：解析 */
    int n = s_hdr_len - 1;
    if (n > (int)sizeof(s_hdr) - 1) {
        n = (int)sizeof(s_hdr) - 1;
    }
    s_hdr[n] = '\0';
    s_in_header = 0;

    char *p = s_hdr;
    if (strncmp(p, "YMFILE,", 7) == 0) {
        p += 7;
        char *comma = strrchr(p, ',');
        if (comma != NULL) {
            *comma = '\0';
            uint32_t sz = 0u;
            for (const char *q = comma + 1; *q >= '0' && *q <= '9'; q++) {
                sz = sz * 10u + (uint32_t)(*q - '0');
            }
            if (p[0] != '\0') {
                strncpy(s_name, p, sizeof(s_name) - 1);
                s_name[sizeof(s_name) - 1] = '\0';
                sanitize_name(s_name);
            }
            s_size  = sz;
            s_state = BT_FILE_RECV;
            ESP_LOGI(TAG, "文件头: 名字=%s 大小=%lu", s_name, (unsigned long)sz);
            return 1;
        }
    }
    /* 头不合法 ⇒ 裸流（丢掉这最多 63 字节的头，代价可忽略） */
    strncpy(s_name, "btrecv.bin", sizeof(s_name) - 1);
    s_size  = 0u;
    s_state = BT_FILE_RECV;
    ESP_LOGW(TAG, "文件头格式不对 ⇒ 按裸流接收");
    return 1;
}

/* ---------------------------------------------------------------------------
 * SPP 回调侧入口（Bluedroid 任务）：只拷原始字节 + 投递连接事件
 * ------------------------------------------------------------------------- */
size_t bt_file_spp_push(const uint8_t *data, size_t len)
{
    if (s_disabled || data == NULL || len == 0u) {
        return 0u;
    }
    size_t w = 0u;
    portENTER_CRITICAL(&s_spp_mux);
    for (; w < len; w++) {
        uint32_t next = (s_spp_head + 1u) & BF_SPP_MASK;
        if (next == s_spp_tail) {
            s_spp_drop_evt = 1u;         /* 丢字节：由 bt_file_poll() 判会话失败 */
            break;                       /* ingress 满 */
        }
        s_spp_ring[s_spp_head] = data[w];
        s_spp_head = next;
    }
    {
        uint32_t occ = (s_spp_head - s_spp_tail) & BF_SPP_MASK;
        if (occ > g_btf_spp_hwm) {
            g_btf_spp_hwm = occ;
        }
    }
    portEXIT_CRITICAL(&s_spp_mux);
    g_btf_spp_rx += (uint32_t)w;
    if (w < len) {
        g_btf_spp_drop += (uint32_t)(len - w);
    }
    return w;
}

void bt_file_spp_peer_event(bool on)
{
    if (s_disabled) {
        return;
    }
    portENTER_CRITICAL(&s_spp_mux);
    s_peer_evt = on ? 1u : 2u;
    portEXIT_CRITICAL(&s_spp_mux);
}

/* ---------------------------------------------------------------------------
 * 命令任务侧消费：原始字节 → 头部解析 → 16 KB 数据环
 * ------------------------------------------------------------------------- */
/* ingress 环还能写多少字节（自测源按整行字节数做背压用）。 */
static uint32_t spp_free(void)
{
    uint32_t used;
    portENTER_CRITICAL(&s_spp_mux);
    used = (s_spp_head - s_spp_tail) & BF_SPP_MASK;
    portEXIT_CRITICAL(&s_spp_mux);
    return (BF_SPP_CAP - 1u) - used;
}

static void bt_file_consume_spp(void)
{
    /* 调用方持有 s_lock。一次调用**连续**把 ingress 排空：直到 ingress 空、
     * 或 16 KB 数据环已满（背压留在 ingress，不把放不下的字节取出来丢掉）。
     * 旧实现每次只取 256 B（≤50 ms 一拍 ⇒ 上限 5.12 KB/s），低于 SPP 入流
     * ⇒ ingress 必然溢出（2026-12-26 审计 P1）。 */
    if (s_state != BT_FILE_WAIT && s_state != BT_FILE_RECV) {
        /* 无活动会话：把 ingress 排空丢弃，避免上一会话残留污染新会话 */
        uint32_t occ;
        portENTER_CRITICAL(&s_spp_mux);
        occ = (s_spp_head - s_spp_tail) & BF_SPP_MASK;
        s_spp_tail = s_spp_head;
        portEXIT_CRITICAL(&s_spp_mux);
        g_btf_spp_consume += occ;
        return;
    }

    /* 上限 192 批：头部逐字节最多 64 拍 + 正文 16383 B / 256 B ≈ 64 拍。 */
    uint8_t buf[256];
    for (uint32_t rounds = 0u; rounds < 192u; rounds++) {
        if (s_in_header) {
            if (ring_free() == 0u) {
                return;                  /* 等数据环腾位置（背压） */
            }
            uint8_t c;
            portENTER_CRITICAL(&s_spp_mux);
            if (s_spp_head == s_spp_tail) {
                portEXIT_CRITICAL(&s_spp_mux);
                return;
            }
            c = s_spp_ring[s_spp_tail];
            s_spp_tail = (s_spp_tail + 1u) & BF_SPP_MASK;
            portEXIT_CRITICAL(&s_spp_mux);
            g_btf_spp_consume++;
            if (header_feed(c)) {
                continue;                /* 该字节被文件头吃掉 */
            }
            /* header_feed 返回 0：头在这一字节结束，它本身就是正文首字节 */
            s_last_rx_ms = (uint32_t)(esp_timer_get_time() / 1000);
            {
                size_t got = ring_push_locked(&c, 1u);
                s_recv += (uint32_t)got;
                g_btf_rx_bytes += (uint32_t)got;
                if (got < 1u) {
                    g_btf_overrun++;
                }
                if (s_state == BT_FILE_WAIT && got > 0u) {
                    s_state = BT_FILE_RECV;
                }
            }
            continue;
        }

        uint32_t freeb = ring_free();
        if (freeb == 0u) {
            return;
        }
        size_t want = (freeb < sizeof(buf)) ? (size_t)freeb : sizeof(buf);
        size_t n = 0u;
        portENTER_CRITICAL(&s_spp_mux);
        while (n < want && s_spp_tail != s_spp_head) {
            buf[n++] = s_spp_ring[s_spp_tail];
            s_spp_tail = (s_spp_tail + 1u) & BF_SPP_MASK;
        }
        portEXIT_CRITICAL(&s_spp_mux);
        if (n == 0u) {
            return;
        }
        g_btf_spp_consume += (uint32_t)n;
        /* 手机还在发 ⇒ 刷新"最后收到字节"的时刻。
         * ⚠ got==0（数据环满）也刷新：那是手机仍在发送中、只是被流控卡住，
         *   不能因此判文件发完了（环空判据此时也不成立，两处互相兜底）。 */
        s_last_rx_ms = (uint32_t)(esp_timer_get_time() / 1000);
        {
            size_t got = ring_push_locked(buf, n);
            s_recv += (uint32_t)got;
            g_btf_rx_bytes += (uint32_t)got;
            if (got < n) {
                g_btf_overrun++;
            }
            if (s_state == BT_FILE_WAIT && got > 0u) {
                s_state = BT_FILE_RECV;
            }
        }
    }
}

/* ---------------------------------------------------------------------------
 * 自测数据源推进（uplink_cmd 任务每拍调）
 * ------------------------------------------------------------------------- */
/* 裸流收尾判定（空闲即收全）。
 *
 * 只在"没有声明总长"的裸流会话上生效；有 YMFILE 头的会话仍按长度收全
 * （bt_file_take 里那条），这里直接跳过，两套判据不打架。
 *
 * ⚠ 必须同时满足**缓冲已排空**才能置 DONE：
 *   对端（STM32 bt_recv.c 收尾判定）是 `state==DONE && s_total==0` 就立刻 finish_ok()，
 *   **不会等缓冲排空** ⇒ 若还有字节没被取走就置 DONE，尾部数据会被整体丢掉。
 */
static void bt_file_eof_check(void)
{
    uint32_t now, tail, head;

    g_eof_run++;                               /* 心跳：本函数到底有没有被周期调用 */

    if (s_state != BT_FILE_RECV) { g_eof_v_state++; return; }
    if (s_size != 0u)            { g_eof_v_size++;  return; }  /* 非裸流：按长度收全 */
    if (s_recv == 0u)            { g_eof_v_recv++;  return; }  /* 还没收到字节 */

    portENTER_CRITICAL(&s_mux);
    tail = s_tail;
    head = s_head;
    portEXIT_CRITICAL(&s_mux);
    if (tail != head)            { g_eof_v_ring++;  return; }  /* 还有字节没被取走 */

    now = (uint32_t)(esp_timer_get_time() / 1000);
    {
        uint32_t idle = (uint32_t)(now - s_last_rx_ms);
        g_eof_idle = idle;                     /* 暴露给 $BS：看空闲到底累积到多少 */
        if (idle > BF_EOF_IDLE_MS)
        {
            s_state = BT_FILE_DONE;
            g_btf_done++;
            g_eof_fired++;
            ESP_LOGI(TAG, "裸流收全（空闲 %lums 无新字节）: %s，共 %lu 字节",
                     (unsigned long)idle, s_name, (unsigned long)s_recv);
        }
        else
        {
            g_eof_v_time++;
        }
    }
}

static void bt_file_poll_locked(void)
{
    /* 应用 SPP 回调投递的连接事件与溢出事件，再把 ingress 环排空解析/入数据环。
     * 调用方持有 s_lock（SPI 取块路径与命令任务都会进来）。 */
    uint8_t evt;
    uint8_t drop_evt;
    portENTER_CRITICAL(&s_spp_mux);
    evt = s_peer_evt;
    s_peer_evt = 0u;
    drop_evt = s_spp_drop_evt;
    s_spp_drop_evt = 0u;
    portEXIT_CRITICAL(&s_spp_mux);
    if (evt != 0u) {
        s_peer = (evt == 1u);
    }
    if (drop_evt != 0u && (s_state == BT_FILE_WAIT || s_state == BT_FILE_RECV)) {
        /* ingress 溢出丢过字节 ⇒ 文件流已断：明确置 ERROR，不让残缺文件走正常收全。 */
        s_state = BT_FILE_ERROR;
        g_btf_spp_fail++;
        ESP_LOGE(TAG, "SPP ingress 溢出丢字节 ⇒ 会话置 ERROR（spp_rx=%lu drop=%lu hwm=%lu）",
                 (unsigned long)g_btf_spp_rx, (unsigned long)g_btf_spp_drop,
                 (unsigned long)g_btf_spp_hwm);
    }

    if (s_test_on == 0) {
        /* 真实 SPP 会话：回调只收字节，头部解析、数据环与"文件发完了没有"全在这里。
         * ⚠ 本函数由命令任务每 ≤50 ms 调一次（uart_read_bytes 超时 50 ms），
         *   频率足够，不需要另外起定时器。 */
        bt_file_consume_spp();
        bt_file_eof_check();
        return;
    }
    /* 2026-12-26：自测源改为经 SPP ingress 环灌入（bt_file_spp_push →
     * bt_file_consume_spp → 16 KB 数据环），与真实 SPP 回调完全同一条路径。
     * 旧实现直接 ring_push_locked 只测到数据环以下，ingress 的排空/背压/溢出
     * 计数在无手机时从未被覆盖（R14 审计指出的验收缺口）。 */
    if (s_test_hdr_sent == 0) {
        uint8_t h[54];
        bmp_header(h, s_test_w, s_test_h);
        if (spp_free() >= sizeof(h) &&
            bt_file_spp_push(h, sizeof(h)) == sizeof(h)) {
            s_test_hdr_sent = 1;
            bt_file_consume_spp();
        }
        return;
    }

    uint32_t stride = bmp_row_bytes(s_test_w);
    while (s_test_row < s_test_h && spp_free() >= stride) {
        bmp_row(s_rowbuf, s_test_w, s_test_row);
        if (bt_file_spp_push(s_rowbuf, stride) < stride) {
            break;                       /* 不应发生（上面已确认空间够） */
        }
        s_test_row++;
        bt_file_consume_spp();           /* 数据环有空位就立刻搬过去 */
    }
    /* 无论是否还有行要推，都把 ingress 里已推的余量搬进数据环：
     * 否则最后一行推完、而数据环当时恰好满时，留在 ingress 的尾字节再没人搬
     * （旧判断 `if (spp_free() < stride)` 在尾量 < stride 时不会触发）。 */
    bt_file_consume_spp();

    /* 收满：不在这里改 s_recv —— 它由 bt_file_consume_spp() 按真正搬进数据环的
     * 字节累加（与真实 SPP 语义一致）。必须在 ingress 排空后才可能凑满 s_size，
     * 否则提前置 s_size 会在尾部字节还留在 ingress 时就被 take() 判 DONE 丢尾。 */
}

void bt_file_poll(void)
{
    if (s_disabled) {
        return;
    }
    bt_lock();
    bt_file_poll_locked();
    bt_unlock();
}

/* ---------------------------------------------------------------------------
 * 会话控制
 * ------------------------------------------------------------------------- */
static void session_reset(void)
{
    portENTER_CRITICAL(&s_mux);
    s_head = 0u;
    s_tail = 0u;
    portEXIT_CRITICAL(&s_mux);
    /* 丢弃 SPP ingress 环里可能残留的上一会话字节（回调仍可按 s_spp_mux 安全写入）。 */
    portENTER_CRITICAL(&s_spp_mux);
    s_spp_head = 0u;
    s_spp_tail = 0u;
    s_spp_drop_evt = 0u;
    portEXIT_CRITICAL(&s_spp_mux);
    s_state   = BT_FILE_IDLE;
    s_name[0] = '\0';
    s_size    = 0u;
    s_recv    = 0u;
    s_taken   = 0u;
    s_seq     = 0u;
    s_in_header = 1;
    s_hdr_len   = 0;
    memset(s_hdr, 0, sizeof(s_hdr));
    s_test_on = 0;
    s_test_row = 0u;
    s_test_hdr_sent = 0;
    s_has_last  = 0;
    s_last_len  = 0u;
    /* 空闲计时的起点取"会话开启"这一刻 ⇒ 裸流在未收到任何字节前（s_recv==0）
     * 不会误判收全；收到第一字节后由 bt_file_consume_spp 接管刷新。 */
    s_last_rx_ms = (uint32_t)(esp_timer_get_time() / 1000);
}

bool bt_file_open(void)
{
    if (s_disabled) {
        return false;
    }
    bt_lock();
    session_reset();
    s_state = BT_FILE_WAIT;
    s_peer  = false;
    g_btf_sessions++;
    bt_unlock();
    ESP_LOGI(TAG, "文件会话开启，等待对端连接 / 文件头");
    return true;
}

void bt_file_abort(void)
{
    if (s_disabled) {
        return;
    }
    bt_lock();
    if (s_state == BT_FILE_IDLE) {
        bt_unlock();
        return;
    }
    ESP_LOGW(TAG, "文件会话中止（已收 %lu 字节）", (unsigned long)s_recv);
    session_reset();
    bt_unlock();
}

bool bt_file_test_open(unsigned w, unsigned h)
{
    if (s_disabled || w < 8u || w > BF_MAX_W || h < 8u || h > BF_MAX_H) {
        return false;
    }
    bt_lock();
    session_reset();
    s_test_on  = 1;
    s_test_w   = w;
    s_test_h   = h;
    s_size     = bmp_file_bytes(w, h);
    strncpy(s_name, "bt_test.bmp", sizeof(s_name) - 1);
    s_peer     = true;                   /* 自测无真实对端，直接算已连 */
    s_state    = BT_FILE_RECV;
    s_in_header = 0;                     /* 自测不走头部解析 */
    g_btf_sessions++;
    bt_unlock();
    ESP_LOGI(TAG, "自测会话: %ux%u BMP = %lu 字节", w, h, (unsigned long)s_size);
    return true;
}

/* ---------------------------------------------------------------------------
 * 取块
 * ------------------------------------------------------------------------- */
size_t bt_file_take(uint8_t *buf, size_t cap)
{
    if (s_disabled || buf == NULL || cap == 0u) {
        return 0u;
    }
    bt_lock();
    bt_file_poll_locked();               /* 自测源按需补货 / SPP ingress 排空 */

    size_t n = 0u;
    portENTER_CRITICAL(&s_mux);
    while (n < cap && s_tail != s_head) {
        buf[n++] = s_ring[s_tail];
        s_tail = (s_tail + 1u) & BF_RING_MASK;
    }
    portEXIT_CRITICAL(&s_mux);
    if (n > 0u) {
        s_taken += (uint32_t)n;
        g_btf_tx_bytes += (uint32_t)n;
    }

    /* 收满判定：有声明的总长、已收够、且环已清空 */
    if (s_size > 0u && s_recv >= s_size && s_state == BT_FILE_RECV && s_tail == s_head) {
        s_state = BT_FILE_DONE;
        g_btf_done++;
        ESP_LOGI(TAG, "文件收全: %s %lu 字节", s_name, (unsigned long)s_size);
    }
    bt_unlock();
    return n;
}

/* ---------------------------------------------------------------------------
 * 按序号取块（命令层唯一入口）—— 序号语义见 bt_file.h
 * ------------------------------------------------------------------------- */
uint32_t bt_file_next_seq(void)
{
    if (s_disabled) {
        return 0u;
    }
    uint32_t v;
    bt_lock();
    v = s_seq;
    bt_unlock();
    return v;
}

int bt_file_get_chunk(uint32_t seq, uint8_t *buf, size_t cap, size_t *out_len)
{
    if (s_disabled || buf == NULL || out_len == NULL || cap < BT_FILE_CHUNK_MAX) {
        return -1;
    }
    int rc = 0;

    bt_lock();
    /* ---- ① 主机要的正是"下一块"：从环里取新的 ---- */
    if (seq == s_seq) {
        size_t n = bt_file_take(buf, cap);
        if (n == 0u) {
            rc = 0;                      /* 暂时没有数据：让主机稍后再来 */
        } else {
            memcpy(s_last, buf, n);      /* 留副本供重传 */
            s_last_len = (uint32_t)n;
            s_has_last = 1;
            s_seq++;
            g_btf_chunks++;
            *out_len = n;
            rc = 1;
        }
        bt_unlock();
        return rc;
    }

    /* ---- ② 主机要"上一块"：说明它那边 CRC 没过，原样重发 ---- */
    if (s_has_last && seq + 1u == s_seq) {
        memcpy(buf, s_last, s_last_len);
        *out_len = s_last_len;
        g_btf_retx++;
        bt_unlock();
        ESP_LOGW(TAG, "重发第 %lu 块（%lu 字节）", (unsigned long)seq,
                 (unsigned long)s_last_len);
        return 1;
    }

    /* ---- ③ 其它序号：对不上（主机可能刚复位完，序号从头来）---- */
    g_btf_badseq++;
    bt_unlock();
    ESP_LOGW(TAG, "GET 序号越界: 请求 %lu，本端下一块是 %lu",
             (unsigned long)seq, (unsigned long)s_seq);
    return -1;
}

/* ---------------------------------------------------------------------------
 * 状态查询（供 $BT 帧组装）—— 见 bt_file.h 的声明
 * ------------------------------------------------------------------------- */
bt_file_state_t bt_file_state(void)
{
    if (s_disabled) {
        return BT_FILE_IDLE;
    }
    bt_file_state_t st;
    bt_lock();
    st = (bt_file_state_t)s_state;
    bt_unlock();
    return st;
}

uint32_t bt_file_size(void)
{
    if (s_disabled) {
        return 0u;
    }
    uint32_t v;
    bt_lock();
    v = s_size;
    bt_unlock();
    return v;
}

uint32_t bt_file_recv(void)
{
    if (s_disabled) {
        return 0u;
    }
    uint32_t v;
    bt_lock();
    v = s_taken;
    bt_unlock();
    return v;
}

uint32_t bt_file_taken(void)                 { return bt_file_recv(); }

bool bt_file_is_open(void)
{
    if (s_disabled) {
        return false;
    }
    bool open;
    bt_lock();
    open = (s_state == BT_FILE_WAIT || s_state == BT_FILE_RECV);
    bt_unlock();
    return open;
}

void bt_file_set_peer_connected(bool on)
{
    if (s_disabled) {
        return;
    }
    bt_lock();
    s_peer = on;
    bt_unlock();
}

bool bt_file_peer_connected(void)
{
    if (s_disabled) {
        return false;
    }
    bool v;
    bt_lock();
    v = s_peer;
    bt_unlock();
    return v;
}

void bt_file_snapshot(bt_file_status_t *out)
{
    if (s_disabled || out == NULL) {
        if (out != NULL) {
            memset(out, 0, sizeof(*out));
            out->state = (int)BT_FILE_IDLE;
        }
        return;
    }
    bt_lock();
    out->state = (int)s_state;
    strncpy(out->name, s_name, sizeof(out->name) - 1u);
    out->name[sizeof(out->name) - 1u] = '\0';
    out->size = s_size;
    out->recv = s_taken;
    bt_unlock();
}

void bt_file_init(void)
{
    if (s_lock == NULL) {
        s_lock = xSemaphoreCreateRecursiveMutexStatic(&s_lock_buf);
    }
    if (s_lock == NULL) {
        s_disabled = 1u;
        ESP_LOGE(TAG, "递归互斥量创建失败：禁用蓝牙文件会话（不退回无锁运行）");
        return;
    }
    s_disabled = 0u;
    bt_lock();
    session_reset();
    bt_unlock();
    ESP_LOGI(TAG, "bt_file 就绪（环 %u 字节，入口互斥已启用）", (unsigned)BF_RING_CAP);
}
