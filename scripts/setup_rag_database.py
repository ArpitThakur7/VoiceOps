"""Download real open repair datasets (MyFixit) + OKF bundle and build a persistent LanceDB hybrid RAG index."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import time

import httpx

from voiceops.config import ROOT
from voiceops.okf import OKF_ROOT, load_bundle
from voiceops.rag_okf import DEFAULT_RAG_OKF_DIR, build_okf_manifest_index, compile_rag_okf_bundle
from voiceops.rag_store import LanceRAGStore, RAGChunk, chunk_guide, chunk_okf_documents, export_cloud_bm25_bundle

MYFIXIT_BASE = "https://raw.githubusercontent.com/rub-ksv/MyFixit-Dataset/master/jsons"
DEFAULT_DATASETS = ("Appliance", "Household", "Electronics")
RAW_DIR = ROOT / "runtime" / "rag" / "raw"

_BENCHMARK_PROBES = [
    ("washing machine drum won't spin or door lock error", ("Washing Machine", "Washer", "Laundr"), "washer"),
    ("dishwasher not draining water pump filter", ("Dishwasher", "Aster D100", "Aster D200"), "dishwasher"),
    ("refrigerator not cooling compressor defrost", ("Refrigerator", "Freezer", "Cooling"), "fridge"),
    ("microwave turntable not spinning magnetron", ("Microwave",), "microwave"),
    ("vacuum cleaner suction power brush roller", ("Vacuum",), "vacuum"),
    ("coffee maker espresso pump descaling not heating", ("Coffee", "Espresso", "Kitchen"), "coffee"),
    ("वाशिंग मशीन स्पिन नहीं कर रही डोर लॉक दिक्कत", ("Washing Machine", "Washer", "Dryer"), "hinglish-washer"),
    ("फ्रिज ठंडा नहीं कर रहा कूलिंग कम है", ("Refrigerator", "Cooling", "Fridge"), "hinglish-fridge"),
]

_BILINGUAL_APPLIANCE_FAQS = [
    {
        "doc_id": "hinglish-faq:washer-spin",
        "category": "Washing Machine",
        "model": "Front-Load & Top-Load Washer Guide",
        "title": "Washing machine drum not spinning or door lock fault (वाशिंग मशीन स्पिन व डोर लॉक)",
        "steps": [
            "Check if the drain pump filter or coin trap at the lower front panel is blocked with lint or coins; a full drum will abort spin.",
            "Verify the door latch clicks firmly and inspect door lock switch continuity before replacing control board relays.",
            "Hinglish caller cue: अगर वाशिंग मशीन स्पिन नहीं कर रही या पानी बाहर नहीं निकल रहा, तो ड्रेन फ़िल्टर और डोर लॉक लैच पहले जांचें।",
        ],
        "tools": ["Flathead screwdriver", "Multimeter", "Towel", "Torx driver"],
        "language": "hi-en",
    },
    {
        "doc_id": "hinglish-faq:fridge-cooling",
        "category": "Refrigerator & Freezer",
        "model": "Frost-Free & Single-Door Refrigerator Guide",
        "title": "Refrigerator cooling issue, frost buildup, or fan noise (फ्रिज कूलिंग समस्या)",
        "steps": [
            "Clean dust buildup from condenser coils behind or beneath the cabinet and ensure the evaporator fan spins freely without ice obstruction.",
            "Inspect the door gasket seal all around for air leaks and test the defrost thermostat and thermistor if ice blocks freezer airflow.",
            "Hinglish caller cue: अगर फ्रिज या फ़्रीज़र ठंडा नहीं कर रहा या पीछे से ज़्यादा आवाज़ आ रही है, तो कंडेनसर कॉइल, पंखे की बर्फ़ और डोर सील जांचें।",
        ],
        "tools": ["Vacuum brush", "Multimeter", "Phillips screwdriver"],
        "language": "hi-en",
    },
    {
        "doc_id": "hinglish-faq:dishwasher-drain",
        "category": "Dishwasher",
        "model": "Residential Built-in Dishwasher Guide",
        "title": "Dishwasher standing water, leak, or drain pump jam (डिशवॉशर ड्रेन व लीक गाइड)",
        "steps": [
            "Remove lower spray arm and twist out the cylindrical sump filter to clear glass fragments or food debris from the drain impeller.",
            "Check the sink garbage-disposal knockout plug and inspect the drain hose loop beneath the counter for kinks or clogs.",
            "Hinglish caller cue: डिशवॉशर में पानी जमा है या नीचे से लीक हो रहा है तो सम्प फ़िल्टर, ड्रेन पाइप और रबर गैसकेट साफ़ करें।",
        ],
        "tools": ["Pliers", "Sponge", "Nut driver"],
        "language": "hi-en",
    },
    {
        "doc_id": "hinglish-faq:microwave-oven",
        "category": "Microwave & Oven",
        "model": "Microwave, Convection Oven & Heating Guide",
        "title": "Microwave turntable motor, keypad, and uneven oven heating (माइक्रोवेव व ओवन गाइड)",
        "steps": [
            "Inspect the coupler ring and turntable drive shaft under the glass tray; replace a cracked plastic coupler or synchronous drive motor.",
            "Never open high-voltage capacitor enclosures while energized; confirm door interlock switches and thermal cavity fuse continuity first.",
            "Hinglish caller cue: माइक्रोवेव या अवन की प्लेट नहीं घूम रही या खाना गरम नहीं हो रहा, तो ट्रे कपलर, डोर स्विच और थर्मल फ़्यूज़ जांचें।",
        ],
        "tools": ["Insulated screwdriver", "Multimeter", "Safety gloves"],
        "language": "hi-en",
    },
    {
        "doc_id": "hinglish-faq:dryer-heat",
        "category": "Dryer",
        "model": "Electric & Vented Clothes Dryer Guide",
        "title": "Dryer drum belt, rollers, and no-heat thermal fuse (ड्रायर हीटिंग व बेल्ट गाइड)",
        "steps": [
            "Clear lint from the exhaust duct and blower housing; restricted airflow frequently trips the one-shot thermal fuse.",
            "Test the high-limit thermostat, thermal cutoff, and heating element coils for continuity, and inspect the drive belt and idler pulley.",
            "Hinglish caller cue: अगर ड्रायर घूम रहा है पर कपड़े गरम या सूखे नहीं कर रहा, तो वेंट लिंट, थर्मल फ़्यूज़ और हीटिंग एलिमेंट चेक करें।",
        ],
        "tools": ["Multimeter", "Putty knife", "1/4-inch nut driver"],
        "language": "hi-en",
    },
    {
        "doc_id": "hinglish-faq:hvac-ac",
        "category": "Air & HVAC",
        "model": "Split AC, Air Conditioner & Air Purifier Guide",
        "title": "AC weak cooling, water dripping indoors, or fan failure (एसी कूलिंग व लीक गाइड)",
        "steps": [
            "Wash washable intake mesh filters and flush the indoor condensate drain line to stop water dripping from the indoor air handler.",
            "Check indoor thermistor resistance and outdoor condenser capacitor swelling if the compressor fails to kick on.",
            "Hinglish caller cue: एसी कम ठंडा कर रहा है या इनडोर यूनिट से पानी टपक रहा है, तो फ़िल्टर धोएँ और ड्रेन पाइप साफ़ करें।",
        ],
        "tools": ["Screwdriver", "Drain brush", "Capacitor discharge resistor"],
        "language": "hi-en",
    },
]


def normalize_category(raw_category: str, ancestors: list[str], title: str) -> str:
    joined = " ".join([raw_category, *ancestors, title]).lower()
    rules = (
        (("dishwasher", "aster d100", "aster d200"), "Dishwasher"),
        (("washing machine", "washer", "laundry"), "Washing Machine"),
        (("dryer", "clothes dryer"), "Dryer"),
        (("refrigerator", "fridge", "freezer", "ice maker"), "Refrigerator & Freezer"),
        (("microwave", "oven", "toaster", "range", "stove", "cooktop"), "Microwave & Oven"),
        (("vacuum", "roomba", "dyson", "floor", "shark"), "Vacuum & Floor Care"),
        (("coffee", "espresso", "kettle", "blender", "mixer", "keurig", "juicer"), "Kitchen & Coffee"),
        (("air conditioner", "humidifier", "purifier", "fan", "heater", "thermostat", "hvac"), "Air & HVAC"),
        (("speaker", "headphone", "audio", "stereo", "amplifier", "tv", "television", "remote"), "TV & Audio"),
        (("camera", "printer", "router", "monitor", "controller", "battery", "charger", "board", "power supply"), "Electronics & Power"),
    )
    for keywords, label in rules:
        if any(k in joined for k in keywords):
            return label
    if any(k in joined for k in ("appliance", "household", "iron", "lamp", "sewing", "clock", "garage")):
        return "Household Appliance"
    return "Electronics & Devices"


def download_dataset(name: str, *, refresh: bool = False) -> Path:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    target = RAW_DIR / f"{name}.json"
    if target.is_file() and target.stat().st_size > 10_000 and not refresh:
        return target
    url = f"{MYFIXIT_BASE}/{name}.json"
    print(f"Downloading {name}.json from MyFixit-Dataset...")
    with httpx.stream("GET", url, follow_redirects=True, timeout=120) as resp:
        resp.raise_for_status()
        with target.open("wb") as out:
            for chunk in resp.iter_bytes(chunk_size=1024 * 64):
                out.write(chunk)
    print(f"Saved {target.name} ({target.stat().st_size / (1024 * 1024):.2f} MB)")
    return target


def extract_myfixit_guides(path: Path, dataset_name: str, max_docs: int = 0) -> list[dict]:
    source = f"ifixit-{dataset_name.lower()}"
    guides: list[dict] = []
    docs_parsed = 0
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            title = str(item.get("Title") or "").strip()
            steps_raw = item.get("Steps") or []
            steps: list[str] = []
            for step in steps_raw:
                lines = [
                    str(part.get("Text") or "").strip()
                    for part in (step.get("Lines") or [])
                    if str(part.get("Text") or "").strip()
                ]
                joined = " ".join(lines).strip()
                if joined:
                    steps.append(joined)
            if not title or not steps:
                continue
            raw_cat = str(item.get("Category") or "Appliance")
            ancestors = [str(a) for a in (item.get("Ancestors") or []) if a]
            category = normalize_category(raw_cat, ancestors, title)
            tools = [str(t.get("Name") or "").strip() for t in (item.get("Toolbox") or []) if t.get("Name")]
            guid_id = str(item.get("Guidid") or f"{dataset_name}-{docs_parsed}")
            guides.append(
                {
                    "doc_id": f"{source}:{guid_id}",
                    "source": source,
                    "category": category,
                    "model": raw_cat,
                    "title": title,
                    "steps": steps,
                    "tools": tools,
                    "url": str(item.get("Url") or ""),
                    "language": "en",
                }
            )
            docs_parsed += 1
            if max_docs > 0 and docs_parsed >= max_docs:
                break
    return guides


def parse_myfixit_file(path: Path, dataset_name: str, max_docs: int = 0) -> list[RAGChunk]:
    chunks: list[RAGChunk] = []
    for item in extract_myfixit_guides(path, dataset_name, max_docs=max_docs):
        chunks.extend(
            chunk_guide(
                doc_id=item["doc_id"],
                source=item["source"],
                category=item["category"],
                model=item["model"],
                title=item["title"],
                steps=item["steps"],
                tools=item["tools"],
                url=item["url"],
                language=item["language"],
                steps_per_chunk=3,
                max_chars=580,
            )
        )
    return chunks


def parse_okf_bundle() -> list[RAGChunk]:
    bundle = load_bundle(OKF_ROOT)
    chunks: list[RAGChunk] = []
    for doc in bundle["documents"].values():
        meta = doc.metadata or {}
        model = str(meta.get("model_id") or doc.title)
        appliance = str(meta.get("appliance") or "").strip().title()
        category = (
            "Dishwasher"
            if appliance.lower() == "dishwasher"
            else ("OKF Service Policy" if doc.doc_type == "service_policy" else "OKF System & Logs")
        )
        lines = [line.strip(" >-*") for line in doc.body.splitlines() if line.strip() and not line.strip().startswith("#")]
        if not lines:
            lines = [doc.description]
        chunks.extend(
            chunk_guide(
                doc_id=f"okf:{doc.path}",
                source="okf",
                category=category,
                model=model,
                title=doc.title,
                steps=lines,
                tools=list(doc.tags[:4]),
                url="",
                language="en",
                steps_per_chunk=4,
                max_chars=580,
            )
        )
    return chunks


def parse_bilingual_faqs() -> list[RAGChunk]:
    chunks: list[RAGChunk] = []
    for item in _BILINGUAL_APPLIANCE_FAQS:
        chunks.extend(
            chunk_guide(
                doc_id=item["doc_id"],
                source="hinglish-faq",
                category=item["category"],
                model=item["model"],
                title=item["title"],
                steps=item["steps"],
                tools=item["tools"],
                url="",
                language=item["language"],
                steps_per_chunk=3,
                max_chars=640,
            )
        )
    return chunks


def benchmark_store(store: LanceRAGStore) -> dict:
    results = {}
    for mode in ("fts", "vector", "hybrid"):
        latencies = []
        hits_top5 = 0
        for query, expected_terms, _label in _BENCHMARK_PROBES:
            res = store.search(query, mode=mode, limit=5)
            latencies.append(res["latency_ms"])
            combined = " ".join(
                f"{hit['category']} {hit['model']} {hit['title']} {hit['text']}".lower()
                for hit in res["hits"]
            )
            if any(term.lower() in combined for term in expected_terms):
                hits_top5 += 1
        latencies_sorted = sorted(latencies)
        p95_idx = min(len(latencies_sorted) - 1, max(0, int(0.95 * len(latencies_sorted))))
        results[mode] = {
            "recall_at_5": f"{hits_top5}/{len(_BENCHMARK_PROBES)}",
            "mean_ms": round(sum(latencies) / max(1, len(latencies)), 2),
            "p95_ms": latencies_sorted[p95_idx],
        }
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--datasets", nargs="+", default=list(DEFAULT_DATASETS))
    parser.add_argument("--max-docs-per-dataset", type=int, default=0, help="0 imports all documents")
    parser.add_argument("--refresh", action="store_true", help="Re-download raw JSON files")
    parser.add_argument("--cloud-only", action="store_true", help="Build offline lightweight OKF + BM25 index without downloading datasets or LanceDB")
    parser.add_argument("--rag-dir", type=Path, default=None, help="Target RAG output root (defaults to runtime/rag)")
    parser.add_argument("--benchmark", action="store_true", help="Run retrieval latency/recall check after build")
    args = parser.parse_args()

    rag_base = args.rag_dir if args.rag_dir is not None else DEFAULT_RAG_OKF_DIR.parent
    okf_target = rag_base / "okf"

    guides: list[dict] = [{**item, "source": "hinglish-faq"} for item in _BILINGUAL_APPLIANCE_FAQS]
    if not args.cloud_only:
        for name in args.datasets:
            raw_path = download_dataset(name, refresh=args.refresh)
            guides.extend(extract_myfixit_guides(raw_path, name, max_docs=args.max_docs_per_dataset))

    print(f"Compiling and validating OKF vault for {len(guides)} guides + core OKF bundle...", flush=True)
    t_okf = time.perf_counter()
    compiled = compile_rag_okf_bundle(guides, okf_dir=okf_target, core_okf_dir=OKF_ROOT, validate=True)
    build_okf_manifest_index(compiled["documents"], okf_dir=okf_target)
    print(
        f"Validated OKF vault: {compiled['total_documents']} OKF files across {compiled['categories']} category hubs "
        f"({time.perf_counter() - t_okf:.2f}s).",
        flush=True,
    )

    all_chunks = chunk_okf_documents(compiled["documents"])
    print(f"Prepared {len(all_chunks)} OKF-verified RAG chunks across {len({c.doc_id for c in all_chunks})} documents.", flush=True)
    if args.cloud_only:
        summary = export_cloud_bm25_bundle(
            all_chunks,
            rag_dir=rag_base,
            extra_stats={
                "okf_documents_vault": compiled["total_documents"],
                "okf_categories": compiled["categories"],
            },
        )
        print(json.dumps(summary, indent=2))
        return
    store = LanceRAGStore(db_dir=rag_base / "lancedb")
    t0 = time.perf_counter()
    summary = store.ingest_chunks(
        all_chunks,
        replace=True,
        batch_size=64,
        commit_batch=2048,
        build_vector_index=True,
        extra_stats={
            "okf_documents_vault": compiled["total_documents"],
            "okf_categories": compiled["categories"],
        },
    )
    summary["wall_seconds"] = round(time.perf_counter() - t0, 2)
    print(json.dumps(summary, indent=2))
    if args.benchmark:
        bench = benchmark_store(store)
        print("Benchmark:", json.dumps(bench, indent=2))


if __name__ == "__main__":
    main()
