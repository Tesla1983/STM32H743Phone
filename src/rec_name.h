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
 * 十五审 P3：
 *   - 带扩展名的最长合法名（31 字节，如 27 主体 + ".wav"）被误拒：
 *     原实现固定 max_body=cap-5；现改为先允许填满 cap-1，再判断是否需要
 *     追加 .WAV（只有缺后缀且放不下 ".WAV" 才拒绝），绝不截断。
 *   - 重命名成功后 rec_list_build() 失败被忽略：新增
 *     REC_RN_ERR_REFRESH(-4) 与 rec_rename_result_hint()，把「已重命名但
 *     列表刷新失败」与「重命名失败」区分开。
 *   - 新增 rec_rename_flow()：重命名编排逻辑（名称收敛→组路径→调 f_rename
 *     回调→调刷新回调）抽成纯函数，宿主单测可模拟 f_rename 失败/刷新失败/
 *     目标冲突等全部路径；固件 BoardRec_Rename 与宿主测试共用同一实现。
 *
 * 本文件把「扩展名判定 / 名称收敛 / 路径容量 / 重命名流程」收敛为唯一真相：
 *   - REC_NAME_MAX=32（含 '\0'，即文件名最多 31 字符，含 .WAV）
 *   - REC_PATH_MAX=48（含 '\0'，= "/YMGUI/RECORD/" 14 字节 + 31 + '\0'）
 *   - 超长用户输入直接拒绝，不静默截断；卡上超长文件名明确不支持，
 *     不把截断路径交给 f_open/f_rename。
 *   - 错误码统一负数（与 audio_rec.h / phone_shell_board.h 的注释一致）。
 * =========================================================================== */
#ifndef REC_NAME_H
#define REC_NAME_H

#include <stddef.h>
#include <stdio.h>
#include <string.h>

#define REC_DIR        "/YMGUI/RECORD"
#define REC_NAME_MAX   32u   /* 含结尾 '\0' 的录音文件名上限（含 .WAV 后缀） */
#define REC_PATH_MAX   48u   /* 含结尾 '\0' 的录音完整路径上限 */

#define REC_RN_ERR_RENAME   (-1)  /* f_rename 失败（卡满/已卸/目标冲突） */
#define REC_RN_ERR_INDEX    (-2)  /* 列表下标非法 */
#define REC_RN_ERR_NAME     (-3)  /* 文件名非法或超长 */
#define REC_RN_ERR_REFRESH  (-4)  /* 文件已重命名成功，但列表重建失败（UI 状态需区分） */
#define REC_RN_ERR_PLAYING  (-5)  /* 目标文件正在播放（FF_FS_LOCK=0，接口层防御） */
#define REC_RN_ERR_RECORDING (-6) /* 正在录音或准备中（录音 FIL 仍打开，公共接口拒绝改名/删除） */

/* 板测钩子拒绝码（g_rec_rn_rc1，与 tools/rec_rename_check.py 一致） */
#define REC_HOOK_ERR_STAT_FAIL  (-92)  /* f_stat 查重返回未知错误：失败关闭，拒绝改卡 */
#define REC_HOOK_ERR_TMP_EXISTS (-93)  /* 临时目标名 REC_RNT.WAV 已存在 */
#define REC_HOOK_ERR_PLAYING    (-94)  /* 正在播放/暂停 */
#define REC_HOOK_ERR_RECORDING  (-95)  /* 正在录音/准备/收尾（含 g_rec_pending） */
#define REC_HOOK_ERR_EMPTY      (-97)  /* 录音列表为空 */
#define REC_HOOK_ERR_SCAN       (-98)  /* 列表扫描失败 */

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
 * 规则（十五审修正）：先按 cap-1 上限复制；已有 .WAV 后缀则只要装入即接受
 * （31 字节合法名不再误拒）；缺后缀则需再容下 ".WAV"+'\0'，否则拒绝。
 * 超长时 *too_long 置 1（可传 NULL），绝不静默截断。 */
