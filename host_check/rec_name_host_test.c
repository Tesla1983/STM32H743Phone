/* ===========================================================================
 * 录音文件名/路径规则与重命名流程宿主单元测试
 * （直接包含固件与 UI 共用的 src/rec_name.h）
 *
 * 十四审 P2：覆盖扩展名大小写、非法字符、超长拒绝、路径容量、返回码协议。
 * 十五审 P3：修正 31 字节带扩展名边界；新增 rec_rename_flow() 流程 Mock，
 *   模拟 f_rename 失败 / 列表刷新失败 / 刷新无匹配 / 非法名不调回调，
 *   以及 UI 提示映射 rec_rename_result_hint() 全分支。
 * 十七审 P3：新增 rec_resolve_play_index() 播放下标重定位测试（按身份键
 *   匹配/重排后换下标/找不到/无播放/正在播的文件本身被改名取新下标）。
 * 十八审 P2/P3：新增 rec_rename_hook_guard() 录音准备态（g_rec_pending）拒绝断言；
 *   播放下标按**完整路径**匹配（跨目录同名文件不得误认）。
 * 十九审 P3：新增 rec_temp_name_stat_verdict() f_stat 失败关闭三态断言；
 *   REC_RN_ERR_PLAYING 接口层在播保护错误码与 UI 提示。
 * 二十审 P3：新增 rec_rename_record_guard() 录音/准备态保护断言与提示。
 * 由 host_check/ci_check_host.sh 编译并运行（无需开发板/FatFs/HAL）。
 * =========================================================================== */
#include <stdio.h>
#include <string.h>
#include "rec_name.h"

static int fails = 0;

#define CHECK(cond, msg) do {                                       \
    if (!(cond)) { printf("FAIL: %s (line %d)\n", (msg), __LINE__); fails++; } \
} while (0)

typedef struct
{
    int  rename_calls;
    int  refresh_calls;
    int  rename_fail;
    int  refresh_fail;
    int  refresh_index;
    int  scan_rc;         /* 模拟 rec_list_build() 返回值：成功=数量(>=0)，失败=负 */
    int  use_scan_sem;    /* 1 = 按真实适配器语义（数量是成功）走 rec_refresh_status_from_scan */
    char got_old[64];
    char got_new[64];
    char got_name[64];
} FlowMock;

static int mock_rename(const char* old_path, const char* new_path, void* ctx)
{
    FlowMock* m = (FlowMock*)ctx;
    m->rename_calls++;
    (void)snprintf(m->got_old, sizeof(m->got_old), "%s", old_path);
    (void)snprintf(m->got_new, sizeof(m->got_new), "%s", new_path);
    return m->rename_fail ? -1 : 0;
}

static int mock_refresh(const char* new_name, void* ctx, int* new_index)
{
    FlowMock* m = (FlowMock*)ctx;
    m->refresh_calls++;
    (void)snprintf(m->got_name, sizeof(m->got_name), "%s", new_name);
    if (m->refresh_fail) { return -1; }
    if (m->use_scan_sem)
    {
        /* 模拟真实适配器：rec_list_build() 返回数量 n>=0 是成功，负值才失败 */
        if (rec_refresh_status_from_scan(m->scan_rc) != 0) { return -1; }
    }
    *new_index = m->refresh_index;
    return 0;
}

