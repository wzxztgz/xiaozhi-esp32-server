"""播放中的打断判断。

先把麦里的声音留下，不立刻停播。音量要明显高于当前环境，
而且不能是刚播出去的声音又漏回来。说完大约一个逗号那么短的一小段，
出现自然停顿后，才切到聆听。
"""

import math

import numpy as np


class BargeGate:
    rate = 16000
    # 开头几帧只用来认环境，避免一开播就被余音切断。
    warmup_ms = 200
    # 至少说完一小段，大约一个逗号的长度，太短的咳嗽和噪声不算。
    min_speech_ms = 480
    # 逗号处的自然停顿。停到这里才切换，不在开口的瞬间切断。
    pause_ms = 320
    # 一直不停也要切走，避免播放盖住整句。
    max_speech_ms = 1400
    rel_ratio = 3.5
    aec_ratio = 2.6
    abs_floor = 550.0
    echo_corr = 0.48
    aec_echo_corr = 0.72
    echo_loud_ratio = 2.5
    echo_lag_s = 0.7
    playback_keep_s = 1.0
    envelope_corr = 0.75

    def __init__(self):
        self.noise_power = 400.0 ** 2
        self.noise_mag = None
        self.playback = np.zeros(0, dtype=np.float32)
        self.recent = np.zeros(0, dtype=np.float32)
        self.buffer = []
        self.speech_ms = 0.0
        self.quiet_ms = 0.0
        self.armed = False
        self.warmup_left = 0.0
        self.mic_env = []
        self.play_env = []
        self._hp = [0.0, 0.0]

    def begin_playback(self):
        self.reset_utterance()
        self.playback = np.zeros(0, dtype=np.float32)
        self.warmup_left = self.warmup_ms
        self.noise_mag = None
        self._hp = [0.0, 0.0]

    def reset_utterance(self):
        self.buffer = []
        self.speech_ms = 0.0
        self.quiet_ms = 0.0
        self.armed = False
        self.recent = np.zeros(0, dtype=np.float32)
        self.mic_env = []
        self.play_env = []

    def note_playback(self, pcm: bytes):
        samples = _samples(pcm)
        if samples.size == 0:
            return
        self.playback = np.concatenate([self.playback, samples])
        keep = int(self.rate * self.playback_keep_s)
        if self.playback.size > keep:
            self.playback = self.playback[-keep:].copy()

    def feed(self, pcm: bytes, aec: bool = False):
        """返回缓冲好的原帧表示可以切到聆听。否则继续播放。"""
        samples = _samples(pcm)
        if samples.size == 0:
            return None
        frame_ms = samples.size * 1000.0 / self.rate
        filtered = self._highpass(samples)
        denoised, mag = self._denoise(filtered)
        rms = _rms(denoised)
        self._remember(filtered)
        self.mic_env.append(rms)
        play_rms = self._tail_rms(samples.size)
        self.play_env.append(play_rms)
        self._trim_env()

        if self.warmup_left > 0:
            self.warmup_left = max(0.0, self.warmup_left - frame_ms)
            self._observe_noise(denoised, mag)
            return None

        ratio = self.aec_ratio if aec else self.rel_ratio
        loud = rms >= max(math.sqrt(self.noise_power) * ratio, self.abs_floor)
        voiced = loud and not self._is_echo(filtered, rms, aec)
        if not voiced:
            self._observe_noise(denoised, mag)
            if not self.armed:
                return None
            self.quiet_ms += frame_ms
            self.buffer.append(pcm)
            if self.speech_ms >= self.min_speech_ms and self.quiet_ms >= self.pause_ms:
                return self._commit()
            if self.quiet_ms >= self.pause_ms:
                self.reset_utterance()
            return None

        self.armed = True
        self.speech_ms += frame_ms
        self.quiet_ms = 0.0
        self.buffer.append(pcm)
        if self.speech_ms >= self.max_speech_ms:
            return self._commit()
        return None

    def _commit(self):
        frames = list(self.buffer)
        self.reset_utterance()
        return frames or None

    def _remember(self, samples: np.ndarray):
        self.recent = np.concatenate([self.recent, samples])
        keep = int(self.rate * 0.16)
        if self.recent.size > keep:
            self.recent = self.recent[-keep:].copy()

    def _trim_env(self):
        keep = 24
        if len(self.mic_env) > keep:
            self.mic_env = self.mic_env[-keep:]
            self.play_env = self.play_env[-keep:]

    def _tail_rms(self, count: int) -> float:
        if self.playback.size == 0 or count <= 0:
            return 0.0
        tail = self.playback[-count:]
        return _rms(tail)

    def _observe_noise(self, denoised: np.ndarray, mag: np.ndarray):
        power = float(np.mean(denoised ** 2))
        rms = math.sqrt(power) if power > 0 else 0.0
        ceiling = max(math.sqrt(self.noise_power) * 1.8, self.abs_floor)
        if rms > ceiling:
            return
        self.noise_power = 0.9 * self.noise_power + 0.1 * power
        if self.noise_mag is None or self.noise_mag.shape != mag.shape:
            self.noise_mag = mag.copy()
        else:
            self.noise_mag = 0.9 * self.noise_mag + 0.1 * mag

    def _denoise(self, samples: np.ndarray):
        spec = np.fft.rfft(samples)
        mag = np.abs(spec).astype(np.float32)
        if self.noise_mag is None or self.noise_mag.shape != mag.shape:
            return samples, mag
        cleaned = np.maximum(mag - 1.2 * self.noise_mag, 0.08 * mag)
        phase = np.exp(1j * np.angle(spec))
        out = np.fft.irfft(cleaned.astype(np.float64) * phase, n=samples.size).astype(np.float32)
        return out, mag

    def _highpass(self, samples: np.ndarray) -> np.ndarray:
        alpha = 0.94
        out = np.empty(samples.size, dtype=np.float32)
        x_prev, y_prev = self._hp
        for index, value in enumerate(samples):
            y_prev = alpha * (y_prev + float(value) - x_prev)
            x_prev = float(value)
            out[index] = y_prev
        self._hp = [x_prev, y_prev]
        return out

    def _is_echo(self, mic: np.ndarray, mic_rms: float, aec: bool) -> bool:
        if self._matches_playback(mic, mic_rms, self.aec_echo_corr if aec else self.echo_corr):
            return True
        return self._envelope_follows_playback(mic_rms)

    def _matches_playback(self, mic: np.ndarray, mic_rms: float, corr_limit: float) -> bool:
        window = self.recent if self.recent.size >= mic.size else mic
        corr, aligned = _best_correlation(window, self.playback, self.echo_lag_s, self.rate)
        if corr < corr_limit:
            return False
        if aligned > 1 and mic_rms > aligned * self.echo_loud_ratio:
            return False
        return True

    def _envelope_follows_playback(self, mic_rms: float) -> bool:
        if len(self.mic_env) < 8:
            return False
        mic = np.asarray(self.mic_env, dtype=np.float32)
        play = np.asarray(self.play_env, dtype=np.float32)
        if play.size < mic.size or float(np.std(play)) < 80:
            return False
        best = 0.0
        max_lag = min(10, play.size - mic.size)
        centered_mic = mic - mic.mean()
        mic_norm = float(np.linalg.norm(centered_mic))
        if mic_norm < 1e-3:
            return False
        for lag in range(0, max_lag + 1):
            end = play.size - lag
            piece = play[end - mic.size : end]
            centered = piece - piece.mean()
            denom = float(np.linalg.norm(centered)) * mic_norm
            if denom < 1e-3:
                continue
            best = max(best, float(np.dot(centered_mic, centered) / denom))
        if best < self.envelope_corr:
            return False
        return mic_rms < max(float(play[-mic.size :].mean()) * 1.15, self.abs_floor)


