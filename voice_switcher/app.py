"""Tk window and system tray; all UI, audio and settings writes are serialized."""
from __future__ import annotations

import json
import logging
import queue
import subprocess
import sys
import tempfile
import time
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

import pystray
from PIL import ImageTk
from .icon import tray_image

from .audio import WindowsAudio
from .core import Device, Profile, ROLES, Settings, load_settings, save_settings, switch_profile
from .windows import Hotkey, Instance, autostart_enabled, set_autostart

BG = "#f2f5fa"
INK = "#172940"
MUTED = "#61748c"
ACCENT = "#1467c6"


class App:
    def __init__(self, root, path, instance):
        self.root, self.path, self.instance = root, path, instance
        self.settings = load_settings(path)
        self.audio = WindowsAudio()
        self.events = queue.Queue()
        self.active = None
        self.closed = False
        self.hotkey = Hotkey(self.events)
        self.tray = None
        self.dialog = None
        self.test_process = None
        self.test_directory = None
        self.status = tk.StringVar(value="就绪")
        self.current = tk.StringVar(value="正在读取设备…")
        self.shortcut = tk.StringVar(value=self.settings.hotkey)
        self.startup = tk.BooleanVar(value=autostart_enabled())
        self.build()
        try:
            self.hotkey.change(self.settings.hotkey)
        except Exception as exc:
            self.status.set(str(exc))
            self.shortcut.set("未注册 · 点击修改")
        self.tray = pystray.Icon("VoiceSwitcher", tray_image(), "Voice Switcher",
                                 self.build_menu())
        self.tray.run_detached()
        self.refresh()
        self.root.after(100, self.process_events)

    def build(self):
        root = self.root
        root.title("Voice Switcher")
        self.window_icon = ImageTk.PhotoImage(tray_image())
        root.iconphoto(True, self.window_icon)
        root.geometry("720x540")
        root.minsize(520, 370)
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW", self.hide)
        root.bind("<Escape>", lambda _: self.hide())
        style = ttk.Style(root)
        style.configure("TButton", padding=(12, 7))
        style.configure("TCheckbutton", background=BG)
        header = tk.Frame(root, bg=BG)
        header.pack(fill="x", padx=22, pady=(22, 14))
        tk.Label(header, text="Voice Switcher", font=("Segoe UI", 23, "bold"),
                 fg=INK, bg=BG).pack(anchor="w")
        tk.Label(header, textvariable=self.current, font=("Segoe UI", 10),
                 fg=MUTED, bg=BG, justify="left", wraplength=570).pack(anchor="w", pady=(5, 0))

        testbar = tk.Frame(root, bg=BG)
        testbar.pack(fill="x", padx=22, pady=(0, 12))
        self.mic_button = ttk.Button(testbar, text="测试麦克风", command=lambda: self.start_test("mic"))
        self.mic_button.pack(side="left")
        self.tone_button = ttk.Button(testbar, text="播放测试音", command=lambda: self.start_test("tone"))
        self.tone_button.pack(side="left", padx=8)
        tk.Label(testbar, text="测试当前系统默认设备", fg=MUTED, bg=BG).pack(side="left")

        tools = tk.Frame(root, bg=BG)
        tools.pack(fill="x", padx=22, pady=(0, 10))
        tk.Label(tools, text="音频预设", font=("Segoe UI", 14, "bold"),
                 fg=INK, bg=BG).pack(side="left")
        ttk.Button(tools, text="+ 新建预设", command=lambda: self.edit()).pack(side="right")
        ttk.Button(tools, text="刷新设备", command=self.refresh).pack(side="right", padx=7)

        area = tk.Frame(root, bg=BG)
        area.pack(fill="both", expand=True, padx=22)
        self.canvas = tk.Canvas(area, bg=BG, borderwidth=0, highlightthickness=0)
        scrollbar = ttk.Scrollbar(area, command=self.canvas.yview, orient="vertical")
        self.canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.cards = tk.Frame(self.canvas, bg=BG)
        self.canvas_window = self.canvas.create_window((0, 0), window=self.cards, anchor="nw")
        self.cards.bind("<Configure>", lambda _: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self.canvas_window, width=e.width))
        root.bind("<MouseWheel>", self.wheel)

        footer = tk.Frame(root, bg=BG)
        footer.pack(fill="x", padx=22, pady=(14, 5))
        ttk.Checkbutton(footer, text="登录时自动启动", variable=self.startup,
                        command=self.toggle_startup).pack(side="left")
        ttk.Button(footer, textvariable=self.shortcut, command=self.change_hotkey).pack(side="right")
        tk.Label(footer, text="呼出快捷键", fg=MUTED, bg=BG).pack(side="right", padx=8)
        tk.Label(root, textvariable=self.status, fg=MUTED, bg=BG,
                 wraplength=580, anchor="w", justify="left").pack(fill="x", padx=22, pady=(0, 12))
        for i in range(1, 10):
            root.bind(str(i), lambda _, n=i: self.apply_index(n - 1))

    def wheel(self, event):
        if self.dialog is None:
            self.canvas.yview_scroll(-int(event.delta / 120), "units")

    def build_menu(self):
        entries = [pystray.MenuItem("打开切换面板", lambda *_: self.events.put(("show", None)),
                                    default=True)]
        def callback(profile):
            def activate(icon, item):
                self.events.put(("apply", profile))
            return activate
        for profile in self.settings.profiles:
            entries.append(pystray.MenuItem(profile.name, callback(profile)))
        entries.extend([
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出", lambda *_: self.events.put(("exit", None))),
        ])
        return pystray.Menu(*entries)

    def render(self):
        for child in self.cards.winfo_children():
            child.destroy()
        if not self.settings.profiles:
            tk.Label(self.cards, text="还没有预设\n点击「新建预设」选择扬声器和麦克风。",
                     bg="white", fg=MUTED, font=("Segoe UI", 11), pady=34,
                     justify="center").pack(fill="x")
        for i, p in enumerate(self.settings.profiles):
            active = p == self.active
            card = tk.Frame(self.cards, bg="white", highlightthickness=1,
                            highlightbackground=ACCENT if active else "#dee5ee")
            card.pack(fill="x", pady=(0, 7))
            body = tk.Frame(card, bg="white")
            body.pack(side="left", fill="both", expand=True, padx=12, pady=11)
            label = f"{i + 1}.  {p.name}" if i < 9 else p.name
            tk.Label(body, text=label, bg="white", fg=INK,
                     font=("Segoe UI", 11, "bold")).pack(anchor="w")
            tk.Label(body, text=f"输出：{p.output.name}\n输入：{p.input.name}", bg="white",
                     fg=MUTED, justify="left", wraplength=300, font=("Segoe UI", 9)).pack(anchor="w", pady=(3, 0))
            actions = tk.Frame(card, bg="white")
            actions.pack(side="right", padx=10, pady=10)
            tk.Button(actions, text="当前配置" if active else "切换", bg=ACCENT,
                      fg="white", activebackground="#1157aa", activeforeground="white",
                      borderwidth=0, padx=13, pady=7, command=lambda profile=p: self.apply(profile)).pack(side="left")
            ttk.Button(actions, text="编辑", width=4, command=lambda profile=p: self.edit(profile)).pack(side="left", padx=4)
            ttk.Button(actions, text="删除", width=4, command=lambda profile=p: self.delete(profile)).pack(side="left")

    def refresh(self):
        self.active = None
        try:
            defaults = {flow: {role: self.audio.default(flow, role) for role in ROLES} for flow in (0, 1)}
            labels = {}
            for flow in (0, 1):
                devices = {d.id: d.name for d in self.audio.devices(flow)}
                labels[flow] = devices.get(defaults[flow][1], defaults[flow][1])
            self.current.set(f"当前输出：{labels[0]}\n当前输入：{labels[1]}")
            for p in self.settings.profiles:
                if set(defaults[0].values()) == {p.output.id} and set(defaults[1].values()) == {p.input.id}:
                    self.active = p
                    break
        except Exception as exc:
            logging.warning("Could not read devices", exc_info=True)
            self.current.set(f"无法读取当前音频设备：{exc}")
        self.render()

    def persist(self, replacement):
        try:
            save_settings(self.path, replacement)
        except Exception as exc:
            messagebox.showerror("保存失败", str(exc), parent=self.root)
            return False
        self.settings = replacement
        if self.tray:
            self.tray.menu = self.build_menu()
            self.tray.update_menu()
        self.refresh()
        return True

    def show(self):
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(250, lambda: self.root.attributes("-topmost", False) if not self.closed else None)
        self.root.focus_force()
        if self.dialog:
            self.dialog.lift()
        else:
            self.refresh()

    def hide(self):
        if self.dialog is None:
            self.root.withdraw()

    def apply_index(self, index):
        if self.dialog is None and 0 <= index < len(self.settings.profiles):
            self.apply(self.settings.profiles[index])

    def apply(self, profile):
        if self.test_process is not None:
            self.status.set("请等待音频测试结束后再切换。")
            return
        if profile not in self.settings.profiles:
            return
        try:
            switch_profile(self.audio, profile)
        except Exception as exc:
            logging.exception("Profile switch failed")
            self.status.set(str(exc))
            self.show()
            messagebox.showerror("未能切换设备", str(exc), parent=self.root)
        else:
            self.status.set(f"已切换至：{profile.name}")
            if self.root.state() == "withdrawn" and self.tray:
                try:
                    self.tray.notify(f"输出：{profile.output.name}\n输入：{profile.input.name}",
                                     f"已切换至 {profile.name}")
                except Exception:
                    logging.exception("Tray notification unavailable")
        self.refresh()

    def start_test(self, mode):
        if self.test_process is not None:
            return
        directory = tempfile.TemporaryDirectory(prefix="voice-switcher-test-")
        self.test_directory = directory
        self.test_result = Path(directory.name) / "result.json"
        args = [sys.executable]
        if not getattr(sys, "frozen", False):
            args.append(str(Path(__file__).resolve().parent.parent / "main.py"))
        args.extend(["--audio-test", mode, str(self.test_result)])
        try:
            self.test_process = subprocess.Popen(args, creationflags=subprocess.CREATE_NO_WINDOW)
        except Exception as exc:
            directory.cleanup()
            self.test_directory = None
            self.status.set(f"无法启动测试：{exc}")
            return
        self.test_deadline = time.monotonic() + 30
        self.mic_button.configure(state="disabled")
        self.tone_button.configure(state="disabled")
        self.status.set("请对麦克风说话，录制 3 秒后自动回放…" if mode == "mic"
                        else "正在播放测试音…")
        self.root.after(120, self.poll_test)

    def poll_test(self):
        process = self.test_process
        if self.closed or process is None:
            return
        if process.poll() is None:
            if time.monotonic() < self.test_deadline:
                self.root.after(120, self.poll_test)
                return
            process.kill()
            process.wait()
            self.status.set("音频测试超时。")
        else:
            try:
                result = json.loads(self.test_result.read_text(encoding="utf-8"))
                self.status.set(result["message"])
            except Exception:
                self.status.set("音频测试异常结束，请重试。")
        self.test_process = None
        self.test_directory.cleanup()
        self.test_directory = None
        self.mic_button.configure(state="normal")
        self.tone_button.configure(state="normal")

    def edit(self, existing=None):
        if self.dialog:
            self.dialog.lift()
            return
        try:
            output, inputs = self.audio.devices(0), self.audio.devices(1)
        except Exception as exc:
            messagebox.showerror("读取设备失败", str(exc), parent=self.root)
            return
        online_ids = {0: {d.id for d in output}, 1: {d.id for d in inputs}}
        if existing:
            # Keep disconnected selections visible and editable, without guessing IDs.
            for devices, selected in ((output, existing.output), (inputs, existing.input)):
                if selected.id not in {d.id for d in devices}:
                    devices.append(selected)
        if not output or not inputs:
            messagebox.showwarning("设备不可用", "请先连接至少一个输入和一个输出设备。", parent=self.root)
            return

        dialog = self.dialog = tk.Toplevel(self.root)
        dialog.title("编辑预设" if existing else "新建预设")
        dialog.transient(self.root)
        dialog.resizable(False, False)
        dialog.grab_set()
        content = ttk.Frame(dialog, padding=18)
        content.pack(fill="both", expand=True)
        name = tk.StringVar(value=existing.name if existing else "")
        ttk.Label(content, text="预设名称").pack(anchor="w")
        name_entry = ttk.Entry(content, width=54, textvariable=name)
        name_entry.pack(fill="x", pady=(4, 12))
        boxes = []
        for caption, devices, old, flow in (("扬声器 / 耳机", output, existing.output if existing else None, 0),
                                             ("麦克风", inputs, existing.input if existing else None, 1)):
            ttk.Label(content, text=caption).pack(anchor="w")
            # The ordinal makes identical display names distinguishable.
            online = online_ids[flow]
            choices = [f"{i+1}. {d.name}" + (" [未连接]" if d.id not in online else "")
                       for i, d in enumerate(devices)]
            box = ttk.Combobox(content, values=choices, state="readonly", width=52)
            box.pack(fill="x", pady=(4, 12))
            try:
                chosen = old.id if old else self.audio.default(flow, 1)
            except Exception:
                chosen = None
            box.current(next((i for i, d in enumerate(devices) if d.id == chosen), 0))
            boxes.append(box)

        def close():
            self.dialog = None
            dialog.destroy()

        def save():
            value = name.get().strip()
            if not value or len(value) > 80:
                messagebox.showwarning("名称无效", "请输入 1–80 字符的预设名称。", parent=dialog)
                return
            if any(p != existing and p.name.casefold() == value.casefold() for p in self.settings.profiles):
                messagebox.showwarning("名称重复", "请使用不同的预设名称。", parent=dialog)
                return
            p = Profile(value, output[boxes[0].current()], inputs[boxes[1].current()])
            profiles = list(self.settings.profiles)
            if existing:
                profiles[profiles.index(existing)] = p
            else:
                profiles.append(p)
            if self.persist(Settings(profiles, self.settings.hotkey)):
                self.status.set(f"已保存：{p.name}")
                close()

        actions = ttk.Frame(content)
        actions.pack(fill="x")
        ttk.Button(actions, text="取消", command=close).pack(side="right")
        ttk.Button(actions, text="保存预设", command=save).pack(side="right", padx=7)
        dialog.protocol("WM_DELETE_WINDOW", close)
        dialog.bind("<Escape>", lambda _: close())
        name_entry.focus_set()

    def delete(self, profile):
        if messagebox.askyesno("删除预设", f"删除「{profile.name}」？不会改变当前音频设备。",
                               parent=self.root):
            if self.persist(Settings([p for p in self.settings.profiles if p != profile], self.settings.hotkey)):
                self.status.set("预设已删除")

    def toggle_startup(self):
        try:
            set_autostart(self.startup.get())
            self.status.set("已开启登录自启动" if self.startup.get() else "已关闭登录自启动")
        except Exception as exc:
            self.startup.set(autostart_enabled())
            messagebox.showerror("无法修改自启动", str(exc), parent=self.root)

    def change_hotkey(self):
        old = self.settings.hotkey
        value = simpledialog.askstring("全局快捷键", "输入组合键，例如 Ctrl+Alt+V 或 Ctrl+Shift+F9",
                                       initialvalue=old, parent=self.root)
        if value is None:
            return
        try:
            value = value.strip()
            self.hotkey.change(value)
        except Exception as exc:
            messagebox.showerror("快捷键不可用", str(exc), parent=self.root)
            return
        if self.persist(Settings(self.settings.profiles, value)):
            self.shortcut.set(value)
            self.status.set(f"全局快捷键已设置：{value}")
        else:
            try:
                self.hotkey.change(old)
            except Exception:
                self.shortcut.set("未注册 · 点击修改")
                logging.exception("Could not restore old hotkey")

    def process_events(self):
        if self.closed:
            return
        try:
            if self.instance.requested():
                self.show()
            while True:
                action, arg = self.events.get_nowait()
                if action == "exit":
                    self.quit()
                    return
                if action == "show":
                    self.show()
                if action == "apply" and self.dialog is None:
                    self.apply(arg)
        except queue.Empty:
            pass
        finally:
            if not self.closed:
                self.root.after(100, self.process_events)

    def quit(self):
        self.closed = True
        self.hotkey.close()
        if self.test_process is not None:
            if self.test_process.poll() is None:
                self.test_process.kill()
                self.test_process.wait()
            self.test_directory.cleanup()
        if self.tray:
            self.tray.stop()
        self.root.destroy()


def run(path, background):
    instance = Instance()
    try:
        if not instance.primary:
            return
        root = tk.Tk()
        root.withdraw()
        app = App(root, path, instance)
        if not background or not app.settings.profiles:
            app.show()
        root.mainloop()
    finally:
        instance.close()
