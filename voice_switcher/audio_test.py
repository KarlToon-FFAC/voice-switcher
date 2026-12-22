"""Signal processing for the microphone meter and short two-note chime."""
from array import array
import io
import math
import wave


def pcm_peak(data: bytes, bits: int, floating: bool = False) -> float:
    """Normalized peak, with silence and malformed/NaN samples handled."""
    if not data:
        return 0.0
    if floating and bits == 32:
        values = array("f")
        values.frombytes(data[:len(data) // 4 * 4])
        peak = max((abs(x) for x in values if math.isfinite(x)), default=0.0)
        return min(1.0, peak)
    if bits == 8:
        return max(abs(x - 128) for x in data) / 128
    if bits in (16, 32):
        values = array("h" if bits == 16 else "i")
        size = bits // 8
        values.frombytes(data[:len(data) // size * size])
        return min(1.0, max((abs(x) for x in values), default=0) / (1 << (bits - 1)))
    if bits == 24:
        peak = max((abs(int.from_bytes(data[i:i+3], "little", signed=True))
                    for i in range(0, len(data) - 2, 3)), default=0)
        return min(1.0, peak / (1 << 23))
    raise ValueError(f"不支持的 PCM 格式：{bits} bit")


def meter_level(peak: float) -> float:
    """A -55..0 dBFS display scale; silence is zero."""
    if not math.isfinite(peak) or peak <= 0:
        return 0.0
    return max(0.0, min(1.0, (20 * math.log10(peak) + 55) / 55))


def chime_wave(rate=44100):
    """Original gentle descending ding-dong; 0.58 seconds, mono PCM16."""
    duration = 0.58
    samples = array("h")
    for i in range(int(rate * duration)):
        t = i / rate
        value = 0.0
        for onset, freq in ((0.0, 1046.5), (0.19, 784.0)):
            age = t - onset
            if 0 <= age < 0.38:
                envelope = min(1.0, age / 0.007) * math.exp(-age * 13) * min(1.0, (0.38-age)/0.025)
                value += 0.22 * envelope * (math.sin(2*math.pi*freq*age) +
                                            0.22*math.sin(2*math.pi*freq*2.01*age))
        samples.append(round(32767 * max(-1, min(1, value))))
    stream = io.BytesIO()
    with wave.open(stream, "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(rate)
        output.writeframes(samples.tobytes())
    return stream.getvalue()


def play_chime():
    """Synchronous memory playback on the caller's worker thread.

    Synchronous playback is the default; the named SND_SYNC constant was
    only exposed in Python 3.14. Do not reference it on Python 3.12.
    """
    import winsound
    winsound.PlaySound(chime_wave(), winsound.SND_MEMORY | winsound.SND_NODEFAULT)
