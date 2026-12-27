/* ===========================================================================
 * 录音文件名/路径规则与重命名流程宿主单元测试
 * （直接包含固件与 UI 共用的 src/rec_name.h）
 *
 * 十四审 P2：覆盖扩展名大小写、非法字符、超长拒绝、路径容量、返回码协议。
 * 十五审 P3：修正 31 字节带扩展名边界；新增 rec_rename_flow() 流程 Mock，
 *   模拟 f_rename 失败 / 列表刷新失败 / 刷新无匹配 / 非法名不调回调，
 *   以及 UI 提示映射 rec_rename_result_hint() 全分支。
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

    /* 5. 错误码协议 + UI 提示映射（全分支） */
    CHECK(REC_RN_ERR_RENAME < 0 && REC_RN_ERR_INDEX < 0 &&
          REC_RN_ERR_NAME < 0 && REC_RN_ERR_REFRESH < 0, "rename errors are negative");
    CHECK((REC_RN_ERR_RENAME != REC_RN_ERR_INDEX) &&
          (REC_RN_ERR_INDEX != REC_RN_ERR_NAME) &&
          (REC_RN_ERR_NAME != REC_RN_ERR_REFRESH), "rename errors distinct");
    CHECK(strcmp(rec_rename_result_hint(2), "已重命名") == 0, "hint success");
    CHECK(strcmp(rec_rename_result_hint(REC_RN_ERR_REFRESH),
                 "已重命名，但列表刷新失败") == 0, "hint refresh fail");
    CHECK(strcmp(rec_rename_result_hint(REC_RN_ERR_NAME),
                 "重命名失败：名字非法或过长") == 0, "hint bad name");
    CHECK(strcmp(rec_rename_result_hint(REC_RN_ERR_INDEX),
                 "重命名失败：下标无效") == 0, "hint bad index");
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

    if (fails == 0) { printf("rec_name_host_test: OK\n"); return 0; }
    printf("rec_name_host_test: %d failed\n", fails);
    return 1;
}