static inline int rec_sanitize_name(const char* src, char* dst, int cap, int* too_long)
{
    int k = 0;
    const char* p;

    if (too_long != NULL) { *too_long = 0; }
    if (src == NULL || src[0] == 0 || dst == NULL || cap < 6) { return -1; }

    for (p = src; *p != 0; ++p)
    {
        char c = *p;
        if (c == '\\' || c == '/' || c == ':' || c == '*' || c == '?' ||
            c == '"' || c == '<' || c == '>' || c == '|') { continue; }
        if (k >= cap - 1)                /* 文件名最多 cap-1 字节 + '\0' */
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
        if (k + 4 >= cap)                /* 容不下 ".WAV" + '\0'：拒绝而非截断 */
        {
            if (too_long != NULL) { *too_long = 1; }
            return -1;
        }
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

/* 重命名结果 → UI 提示文案（UI 与宿主测试共用同一分支表）。 */
static inline const char* rec_rename_result_hint(int rc)
{
    if (rc >= 0) { return "已重命名"; }
    if (rc == REC_RN_ERR_REFRESH) { return "已重命名，但列表刷新失败"; }
    if (rc == REC_RN_ERR_NAME) { return "重命名失败：名字非法或过长"; }
    if (rc == REC_RN_ERR_INDEX) { return "重命名失败：下标无效"; }
    if (rc == REC_RN_ERR_PLAYING) { return "重命名失败：该文件正在播放"; }
    if (rc == REC_RN_ERR_RECORDING) { return "重命名失败：正在录音或准备中"; }
    return "重命名失败（卡满/已卸？）";
}

/* 公共接口录音/准备态保护（二十审 P3，纯函数，宿主单测覆盖）：
 *   g_rec_state != 0（录音中/收尾中）或 g_rec_pending != 0（等放音淡出/ES8311
 *   ADC 隔拍重试）时，录音引擎仍持有打开的 FIL；FF_FS_LOCK=0 下不得改名或删除
 *   卡上文件。返回 REC_RN_ERR_RECORDING(-6) 表示拒绝，0 表示未处于录音状态。 */
static inline int rec_rename_record_guard(int rec_state, int rec_pending)
{
    return (rec_state != 0 || rec_pending != 0) ? REC_RN_ERR_RECORDING : 0;
}

/* f_stat 查重三态判定（十九审 P3，纯函数，宿主单测覆盖，失败关闭）：
 *   FR_OK      -> REC_HOOK_ERR_TMP_EXISTS (-93)：目标已存在，拒绝执行；
 *   FR_NO_FILE -> 0：确认目标不存在，可以继续；
 *   其他错误   -> REC_HOOK_ERR_STAT_FAIL (-92)：查询状态不确定，拒绝执行
 *                （FR_DISK_ERR / FR_NOT_READY / FR_NO_PATH 等均不得当作查重通过）。 */
static inline int rec_temp_name_stat_verdict(int fr, int fr_ok, int fr_no_file)
{
    if (fr == fr_ok) { return REC_HOOK_ERR_TMP_EXISTS; }
    if (fr == fr_no_file) { return 0; }
    return REC_HOOK_ERR_STAT_FAIL;
}

/* 刷新适配：扫描结果（成功返回录音数量 n>=0；失败返回负值）→ 回调状态码。
 * 十六审 P1：数量 1/12 都是成功，不能写 `!= 0` 当失败；仅负值才算刷新失败。 */
static inline int rec_refresh_status_from_scan(int scan_rc)
{
    return (scan_rc < 0) ? -1 : 0;
}

/* 板测钩子运行状态检查（十八审 P2，纯函数，宿主单测可覆盖）：
 *   rec_state   = (g_rec_state != 0)            正在录音/收尾
 *   rec_pending = (g_rec_pending != 0)          录音准备中（等放音淡出/ES8311 ADC 隔拍重试）
 *   wav_playing = (wav_play_busy || paused)     正在播放/暂停
 * 返回 0 = 允许执行；-95 = 录音/准备/收尾中；-94 = 播放/暂停中。
 * ⚠ 原实现只查 rec_state 与 wav_playing —— audio_rec_start() 返回 REC_AGAIN 期间
 *   g_rec_state 仍为 0 且播放可能已停，两条件全部放行，钩子会改卡上文件。 */
static inline int rec_rename_hook_guard(int rec_state, int rec_pending, int wav_playing)
{
    if (rec_state != 0 || rec_pending != 0) { return -95; }
    if (wav_playing != 0)                  { return -94; }
    return 0;
}

/* 刷新/扫描后播放下标定位（十七审 P3，纯函数，宿主单测可覆盖）：
 *   - renaming_play=1：正在播的文件本身被重命名 ⇒ 取新下标 new_index（越界则 -1）；
 *   - 否则按身份键 cur_key 在 keys[0..n-1] 里查找，找不到 -1；
 *   - 无播放（cur_key 为空/NULL）或列表为空 ⇒ -1。
 * 目的：目录重排（重命名/删除/新增）或扫描失败恢复后数组下标不再是稳定身份，
 *       播放卡片不能靠旧下标保持高亮。
 * 十八审 P3：身份键必须是**完整路径**（wav_play_current_path()），不能只用文件名 ——
 *       音乐 /YMGUI/MUSIC/REC_0001.WAV 与录音 /YMGUI/RECORD/REC_0001.WAV basename 相同。 */
static inline int rec_resolve_play_index(int renaming_play, int new_index,
                                         const char* cur_key,
                                         const char* const* keys, int n)
{
    int k;
    if (renaming_play)
    {
        return (new_index >= 0 && new_index < n) ? new_index : -1;
    }
    if (cur_key == NULL || cur_key[0] == 0 || keys == NULL || n <= 0)
    {
        return -1;
    }
    for (k = 0; k < n; ++k)
    {
        if (keys[k] != NULL && strcmp(keys[k], cur_key) == 0) { return k; }
    }
    return -1;
}

/* 重命名流程回调：do_rename 返回 0 成功；do_refresh 返回 0 成功并写 new_index。 */
typedef int (*rec_rename_op_fn)(const char* old_path, const char* new_path, void* ctx);
typedef int (*rec_refresh_op_fn)(const char* new_name, void* ctx, int* new_index);

/* 完整重命名编排（纯逻辑，供 BoardRec_Rename 与宿主 Mock 共用）：
 *   1) rec_sanitize_name 收敛（非法/超长 -> REC_RN_ERR_NAME，不调任何回调）
 *   2) 组 "%s/%s" = REC_DIR + 名称，并校验完整路径不超 REC_PATH_MAX
 *   3) do_rename 失败 -> REC_RN_ERR_RENAME（不调刷新）
 *   4) do_refresh 失败或未给出有效下标 -> REC_RN_ERR_REFRESH（文件已改名）
 *   5) 成功返回新下标 >= 0，并写 *out_new_index（可传 NULL）
 * 返回负数错误码见 REC_RN_ERR_*。 */
static inline int rec_rename_flow(const char* old_path, const char* newname,
                                  rec_rename_op_fn do_rename,
                                  rec_refresh_op_fn do_refresh, void* ctx,
                                  int* out_new_index)
{
    char dst[REC_NAME_MAX];
    char full[REC_PATH_MAX];
    int n;
    int idx = -1;

    if (out_new_index != NULL) { *out_new_index = -1; }
    if (old_path == NULL || old_path[0] == 0 ||
        do_rename == NULL || do_refresh == NULL)
    {
        return REC_RN_ERR_INDEX;
    }
    if (rec_sanitize_name(newname, dst, (int)sizeof(dst), NULL) != 0)
    {
        return REC_RN_ERR_NAME;
    }
    n = snprintf(full, sizeof(full), "%s/%s", REC_DIR, dst);
    if (n < 0 || (size_t)n >= sizeof(full)) { return REC_RN_ERR_NAME; }

    if (do_rename(old_path, full, ctx) != 0) { return REC_RN_ERR_RENAME; }
    if (do_refresh(dst, ctx, &idx) != 0 || idx < 0) { return REC_RN_ERR_REFRESH; }
    if (out_new_index != NULL) { *out_new_index = idx; }
    return idx;
}

#endif /* REC_NAME_H */
