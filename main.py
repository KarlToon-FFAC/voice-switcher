import sys
import logging
from pathlib import Path
import os

if __name__ == "__main__":
    if sys.platform != "win32":
        raise SystemExit("Voice Switcher requires Windows 10/11.")
    if len(sys.argv) == 4 and sys.argv[1] == "--audio-test":
        from voice_switcher.audio_test import main
        main(sys.argv[2], sys.argv[3])
        raise SystemExit(0)
    directory = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "VoiceSwitcher"
    directory.mkdir(parents=True, exist_ok=True)
    from logging.handlers import RotatingFileHandler
    logging.basicConfig(
        handlers=[RotatingFileHandler(directory / "app.log", maxBytes=500_000,
                                      backupCount=2, encoding="utf-8")],
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    try:
        from voice_switcher.app import run
        run(directory / "settings.json", "--background" in sys.argv)
    except Exception:
        logging.exception("Application failed")
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, f"启动失败，请查看日志：\n{directory / 'app.log'}",
                                        "Voice Switcher", 0x10)
        raise
