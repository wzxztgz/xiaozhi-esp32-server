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
        sample_rate: int = 24000,
        window_ms: int = 10,
        lead_keep_ms: int = 30,
        tail_keep_ms: int = 50,
        max_lead_trim_ms: int = 1000,
        max_hold_silence_ms: int = 800,
        fade_in_ms: int = 5,
        fade_out_ms: int = 10,
        ac_std_threshold: float = 45.0,
        diff_rms_threshold: float = 20.0,
        strong_ac_std_threshold: float = 180.0,
        strong_diff_rms_threshold: float = 45.0,
    ):
        self.window_ms = max(5, int(window_ms))
        self.lead_keep_ms = max(0, int(lead_keep_ms))
        self.tail_keep_ms = max(0, int(tail_keep_ms))
        self.max_lead_trim_ms = max(self.lead_keep_ms, int(max_lead_trim_ms))
        self.max_hold_silence_ms = max(self.tail_keep_ms + self.window_ms, int(max_hold_silence_ms))
        self.fade_in_ms = max(0, int(fade_in_ms))
        self.fade_out_ms = max(0, int(fade_out_ms))
        self.ac_std_threshold = float(ac_std_threshold)
        self.diff_rms_threshold = float(diff_rms_threshold)
        self.strong_ac_std_threshold = float(strong_ac_std_threshold)
        self.strong_diff_rms_threshold = float(strong_diff_rms_threshold)

        self.sample_rate = 24000
        self._win_samples = 240
        self._lead_keep_wins = 3
        self._tail_keep_wins = 5
        self._fade_out_wins = 1
        self._immediate_post_wins = 4
        self._max_lead_samples = 24000
        self._max_hold_wins = 80
        self._fade_in_samples = 120
        self._fade_out_samples = 240

        self._odd_byte = b""
        self._lead_buf = np.empty(0, dtype=np.int16)
        self._tail_buf = np.empty(0, dtype=np.int16)
        self._speech_started = False
        self._received_any_pcm = False
        self._prev_win_active = False
        self._post_voice_emitted_wins = 0

        # 统计与诊断指标（用于日志观测与问题排查）
        self.chunk_count = 0
        self.input_samples = 0
        self.output_samples = 0
        self.trimmed_lead_ms = 0.0
        self.trimmed_tail_ms = 0.0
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
        self._immediate_post_wins = max(0, self._tail_keep_wins - self._fade_out_wins)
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
        return self.input_samples * 1000.0 / self.sample_rate

    @property
    def output_ms(self) -> float:
        return self.output_samples * 1000.0 / self.sample_rate

    @property
    def buffered_lead_ms(self) -> float:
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
        """计算每个完整窗口的 (active, strong, ac_std, diff_rms)。"""
        n_wins = len(samples) // self._win_samples
        if n_wins <= 0:
            empty_bool = np.zeros(0, dtype=bool)
            empty_f32 = np.zeros(0, dtype=np.float32)
            return empty_bool, empty_bool, empty_f32, empty_f32

        frames = samples[: n_wins * self._win_samples].reshape(
            n_wins, self._win_samples
        ).astype(np.float32)
        centered = frames - np.mean(frames, axis=1, keepdims=True)
        ac_std = np.sqrt(np.mean(centered * centered, axis=1))
        diffs = np.diff(frames, axis=1)
        diff_rms = np.sqrt(np.mean(diffs * diffs, axis=1))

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
        """处理一段流式 PCM 字节并返回当前可立即编码的 PCM 字节。"""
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
        if len(samples) > 0:
            self._tail_buf = (
                samples.copy()
                if len(self._tail_buf) == 0
                else np.concatenate((self._tail_buf, samples))
            )

        active, strong, ac_std, diff_rms = self._classify_windows(self._tail_buf)
        n_wins = len(active)

        confirmed = strong.copy()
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
                last_vw = int(voice_wins[-1])
                emit_wins = min(n_wins, last_vw + 1 + self._immediate_post_wins)
                if emit_wins > 0:
                    self._post_voice_emitted_wins = emit_wins - (last_vw + 1)
                    self._prev_win_active = bool(active[emit_wins - 1])
                    cut = emit_wins * self._win_samples
                    emitted_chunks.append(self._tail_buf[:cut])
                    self._tail_buf = self._tail_buf[cut:]
            else:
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

        # is_end == True：收尾并裁掉会话末尾多余静音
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
