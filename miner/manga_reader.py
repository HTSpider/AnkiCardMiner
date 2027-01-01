"""manga-ocr: reads Japanese in a speech bubble (up-and-down or across, with furigana). Loaded once, in the background."""
import ctypes
import os
import threading
import time
from ctypes import wintypes

MODEL = "kha-white/manga-ocr-base"
THREADS = 6  # more hardly helps, and this leaves room for a game


def _full_speed():
    """Windows slows a program down to save power while its window is behind others, and reading gets about ten times slower."""
    if os.name != "nt":
        return
    kernel = ctypes.WinDLL("kernel32")
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    never = (wintypes.ULONG * 3)(1, 1, 0)  # version, PROCESS_POWER_THROTTLING_EXECUTION_SPEED, off
    kernel.SetProcessInformation(kernel.GetCurrentProcess(), 4, never, ctypes.sizeof(never))  # 4: ProcessPowerThrottling


class MangaReader:
    def __init__(self):
        self.model = None
        self.state = "off"  # off -> loading -> ready (or failed)
        self.problem = None
        self.ready = threading.Event()
        self.lock = threading.Lock()
        self._taps = 0  # bubbles someone is waiting for right now
        self._counting = threading.Lock()

    def start(self, download=True):
        with self.lock:
            if self.state in ("loading", "ready"):
                return
            self.state = "loading"
            self.ready.clear()
        threading.Thread(target=self._load, args=(download,), daemon=True).start()

    def _load(self, download=True):
        try:
            _full_speed()
            self.model = self._open(download)
            self.state = "ready"
        except Exception as problem:  # not installed, or the model couldn't be downloaded
            self.problem = str(problem)
            self.state = "failed"
        self.ready.set()

    def _open(self, download):
        """From this PC without going online. It's only downloaded the first time, and never for a page of Kotatsu's."""
        from huggingface_hub import snapshot_download
        from manga_ocr import MangaOcr  # slow to import (it brings in torch), so only here
        import torch
        torch.set_num_threads(min(THREADS, os.cpu_count() or 1))
        try:
            return MangaOcr(snapshot_download(MODEL, local_files_only=True))
        except Exception:
            if not download:
                raise
        return MangaOcr()

    def _wait(self, wait, download=True):
        self.start(download)
        if not self.ready.wait(wait):
            raise RuntimeError("The manga reader is still getting ready. Try again in a moment.")
        if self.model is None:
            raise RuntimeError("The manga reader couldn't start. Run: python -m pip install manga-ocr")

    def read(self, image, wait=180):
        """The text in the picture (a bubble). Raises RuntimeError if the reader can't be used."""
        self._wait(wait)
        with self._counting:
            self._taps += 1
        try:
            with self.lock:  # one bubble at a time; the model isn't made for several at once
                text = self.model(image.convert("RGB"))
        finally:
            with self._counting:
                self._taps -= 1
        return _tidy(text)

    def _read_sure(self, images):
        """[(text, how sure the reader is, 0 to 1)] for a few bubbles of a whole page. Lets anyone who tapped a bubble go first."""
        while self._taps:
            time.sleep(0.01)
        with self.lock:
            return [(_tidy(text), sure) for text, sure in self._look(images)]

    def _look(self, images):
        """Letters may repeat here: the reader's usual ban on that can't read じゃんじゃん."""
        import torch
        from manga_ocr.ocr import post_process
        from transformers.modeling_outputs import BaseModelOutput
        ocr = self.model
        end, out = ocr.model.generation_config.eos_token_id, []
        with torch.no_grad():
            pixels = torch.stack([ocr._preprocess(image.convert("L").convert("RGB")) for image in images]).to(ocr.model.device)
            seen = ocr.model.encoder(pixels).last_hidden_state
            ids = ocr.model.generate(encoder_outputs=BaseModelOutput(last_hidden_state=seen.clone()), max_length=300, no_repeat_ngram_size=0)
            chances = ocr.model(encoder_outputs=(seen,), decoder_input_ids=ids[:, :-1]).logits.log_softmax(-1).gather(2, ids[:, 1:, None])[:, :, 0]
        for row, each in zip(ids, chances):
            ends = (row[1:] == end).nonzero()
            length = int(ends[0]) if len(ends) else len(each)  # not the mark that ends the text, nor what fills the row up
            out.append((post_process(ocr.tokenizer.decode(row[:length + 1], skip_special_tokens=True)), float(each[:max(1, length)].mean().exp())))
        return out


def _tidy(text):
    return text.translate(str.maketrans({"!": "！", "?": "？", ".": "．"})).replace("．．．", "…").strip()
