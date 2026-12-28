"""Finds lines of Japanese in a picture with the text reader built into Windows. It misreads manga, but it's quick and
says where the lines are."""
import ctypes as C
import math
import time
import uuid

LANGUAGES = "Windows.Globalization.Language", "9B0252AC-0C27-44F8-B792-9793FB66C63E"
ENGINES = "Windows.Media.Ocr.OcrEngine", "5BFFA85A-3384-3540-9940-699120D428A8"
BITMAPS = "Windows.Graphics.Imaging.SoftwareBitmap", "DF0385DB-672F-4A9D-806E-C2442F343E86"
BUFFERS = "Windows.Storage.Streams.Buffer", "71AF914D-C10F-484B-BC50-14BC623B3A27"
BUFFER_BYTES = "905A0FEF-BC53-11DF-8C49-001E4FC686DA"
ASYNC_INFO = "00000036-0000-0000-C000-000000000046"
BGRA = 87
STARTED_ANOTHER_WAY = 0x80010106

combase = C.WinDLL("combase")
combase.WindowsCreateString.argtypes = [C.c_wchar_p, C.c_uint32, C.POINTER(C.c_void_p)]
combase.WindowsDeleteString.argtypes = [C.c_void_p]
combase.WindowsGetStringRawBuffer.argtypes = [C.c_void_p, C.c_void_p]
combase.WindowsGetStringRawBuffer.restype = C.c_void_p
combase.RoGetActivationFactory.argtypes = [C.c_void_p, C.c_void_p, C.POINTER(C.c_void_p)]


class _Rect(C.Structure):
    _fields_ = [("x", C.c_float), ("y", C.c_float), ("w", C.c_float), ("h", C.c_float)]


def _check(code):
    if code < 0:
        raise OSError(f"Windows' text reader failed (0x{code & 0xFFFFFFFF:08X})")


def _call(thing, slot, types, *values):
    """Calls a Windows object's method by its place in the object's table."""
    table = C.cast(thing, C.POINTER(C.c_void_p))[0]
    method = C.cast(table, C.POINTER(C.c_void_p))[slot]
    _check(C.WINFUNCTYPE(C.c_int32, C.c_void_p, *types)(method)(thing, *values))


def _value(thing, slot, kind):
    out = kind()
    _call(thing, slot, [C.POINTER(kind)], C.byref(out))
    return out


class _Session:
    """Everything one search made, let go of together at the end."""

    def __enter__(self):
        self.made = []
        code = combase.RoInitialize(1)
        self.started = code >= 0
        if code < 0 and code & 0xFFFFFFFF != STARTED_ANOTHER_WAY:
            _check(code)
        return self

    def __exit__(self, *problem):
        for thing in reversed(self.made):
            table = C.cast(thing, C.POINTER(C.c_void_p))[0]
            C.WINFUNCTYPE(C.c_uint32, C.c_void_p)(C.cast(table, C.POINTER(C.c_void_p))[2])(thing)
        if self.started:
            combase.RoUninitialize()

    def keep(self, thing):
        if thing:
            self.made.append(thing)
        return thing

    def get(self, thing, slot, *before):
        out = C.c_void_p()
        _call(thing, slot, [kind for kind, _ in before] + [C.POINTER(C.c_void_p)], *[value for _, value in before], C.byref(out))
        return self.keep(out.value)

    def ask(self, thing, name):
        return self.get(thing, 0, (C.c_char_p, uuid.UUID(name).bytes_le))

    def factory(self, name, iid):
        out, text = C.c_void_p(), _string(name)
        code = combase.RoGetActivationFactory(text, uuid.UUID(iid).bytes_le, C.byref(out))
        combase.WindowsDeleteString(text)
        _check(code)
        return self.keep(out.value)

    def items(self, listed):
        return [self.get(listed, 6, (C.c_uint32, n)) for n in range(_value(listed, 7, C.c_uint32).value)]


def _string(text):
    out = C.c_void_p()
    _check(combase.WindowsCreateString(text, len(text), C.byref(out)))
    return out


def _text(thing, slot):
    held = _value(thing, slot, C.c_void_p)
    text = C.wstring_at(combase.WindowsGetStringRawBuffer(held, None))
    combase.WindowsDeleteString(held)
    return text


def find_lines(image, wait=15):
    """[(left, top, right, bottom, text)] in the picture's pixels."""
    with _Session() as windows:
        language = _string("ja")
        japanese = windows.get(windows.factory(*LANGUAGES), 6, (C.c_void_p, language))
        combase.WindowsDeleteString(language)
        engine = windows.get(windows.factory(*ENGINES), 9, (C.c_void_p, japanese))
        if not engine:
            raise RuntimeError("Windows can't read Japanese on this PC yet. Add Japanese in Windows' language settings.")
        data = image.convert("RGBA").tobytes("raw", "BGRA")
        buffer = windows.get(windows.factory(*BUFFERS), 6, (C.c_uint32, len(data)))
        place = _value(windows.ask(buffer, BUFFER_BYTES), 3, C.c_void_p)  # plain memory, not something to let go of
        C.memmove(place, data, len(data))
        _call(buffer, 8, [C.c_uint32], len(data))
        bitmap = windows.get(windows.factory(*BITMAPS), 9, (C.c_void_p, buffer), (C.c_int32, BGRA), (C.c_int32, image.width), (C.c_int32, image.height))
        job = windows.get(engine, 6, (C.c_void_p, bitmap))
        info, end = windows.ask(job, ASYNC_INFO), time.monotonic() + wait
        while not (status := _value(info, 7, C.c_int32).value) and time.monotonic() < end:
            time.sleep(0.005)
        if status != 1:
            raise RuntimeError("Windows' text reader didn't finish.")
        result = windows.get(job, 8)
        # Windows straightens a tilted picture first, and its boxes are for the straightened copy: turn them back.
        angle = windows.get(result, 7)
        turn = math.radians(_value(angle, 6, C.c_double).value) if angle else 0.0
        sin, cos, mx, my = math.sin(turn), math.cos(turn), image.width / 2, image.height / 2
        out = []
        for line in windows.items(windows.get(result, 6)):
            boxes = []
            for word in windows.items(windows.get(line, 6)):
                r = _value(word, 6, _Rect)
                dx, dy = r.x + r.w / 2 - mx, r.y + r.h / 2 - my
                x, y = mx + dx * cos - dy * sin - r.w / 2, my + dx * sin + dy * cos - r.h / 2
                boxes.append((x, y, x + r.w, y + r.h))
            if boxes:
                left, top, right, bottom = zip(*boxes)
                out.append((min(left), min(top), max(right), max(bottom), _text(line, 7).replace(" ", "")))
        return out
