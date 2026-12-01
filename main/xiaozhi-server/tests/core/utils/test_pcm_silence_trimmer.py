"""流式 PCM 首尾静音裁剪器与火山双流式 TTS 裁剪集成测试。"""

import types
import numpy as np
import pytest

from core.utils import opus_encoder_utils
from core.utils.pcm_silence_trimmer import PcmSilenceTrimmer
from core.providers.tts.huoshan_double_stream import TTSProvider as HuoshanDoubleStreamTTS


def _sine_pcm(duration_ms: int, sample_rate: int = 24000, freq_hz: float = 440.0, amp: float = 8000.0) -> np.ndarray:
    n = (sample_rate * duration_ms) // 1000
    t = np.arange(n, dtype=np.float32) / float(sample_rate)
    return np.round(amp * np.sin(2.0 * np.pi * freq_hz * t)).astype(np.int16)


def _fricative_pcm(duration_ms: int, sample_rate: int = 24000, amp: float = 180.0, seed: int = 7) -> np.ndarray:
    """模拟轻擦音（f / s / h）高频低幅噪声，验证不会被当成静音误裁。"""
    rng = np.random.default_rng(seed)
    n = (sample_rate * duration_ms) // 1000
    noise = rng.normal(0.0, amp, size=n)
    return np.clip(np.round(noise), -32768, 32767).astype(np.int16)


def _vocoder_dc_silence(duration_ms: int, sample_rate: int = 24000) -> np.ndarray:
    """模拟豆包 2.0 / 复刻音色常见的首尾声码器直流漂移与极低频起伏（峰值可达 ~300，但无语音能量）。"""
    n = (sample_rate * duration_ms) // 1000
    t = np.arange(n, dtype=np.float32) / float(sample_rate)
    drift = 160.0 + 130.0 * np.sin(2.0 * np.pi * 6.0 * t)
    return np.round(drift).astype(np.int16)


