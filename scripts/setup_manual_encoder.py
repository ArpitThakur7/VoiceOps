"""Fetch the optional CPU encoders for local English and multilingual hybrid manual retrieval."""
import argparse

from setup_models import ROOT, download

REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
BASE = f"https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/{REVISION}"
FILES = {
    "onnx/model.onnx": "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452",
    "tokenizer.json": "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037",
}

MULTI_REVISION = "761b726dd34fb83930e26aab4e9ac3899aa1fa78"
MULTI_BASE = f"https://huggingface.co/Xenova/multilingual-e5-small/resolve/{MULTI_REVISION}"
MULTI_FILES = {
    "onnx/model_quantized.onnx": "f80102d3f2a1229f387d3c81909990d8945513e347b0eab049f7de3c6f98c193",
    "tokenizer.json": "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--english-only", action="store_true")
    args = parser.parse_args()
    for name, digest in FILES.items():
        download(f"{BASE}/{name}", ROOT / "models" / "manual-minilm" / name, digest)
    if not args.english_only:
        for name, digest in MULTI_FILES.items():
            download(f"{MULTI_BASE}/{name}", ROOT / "models" / "manual-multilingual-e5" / name, digest)
