"""Step 1: grab a picture of the game, find the dialogue box, enlarge it sharply."""
import ctypes
from ctypes import wintypes
from math import ceil

import numpy as np
from PIL import Image

VIEWER_TITLE = "3DSnickerStream"
TARGET_HEIGHT = 400  # the enlarged box will be at least this many pixels tall

# The small "next" icon sits in the box's bottom-right corner. These are
# fractions of the box size; everything past them is painted over in blue.
ICON_LEFT = 0.90
ICON_TOP = 0.60
CORNER_SIZE = 0.15  # fraction of the box height


def find_viewer_window(wanted_title=VIEWER_TITLE):
    """Return the viewer's window handle, or None if it isn't open."""
    user32 = ctypes.windll.user32
    user32.SetProcessDPIAware()
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def check(hwnd, _):
        length = user32.GetWindowTextLengthW(hwnd)
        title = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title, length + 1)
        # Exact match: other windows can have the name in their title, e.g. an
        # editor showing a screenshot called "3DSnickerStream_abc.png".
        if user32.IsWindowVisible(hwnd) and title.value == wanted_title:
            found.append(hwnd)
        return True

    user32.EnumWindows(check, 0)
    return found[0] if found else None


def grab_window(hwnd):
    """Take a picture of a window, even if another window is covering it."""
    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.GetDC.restype = wintypes.HDC
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.GetBitmapBits.argtypes = [wintypes.HBITMAP, ctypes.c_long, ctypes.c_void_p]
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]

    rect = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(rect))
    width, height = rect.right, rect.bottom
    if width <= 0 or height <= 0:
        raise RuntimeError("The viewer window is minimized.")

    screen = user32.GetDC(hwnd)
    memory = gdi32.CreateCompatibleDC(screen)
    bitmap = gdi32.CreateCompatibleBitmap(screen, width, height)
    gdi32.SelectObject(memory, bitmap)
    try:
        PW_CLIENTONLY_FULLCONTENT = 1 | 2
        if not user32.PrintWindow(hwnd, memory, PW_CLIENTONLY_FULLCONTENT):
            raise RuntimeError("Windows refused to capture the viewer window.")
        buffer = ctypes.create_string_buffer(width * height * 4)
        gdi32.GetBitmapBits(bitmap, len(buffer), buffer)
    finally:
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(memory)
        user32.ReleaseDC(hwnd, screen)
    return Image.frombuffer("RGB", (width, height), buffer, "raw", "BGRX", 0, 1)


def find_dialogue_box(image):
    """Return (left, top, right, bottom) of the blue box, or None if there isn't one."""
    pixels = np.asarray(image.convert("RGB")).astype(int)
    red, green, blue = pixels[..., 0], pixels[..., 1], pixels[..., 2]
    is_box_blue = (blue > 110) & (red < 70) & (green < 70)

    row_counts = is_box_blue.sum(axis=1)
    if row_counts.max() == 0:
        return None
    rows = np.flatnonzero(row_counts > row_counts.max() * 0.5)
    # Water in the game is blue too, so only keep the lowest unbroken band of rows.
    top = bottom = rows[-1]
    for row in rows[-2::-1]:
        if top - row > max(3, image.height // 40):
            break
        top = row

    columns = np.flatnonzero(is_box_blue[top : bottom + 1].mean(axis=0) > 0.5)
    if columns.size == 0:
        return None
    box = (int(columns[0]), int(top), int(columns[-1]) + 1, int(bottom) + 1)

    width, height = box[2] - box[0], box[3] - box[1]
    if height < image.height * 0.08 or not 3 <= width / height <= 7:
        return None
    return box


def crop_game(image, box):
    """Cut just the game picture out of the frame, using the box to measure its position."""
    left, _, right, bottom = box
    scale = (right - left) / 152  # the box is about 152 game pixels wide
    game_left = left - 4 * scale
    game_top = bottom - 140 * scale
    return image.convert("RGB").crop(
        (
            max(0, round(game_left)),
            max(0, round(game_top)),
            min(image.width, round(game_left + 160 * scale)),
            min(image.height, round(game_top + 144 * scale)),
        )
    )


def prepare_box(image, box):
    """Crop the box, cover the corner icon and enlarge by a whole number (no smoothing)."""
    crop = image.convert("RGB").crop(box)
    pixels = np.asarray(crop).copy()
    height, width = pixels.shape[:2]
    background = np.median(pixels.reshape(-1, 3), axis=0)
    pixels[int(height * ICON_TOP) :, int(width * ICON_LEFT) :] = background
    # The four corners hold decorative flowers.
    corner = int(height * CORNER_SIZE)
    for rows in (slice(0, corner), slice(height - corner, height)):
        for columns in (slice(0, corner), slice(width - corner, width)):
            pixels[rows, columns] = background
    crop = Image.fromarray(pixels)
    factor = max(1, ceil(TARGET_HEIGHT / height))
    return crop.resize((width * factor, height * factor), Image.NEAREST), factor
