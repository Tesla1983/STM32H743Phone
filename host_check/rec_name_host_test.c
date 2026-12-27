/* ===========================================================================
 * 录音文件名/路径规则宿主单元测试（直接包含固件与 UI 共用的 src/rec_name.h）
 *
 * 十四审 P2：覆盖扩展名大小写、非法字符、超长拒绝、路径容量、返回码协议。
 * 由 host_check/ci_check_host.sh 编译并运行（无需开发板/FatFs/HAL）。
 * =========================================================================== */
#include <stdio.h>
#include <string.h>
#include "rec_name.h"

static int fails = 0;

#define CHECK(cond, msg) do {                                       \
    if (!(cond)) { printf("FAIL: %s (line %d)\n", (msg), __LINE__); fails++; } \
} while (0)

int main(void)
{
    char dst[REC_NAME_MAX];
    int too_long = 0;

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

    /* 3. 超长拒绝（不静默截断、不丢 .WAV）：
     * REC_NAME_MAX=32 ⇒ 文件名最多 31 字符 ⇒ 主体最多 27 字符 + ".WAV" */
    CHECK(rec_sanitize_name("123456789012345678901234567", dst,
                            (int)sizeof(dst), &too_long) == 0 &&
          strcmp(dst, "123456789012345678901234567.WAV") == 0 && too_long == 0,
          "27-char body accepted (31 chars with .WAV)");
    CHECK(rec_sanitize_name("1234567890123456789012345678", dst,
                            (int)sizeof(dst), &too_long) != 0 && too_long == 1,
          "28-char body rejected as too_long");
    CHECK(rec_sanitize_name("123456789012345678901234567.wav", dst,
                            (int)sizeof(dst), &too_long) != 0 && too_long == 1,
          "27-char body + .wav rejected as too_long");

    /* 4. 路径容量：REC_DIR="/YMGUI/RECORD" (13) + '/' + 文件名 <= 47 */
    CHECK(rec_path_fits("REC_0001.WAV") == 1, "default name fits");
    CHECK(rec_path_fits("123456789012345678901234567.WAV") == 1, "31-char name fits");
    CHECK(rec_path_fits("1234567890123456789012345678.WAV") == 0, "32-char name rejected");
    CHECK(rec_path_fits("") == 0, "empty name rejected");
    CHECK(rec_path_fits(NULL) == 0, "NULL name rejected");

    /* 5. 重命名错误码协议：负数失败，成功下标 >= 0（与 UI rc>=0 判定一致） */
    CHECK(REC_RN_ERR_RENAME < 0 && REC_RN_ERR_INDEX < 0 && REC_RN_ERR_NAME < 0,
          "rename errors are negative");
    CHECK((REC_RN_ERR_RENAME != REC_RN_ERR_INDEX) &&
          (REC_RN_ERR_INDEX != REC_RN_ERR_NAME), "rename errors distinct");

    if (fails == 0) { printf("rec_name_host_test: OK\n"); return 0; }
    printf("rec_name_host_test: %d failed\n", fails);
    return 1;
}
