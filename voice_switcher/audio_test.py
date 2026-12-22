"""Short WASAPI checks, executed in a fresh process to query current defaults.

Microphone samples are kept exclusively in memory and played back once.
Only a textual result is written to the temporary result file.
"""
from array import array
import json
import math
from pathlib import Path


def tone(rate, channels, seconds=1.6):
    frames = int(rate * seconds)
    samples = array("h")
    for i in range(frames):
        t = i / rate
        envelope = min(1.0, t / 0.06, (seconds - t) / 0.08)
        frequency = 440 if t < seconds / 2 else 660
        value = int(6500 * max(0, envelope) * math.sin(2 * math.pi * frequency * t))
        samples.extend([value] * channels)
    return samples


def convert(samples, in_rate, out_rate, channels):
    """Linear interpolation and mono-to-stereo conversion for short test audio."""
    result = array("h")
    if not samples:
        return result
    for i in range(round(len(samples) * out_rate / in_rate)):
        pos = min(i * in_rate / out_rate, len(samples) - 1)
        left = int(pos)
        right = min(left + 1, len(samples) - 1)
        value = round(samples[left] + (samples[right] - samples[left]) * (pos - left))
        result.extend([value] * channels)
    return result


def run_test(mode):
    import sounddevice as sd

    host = next((h for h in sd.query_hostapis() if "WASAPI" in h["name"].upper()), None)
    if host is None:
        raise RuntimeError("没有可用的 Windows WASAPI 音频接口")
    out_id = host["default_output_device"]
    if out_id < 0:
        raise RuntimeError("没有默认播放设备")
    out = sd.query_devices(out_id)
    out_rate = int(out["default_samplerate"])
    channels = min(2, int(out["max_output_channels"]))
    if not channels:
        raise RuntimeError("默认播放设备不可用")

    if mode == "tone":
        samples = tone(out_rate, channels)
        result = f"测试音已播放：{out['name']}"
    elif mode == "mic":
        mic_id = host["default_input_device"]
        if mic_id < 0:
            raise RuntimeError("没有默认麦克风")
        mic = sd.query_devices(mic_id)
        in_rate = int(mic["default_samplerate"])
        with sd.RawInputStream(device=mic_id, channels=1, dtype="int16",
                               samplerate=in_rate) as stream:
            data, overflow = stream.read(in_rate * 3)
        recorded = array("h")
        recorded.frombytes(bytes(data))
        peak = max((abs(x) for x in recorded), default=0)
        level = 20 * math.log10(peak / 32768) if peak else float("-inf")
        samples = convert(recorded, in_rate, out_rate, channels)
        result = f"麦克风：{mic['name']}，峰值 {level:.1f} dBFS，已回放 3 秒录音"
        if peak < 100:
            result += "（信号很低，请检查静音或输入音量）"
        if overflow:
            result += "（检测到输入缓冲溢出）"
    else:
        raise ValueError("未知测试类型")
    with sd.RawOutputStream(device=out_id, channels=channels, dtype="int16",
                            samplerate=out_rate) as stream:
        stream.write(samples.tobytes())
    return result


def main(mode, destination):
    try:
        result = {"ok": True, "message": run_test(mode)}
    except Exception as exc:
        result = {"ok": False, "message": f"音频测试失败：{exc}"}
    Path(destination).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
