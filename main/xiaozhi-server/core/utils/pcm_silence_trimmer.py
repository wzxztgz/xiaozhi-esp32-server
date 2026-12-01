"""
流式 PCM 首尾静音裁剪工具

针对豆包语音合成 2.0 / 声音复刻 2.0 等流式 TTS 返回首尾数百毫秒静音包的问题，
在编码 Opus 前对单声道 16-bit PCM 流进行低延迟首尾静音裁剪：
- 句首：利用去直流标准差（AC std）与一阶差分均方根（diff RMS）联合检测人声起点，
  过滤声码器首包直流漂移与高频底噪，保留少量前置气口并施加短淡入；
- 句中：一旦后续出现人声，之前暂存的停顿原样放出，完整保留自然语调与停连；
- 句尾：流式阶段立即放出人声及尾音前段自然衰减，仅扣留超出保留时长的纯静音后缀；
  会话结束（is_end=True）时丢弃多余尾静音并对保留尾音施加短淡出。
"""

import math
from typing import Any
import numpy as np


class PcmSilenceTrimmer:
    """单声道 16-bit 小端 PCM 流式首尾静音裁剪器。"""

    def __init__(
        self,
        sample_rate: int = 24000,               # 输入 PCM 采样率（Hz），常见 16000 / 24000
        window_ms: int = 10,                    # 能量检测分帧窗口时长（ms），越小起音定位越细
        lead_keep_ms: int = 30,                 # 句首起音前保留的前置过渡时长（ms），防止切掉轻辅音气口
        tail_keep_ms: int = 50,                 # 句尾末个人声窗后保留的尾音余韵时长（ms），防止收音生硬截断
        max_lead_trim_ms: int = 1000,           # 句首最多允许缓冲/裁剪的静音上限（ms），超限强制放行防死等
        max_hold_silence_ms: int = 800,         # 句中连续静音最多暂存时长（ms），超限先吐出早段避免流式积压
        fade_in_ms: int = 5,                    # 句首发生裁剪时施加的线性淡入时长（ms），消除截断阶跃爆音
        fade_out_ms: int = 10,                  # 句尾发生裁剪时施加的线性淡出时长（ms），平滑归零衔接尾帧补零
        first_frame_align_ms: int = 0,          # 流式首帧对齐目标时长（ms，0=关闭；接 60ms Opus 编码器时设为 60）
        max_align_backoff_ms: int = 30,         # 为凑满首帧最多允许额外多留的前置静音上限（ms），避免等下一块网络包
        ac_std_threshold: float = 45.0,         # 弱激活：去直流标准差阈值，过滤幅度接近零的微弱底噪
        diff_rms_threshold: float = 20.0,       # 弱激活：相邻采样一阶差分 RMS 阈值，过滤声码器极低频直流漂移
        strong_ac_std_threshold: float = 180.0, # 强激活：单窗即可确认起声的去直流标准差阈值（无需等双窗连续确认）
        strong_diff_rms_threshold: float = 45.0,# 强激活：单窗即可确认起声的一阶差分 RMS 阈值
    ):
        """初始化流式 PCM 静音裁剪器。

        检测原理说明：
        豆包 2.0 / 复刻声码器在首尾静音段存在两类典型伪影：
        1) 极低频基线漂移（峰值可达 ~300，ac_std 偏高但相邻采样变化极慢，diff_rms 很低）；
        2) 句尾极微弱高频抖动（diff_rms 略高但整体振幅 ac_std 极低）。
        因此采用「去直流标准差 ac_std + 一阶差分均方根 diff_rms」联合门限：
        - 强激活（strong）：单窗同时满足高标准差与高差分能量，单窗立即确认人声；
        - 弱激活（active）：满足常规轻辅音门限，需连续两窗同时命中才确认人声，兼顾轻擦音保留与抗脉冲毛刺。
        """
        self.window_ms = max(5, int(window_ms))
        self.lead_keep_ms = max(0, int(lead_keep_ms))
        self.tail_keep_ms = max(0, int(tail_keep_ms))
        self.max_lead_trim_ms = max(self.lead_keep_ms, int(max_lead_trim_ms))
        self.max_hold_silence_ms = max(self.tail_keep_ms + self.window_ms, int(max_hold_silence_ms))
        self.fade_in_ms = max(0, int(fade_in_ms))
        self.fade_out_ms = max(0, int(fade_out_ms))
        self.first_frame_align_ms = max(0, int(first_frame_align_ms))
        self.max_align_backoff_ms = max(0, int(max_align_backoff_ms))
        self.ac_std_threshold = float(ac_std_threshold)
        self.diff_rms_threshold = float(diff_rms_threshold)
        self.strong_ac_std_threshold = float(strong_ac_std_threshold)
        self.strong_diff_rms_threshold = float(strong_diff_rms_threshold)

        # 按采样率折算后的内部窗口/采样点参数（在 reset 中根据实际 sample_rate 重算）
        self.sample_rate = 24000
        self._win_samples = 240          # 单个检测窗口包含的采样点数
        self._lead_keep_wins = 3         # 句首保留窗口数
        self._tail_keep_wins = 5         # 句尾总保留窗口数
        self._fade_out_wins = 1          # 句尾需留待 is_end 做淡出的窗口数
        self._immediate_post_wins = 4    # 流式阶段人声后可立即下发的尾随窗口数（tail_keep - fade_out）
        self._first_frame_align_wins = 0 # 首帧对齐所需的最小完整窗口数
        self._max_align_backoff_wins = 3 # 首帧对齐最多回退借用的前置窗口数
        self._max_lead_samples = 24000   # 句首缓冲采样点上限
        self._max_hold_wins = 80         # 句中静音缓存窗口上限
        self._fade_in_samples = 120      # 句首淡入采样点数
        self._fade_out_samples = 240     # 句尾淡出采样点数

        # 流式状态缓存
        self._odd_byte = b""             # 跨分片奇数字节暂存（16-bit PCM 每采样占 2 字节）
        self._lead_buf = np.empty(0, dtype=np.int16)  # 检出起音前的句首 PCM 缓冲区
        self._tail_buf = np.empty(0, dtype=np.int16)  # 检出起音后的句中停顿/句尾候选静音缓冲区
        self._speech_started = False     # 当前会话是否已检出人声起点并进入活跃放行态
        self._received_any_pcm = False   # 当前会话是否收到过至少 1 个有效采样点
        self._prev_win_active = False    # 上一批已吐出末尾窗口是否为 active（用于跨分片双窗连续确认）
        self._post_voice_emitted_wins = 0  # 最近一次人声后已立即放出的静音窗口数

        # 统计与诊断指标（用于日志观测与问题排查）：
        # onset_reason 取值："strong"(单窗强激活) | "pair"(双窗连续激活) | "short_end"(极短句收尾激活)
        #                  | "max_lead_limit"(句首超上限强制放行) | "pure_silence"(整句纯静音兜底) | "none"
        self.chunk_count = 0
        self.input_samples = 0
        self.output_samples = 0
        self.trimmed_lead_ms = 0.0
        self.trimmed_tail_ms = 0.0
        self.align_backoff_ms = 0.0
        self.mid_force_flush_ms = 0.0
        self.onset_ms: float | None = None
        self.onset_reason = "none"
        self.onset_ac_std = 0.0
        self.onset_diff_rms = 0.0
        self.lead_noise_max_std = 0.0
        self.lead_noise_max_diff = 0.0
        self.tail_noise_max_std = 0.0
        self.tail_noise_max_diff = 0.0

        self.reset(sample_rate)

    def reset(self, sample_rate: int | None = None):
        """重置单轮合成状态；可同步更新采样率。"""
        if sample_rate is not None and int(sample_rate) > 0:
            self.sample_rate = int(sample_rate)

        sr = self.sample_rate
        self._win_samples = max(2, (sr * self.window_ms) // 1000)
        self._lead_keep_wins = max(0, round(self.lead_keep_ms / self.window_ms))
        self._tail_keep_wins = max(0, round(self.tail_keep_ms / self.window_ms))
        self._fade_out_wins = (
            max(1, math.ceil(self.fade_out_ms / self.window_ms))
            if self.fade_out_ms > 0 and self._tail_keep_wins > 0
            else 0
        )
        # 流式过程中无需等 is_end 即可紧跟人声立即下发的尾音窗口数；
        # 仅预留最后 _fade_out_wins 个窗口，以便若此处真是句尾时能施加平滑淡出。
        self._immediate_post_wins = max(0, self._tail_keep_wins - self._fade_out_wins)
        self._first_frame_align_wins = (
            math.ceil(self.first_frame_align_ms / self.window_ms)
            if self.first_frame_align_ms > 0
            else 0
        )
        self._max_align_backoff_wins = max(
            0, round(self.max_align_backoff_ms / self.window_ms)
        )
        self._max_lead_samples = max(
            self._win_samples * (self._lead_keep_wins + 2),
            (sr * self.max_lead_trim_ms) // 1000,
        )
        self._max_hold_wins = max(
            self._tail_keep_wins + 2,
            round(self.max_hold_silence_ms / self.window_ms),
        )
        self._fade_in_samples = (sr * self.fade_in_ms) // 1000
        self._fade_out_samples = (sr * self.fade_out_ms) // 1000

        self._odd_byte = b""
        self._lead_buf = np.empty(0, dtype=np.int16)
        self._tail_buf = np.empty(0, dtype=np.int16)
        self._speech_started = False
        self._received_any_pcm = False
        self._prev_win_active = False
        self._post_voice_emitted_wins = 0

        self.chunk_count = 0
        self.input_samples = 0
        self.output_samples = 0
        self.trimmed_lead_ms = 0.0
        self.trimmed_tail_ms = 0.0
        self.align_backoff_ms = 0.0
        self.mid_force_flush_ms = 0.0
        self.onset_ms = None
        self.onset_reason = "none"
        self.onset_ac_std = 0.0
        self.onset_diff_rms = 0.0
        self.lead_noise_max_std = 0.0
        self.lead_noise_max_diff = 0.0
        self.tail_noise_max_std = 0.0
        self.tail_noise_max_diff = 0.0

    @property
    def input_ms(self) -> float:
        """当前会话累计输入的 PCM 总时长（ms）。"""
        return self.input_samples * 1000.0 / self.sample_rate

    @property
    def output_ms(self) -> float:
        """当前会话累计输出的 PCM 总时长（ms）。"""
        return self.output_samples * 1000.0 / self.sample_rate

    @property
    def buffered_lead_ms(self) -> float:
        """起音前当前仍在句首缓冲区等待判定的 PCM 时长（ms）。"""
        return len(self._lead_buf) * 1000.0 / self.sample_rate

    def get_stats(self) -> dict[str, Any]:
        """返回当前会话静音裁剪统计快照，便于调试与单测断言。"""
        return {
            "sample_rate": self.sample_rate,
            "chunk_count": self.chunk_count,
            "input_ms": round(self.input_ms, 1),
            "output_ms": round(self.output_ms, 1),
            "trimmed_lead_ms": round(self.trimmed_lead_ms, 1),
            "trimmed_tail_ms": round(self.trimmed_tail_ms, 1),
            "align_backoff_ms": round(self.align_backoff_ms, 1),
            "mid_force_flush_ms": round(self.mid_force_flush_ms, 1),
            "onset_ms": round(self.onset_ms, 1) if self.onset_ms is not None else None,
            "onset_reason": self.onset_reason,
            "onset_ac_std": round(self.onset_ac_std, 1),
            "onset_diff_rms": round(self.onset_diff_rms, 1),
            "lead_noise_max_std": round(self.lead_noise_max_std, 1),
            "lead_noise_max_diff": round(self.lead_noise_max_diff, 1),
            "tail_noise_max_std": round(self.tail_noise_max_std, 1),
            "tail_noise_max_diff": round(self.tail_noise_max_diff, 1),
        }

    def format_summary(self) -> str:
        """格式化单轮静音裁剪关键指标摘要，供日志直接输出。"""
        onset_str = f"{self.onset_ms:.0f}ms" if self.onset_ms is not None else "N/A"
        lead_detail = (
            f"onset={onset_str}, reason={self.onset_reason}, "
            f"onset_std={self.onset_ac_std:.1f}, onset_diff={self.onset_diff_rms:.1f}"
        )
        if self.align_backoff_ms > 0:
            lead_detail += f", align_backoff={self.align_backoff_ms:.0f}ms"
        if self.trimmed_lead_ms > 0:
            lead_detail += (
                f", noise_max=({self.lead_noise_max_std:.1f}/{self.lead_noise_max_diff:.1f})"
            )
        tail_detail = f"{self.trimmed_tail_ms:.0f}ms"
        if self.trimmed_tail_ms > 0:
            tail_detail += (
                f"(noise_max={self.tail_noise_max_std:.1f}/{self.tail_noise_max_diff:.1f})"
            )
        parts = [
            f"in={self.input_ms:.0f}ms -> out={self.output_ms:.0f}ms",
            f"chunks={self.chunk_count}",
            f"lead_cut={self.trimmed_lead_ms:.0f}ms({lead_detail})",
            f"tail_cut={tail_detail}",
        ]
        if self.mid_force_flush_ms > 0:
            parts.append(f"mid_force_flush={self.mid_force_flush_ms:.0f}ms")
        return ", ".join(parts)

    def _classify_windows(
        self, samples: np.ndarray
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """按固定窗口计算 (active, strong, ac_std, diff_rms)。"""
        n_wins = len(samples) // self._win_samples
        if n_wins <= 0:
            empty_bool = np.zeros(0, dtype=bool)
            empty_f32 = np.zeros(0, dtype=np.float32)
            return empty_bool, empty_bool, empty_f32, empty_f32

        frames = samples[: n_wins * self._win_samples].reshape(
            n_wins, self._win_samples
        ).astype(np.float32)
        # 先减窗口均值消除直流偏置（DC offset），再算标准差衡量真实交流振幅
        centered = frames - np.mean(frames, axis=1, keepdims=True)
        ac_std = np.sqrt(np.mean(centered * centered, axis=1))
        # 计算一阶差分 RMS，衡量高频/中频语音动态变化（区分平稳基线漂移与真实发声）
        diffs = np.diff(frames, axis=1)
        diff_rms = np.sqrt(np.mean(diffs * diffs, axis=1))

        # 附加兜底分支 (ac_std >= 350 & diff_rms >= 10) / (ac_std >= 600)：
        # 兼容极低基频男声鼻音/元音（振幅足够高但相邻点差分偏小的情况）。
        active = (
            (ac_std >= self.ac_std_threshold) & (diff_rms >= self.diff_rms_threshold)
        ) | ((ac_std >= 350.0) & (diff_rms >= 10.0))
        strong = (
            (ac_std >= self.strong_ac_std_threshold)
            & (diff_rms >= self.strong_diff_rms_threshold)
        ) | (ac_std >= 600.0)
        return active, strong, ac_std, diff_rms

    @staticmethod
    def _apply_fade(samples: np.ndarray, fade_samples: int, fade_in: bool) -> np.ndarray:
        """对首部（fade_in=True）或尾部（fade_in=False）施加线性包络淡入/淡出。"""
        n = len(samples)
        if fade_samples <= 0 or n == 0:
            return samples
        k = min(fade_samples, n)
        out = samples.copy()
        ramp = (
            np.linspace(0.0, 1.0, k, dtype=np.float32)
            if fade_in
            else np.linspace(1.0, 0.0, k, dtype=np.float32)
        )
        if fade_in:
            out[:k] = np.clip(
                np.round(out[:k].astype(np.float32) * ramp), -32768, 32767
            ).astype(np.int16)
        else:
            out[n - k :] = np.clip(
                np.round(out[n - k :].astype(np.float32) * ramp), -32768, 32767
            ).astype(np.int16)
        return out

    def process(self, pcm_bytes: bytes, is_end: bool = False) -> bytes:
        """处理一段流式 PCM 字节并返回当前可立即送入编码器的 PCM 字节。

        Args:
            pcm_bytes: 本次收到的原始 16-bit 小端单声道 PCM 字节流（允许任意字节长度）
            is_end: 当前是否为整轮 TTS 流的结束冲刷标志
        """
        # 对齐 2 字节采样边界：网络分片若出现奇数字节，尾字节留到下一包拼接
        raw = self._odd_byte + (pcm_bytes or b"")
        if len(raw) % 2 == 1:
            if not is_end:
                self._odd_byte = raw[-1:]
                raw = raw[:-1]
            else:
                self._odd_byte = b""
                raw = raw[:-1]
        else:
            self._odd_byte = b""

        samples = (
            np.frombuffer(raw, dtype=np.int16)
            if raw
            else np.empty(0, dtype=np.int16)
        )
        if len(samples) > 0:
            self._received_any_pcm = True
            self.chunk_count += 1
            self.input_samples += len(samples)

        if not self._speech_started:
            out_bytes = self._process_leading(samples, is_end=is_end)
        else:
            out_bytes = self._process_active(samples, is_end=is_end)

        if out_bytes:
            self.output_samples += len(out_bytes) // 2
        return out_bytes

    def _process_leading(self, samples: np.ndarray, is_end: bool) -> bytes:
        """阶段一（起音前）：缓冲并剥离句首静音，一旦检出起音立即切入活跃态。"""
        if len(samples) > 0:
            self._lead_buf = (
                samples.copy()
                if len(self._lead_buf) == 0
                else np.concatenate((self._lead_buf, samples))
            )

        active, strong, ac_std, diff_rms = self._classify_windows(self._lead_buf)
        n_wins = len(active)

        onset_win = None
        onset_reason = "none"
        if n_wins > 0:
            # 单窗强能量直接确认；弱能量需相邻双窗连续命中才确认为有效起音
            confirmed = strong.copy()
            if n_wins >= 2:
                confirmed[:-1] |= active[:-1] & active[1:]
            idx = np.flatnonzero(confirmed)
            if len(idx) > 0:
                onset_win = int(idx[0])
                onset_reason = "strong" if bool(strong[onset_win]) else "pair"
                self.onset_ac_std = float(ac_std[onset_win])
                self.onset_diff_rms = float(diff_rms[onset_win])

        # 极短音频兜底：总长不足两个窗口但在结束时已有显著能量
        if onset_win is None and is_end and len(self._lead_buf) >= 2:
            seg = self._lead_buf.astype(np.float32)
            seg_std = float(np.sqrt(np.mean((seg - np.mean(seg)) ** 2)))
            seg_diff = float(np.sqrt(np.mean(np.diff(seg) ** 2)))
            if (
                seg_std >= self.ac_std_threshold
                and seg_diff >= self.diff_rms_threshold
            ) or seg_std >= 350.0:
                onset_win = 0
                onset_reason = "short_end"
                self.onset_ac_std = seg_std
                self.onset_diff_rms = seg_diff

        if onset_win is not None:
            keep_start_win = max(0, onset_win - self._lead_keep_wins)
            # 流式首帧对齐：若当前块检出起声后剩余完整窗口不足一帧 Opus（如 375ms 首包裁 330ms 后仅剩 40ms），
            # 从已缓冲的前置静音里适度多留 10~30ms 凑满 60ms，避免为等下一块网络 PCM 白白卡顿 80~90ms。
            if not is_end and self._first_frame_align_wins > 0:
                avail_wins = n_wins - keep_start_win
                if 0 < avail_wins < self._first_frame_align_wins:
                    needed_backoff = self._first_frame_align_wins - avail_wins
                    if (
                        needed_backoff <= self._max_align_backoff_wins
                        and keep_start_win >= needed_backoff
                    ):
                        keep_start_win -= needed_backoff
                        self.align_backoff_ms = (
                            needed_backoff * self._win_samples * 1000.0 / self.sample_rate
                        )
            if keep_start_win > 0 and n_wins > 0:
                cut_stat_wins = min(keep_start_win, n_wins)
                self.lead_noise_max_std = max(
                    self.lead_noise_max_std, float(np.max(ac_std[:cut_stat_wins]))
                )
                self.lead_noise_max_diff = max(
                    self.lead_noise_max_diff, float(np.max(diff_rms[:cut_stat_wins]))
                )
            cut_samples = keep_start_win * self._win_samples
            self.onset_ms = (onset_win * self._win_samples) * 1000.0 / self.sample_rate
            self.onset_reason = onset_reason
            self.trimmed_lead_ms += cut_samples * 1000.0 / self.sample_rate
            rem = self._lead_buf[cut_samples:].copy()
            if cut_samples > 0:
                rem = self._apply_fade(rem, self._fade_in_samples, fade_in=True)
            self._lead_buf = np.empty(0, dtype=np.int16)
            self._speech_started = True
            self._prev_win_active = False
            self._post_voice_emitted_wins = 0
            return self._process_active(rem, is_end=is_end)

        if n_wins > 0:
            self.lead_noise_max_std = max(
                self.lead_noise_max_std, float(np.max(ac_std))
            )
            self.lead_noise_max_diff = max(
                self.lead_noise_max_diff, float(np.max(diff_rms))
            )

        if is_end:
            # 整轮全是静音：保留极短片段以免上游静音探测误判为无响应，其余静音全部裁掉
            if not self._received_any_pcm or len(self._lead_buf) == 0:
                self._lead_buf = np.empty(0, dtype=np.int16)
                return b""
            self.onset_reason = "pure_silence"
            keep_samples = min(
                len(self._lead_buf),
                max(self._win_samples, self._tail_keep_wins * self._win_samples),
            )
            trimmed = len(self._lead_buf) - keep_samples
            self.trimmed_lead_ms += trimmed * 1000.0 / self.sample_rate
            out = self._lead_buf[:keep_samples].copy()
            if trimmed > 0:
                out = self._apply_fade(out, self._fade_in_samples, fade_in=True)
                out = self._apply_fade(out, self._fade_out_samples, fade_in=False)
            self._lead_buf = np.empty(0, dtype=np.int16)
            return out.tobytes()

        # 首部静音超过上限时强制进入放行态，避免异常低音量音频无限积压
        if len(self._lead_buf) >= self._max_lead_samples:
            # 若末窗口刚出现弱激活，再多等一个窗口以完成双窗确认
            if n_wins > 0 and active[-1] and len(self._lead_buf) < self._max_lead_samples + 2 * self._win_samples:
                return b""
            keep_samples = self._lead_keep_wins * self._win_samples
            cut_samples = max(0, len(self._lead_buf) - keep_samples)
            self.onset_ms = cut_samples * 1000.0 / self.sample_rate
            self.onset_reason = "max_lead_limit"
            self.trimmed_lead_ms += cut_samples * 1000.0 / self.sample_rate
            rem = self._lead_buf[cut_samples:].copy()
            if cut_samples > 0:
                rem = self._apply_fade(rem, self._fade_in_samples, fade_in=True)
            self._lead_buf = np.empty(0, dtype=np.int16)
            self._speech_started = True
            self._prev_win_active = False
            self._post_voice_emitted_wins = 0
            return self._process_active(rem, is_end=is_end)

        return b""

    def _process_active(self, samples: np.ndarray, is_end: bool) -> bytes:
        """阶段二（起音后）：活跃人声零延迟直通，暂存尾部静音并在流结束时裁除多余尾包。

        流式策略：
        - 只要 _tail_buf 中出现确认的人声窗口，其之前暂存的所有句中停顿连同该人声窗口一起原样吐出，
          从而保证句中自然停连 0 损伤；
        - 人声窗口之后紧跟的前 _immediate_post_wins 个窗口也立即吐出，仅扣留后续静音作为“疑似句尾”；
        - 当 is_end=True 到达时，确认剩余缓冲确系句尾静音，仅补齐到 tail_keep_ms 并做淡出，其余全部丢弃。
        """
        if len(samples) > 0:
            self._tail_buf = (
                samples.copy()
                if len(self._tail_buf) == 0
                else np.concatenate((self._tail_buf, samples))
            )

        active, strong, ac_std, diff_rms = self._classify_windows(self._tail_buf)
        n_wins = len(active)

        confirmed = strong.copy()
        # 若上一批刚吐出的最后一个窗口已是 active，本批首窗仍为 active 时同样构成跨批连续双窗确认
        if n_wins >= 1 and self._prev_win_active and active[0]:
            confirmed[0] = True
        if n_wins >= 2:
            pair = active[:-1] & active[1:]
            confirmed[:-1] |= pair
            confirmed[1:] |= pair

        voice_wins = np.flatnonzero(confirmed)

        if not is_end:
            emitted_chunks = []
            if len(voice_wins) > 0:
                # 发现后续人声：此前暂存的句中静音 + 当前人声 + 前段尾随过渡全部立即下发
                last_vw = int(voice_wins[-1])
                emit_wins = min(n_wins, last_vw + 1 + self._immediate_post_wins)
                if emit_wins > 0:
                    self._post_voice_emitted_wins = emit_wins - (last_vw + 1)
                    self._prev_win_active = bool(active[emit_wins - 1])
                    cut = emit_wins * self._win_samples
                    emitted_chunks.append(self._tail_buf[:cut])
                    self._tail_buf = self._tail_buf[cut:]
            else:
                # 当前块全为静音：若距上一人声尚未放满 _immediate_post_wins，先补放该前段尾音
                can_emit_post = max(
                    0, self._immediate_post_wins - self._post_voice_emitted_wins
                )
                emit_wins = min(n_wins, can_emit_post)
                if emit_wins > 0:
                    self._post_voice_emitted_wins += emit_wins
                    self._prev_win_active = bool(active[emit_wins - 1])
                    cut = emit_wins * self._win_samples
                    emitted_chunks.append(self._tail_buf[:cut])
                    self._tail_buf = self._tail_buf[cut:]

            # 句中超长停顿保护：静音缓存超过上限时放出较早部分，不在流中无限积压
            rem_wins = len(self._tail_buf) // self._win_samples
            if rem_wins > self._max_hold_wins:
                force_wins = rem_wins - self._max_hold_wins
                self._post_voice_emitted_wins += force_wins
                self._prev_win_active = False
                cut = force_wins * self._win_samples
                self.mid_force_flush_ms += cut * 1000.0 / self.sample_rate
                emitted_chunks.append(self._tail_buf[:cut])
                self._tail_buf = self._tail_buf[cut:]

            if not emitted_chunks:
                return b""
            if len(emitted_chunks) == 1:
                return emitted_chunks[0].tobytes()
            return np.concatenate(emitted_chunks).tobytes()

        # is_end == True：收尾阶段，先检查末尾不足一个完整窗口的残余采样点是否仍为人声
        rem_offset = n_wins * self._win_samples
        tail_rem = self._tail_buf[rem_offset:]
        rem_has_voice = False
        if len(tail_rem) >= 2:
            seg = tail_rem.astype(np.float32)
            seg_std = float(np.sqrt(np.mean((seg - np.mean(seg)) ** 2)))
            seg_diff = float(np.sqrt(np.mean(np.diff(seg) ** 2)))
            if (
                seg_std >= self.strong_ac_std_threshold
                and seg_diff >= self.strong_diff_rms_threshold
            ) or seg_std >= 600.0:
                rem_has_voice = True
            elif (
                seg_std >= self.ac_std_threshold
                and seg_diff >= self.diff_rms_threshold
                and (
                    (n_wins > 0 and active[-1])
                    or (n_wins == 0 and self._prev_win_active)
                )
            ):
                rem_has_voice = True

        # 计算句尾最终保留采样数：距最后一个人声窗口累计保留 _tail_keep_wins 个窗口，其余尾部静音全部裁除
        if rem_has_voice:
            keep_samples = len(self._tail_buf)
        elif len(voice_wins) > 0:
            last_vw = int(voice_wins[-1])
            keep_samples = min(
                len(self._tail_buf),
                (last_vw + 1 + self._tail_keep_wins) * self._win_samples,
            )
        else:
            remain_keep_wins = max(
                0, self._tail_keep_wins - self._post_voice_emitted_wins
            )
            keep_samples = min(
                len(self._tail_buf), remain_keep_wins * self._win_samples
            )

        trimmed_samples = len(self._tail_buf) - keep_samples
        if trimmed_samples > 0 and n_wins > 0:
            start_cut_win = min(n_wins, keep_samples // self._win_samples)
            if start_cut_win < n_wins:
                self.tail_noise_max_std = max(
                    self.tail_noise_max_std, float(np.max(ac_std[start_cut_win:]))
                )
                self.tail_noise_max_diff = max(
                    self.tail_noise_max_diff, float(np.max(diff_rms[start_cut_win:]))
                )
        self.trimmed_tail_ms += trimmed_samples * 1000.0 / self.sample_rate

        out = self._tail_buf[:keep_samples].copy()
        if trimmed_samples > 0 and len(out) > 0:
            out = self._apply_fade(out, self._fade_out_samples, fade_in=False)

        self._tail_buf = np.empty(0, dtype=np.int16)
        self._prev_win_active = False
        self._post_voice_emitted_wins = 0
        return out.tobytes()
