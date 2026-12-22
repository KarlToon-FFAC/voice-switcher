"""One source for the tray image and the packaged EXE icon."""
from PIL import Image, ImageDraw


def tray_image(color="#1255BD"):
    image = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
    d = ImageDraw.Draw(image)
    d.rounded_rectangle((3, 3, 125, 125), radius=30, fill=color)
    d.arc((20, 18, 108, 101), 180, 360, fill="white", width=10)
    d.rounded_rectangle((17, 57, 41, 96), radius=9, fill="white")
    d.rounded_rectangle((87, 57, 111, 96), radius=9, fill="white")
    # Warm orange mic is recognizable even in the 16px tray.
    d.rounded_rectangle((52, 39, 76, 76), radius=12, fill="#FFB526")
    d.arc((46, 53, 82, 86), 0, 180, fill="#FFB526", width=6)
    d.line((64, 86, 64, 101), fill="#FFB526", width=6)
    d.line((54, 101, 74, 101), fill="#FFB526", width=6)
    return image


if __name__ == "__main__":
    tray_image().save("voice-switcher.ico", sizes=[(16, 16), (24, 24), (32, 32),
                                                   (48, 48), (64, 64), (128, 128)])