def _samples(pcm: bytes) -> np.ndarray:
    if not pcm:
        return np.zeros(0, dtype=np.float32)
    even = pcm[: len(pcm) // 2 * 2]
    if not even:
        return np.zeros(0, dtype=np.float32)
    return np.frombuffer(even, dtype=np.int16).astype(np.float32)


def _rms(samples: np.ndarray) -> float:
    if samples.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(samples.astype(np.float32) ** 2)))


def _downsample(samples: np.ndarray, factor: int) -> np.ndarray:
    count = samples.size // factor
    if count <= 0:
        return np.zeros(0, dtype=np.float32)
    trimmed = samples[: count * factor]
    return trimmed.reshape(count, factor).mean(axis=1)


def _best_correlation(mic: np.ndarray, playback: np.ndarray, lag_s: float, rate: int):
    factor = 8
    mic_ds = _downsample(mic, factor)
    play_ds = _downsample(playback, factor)
    if mic_ds.size < 8 or play_ds.size < mic_ds.size:
        return 0.0, 0.0
    centered = mic_ds - mic_ds.mean()
    mic_norm = float(np.linalg.norm(centered))
    if mic_norm < 1e-3:
        return 0.0, 0.0
    best = 0.0
    aligned = 0.0
    max_lag = min(play_ds.size - mic_ds.size, int(lag_s * rate / factor))
    step = max(1, int(0.02 * rate / factor))
    for lag in range(0, max_lag + 1, step):
        end = play_ds.size - lag
        piece = play_ds[end - mic_ds.size : end]
        centered_piece = piece - piece.mean()
        piece_norm = float(np.linalg.norm(centered_piece))
        if piece_norm < 1e-3:
            continue
        corr = float(np.dot(centered, centered_piece) / (mic_norm * piece_norm))
        if corr > best:
            best = corr
            aligned = _rms(piece)
    return best, aligned