def _vocoder_tail_with_eof_dither(duration_ms: int, sample_rate: int = 24000) -> np.ndarray:
    """模拟句尾静音及末尾 20ms 高频微弱抖动底噪（ac_std 极低、diff_rms 略高）。"""
    n = (sample_rate * duration_ms) // 1000
    out = _vocoder_dc_silence(duration_ms, sample_rate=sample_rate).astype(np.float32)
    tail_n = min(n, (sample_rate * 20) // 1000)
    if tail_n > 0:
        alt = np.where(np.arange(tail_n) % 2 == 0, 12.0, -12.0)
        out[-tail_n:] = alt
    return np.round(out).astype(np.int16)


def _stream_in_chunks(trimmer: PcmSilenceTrimmer, raw_bytes: bytes, chunk_bytes: int) -> bytes:
    parts = []
    for i in range(0, len(raw_bytes), chunk_bytes):
        out = trimmer.process(raw_bytes[i : i + chunk_bytes], is_end=False)
        if out:
            parts.append(out)
    tail = trimmer.process(b"", is_end=True)
    if tail:
        parts.append(tail)
    return b"".join(parts)


@pytest.mark.parametrize("sample_rate", [16000, 24000])
def test_trims_hundreds_of_ms_of_leading_and_trailing_vocoder_silence(sample_rate: int):
    lead = _vocoder_dc_silence(450, sample_rate=sample_rate)
    voice = _sine_pcm(600, sample_rate=sample_rate)
    trail = _vocoder_tail_with_eof_dither(500, sample_rate=sample_rate)
    full = np.concatenate((lead, voice, trail))

    trimmer = PcmSilenceTrimmer(sample_rate=sample_rate)
    chunk_bytes = (sample_rate * 320 // 1000) * 2
    out_bytes = _stream_in_chunks(trimmer, full.tobytes(), chunk_bytes)
    out = np.frombuffer(out_bytes, dtype=np.int16)
    out_ms = len(out) * 1000.0 / sample_rate

    # 600ms 人声 + 30ms 前置保留 + 50ms 尾音保留 = 680ms
    assert 660 <= out_ms <= 700, out_ms
    assert 410 <= trimmer.trimmed_lead_ms <= 430
    assert 440 <= trimmer.trimmed_tail_ms <= 460
    # 首尾施加了短淡入淡出，首末采样点平滑归零不产生爆音阶跃
    assert abs(int(out[0])) <= 5
    assert abs(int(out[-1])) <= 5


def test_preserves_soft_initial_consonant_and_zero_leading_silence():
    sample_rate = 24000
    soft_f = _fricative_pcm(60, sample_rate=sample_rate, amp=160.0)
    vowel = _sine_pcm(400, sample_rate=sample_rate)
    trail = _vocoder_dc_silence(380, sample_rate=sample_rate)
    full = np.concatenate((soft_f, vowel, trail))

    trimmer = PcmSilenceTrimmer(sample_rate=sample_rate)
    out_bytes = _stream_in_chunks(trimmer, full.tobytes(), chunk_bytes=9600)
    out = np.frombuffer(out_bytes, dtype=np.int16)

    # 句首就是轻擦音时 0ms 被裁，且前段采样点完全不加淡入衰减
    assert trimmer.trimmed_lead_ms == 0.0
    assert np.array_equal(out[: len(soft_f)], soft_f)
    assert trimmer.trimmed_tail_ms >= 320.0


def test_preserves_mid_sentence_pause_completely():
    sample_rate = 24000
    lead = _vocoder_dc_silence(320, sample_rate=sample_rate)
    clause1 = _sine_pcm(300, sample_rate=sample_rate, freq_hz=350.0)
    mid_pause = np.zeros((sample_rate * 350) // 1000, dtype=np.int16)
    clause2 = _sine_pcm(300, sample_rate=sample_rate, freq_hz=520.0)
    trail = _vocoder_dc_silence(400, sample_rate=sample_rate)
    full = np.concatenate((lead, clause1, mid_pause, clause2, trail))

    trimmer = PcmSilenceTrimmer(sample_rate=sample_rate)
    out_bytes = _stream_in_chunks(trimmer, full.tobytes(), chunk_bytes=4800)
    out = np.frombuffer(out_bytes, dtype=np.int16)
    out_ms = len(out) * 1000.0 / sample_rate

    # 300ms + 350ms(句中停顿完整保留) + 300ms + 30ms(前) + 50ms(后) = 1030ms
    assert abs(out_ms - 1030.0) <= 10.0


@pytest.mark.parametrize("chunk_bytes", [73, 321, 1920, 15360, 1000000])
def test_streaming_output_is_bit_identical_across_arbitrary_chunk_sizes(chunk_bytes: int):
    sample_rate = 24000
    full = np.concatenate((
        _vocoder_dc_silence(340, sample_rate=sample_rate),
        _fricative_pcm(40, sample_rate=sample_rate, amp=170.0),
        _sine_pcm(350, sample_rate=sample_rate, freq_hz=420.0),
        np.zeros((sample_rate * 220) // 1000, dtype=np.int16),
        _sine_pcm(280, sample_rate=sample_rate, freq_hz=600.0),
        _vocoder_tail_with_eof_dither(410, sample_rate=sample_rate),
    )).tobytes()

    ref_trimmer = PcmSilenceTrimmer(sample_rate=sample_rate)
    expected = _stream_in_chunks(ref_trimmer, full, len(full))

    cur_trimmer = PcmSilenceTrimmer(sample_rate=sample_rate)
    actual = _stream_in_chunks(cur_trimmer, full, chunk_bytes)
    assert actual == expected


def test_active_speech_emits_immediately_without_waiting_for_stream_end():
    sample_rate = 24000
    trimmer = PcmSilenceTrimmer(sample_rate=sample_rate)
    chunk1 = np.concatenate((
        _vocoder_dc_silence(300, sample_rate=sample_rate),
        _sine_pcm(180, sample_rate=sample_rate),
    )).tobytes()

    # 首包带有 300ms 静音 + 180ms 人声时，无需等下一包或 is_end，人声立即产出
    emitted1 = trimmer.process(chunk1, is_end=False)
    emitted1_ms = (len(emitted1) // 2) * 1000.0 / sample_rate
    assert emitted1_ms >= 200.0


def test_pure_silence_session_keeps_minimal_slice_instead_of_empty_stream():
    sample_rate = 24000
    trimmer = PcmSilenceTrimmer(sample_rate=sample_rate)
    pure_silence = _vocoder_dc_silence(600, sample_rate=sample_rate).tobytes()
    assert trimmer.process(pure_silence, is_end=False) == b""
    tail = trimmer.process(b"", is_end=True)
    tail_ms = (len(tail) // 2) * 1000.0 / sample_rate
    assert 10.0 <= tail_ms <= 60.0


def test_huoshan_double_stream_reduces_silence_opus_packets():
    sample_rate = 24000
    raw_pcm = np.concatenate((
        _vocoder_dc_silence(420, sample_rate=sample_rate),
        _sine_pcm(480, sample_rate=sample_rate),
        _vocoder_tail_with_eof_dither(480, sample_rate=sample_rate),
    )).tobytes()

    def _run_provider(enable_trim: bool) -> list[bytes]:
        tts = HuoshanDoubleStreamTTS(
            {
                "appid": "app",
                "access_token": "token",
                "resource_id": "seed-tts-2.0",
                "ws_url": "ws://127.0.0.1:1/tts",
                "speaker": "ICL_uranus_zh_male_badaozongcai_tob",
                "enable_silence_trim": enable_trim,
            },
            True,
        )
        tts.conn = types.SimpleNamespace(sample_rate=sample_rate)
        tts.opus_encoder = opus_encoder_utils.OpusEncoderUtils(
            sample_rate=sample_rate, channels=1, frame_size_ms=60
        )
        frames: list[bytes] = []
        chunk = (sample_rate * 320 // 1000) * 2
        try:
            for offset in range(0, len(raw_pcm), chunk):
                tts.wav_to_opus_data_audio_raw_stream(
                    raw_pcm[offset : offset + chunk],
                    is_end=False,
                    callback=frames.append,
                )
            tts.wav_to_opus_data_audio_raw_stream(
                b"", is_end=True, callback=frames.append
            )
        finally:
            tts.opus_encoder.close()
        return frames

    untrimmed_frames = _run_provider(enable_trim=False)
    trimmed_frames = _run_provider(enable_trim=True)

    # 未裁剪：1380ms -> 23 个 60ms Opus 包；裁剪后：~560ms -> 10 个 60ms Opus 包
    assert len(untrimmed_frames) == 23
    assert 9 <= len(trimmed_frames) <= 10


def test_silence_trim_emits_diagnostic_logs():
    sample_rate = 24000
    raw_pcm = np.concatenate((
        _vocoder_dc_silence(420, sample_rate=sample_rate),
        _sine_pcm(480, sample_rate=sample_rate),
        _vocoder_tail_with_eof_dither(480, sample_rate=sample_rate),
    )).tobytes()

    captured: list[tuple[str, str]] = []

    class _FakeBoundLogger:
        def debug(self, msg):
            captured.append(("DEBUG", str(msg)))

        def info(self, msg):
            captured.append(("INFO", str(msg)))

        def warning(self, msg):
            captured.append(("WARNING", str(msg)))

    class _FakeLogger:
        def bind(self, **_kwargs):
            return _FakeBoundLogger()

    tts = HuoshanDoubleStreamTTS(
        {
            "appid": "app",
            "access_token": "token",
            "resource_id": "seed-tts-2.0",
            "ws_url": "ws://127.0.0.1:1/tts",
            "speaker": "ICL_uranus_zh_male_badaozongcai_tob",
        },
        True,
    )
    tts.conn = types.SimpleNamespace(
        sample_rate=sample_rate,
        sentence_id="sess_debug_01",
        logger=_FakeLogger(),
    )
    tts.opus_encoder = opus_encoder_utils.OpusEncoderUtils(
        sample_rate=sample_rate, channels=1, frame_size_ms=60
    )
    frames: list[bytes] = []
    chunk = (sample_rate * 200 // 1000) * 2
    try:
        for offset in range(0, len(raw_pcm), chunk):
            tts.wav_to_opus_data_audio_raw_stream(
                raw_pcm[offset : offset + chunk],
                is_end=False,
                callback=frames.append,
            )
        tts.wav_to_opus_data_audio_raw_stream(
            b"", is_end=True, callback=frames.append
        )
    finally:
        tts.opus_encoder.close()

    debug_msgs = [m for lvl, m in captured if lvl == "DEBUG"]
    info_msgs = [m for lvl, m in captured if lvl == "INFO"]

    assert any("TTS首包PCM到达" in m and "sess_debug_01" in m for m in debug_msgs)
    assert any("TTS句首静音缓冲中" in m for m in debug_msgs)
    assert any("TTS检测到人声起点" in m for m in debug_msgs)
    assert any("event=tts_first_voiced_pcm" in m for m in info_msgs)
    assert any(
        "TTS静音裁剪汇总" in m
        and "session=sess_debug_01" in m
        and "opus_frames=10/23(-13)" in m
        for m in info_msgs
    )


@pytest.mark.parametrize("onset_ms", [350, 360])
def test_first_chunk_375ms_late_onset_emits_first_opus_immediately(onset_ms: int):
    """复现 TC04/TC05 边界：火山首包固定 375ms，当起声落在 350~360ms（原本裁 320~330ms 仅剩 40~50ms < 60ms）时，
    首帧对齐自动多保留 10~20ms 前置静音凑满 60ms，无需等待 chunk#2 即可在首包立即产出首个 Opus 包。
    """
    sample_rate = 24000
    chunk1 = np.concatenate((
        _vocoder_dc_silence(onset_ms, sample_rate=sample_rate),
        _sine_pcm(375 - onset_ms, sample_rate=sample_rate),
    )).tobytes()
    assert len(chunk1) == 18000  # 24kHz * 375ms * 2B

    tts = HuoshanDoubleStreamTTS(
        {
            "appid": "app",
            "access_token": "token",
            "resource_id": "seed-tts-2.0",
            "ws_url": "ws://127.0.0.1:1/tts",
            "speaker": "saturn_zh_female_keainvsheng_tob",
        },
        True,
    )
    tts.conn = types.SimpleNamespace(sample_rate=sample_rate, sentence_id="tc04_tc05")
    tts.opus_encoder = opus_encoder_utils.OpusEncoderUtils(
        sample_rate=sample_rate, channels=1, frame_size_ms=60
    )
    frames: list[bytes] = []
    try:
        # 仅喂入 chunk#1（尚未收到 chunk#2），就应当立即编出第 1 个 60ms Opus 包
        tts.wav_to_opus_data_audio_raw_stream(
            chunk1, is_end=False, callback=frames.append
        )
        assert len(frames) == 1
        assert tts._silence_trimmer.trimmed_lead_ms == 310.0
        assert tts._silence_trimmer.align_backoff_ms == float(onset_ms - 340)
    finally:
        tts.opus_encoder.close()


