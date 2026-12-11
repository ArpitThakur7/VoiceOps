"""Pronounce Latin-script product names and Hindi words in a single Kokoro reply."""
import re

from kokoro_onnx.tokenizer import Tokenizer


class HindiEnglishTokenizer(Tokenizer):
    def phonemize(self, text, lang="en-us", norm=True):
        if lang != "hi":
            return super().phonemize(text, lang, norm)
        # Keep adjacent English words together, including model numbers and times.
        parts = re.split(r"([A-Za-z][A-Za-z0-9]*(?:[ \-]+[A-Za-z0-9]+)*)", text)
        phonemes = []
        for index, part in enumerate(parts):
            if part.strip():
                phonemes.append(super().phonemize(part, "en-us" if index % 2 else "hi", norm))
        return " ".join(phonemes)
