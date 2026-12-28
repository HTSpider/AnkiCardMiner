"""manga-ocr: reads Japanese in a speech bubble (up-and-down or across, with furigana). Loaded once, in the background."""
import threading
import time

MODEL = "kha-white/manga-ocr-base"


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

    def _read_sure(self, image):
        """(text, how sure the reader is, 0 to 1), for one bubble of a whole page. Lets anyone who tapped a bubble go first."""
        while self._taps:
            time.sleep(0.01)
        with self.lock:
            text, sure = self._look(image)
        return _tidy(text), sure

    def _look(self, image):
        """Letters may repeat here: the reader's usual ban on that can't read じゃんじゃん."""
        import torch
        from manga_ocr.ocr import post_process
        ocr = self.model
        with torch.no_grad():
            pixels = ocr._preprocess(image.convert("L").convert("RGB"))[None].to(ocr.model.device)
            ids = ocr.model.generate(pixels, max_length=300, no_repeat_ngram_size=0)
            chances = ocr.model(pixel_values=pixels, decoder_input_ids=ids[:, :-1]).logits.log_softmax(-1)[0]
            each = chances.gather(1, ids[0, 1:, None])[:, 0]
            each = each[:-1] if len(each) > 1 else each  # not the mark that ends the text
            return post_process(ocr.tokenizer.decode(ids[0], skip_special_tokens=True)), float(each.mean().exp())


def _tidy(text):
    return text.translate(str.maketrans({"!": "！", "?": "？", ".": "．"})).replace("．．．", "…").strip()
