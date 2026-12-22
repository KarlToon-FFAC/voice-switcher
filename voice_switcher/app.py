"""Compact borderless switcher. Tk owns UI; capture and chime run on workers."""
from __future__ import annotations

from collections import deque
from contextlib import contextmanager
import logging
import math
import queue
import threading
import time
import tkinter as tk
from tkinter import colorchooser, font, messagebox, simpledialog, ttk

import pystray
from PIL import ImageTk

from .audio import WindowsAudio
from .audio_test import play_chime, meter_level
from .core import (Profile, ROLES, Settings, load_settings,
                   next_color, save_settings, switch_profile)
from .icon import tray_image
from .windows import (Hotkey, Instance, activate_popup, autostart_enabled,
                      popup_active, position_popup, set_autostart)

BG = "#f5f7fa"
INK = "#172940"
MUTED = "#65758b"
ACCENT = "#1467c6"
NEUTRAL = "#59697c"
WIDTH = 340
ROW = 32
VISIBLE_ROWS = 5


class App:
    def __init__(self, root, path, instance):
        self.root, self.path, self.instance = root, path, instance
        self.settings = load_settings(path)
        self.audio = WindowsAudio()
        self.events = queue.Queue()
        self.active = None
        self.defaults = {}
        self.closed = False
        self.visible = False
        self.modal_depth = 0
        self.dialog = None
        self.focus_grace = 0.0
        self.next_refresh = 0.0
        self.tray_color = None
        self.tray = None
        self.hotkey = Hotkey(self.events)
        self.mic = None
        self.mic_token = 0
        self.mic_ready = False
        self.mic_deadline = 0.0
        self.playing = False
        self.levels = deque([0.0] * 32, maxlen=32)
        self.status = tk.StringVar(value="就绪")
        self.output_text = tk.StringVar(value="—")
        self.input_text = tk.StringVar(value="—")
        self.shortcut = tk.StringVar(value=self.settings.hotkey)
        self.startup = tk.BooleanVar(value=autostart_enabled())
        self.build()
        try:
            self.hotkey.change(self.settings.hotkey)
        except Exception as exc:
            self.status.set(str(exc))
            self.shortcut.set("未注册")
        self.tray = pystray.Icon("VoiceSwitcher", tray_image(NEUTRAL), "Voice Switcher", self.build_menu())
        self.tray.run_detached()
        self.refresh()
        self.root.after(45, self.process_events)

    def button(self, parent, text, command, **kw):
        options = dict(bg="white", fg=INK, activebackground="#dce8f6",
                       activeforeground=INK, relief="flat", bd=0, padx=6, pady=3,
                       font=("Segoe UI", 9), cursor="hand2", highlightthickness=0)
        options.update(kw)
        return tk.Button(parent, text=text, command=command, **options)

    def build(self):
        root = self.root
        root.title("Voice Switcher")
        self.window_icon = ImageTk.PhotoImage(tray_image())
        root.iconphoto(True, self.window_icon)
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.resizable(False, False)
        root.configure(bg="#b9c8d9")
        root.protocol("WM_DELETE_WINDOW", self.hide)
        root.bind("<Escape>", lambda _: self.hide())
        root.bind("<MouseWheel>", self.wheel)
        for i in range(1, 10):
            root.bind(str(i), lambda _, n=i: self.apply_index(n - 1))

        body = tk.Frame(root, bg=BG, padx=8, pady=7)
        body.pack(fill="both", expand=True, padx=1, pady=1)
        header = tk.Frame(body, bg=BG)
        header.pack(fill="x")
        self.color_mark = tk.Label(header, text="●", fg=NEUTRAL, bg=BG, font=("Segoe UI", 11))
        self.color_mark.pack(side="left")
        self.active_label = tk.Label(header, text="音频预设", fg=INK, bg=BG,
                                     font=("Segoe UI", 10, "bold"))
        self.active_label.pack(side="left", padx=(3, 0))
        self.button(header, "×", self.hide, bg=BG, font=("Segoe UI", 12), padx=5).pack(side="right")
        self.button(header, "⚙", self.manage, bg=BG, font=("Segoe UI Symbol", 12), padx=5).pack(side="right")
        self.button(header, "+", self.edit, bg=BG, font=("Segoe UI", 12), padx=5).pack(side="right")

        self.device_font = font.Font(root=root, family="Segoe UI", size=9)
        for label, var in (("输出", self.output_text), ("输入", self.input_text)):
            line = tk.Frame(body, bg=BG)
            line.pack(fill="x", pady=1)
            tk.Label(line, text=label, fg=MUTED, bg=BG, font=self.device_font).pack(side="left")
            tk.Label(line, textvariable=var, fg=INK, bg=BG,
                     font=self.device_font, anchor="w").pack(side="left", padx=7)

        testbar = tk.Frame(body, bg=BG)
        testbar.pack(fill="x", pady=(5, 5))
        self.mic_button = self.button(testbar, "麦克风", self.toggle_mic)
        self.mic_button.pack(side="left")
        self.meter = tk.Canvas(testbar, bg="#e4e9f0", width=138, height=21,
                               highlightthickness=0, borderwidth=0)
        self.meter.pack(side="left", fill="x", expand=True, padx=5)
        self.meter.bind("<Configure>", lambda _: self.draw_meter())
        self.tone_button = self.button(testbar, "♫ 试听", self.play_tone)
        self.tone_button.pack(side="right")

        list_frame = tk.Frame(body, bg=BG)
        list_frame.pack(fill="x")
        self.canvas = tk.Canvas(list_frame, bg=BG, borderwidth=0, highlightthickness=0, height=ROW)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar = ttk.Scrollbar(list_frame, command=self.canvas.yview, orient="vertical")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.cards = tk.Frame(self.canvas, bg=BG)
        self.canvas_window = self.canvas.create_window((0, 0), window=self.cards, anchor="nw")
        self.cards.bind("<Configure>", lambda _: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self.canvas_window, width=e.width))

        self.status_label = tk.Label(body, textvariable=self.status, fg=MUTED, bg=BG,
                                     font=("Segoe UI", 8), anchor="w", justify="left", wraplength=WIDTH-22)
        self.status_label.pack(fill="x", pady=(4, 0))
        self.draw_meter()

    def fitted(self, value, max_width=260):
        if self.device_font.measure(value) <= max_width:
            return value
        while value and self.device_font.measure(value + "…") > max_width:
            value = value[:-1]
        return value + "…"

    def wheel(self, event):
        if not self.modal_depth:
            self.canvas.yview_scroll(-int(event.delta / 120), "units")

    def build_menu(self):
        def callback(profile):
            return lambda icon, item: self.events.put(("apply", profile))
        entries = [pystray.MenuItem("打开切换面板", lambda *_: self.events.put(("show", None)), default=True)]
        for p in self.settings.profiles:
            def checked(item, profile=p):
                return self.active == profile
            entries.append(pystray.MenuItem(p.name, callback(p), checked=checked, radio=True))
        entries.extend([pystray.Menu.SEPARATOR,
                        pystray.MenuItem("管理预设", lambda *_: self.events.put(("manage", None))),
                        pystray.MenuItem("退出", lambda *_: self.events.put(("exit", None)))])
        return pystray.Menu(*entries)

    def update_tray(self):
        color = self.active.color if self.active else NEUTRAL
        self.color_mark.configure(fg=color)
        self.active_label.configure(text=self.fitted(self.active.name if self.active else "音频预设", 178))
        if self.tray is not None:
            self.tray.title = ("Voice Switcher · " + self.active.name[:40]) if self.active else "Voice Switcher"
            if self.tray_color != color:
                self.tray.icon = tray_image(color)
                self.tray_color = color
            self.tray.update_menu()

    def render(self):
        for child in self.cards.winfo_children():
            child.destroy()
        profiles = self.settings.profiles
        n = len(profiles)
        self.canvas.configure(height=(ROW+2) * max(1, min(n, VISIBLE_ROWS)))
        if n > VISIBLE_ROWS:
            self.scrollbar.pack(side="right", fill="y", before=self.canvas)
        else:
            self.scrollbar.pack_forget()
        if not profiles:
            tk.Label(self.cards, text="＋ 新建一套音频预设", bg="#e8eef6", fg=ACCENT,
                     font=("Segoe UI", 10), cursor="hand2").pack(fill="both", ipady=6)
            self.cards.winfo_children()[0].bind("<Button-1>", lambda _: self.edit())
        for i, p in enumerate(profiles):
            active = p == self.active
            row_bg = "#e3eefc" if active else "white"
            row = tk.Frame(self.cards, bg=row_bg, height=ROW, cursor="hand2")
            row.pack(fill="x", pady=(0, 2))
            row.pack_propagate(False)
            dot = tk.Label(row, text="●", bg=row_bg, fg=p.color, font=("Segoe UI", 12))
            dot.pack(side="left", padx=(7, 5))
            number = f"{i+1}  " if i < 9 else ""
            label = tk.Label(row, text=number + self.fitted(p.name, 210), bg=row_bg,
                             fg=INK, font=("Segoe UI", 10, "bold" if active else "normal"), anchor="w")
            label.pack(side="left", fill="x", expand=True)
            selected = tk.Label(row, text="✓" if active else "›", fg=p.color if active else MUTED,
                                bg=row_bg, font=("Segoe UI", 12, "bold"))
            selected.pack(side="right", padx=8)
            for widget in (row, dot, label, selected):
                widget.bind("<Button-1>", lambda _, profile=p: self.apply(profile))
                widget.bind("<Button-3>", lambda _, profile=p: self.edit(profile))
        self.canvas.yview_moveto(0)
        self.root.update_idletasks()
        self.root.geometry(f"{WIDTH}x{self.root.winfo_reqheight()}")

    def sync_active(self, defaults):
        self.defaults = defaults
        self.active = next((p for p in self.settings.profiles
                            if {defaults.get((0, r)) for r in ROLES} == {p.output.id}
                            and {defaults.get((1, r)) for r in ROLES} == {p.input.id}), None)
        self.update_tray()

    def get_defaults(self):
        return {(flow, role): self.audio.default(flow, role) for flow in (0, 1) for role in ROLES}

    def refresh(self):
        try:
            defaults = self.get_defaults()
            self.sync_active(defaults)
            labels = {}
            for flow in (0, 1):
                devices = {d.id: d.name for d in self.audio.devices(flow)}
                id = defaults[flow, 1]
                labels[flow] = devices.get(id, "未知设备")
            self.output_text.set(self.fitted(labels[0]))
            self.input_text.set(self.fitted(labels[1]))
        except Exception:
            logging.warning("Could not read devices", exc_info=True)
            self.sync_active({})
            self.output_text.set("无法读取设备")
            self.input_text.set("无法读取设备")
        self.render()
        self.next_refresh = time.monotonic() + 3

    def refresh_if_changed(self):
        try:
            defaults = self.get_defaults()
        except Exception:
            defaults = {}
        if defaults != self.defaults:
            if self.visible:
                self.stop_mic()
                self.refresh()
            else:
                self.sync_active(defaults)
        self.next_refresh = time.monotonic() + 3

    @contextmanager
    def modal(self):
        self.modal_depth += 1
        try:
            yield
        finally:
            self.modal_depth -= 1
            self.focus_grace = time.monotonic() + 0.6

    def alert(self, kind, title, text, parent=None):
        with self.modal():
            return getattr(messagebox, kind)(title, text, parent=parent or self.root)

    def persist(self, replacement):
        try:
            save_settings(self.path, replacement)
        except Exception as exc:
            self.alert("showerror", "保存失败", str(exc))
            return False
        self.settings = replacement
        self.tray.menu = self.build_menu()
        self.refresh()
        return True

    def show(self):
        if self.dialog:
            self.dialog.lift()
            self.dialog.focus_force()
            return
        self.visible = True
        self.focus_grace = time.monotonic() + 1.0
        self.refresh()
        self.root.deiconify()
        self.root.update_idletasks()
        position_popup(self.root)
        self.root.lift()
        activate_popup(self.root)

    def hide(self):
        if self.modal_depth:
            return
        if self.mic and not self.mic[1].is_set():
            self.status.set("麦克风检测已停止")
        self.stop_mic()
        self.visible = False
        self.root.withdraw()

    def apply_index(self, index):
        if not self.modal_depth and 0 <= index < len(self.settings.profiles):
            self.apply(self.settings.profiles[index])

    def apply(self, profile):
        if profile not in self.settings.profiles:
            return
        self.stop_mic()
        try:
            switch_profile(self.audio, profile)
        except Exception as exc:
            logging.exception("Profile switch failed")
            self.status.set("切换失败")
            self.show()
            self.alert("showerror", "未能切换设备", str(exc))
        else:
            self.status.set("已切换 · " + self.fitted(profile.name, 200))
            # Preserve the existing visibility: a popup selection stays open;
            # a tray-menu selection must not open a hidden popup.
            self.refresh()

    def draw_meter(self):
        self.meter.delete("all")
        width = max(138, self.meter.winfo_width())
        height = max(21, self.meter.winfo_height())
        step = width / len(self.levels)
        for i, level in enumerate(self.levels):
            color = "#bfccd8" if level == 0 else ("#E45B53" if level >= .94 else "#E0A229" if level >= .80 else "#15966B")
            h = max(2, level * (height - 4))
            self.meter.create_rectangle(i*step+1, (height-h)/2, (i+1)*step-1,
                                        (height+h)/2, fill=color, outline="")

    def toggle_mic(self):
        if self.mic is not None:
            if not self.mic[1].is_set():
                self.stop_mic()
                self.status.set("麦克风检测已停止")
            else:
                self.status.set("等待麦克风释放…")
            return
        self.mic_token += 1
        token = self.mic_token
        stop = threading.Event()
        self.mic = (token, stop)
        self.mic_ready = False
        self.mic_deadline = time.monotonic() + 4.0
        self.mic_button.configure(text="停止", bg="#dce9f8", fg=ACCENT)
        self.status.set("正在启用麦克风…")
        def work():
            try:
                from .capture import monitor
                monitor(stop, lambda kind, value: self.events.put(("mic", (token, kind, value))))
            except Exception as exc:
                logging.exception("Mic monitor failed")
                self.events.put(("mic", (token, "error", str(exc))))
            finally:
                self.events.put(("mic", (token, "done", None)))
        threading.Thread(target=work, name="mic-monitor", daemon=True).start()

    def stop_mic(self):
        if self.mic:
            self.mic[1].set()
        self.mic_ready = False
        self.mic_button.configure(text="麦克风", bg="white", fg=INK)
        self.levels = deque([0.0] * 32, maxlen=32)
        self.draw_meter()

    def handle_mic(self, data):
        token, kind, value = data
        if not self.mic or self.mic[0] != token:
            return
        stopped = self.mic[1].is_set()
        if kind == "done":
            self.mic = None
            self.stop_mic()
        elif kind == "error":
            if not stopped:
                self.status.set("麦克风不可用 · " + self.fitted(value, 170))
            self.stop_mic()
        elif not stopped and kind == "ready":
            self.mic_ready = True
            self.status.set("正在检测麦克风 · 请说话")
        elif not stopped and kind == "level":
            self.levels.append(meter_level(value))
            self.draw_meter()
            db = f"{20*math.log10(value):.0f} dBFS" if value > 0.0001 else "静音"
            self.status.set("麦克风 · " + db)

    def play_tone(self):
        if self.playing:
            return
        self.playing = True
        self.tone_button.configure(state="disabled")
        def work():
            try:
                play_chime()
                self.events.put(("tone", None))
            except Exception as exc:
                logging.exception("Chime failed")
                self.events.put(("tone", str(exc)))
        threading.Thread(target=work, name="chime", daemon=True).start()

    def open_dialog(self, title):
        if self.dialog:
            self.dialog.destroy()
        else:
            self.modal_depth += 1
        self.stop_mic()
        dialog = self.dialog = tk.Toplevel(self.root)
        dialog.title(title)
        dialog.transient(self.root)
        dialog.resizable(False, False)
        dialog.attributes("-topmost", True)
        dialog.protocol("WM_DELETE_WINDOW", self.close_dialog)
        dialog.bind("<Escape>", lambda _: self.close_dialog())
        dialog.grab_set()
        return dialog

    def close_dialog(self):
        if self.dialog:
            self.dialog.destroy()
            self.dialog = None
            self.modal_depth -= 1
        self.focus_grace = time.monotonic() + .6
        if self.visible:
            activate_popup(self.root)

    def manage(self):
        dialog = self.open_dialog("Voice Switcher · 设置")
        content = ttk.Frame(dialog, padding=12)
        content.pack(fill="both", expand=True)
        items = tk.Listbox(content, width=38, height=min(8, max(3, len(self.settings.profiles))), exportselection=False)
        items.pack(fill="x")
        for i, p in enumerate(self.settings.profiles):
            items.insert("end", "●  " + p.name)
            items.itemconfigure(i, foreground=p.color)
        def selected():
            sel = items.curselection()
            return self.settings.profiles[sel[0]] if sel else None
        def edit_selected():
            p = selected()
            if p:
                self.edit(p)
        def delete_selected():
            p = selected()
            if p and self.alert("askyesno", "删除预设", f"删除「{p.name}」？", dialog):
                if self.persist(Settings([q for q in self.settings.profiles if q != p], self.settings.hotkey)):
                    self.manage()
        actions = ttk.Frame(content)
        actions.pack(fill="x", pady=(5, 10))
        ttk.Button(actions, text="新建", command=self.edit).pack(side="left")
        ttk.Button(actions, text="编辑", command=edit_selected).pack(side="left", padx=3)
        ttk.Button(actions, text="删除", command=delete_selected).pack(side="left")
        ttk.Checkbutton(content, text="登录时自动启动", variable=self.startup, command=self.toggle_startup).pack(anchor="w")
        keys = ttk.Frame(content)
        keys.pack(fill="x", pady=(7, 0))
        ttk.Label(keys, text="全局快捷键").pack(side="left")
        ttk.Button(keys, textvariable=self.shortcut, command=self.change_hotkey).pack(side="right")
        items.bind("<Double-Button-1>", lambda _: edit_selected())
        items.focus_set()

    def edit(self, existing=None):
        try:
            output, inputs = self.audio.devices(0), self.audio.devices(1)
        except Exception as exc:
            self.alert("showerror", "读取设备失败", str(exc), self.dialog)
            return
        online_ids = {0: {d.id for d in output}, 1: {d.id for d in inputs}}
        if existing:
            for devices, selected in ((output, existing.output), (inputs, existing.input)):
                if selected.id not in {d.id for d in devices}:
                    devices.append(selected)
        if not output or not inputs:
            self.alert("showwarning", "设备不可用", "请先连接至少一个输入和一个输出设备。", self.dialog)
            return
        dialog = self.open_dialog("编辑预设" if existing else "新建预设")
        content = ttk.Frame(dialog, padding=12)
        content.pack(fill="both", expand=True)
        name = tk.StringVar(value=existing.name if existing else "")
        color = tk.StringVar(value=existing.color if existing else next_color(self.settings.profiles))
        ttk.Label(content, text="名称").pack(anchor="w")
        name_entry = ttk.Entry(content, width=40, textvariable=name)
        name_entry.pack(fill="x", pady=(3, 8))
        boxes = []
        for caption, devices, old, flow in (("扬声器 / 耳机", output, existing.output if existing else None, 0),
                                             ("麦克风", inputs, existing.input if existing else None, 1)):
            ttk.Label(content, text=caption).pack(anchor="w")
            choices = [f"{i+1}. {d.name}" + (" [未连接]" if d.id not in online_ids[flow] else "")
                       for i, d in enumerate(devices)]
            box = ttk.Combobox(content, values=choices, state="readonly", width=38)
            box.pack(fill="x", pady=(3, 8))
            try:
                chosen = old.id if old else self.audio.default(flow, 1)
            except Exception:
                chosen = None
            box.current(next((i for i, d in enumerate(devices) if d.id == chosen), 0))
            boxes.append(box)
        colors = ttk.Frame(content)
        colors.pack(fill="x", pady=(2, 8))
        ttk.Label(colors, text="托盘图标颜色").pack(side="left")
        swatch = tk.Button(colors, bg=color.get(), width=5, relief="flat", cursor="hand2")
        swatch.pack(side="right")
        def pick():
            with self.modal():
                _, chosen = colorchooser.askcolor(color.get(), parent=dialog, title="预设颜色")
            if chosen:
                color.set(chosen)
                swatch.configure(bg=chosen)
        swatch.configure(command=pick)
        def save():
            value = name.get().strip()
            if not value or len(value) > 80:
                self.alert("showwarning", "名称无效", "请输入 1–80 字符的预设名称。", dialog)
                return
            if any(p != existing and p.name.casefold() == value.casefold() for p in self.settings.profiles):
                self.alert("showwarning", "名称重复", "请使用不同的预设名称。", dialog)
                return
            p = Profile(value, output[boxes[0].current()], inputs[boxes[1].current()], color.get())
            profiles = list(self.settings.profiles)
            if existing:
                profiles[profiles.index(existing)] = p
            else:
                profiles.append(p)
            if self.persist(Settings(profiles, self.settings.hotkey)):
                self.status.set("已保存")
                self.close_dialog()
        actions = ttk.Frame(content)
        actions.pack(fill="x")
        ttk.Button(actions, text="取消", command=self.close_dialog).pack(side="right")
        ttk.Button(actions, text="保存", command=save).pack(side="right", padx=4)
        name_entry.focus_set()

    def toggle_startup(self):
        try:
            set_autostart(self.startup.get())
            self.status.set("已开启登录自启动" if self.startup.get() else "已关闭登录自启动")
        except Exception as exc:
            self.startup.set(autostart_enabled())
            self.alert("showerror", "无法修改自启动", str(exc), self.dialog)

    def change_hotkey(self):
        old = self.settings.hotkey
        with self.modal():
            value = simpledialog.askstring("全局快捷键", "例如 Ctrl+Alt+V 或 Ctrl+Shift+F9",
                                           initialvalue=old, parent=self.dialog or self.root)
        if value is None:
            return
        try:
            value = value.strip()
            self.hotkey.change(value)
        except Exception as exc:
            self.alert("showerror", "快捷键不可用", str(exc), self.dialog)
            return
        if self.persist(Settings(self.settings.profiles, value)):
            self.shortcut.set(value)
        else:
            try:
                self.hotkey.change(old)
            except Exception:
                self.shortcut.set("未注册")
                logging.exception("Could not restore old hotkey")

    def process_events(self):
        if self.closed:
            return
        try:
            if self.instance.requested():
                self.show()
            for _ in range(128):
                try:
                    action, arg = self.events.get_nowait()
                except queue.Empty:
                    break
                if action == "exit":
                    self.quit()
                    return
                if action == "show":
                    self.show()
                elif action == "manage":
                    self.show()
                    self.manage()
                elif action == "apply" and not self.modal_depth:
                    self.apply(arg)
                elif action == "mic":
                    self.handle_mic(arg)
                elif action == "tone":
                    self.playing = False
                    self.tone_button.configure(state="normal")
                    if arg:
                        self.status.set("播放失败 · " + self.fitted(arg, 170))
                    elif not self.mic_ready:
                        self.status.set("已播放提示音")
            now = time.monotonic()
            if self.mic and not self.mic_ready and not self.mic[1].is_set() and now > self.mic_deadline:
                self.stop_mic()
                self.status.set("麦克风启动超时 · 请检查设备")
            if self.visible and not self.modal_depth and now > self.focus_grace and not popup_active(self.root):
                self.hide()
            if now >= self.next_refresh and not self.modal_depth and self.mic is None:
                self.refresh_if_changed()
        finally:
            if not self.closed:
                self.root.after(45, self.process_events)

    def quit(self):
        self.closed = True
        self.stop_mic()
        self.hotkey.close()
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