int main(void)
{
    char dst[REC_NAME_MAX];
    int too_long = 0;
    int new_idx = -99;
    FlowMock m;

    /* 1. 扩展名大小写（含 .WAV / .wav / .Wav，拒绝 .WAVE / .wa / 无后缀） */
    CHECK(rec_is_wav_ext("test.WAV", 8) == 1, "test.WAV");
    CHECK(rec_is_wav_ext("test.wav", 8) == 1, "test.wav");
    CHECK(rec_is_wav_ext("test.Wav", 8) == 1, "test.Wav");
    CHECK(rec_is_wav_ext("test.wAv", 8) == 1, "test.wAv");
    CHECK(rec_is_wav_ext("test.WAVE", 9) == 0, "test.WAVE");
    CHECK(rec_is_wav_ext("test.wa", 7) == 0, "test.wa");
    CHECK(rec_is_wav_ext("test", 4) == 0, "test");
    CHECK(rec_is_wav_ext(NULL, 8) == 0, "NULL");

    /* 2. 名称收敛：有 .wav 不重复追加，无后缀追加 .WAV，非法字符剔除 */
    CHECK(rec_sanitize_name("test", dst, (int)sizeof(dst), &too_long) == 0 &&
          strcmp(dst, "test.WAV") == 0 && too_long == 0, "test -> test.WAV");
    CHECK(rec_sanitize_name("test.WAV", dst, (int)sizeof(dst), &too_long) == 0 &&
          strcmp(dst, "test.WAV") == 0, "test.WAV unchanged");
    CHECK(rec_sanitize_name("test.wav", dst, (int)sizeof(dst), &too_long) == 0 &&
          strcmp(dst, "test.wav") == 0, "test.wav no double .WAV");
    CHECK(rec_sanitize_name("meeting.Wav", dst, (int)sizeof(dst), &too_long) == 0 &&
          strcmp(dst, "meeting.Wav") == 0, "meeting.Wav no double .WAV");
    CHECK(rec_sanitize_name("a/b:c*d?", dst, (int)sizeof(dst), &too_long) == 0 &&
          strcmp(dst, "abcd.WAV") == 0, "illegal chars stripped");
    CHECK(rec_sanitize_name("", dst, (int)sizeof(dst), &too_long) != 0, "empty rejected");
    CHECK(rec_sanitize_name(NULL, dst, (int)sizeof(dst), &too_long) != 0, "NULL rejected");

    /* 3. 长度边界（十五审修正）：REC_NAME_MAX=32 ⇒ 文件名最多 31 字节：
     *    - 已带 .WAV 后缀：31 字节合法名必须接受（原实现误拒）
     *    - 缺后缀：最多 27 字节主体 + ".WAV" = 31 字节；28 字节主体拒绝 */
    CHECK(rec_sanitize_name("123456789012345678901234567", dst,
                            (int)sizeof(dst), &too_long) == 0 &&
          strcmp(dst, "123456789012345678901234567.WAV") == 0 && too_long == 0,
          "27-char body -> 31 chars with .WAV accepted");
    CHECK(rec_sanitize_name("1234567890123456789012345678", dst,
                            (int)sizeof(dst), &too_long) != 0 && too_long == 1,
          "28-char body without ext rejected as too_long");
    CHECK(rec_sanitize_name("123456789012345678901234567.wav", dst,
                            (int)sizeof(dst), &too_long) == 0 &&
          strcmp(dst, "123456789012345678901234567.wav") == 0 && too_long == 0,
          "27-char body + .wav (31 bytes) accepted");
    CHECK(rec_sanitize_name("1234567890123456789012345678.wav", dst,
                            (int)sizeof(dst), &too_long) != 0 && too_long == 1,
          "28-char body + .wav (32 bytes) rejected");
    CHECK(rec_sanitize_name("12345678901234567890123456789012", dst,
                            (int)sizeof(dst), &too_long) != 0 && too_long == 1,
          "32-char no-ext rejected");

    /* 4. 路径容量：REC_DIR="/YMGUI/RECORD" (13) + '/' + 文件名 <= 47 */
    CHECK(rec_path_fits("REC_0001.WAV") == 1, "default name fits");
    CHECK(rec_path_fits("123456789012345678901234567.WAV") == 1, "31-char name fits");
    CHECK(rec_path_fits("1234567890123456789012345678.WAV") == 0, "32-char name rejected");
    CHECK(rec_path_fits("") == 0, "empty name rejected");
    CHECK(rec_path_fits(NULL) == 0, "NULL name rejected");

    /* 4b. UTF-8 中文/混合名按**字节**计长（REC_NAME_MAX=32 字节含 '\0'）：
     *     - 9 个中文（27 字节）+ ".wav"（4）= 31 字节：必须接受
     *     - 9 个中文无后缀：27 + ".WAV"(4) = 31 字节：接受并补后缀
     *     - 10 个中文（30 字节）+ 后缀 = 34 字节：拒绝，不截断 */
    CHECK(rec_sanitize_name("\xE4\xB8\x80\xE4\xBA\x8C\xE4\xB8\x89\xE5\x9B\x9B"
                            "\xE4\xBA\x94\xE5\x85\xAD\xE4\xB8\x83\xE5\x85\xAB\xE4\xB9\x9D.wav",
                            dst, (int)sizeof(dst), &too_long) == 0 &&
          strlen(dst) == 31 && too_long == 0,
          "9 CJK (27B) + .wav = 31B accepted");
    CHECK(rec_sanitize_name("\xE4\xB8\x80\xE4\xBA\x8C\xE4\xB8\x89\xE5\x9B\x9B"
                            "\xE4\xBA\x94\xE5\x85\xAD\xE4\xB8\x83\xE5\x85\xAB\xE4\xB9\x9D",
                            dst, (int)sizeof(dst), &too_long) == 0 &&
          strlen(dst) == 31 && too_long == 0,
          "9 CJK + auto .WAV = 31B accepted");
    CHECK(rec_sanitize_name("\xE4\xB8\x80\xE4\xBA\x8C\xE4\xB8\x89\xE5\x9B\x9B"
                            "\xE4\xBA\x94\xE5\x85\xAD\xE4\xB8\x83\xE5\x85\xAB\xE4\xB9\x9D"
                            "\xE5\x8D\x81.wav",
                            dst, (int)sizeof(dst), &too_long) != 0 && too_long == 1,
          "10 CJK + .wav = 34B rejected");
    CHECK(rec_sanitize_name("\xE4\xBC\x9A\xE8\xAE\xAE" "a.WAV",
                            dst, (int)sizeof(dst), &too_long) == 0 &&
          strcmp(dst, "\xE4\xBC\x9A\xE8\xAE\xAE" "a.WAV") == 0 && too_long == 0,
          "mixed CJK+ascii .WAV accepted");
    CHECK(rec_path_fits("\xE4\xB8\x80\xE4\xBA\x8C\xE4\xB8\x89\xE5\x9B\x9B"
                        "\xE4\xBA\x94\xE5\x85\xAD\xE4\xB8\x83\xE5\x85\xAB\xE4\xB9\x9D.wav") == 1,
          "31B CJK name path fits");
    CHECK(rec_path_fits("\xE4\xB8\x80\xE4\xBA\x8C\xE4\xB8\x89\xE5\x9B\x9B"
                        "\xE4\xBA\x94\xE5\x85\xAD\xE4\xB8\x83\xE5\x85\xAB\xE4\xB9\x9D"
                        "\xE5\x8D\x81.wav") == 0,
          "34B CJK name path rejected");

    /* 5. 错误码协议 + UI 提示映射（全分支） */
    CHECK(REC_RN_ERR_RENAME < 0 && REC_RN_ERR_INDEX < 0 &&
          REC_RN_ERR_NAME < 0 && REC_RN_ERR_REFRESH < 0 &&
          REC_RN_ERR_PLAYING < 0 && REC_RN_ERR_RECORDING < 0,
          "rename errors are negative");
    CHECK((REC_RN_ERR_RENAME != REC_RN_ERR_INDEX) &&
          (REC_RN_ERR_INDEX != REC_RN_ERR_NAME) &&
          (REC_RN_ERR_NAME != REC_RN_ERR_REFRESH) &&
          (REC_RN_ERR_PLAYING != REC_RN_ERR_REFRESH) &&
          (REC_RN_ERR_RECORDING != REC_RN_ERR_PLAYING), "rename errors distinct");
    CHECK(strcmp(rec_rename_result_hint(2), "已重命名") == 0, "hint success");
    CHECK(strcmp(rec_rename_result_hint(REC_RN_ERR_REFRESH),
                 "已重命名，但列表刷新失败") == 0, "hint refresh fail");
    CHECK(strcmp(rec_rename_result_hint(REC_RN_ERR_NAME),
                 "重命名失败：名字非法或过长") == 0, "hint bad name");
    CHECK(strcmp(rec_rename_result_hint(REC_RN_ERR_INDEX),
                 "重命名失败：下标无效") == 0, "hint bad index");
    CHECK(strcmp(rec_rename_result_hint(REC_RN_ERR_PLAYING),
                 "重命名失败：该文件正在播放") == 0, "hint playing");
    CHECK(strcmp(rec_rename_result_hint(REC_RN_ERR_RECORDING),
                 "重命名失败：正在录音或准备中") == 0, "hint recording");
    CHECK(strcmp(rec_rename_result_hint(REC_RN_ERR_RENAME),
                 "重命名失败（卡满/已卸？）") == 0, "hint rename fail");

    /* 6. rec_rename_flow 流程 Mock —— 成功 */
    memset(&m, 0, sizeof(m));
    m.refresh_index = 3;
    CHECK(rec_rename_flow("/YMGUI/RECORD/REC_0001.WAV", "meeting",
                          mock_rename, mock_refresh, &m, &new_idx) == 3 &&
          new_idx == 3 && m.rename_calls == 1 && m.refresh_calls == 1 &&
          strcmp(m.got_old, "/YMGUI/RECORD/REC_0001.WAV") == 0 &&
          strcmp(m.got_new, "/YMGUI/RECORD/meeting.WAV") == 0 &&
          strcmp(m.got_name, "meeting.WAV") == 0, "flow success");

    /* 6b. 小写 .wav 保留原大小写，不重复追加 */
    memset(&m, 0, sizeof(m));
    m.refresh_index = 0;
    CHECK(rec_rename_flow("/YMGUI/RECORD/REC_0001.WAV", "meeting.wav",
                          mock_rename, mock_refresh, &m, &new_idx) == 0 &&
          strcmp(m.got_new, "/YMGUI/RECORD/meeting.wav") == 0 &&
          strcmp(m.got_name, "meeting.wav") == 0, "flow keeps .wav case");

    /* 6c. 31 字节带扩展名最长合法名 → 完整路径可写入 */
    memset(&m, 0, sizeof(m));
    CHECK(rec_rename_flow("/YMGUI/RECORD/REC_0001.WAV",
                          "123456789012345678901234567.wav",
                          mock_rename, mock_refresh, &m, &new_idx) == 0 &&
          strcmp(m.got_new, "/YMGUI/RECORD/123456789012345678901234567.wav") == 0,
          "flow accepts 31-byte name with ext");

    /* 6d. f_rename 失败 → -1，且不调用刷新 */
    memset(&m, 0, sizeof(m));
    m.rename_fail = 1;
    CHECK(rec_rename_flow("/YMGUI/RECORD/REC_0001.WAV", "x",
                          mock_rename, mock_refresh, &m, &new_idx) == REC_RN_ERR_RENAME &&
          m.rename_calls == 1 && m.refresh_calls == 0 && new_idx == -1,
          "flow f_rename fail");

    /* 6e. 重命名成功但列表刷新失败 → -4（不再返回 0 假成功） */
    memset(&m, 0, sizeof(m));
    m.refresh_fail = 1;
    CHECK(rec_rename_flow("/YMGUI/RECORD/REC_0001.WAV", "x",
                          mock_rename, mock_refresh, &m, &new_idx) == REC_RN_ERR_REFRESH &&
          m.rename_calls == 1 && m.refresh_calls == 1 && new_idx == -1,
          "flow refresh fail");

    /* 6f. 刷新成功但未找到新名字（index=-1）→ 同样 -4 */
    memset(&m, 0, sizeof(m));
    m.refresh_index = -1;
    CHECK(rec_rename_flow("/YMGUI/RECORD/REC_0001.WAV", "x",
                          mock_rename, mock_refresh, &m, &new_idx) == REC_RN_ERR_REFRESH &&
          new_idx == -1, "flow refresh no match");

    /* 6g. 非法名/超长 → -3，且两个回调都不能被调用 */
    memset(&m, 0, sizeof(m));
    CHECK(rec_rename_flow("/YMGUI/RECORD/REC_0001.WAV", "///",
                          mock_rename, mock_refresh, &m, NULL) == REC_RN_ERR_NAME &&
          m.rename_calls == 0 && m.refresh_calls == 0, "flow invalid name no callbacks");
    memset(&m, 0, sizeof(m));
    CHECK(rec_rename_flow("/YMGUI/RECORD/REC_0001.WAV",
                          "1234567890123456789012345678.wav",
                          mock_rename, mock_refresh, &m, NULL) == REC_RN_ERR_NAME &&
          m.rename_calls == 0 && m.refresh_calls == 0, "flow too-long no callbacks");

    /* 7. 十六审 P1/P2：真实刷新适配层语义 —— 扫描返回数量 n>=0 是成功，负值才失败。
     *    rec_refresh_status_from_scan 直接覆盖映射；再用 mock 把"扫描返回值"喂进
     *    rec_rename_flow，覆盖 12 条/1 条/空目录/挂载失败/打开失败/读取失败。 */
    CHECK(rec_refresh_status_from_scan(0) == 0, "scan 0 (empty) is ok");
    CHECK(rec_refresh_status_from_scan(1) == 0, "scan 1 is ok");
    CHECK(rec_refresh_status_from_scan(12) == 0, "scan 12 is ok");
    CHECK(rec_refresh_status_from_scan(-1) == -1, "scan -1 (opendir fail) is bad");
    CHECK(rec_refresh_status_from_scan(-2) == -1, "scan -2 (mount fail) is bad");
    CHECK(rec_refresh_status_from_scan(-3) == -1, "scan -3 (readdir fail) is bad");

    memset(&m, 0, sizeof(m));
    m.use_scan_sem = 1;
    m.scan_rc = 12;                      /* 真实板：12 条录音，必须成功（原 !=0 误判） */
    m.refresh_index = 5;
    CHECK(rec_rename_flow("/YMGUI/RECORD/REC_0001.WAV", "meeting",
                          mock_rename, mock_refresh, &m, &new_idx) == 5 &&
          new_idx == 5 && m.refresh_calls == 1, "flow refresh scan=12 success");

    memset(&m, 0, sizeof(m));
    m.use_scan_sem = 1;
    m.scan_rc = 1;                       /* 只有 1 条时同样必须成功 */
    m.refresh_index = 0;
    CHECK(rec_rename_flow("/YMGUI/RECORD/REC_0001.WAV", "meeting",
                          mock_rename, mock_refresh, &m, &new_idx) == 0 &&
          new_idx == 0, "flow refresh scan=1 success");

    memset(&m, 0, sizeof(m));
    m.use_scan_sem = 1;
    m.scan_rc = -1;                      /* 打开目录失败 */
    CHECK(rec_rename_flow("/YMGUI/RECORD/REC_0001.WAV", "meeting",
                          mock_rename, mock_refresh, &m, &new_idx) == REC_RN_ERR_REFRESH &&
          m.rename_calls == 1 && m.refresh_calls == 1, "flow refresh scan=-1 -> -4");

    memset(&m, 0, sizeof(m));
    m.use_scan_sem = 1;
    m.scan_rc = -2;                      /* 挂载失败 */
    CHECK(rec_rename_flow("/YMGUI/RECORD/REC_0001.WAV", "meeting",
                          mock_rename, mock_refresh, &m, &new_idx) == REC_RN_ERR_REFRESH,
          "flow refresh scan=-2 -> -4");

    memset(&m, 0, sizeof(m));
    m.use_scan_sem = 1;
    m.scan_rc = -3;                      /* 读取中途失败 */
    CHECK(rec_rename_flow("/YMGUI/RECORD/REC_0001.WAV", "meeting",
                          mock_rename, mock_refresh, &m, &new_idx) == REC_RN_ERR_REFRESH,
          "flow refresh scan=-3 -> -4");

    memset(&m, 0, sizeof(m));
    m.use_scan_sem = 1;
    m.scan_rc = 0;                       /* 空目录：扫描成功但找不到新名 → 刷新异常 -4 */
    m.refresh_index = -1;
    CHECK(rec_rename_flow("/YMGUI/RECORD/REC_0001.WAV", "meeting",
                          mock_rename, mock_refresh, &m, &new_idx) == REC_RN_ERR_REFRESH,
          "flow refresh empty dir no match -> -4");

    /* 8. 十七审 P3：扫描/刷新后播放下标按"在播文件名"重定位（不靠下标身份） */
    {
        const char* before_names[] = {"REC_0001.WAV", "REC_0002.WAV", "REC_0003.WAV"};
        const char* after_names[]  = {"REC_0001.WAV", "REC_0003.WAV", "REC_0002.WAV"};
        CHECK(rec_resolve_play_index(0, -1, NULL, after_names, 3) == -1,
              "play idx null name -> -1");
        CHECK(rec_resolve_play_index(0, -1, "", after_names, 3) == -1,
              "play idx empty name -> -1");
        CHECK(rec_resolve_play_index(0, -1, "REC_0003.WAV", after_names, 0) == -1,
              "play idx empty list -> -1");
        CHECK(rec_resolve_play_index(0, -1, "REC_0003.WAV", after_names, 3) == 1,
              "play idx reordered matches by name");
        CHECK(rec_resolve_play_index(0, -1, "REC_9999.WAV", after_names, 3) == -1,
              "play idx not found -> -1");
        CHECK(rec_resolve_play_index(0, -1, "REC_0001.WAV", before_names, 3) == 0,
              "play idx unchanged");
        CHECK(rec_resolve_play_index(1, 2, "REC_0002.WAV", after_names, 3) == 2,
              "play idx renaming playing -> new index");
        CHECK(rec_resolve_play_index(1, 3, "REC_0002.WAV", after_names, 3) == -1,
              "play idx renaming out of range -> -1");
        CHECK(rec_resolve_play_index(1, -1, NULL, NULL, 0) == -1,
              "play idx renaming invalid -> -1");

        /* 十八审 P3：身份键须为完整路径 —— 跨目录同名 basename 不得误认 */
        {
            const char* rec_paths[] = {"/YMGUI/RECORD/REC_0001.WAV",
                                       "/YMGUI/RECORD/REC_0002.WAV"};
            CHECK(rec_resolve_play_index(0, -1, "/YMGUI/RECORD/REC_0002.WAV",
                                         rec_paths, 2) == 1,
                  "play idx full path match");
            CHECK(rec_resolve_play_index(0, -1, "/YMGUI/MUSIC/REC_0001.WAV",
                                         rec_paths, 2) == -1,
                  "play idx music same basename not matched");
        }
    }

    /* 9. 十八审 P2：板测钩子运行状态检查（含 g_rec_pending 录音准备态） */
    CHECK(rec_rename_hook_guard(0, 0, 0) == 0, "hook guard idle -> allow");
    CHECK(rec_rename_hook_guard(1, 0, 0) == -95, "hook guard recording -> -95");
    CHECK(rec_rename_hook_guard(0, 1, 0) == -95, "hook guard pending (REC_AGAIN) -> -95");
    CHECK(rec_rename_hook_guard(0, 0, 1) == -94, "hook guard playing -> -94");
    CHECK(rec_rename_hook_guard(2, 0, 0) == -95, "hook guard stopping -> -95");
    CHECK(rec_rename_hook_guard(0, 1, 1) == -95, "hook guard pending+playing -> -95");

    /* 10. 十九审 P3：f_stat 查重失败关闭三态（FatFs: FR_OK=0, FR_NO_FILE=4） */
    CHECK(rec_temp_name_stat_verdict(0, 0, 4) == REC_HOOK_ERR_TMP_EXISTS,
          "stat FR_OK -> -93 exists");
    CHECK(rec_temp_name_stat_verdict(4, 0, 4) == 0,
          "stat FR_NO_FILE -> 0 allowed");
    CHECK(rec_temp_name_stat_verdict(1, 0, 4) == REC_HOOK_ERR_STAT_FAIL,
          "stat FR_DISK_ERR -> -92 fail closed");
    CHECK(rec_temp_name_stat_verdict(3, 0, 4) == REC_HOOK_ERR_STAT_FAIL,
          "stat FR_NOT_READY -> -92 fail closed");
    CHECK(rec_temp_name_stat_verdict(5, 0, 4) == REC_HOOK_ERR_STAT_FAIL,
          "stat FR_NO_PATH -> -92 fail closed");
    CHECK(rec_temp_name_stat_verdict(6, 0, 4) == REC_HOOK_ERR_STAT_FAIL,
          "stat FR_INVALID_NAME -> -92 fail closed");

    /* 11. 二十审 P3：公共接口录音/准备态保护 */
    CHECK(rec_rename_record_guard(0, 0) == 0, "record guard idle -> 0");
    CHECK(rec_rename_record_guard(1, 0) == REC_RN_ERR_RECORDING,
          "record guard recording -> -6");
    CHECK(rec_rename_record_guard(0, 1) == REC_RN_ERR_RECORDING,
          "record guard pending -> -6");
    CHECK(rec_rename_record_guard(2, 0) == REC_RN_ERR_RECORDING,
          "record guard stopping -> -6");

    if (fails == 0) { printf("rec_name_host_test: OK\n"); return 0; }
    printf("rec_name_host_test: %d failed\n", fails);
    return 1;
}
