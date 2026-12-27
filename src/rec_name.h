/* ===========================================================================
 * 录音文件名/路径纯 C 工具（无 FatFs / HAL 依赖，宿主单测直接包含本文件）
 *
 * 十四审 P2：录音重命名曾有 3 处联动缺陷——
 *   1. BoardRec_Rename() 返回正数错误码 1/2/3，与头文件约定及 UI 的
 *      `rc >= 0` 成功判定冲突，导致 `else if (rc == 3)` 永不可达；
 *   2. .WAV 扩展名大小写判断把小写 v 误写成 e（两处），使 test.wav 被
 *      二次追加成 test.wav.WAV；
 *   3. 目标路径 full[48] 与列表 name[32]/path[48] 容量有限，用户输入
 *      31 字符再补 .WAV 会被 snprintf 静默截断，可能丢掉 .WAV 后缀
 *      使录音从列表中消失。
 *
 * 本文件把「扩展名判定 / 名称收敛 / 路径容量」收敛为唯一真相：
 *   - REC_NAME_MAX=32（含 '\0'，即文件名最多 31 字符，含 .WAV）
 *   - REC_PATH_MAX=48（含 '\0'，= "/YMGUI/RECORD/" 14 字节 + 31 + '\0'）
 *   - 超长用户输入直接拒绝，不静默截断；卡上超长文件名明确不支持，
 *     不把截断路径交给 f_open/f_rename。
 *   - 错误码统一负数（与 audio_rec.h / phone_shell_board.h 的注释一致）。
 * =========================================================================== */
#ifndef REC_NAME_H
#define REC_NAME_H

#include <stddef.h>

#define REC_DIR        "/YMGUI/RECORD"
#define REC_NAME_MAX   32u   /* 含结尾 '\0' 的录音文件名上限（含 .WAV 后缀） */
#define REC_PATH_MAX   48u   /* 含结尾 '\0' 的录音完整路径上限 */

#define REC_RN_ERR_RENAME  (-1)  /* f_rename 失败（卡满/已卸/目标冲突） */
#define REC_RN_ERR_INDEX   (-2)  /* 列表下标非法 */
#define REC_RN_ERR_NAME    (-3)  /* 文件名非法或超长 */

/* 末 4 字符是否为 .WAV（不区分大小写）。 */
static inline int rec_is_wav_ext(const char* s, int len)
{
    if (s == NULL || len < 4) { return 0; }
    return (s[len - 4] == '.') &&
           (s[len - 3] == 'W' || s[len - 3] == 'w') &&
           (s[len - 2] == 'A' || s[len - 2] == 'a') &&
           (s[len - 1] == 'V' || s[len - 1] == 'v');
}

/* 收敛成合法 FAT 文件名：丢非法字符、限长、强制 .WAV 后缀。
 * cap 必须为 dst 缓冲区字节数（>=6）；成功返回 0，输入不可用/超长返回 -1。
 * 超长时 *too_long 置 1（可传 NULL），绝不静默截断。 */
static inline int rec_sanitize_name(const char* src, char* dst, int cap, int* too_long)
{
    int k = 0;
    int max_body;
    const char* p;

    if (too_long != NULL) { *too_long = 0; }
    if (src == NULL || src[0] == 0 || dst == NULL || cap < 6) { return -1; }
    max_body = cap - 5;              /* 预留 ".WAV" + '\0' */

    for (p = src; *p != 0; ++p)
    {
        char c = *p;
        if (c == '\\' || c == '/' || c == ':' || c == '*' || c == '?' ||
            c == '"' || c == '<' || c == '>' || c == '|') { continue; }
        if (k >= max_body)
        {
            if (too_long != NULL) { *too_long = 1; }
            return -1;
        }
        dst[k++] = c;
    }
    dst[k] = 0;
    if (k == 0) { return -1; }

    if (!rec_is_wav_ext(dst, k))
    {
        dst[k++] = '.';
        dst[k++] = 'W';
        dst[k++] = 'A';
        dst[k++] = 'V';
        dst[k] = 0;
    }
    return 0;
}

/* 文件名能否完整装入 REC_NAME_MAX / REC_PATH_MAX（不截断）。 */
static inline int rec_path_fits(const char* fname)
{
    int len = 0;
    if (fname == NULL) { return 0; }
    while (fname[len] != 0)
    {
        if (++len >= 256) { return 0; }   /* FatFs LFN 上界外，直接不支持 */
    }
    if (len <= 0 || (size_t)len >= REC_NAME_MAX) { return 0; }
    if ((int)sizeof(REC_DIR) + len >= (int)REC_PATH_MAX) { return 0; }
    return 1;
}

#endif /* REC_NAME_H */
