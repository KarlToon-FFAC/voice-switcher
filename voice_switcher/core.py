"""Platform-independent profiles, persistence and verified switch transaction."""
from __future__ import annotations

import colorsys
import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol

ROLES = (0, 1, 2)  # Console, Multimedia, Communications
DEFAULT_HOTKEY = "Ctrl+Alt+V"
PROFILE_COLORS = ("#1267D5", "#15966B", "#9255D0", "#E57826", "#CB4251",
                  "#0B929D", "#AD8A15", "#5A6EAA", "#D34D9C", "#656B70")


def valid_color(value):
    return (isinstance(value, str) and len(value) == 7 and value[0] == "#"
            and all(c in "0123456789abcdefABCDEF" for c in value[1:]))


def next_color(profiles):
    used = {p.color.lower() for p in profiles}
    for c in PROFILE_COLORS:
        if c.lower() not in used:
            return c
    for index in range(len(used) + 1):
        rgb = colorsys.hsv_to_rgb((index * 0.61803398875) % 1, 0.65, 0.70)
        c = "#" + "".join(f"{round(v * 255):02X}" for v in rgb)
        if c.lower() not in used:
            return c
    return "#1267D5"


@dataclass(frozen=True)
class Device:
    id: str
    name: str


@dataclass(frozen=True)
class Profile:
    name: str
    output: Device
    input: Device
    color: str = PROFILE_COLORS[0]


class AudioBackend(Protocol):
    def devices(self, flow: int) -> list[Device]: ...
    def default(self, flow: int, role: int) -> str: ...
    def set_default(self, device_id: str, role: int) -> None: ...


class SwitchError(RuntimeError):
    pass


def switch_profile(audio: AudioBackend, profile: Profile) -> None:
    """Preflight both IDs, snapshot all roles, then switch and verify.

    A failure triggers best-effort rollback of all six roles (Windows does not
    offer an atomic API for two endpoints). Never guess by display name.
    """
    targets = {0: profile.output, 1: profile.input}
    for flow, target in targets.items():
        if target.id not in {d.id for d in audio.devices(flow)}:
            raise SwitchError(f"设备未连接或已禁用：{target.name}。未切换任何设备。")
    try:
        before = {(flow, role): audio.default(flow, role)
                  for flow in targets for role in ROLES}
        if not all(before.values()):
            raise RuntimeError("无法读取所有当前默认设备")
    except Exception as exc:
        raise SwitchError(f"无法获取切换前的设备状态，未执行切换：{exc}") from exc

    try:
        for flow, target in targets.items():
            for role in ROLES:
                if audio.default(flow, role) != target.id:
                    audio.set_default(target.id, role)
        for flow, target in targets.items():
            for role in ROLES:
                if audio.default(flow, role) != target.id:
                    raise RuntimeError(f"验证失败：{target.name} (role {role})")
    except Exception as exc:
        rollback_errors = []
        for (flow, role), previous in before.items():
            try:
                if audio.default(flow, role) != previous:
                    audio.set_default(previous, role)
            except Exception as rollback_exc:
                rollback_errors.append(str(rollback_exc))
        for (flow, role), previous in before.items():
            try:
                if audio.default(flow, role) != previous:
                    rollback_errors.append(f"role {flow}/{role} 未恢复")
            except Exception as rollback_exc:
                rollback_errors.append(str(rollback_exc))
        detail = "；恢复未完全成功，请检查系统声音设置" if rollback_errors else "；已恢复原设备"
        raise SwitchError(f"切换失败：{exc}{detail}") from exc


@dataclass
class Settings:
    profiles: list[Profile]
    hotkey: str = DEFAULT_HOTKEY


def load_settings(path: Path) -> Settings:
    if not path.exists():
        return Settings([])
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("version") != 1:
        raise ValueError("不支持的配置版本")
    profiles = []
    names = set()
    for item in data["profiles"]:
        color = item.get("color", next_color(profiles))
        if not valid_color(color):
            raise ValueError("预设颜色无效")
        p = Profile(item["name"], Device(**item["output"]), Device(**item["input"]), color)
        if not all(isinstance(v, str) and v.strip() for v in
                   (p.name, p.input.id, p.input.name, p.output.id, p.output.name)):
            raise ValueError("预设数据无效")
        if p.name.casefold() in names:
            raise ValueError("预设名称重复")
        names.add(p.name.casefold())
        profiles.append(p)
    hotkey = data.get("hotkey", DEFAULT_HOTKEY)
    parse_hotkey(hotkey)
    return Settings(profiles, hotkey)


def save_settings(path: Path, settings: Settings) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    try:
        temp.write_text(json.dumps({"version": 1, "hotkey": settings.hotkey,
                                    "profiles": [asdict(p) for p in settings.profiles]},
                                   ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()


def parse_hotkey(value: str) -> tuple[int, int]:
    """Return Win32 MOD flags and virtual-key code; reject bare/global text keys."""
    if not isinstance(value, str):
        raise ValueError("快捷键必须是字符串")
    parts = [p.strip().upper() for p in value.split("+")]
    flags = {"ALT": 1, "CTRL": 2, "SHIFT": 4, "WIN": 8}
    mods = parts[:-1]
    if not mods or len(set(mods)) != len(mods) or any(m not in flags for m in mods):
        raise ValueError("格式示例：Ctrl+Alt+V、Ctrl+Shift+F9")
    key = parts[-1]
    if len(key) == 1 and key in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789":
        vk = ord(key)
    elif key in {f"F{i}" for i in range(1, 13)}:
        vk = 0x70 + int(key[1:]) - 1
    else:
        raise ValueError("主键支持 A-Z、0-9 或 F1-F12")
    if key == "F12":
        raise ValueError("F12 为 Windows 调试保留键")
    if not any(m in mods for m in ("ALT", "CTRL", "WIN")):
        raise ValueError("快捷键至少包含 Ctrl、Alt 或 Win")
    return sum(flags[m] for m in mods) | 0x4000, vk  # MOD_NOREPEAT
