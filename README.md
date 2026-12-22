# Voice Switcher

Windows 10 / 11 音频设备一键切换工具。将一个扬声器或耳机与一个麦克风绑定为预设，在系统托盘或快捷面板中一次点击即可切换。

## 快速使用

1. 安装 [Python 3.12 (64-bit)](https://www.python.org/downloads/windows/)，启用 Python Launcher（py）。
2. 克隆或下载本仓库，双击 `run.cmd`。首次运行会创建独立虚拟环境并安装依赖。不需要管理员权限，之后继续双击 `run.cmd` 即可快速启动，不会重复安装依赖。更新依赖时请删除 `.venv/.voice-switcher-ready` 再运行。
3. 点击迷你浮窗的「+」，选择输出设备和麦克风，例如「会议」「桌面音箱」「游戏耳机」。
4. 点击「麦克风」开始实时电平波形，再点「停止」结束；「♫ 试听」播放约 0.58 秒的叮咚提示音。实时检测默认麦克风，不录制或回放音频，窗口隐藏即停止。
5. 无标题栏迷你浮窗跟随鼠标打开，失焦或按 Esc 自动隐藏，切换成功后保留浮窗，方便继续测试设备。默认全局快捷键 **Ctrl+Alt+V**，也可以点击托盘图标打开面板。托盘右键菜单可以直接切换预设；面板可点击整行预设，也可按数字 1–9 切换前九项。不同预设有自动分配的托盘颜色；右键预设或点击齿轮进入管理，可修改颜色。
6. 在齿轮设置中按需勾选「登录时自动启动」。程序只写入当前用户的 Run 注册表项，不要求管理员权限。
7. 右键托盘图标 → 退出，彻底停止程序。

## 生成独立 EXE

双击 `build.cmd`，产物为 `dist/VoiceSwitcher.exe`，以后无需安装 Python 即可运行。建议将 EXE 放在固定目录后再开启自启动。移动 EXE 或源码目录前请先关闭自启动，移动后重新勾选。

## 行为与边界

- 使用系统 Core Audio 端点 ID，分别设置默认播放和录音设备，覆盖 Console、Multimedia、Communications 三种角色。
- 对于拔掉、禁用、驱动重装后 ID 改变的设备，不猜测同名设备；重新连接或编辑对应预设。
- 切换前检查两种设备都可用并保存原默认设备；失败时尽力回滚，再报告恢复结果。Windows 不提供双端点原子事务。
- 不改音量、静音状态、应用单独指定的输入输出设备，也不会在后台录音。主动麦克风检测使用后台 WASAPI 工作线程短时读取采样、立即计算实时峰值，不保存或回放任何样本。某些应用只在重启会话时重新读取系统默认设备。
- 全局快捷键使用 Windows RegisterHotKey，不安装键盘监听钩子。默认组合键冲突时可通过托盘打开面板修改。
- 配置和日志位于 `%LOCALAPPDATA%\VoiceSwitcher\`，分别是 `settings.json` 和 `app.log`。删除配置前请先退出程序；损坏配置不会被静默覆盖。
- 启动第二个实例会呼出已有实例。登录自动启动时如果已有预设，面板默认隐藏。
- 默认不主动开启自启动，由用户勾选，可随时取消。

## 开发与验证

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe main.py
```

核心逻辑单元测试使用模拟设备，验证预检、三角色切换、失败回滚、重复切换、配置持久化和快捷键格式。Windows CI 另有依赖导入与托盘图标冒烟测试（不修改实际系统声音设置）。

真实设备验收：至少连接两组输入输出设备；分别创建预设并通过托盘、快捷键和数字键切换；在 Windows 声音设置中确认默认设备及通信设备；拔掉预设设备验证不会单边切换；勾选自启动后注销并重新登录；验证关闭面板不影响快捷键以及退出后快捷键已释放。

## 技术栈

Python 3.12、Tkinter、pystray、Pillow、原生 WASAPI 实时采样、winsound 提示音、pycaw（Windows Core Audio / PolicyConfig）。PolicyConfig 为 Windows 未公开的兼容接口，因此未来系统更新可能需要适配。
