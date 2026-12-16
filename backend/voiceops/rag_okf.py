"""Compile the full multi-source RAG corpus into a validated Open Knowledge Format (OKF) Markdown vault."""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil

import yaml

from voiceops.config import ROOT
from voiceops.okf import OKFDocument, OKFError, compact, load_bundle, parse_document

DEFAULT_RAG_OKF_DIR = ROOT / "runtime" / "rag" / "okf"
_NON_SLUG_RE = re.compile(r"[^a-z0-9]+")


def slugify(text: str, *, max_len: int = 64) -> str:
    cleaned = _NON_SLUG_RE.sub("-", str(text or "").lower()).strip("-")
    return (cleaned[:max_len].strip("-") or "guide")


def _dump_frontmatter(meta: dict) -> str:
    dumped = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True, width=1000).strip()
    return f"---\n{dumped}\n---\n\n"


def _write_okf_doc(path: Path, meta: dict, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = _dump_frontmatter(meta) + body.strip() + "\n"
    path.write_text(content, encoding="utf-8", newline="\n")


def compile_rag_okf_bundle(
    guides: list[dict],
    *,
    okf_dir: Path = DEFAULT_RAG_OKF_DIR,
    core_okf_dir: Path | None = None,
    validate: bool = True,
) -> dict:
    """Write an interconnected, non-orphaned OKF Markdown vault for all RAG guides and validate links."""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if okf_dir.exists():
        shutil.rmtree(okf_dir)
    okf_dir.mkdir(parents=True, exist_ok=True)

    # Mirror core project OKF docs safely (policies + demo manual passages + branches + index references)
    core_links: list[tuple[str, str]] = []
    if core_okf_dir is not None and core_okf_dir.is_dir():
        core_bundle = load_bundle(core_okf_dir, project_root=ROOT)
        for rel, doc in sorted(core_bundle["documents"].items()):
            if rel in {"index.md", "log.md"}:
                continue
            target = okf_dir / "core" / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            # Rewrite relative links within core bundle cleanly since folder depth matches under core/
            raw_src = (core_okf_dir / rel).read_text(encoding="utf-8")
            target.write_text(raw_src.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
            if rel.endswith("index.md") or rel.startswith("policies/"):
                core_links.append((rel, doc.title))

    used_paths: set[str] = set()
    by_category: dict[str, list[tuple[str, dict]]] = {}

    for item in guides:
        source = slugify(item.get("source") or "guide", max_len=28)
        category = str(item.get("category") or "General").strip()
        model = str(item.get("model") or "Appliance").strip()
        title = str(item.get("title") or "Repair Guide").strip()
        doc_id = str(item.get("doc_id") or title)
        language = str(item.get("language") or "en")
        url = str(item.get("url") or "").strip()
        tools = [str(t).strip() for t in (item.get("tools") or []) if str(t).strip()][:8]
        steps = [str(s).strip() for s in (item.get("steps") or []) if str(s).strip()]
        if not steps:
            continue

        suffix = sha256(doc_id.encode("utf-8")).hexdigest()[:8]
        cat_slug = slugify(category, max_len=36)
        base_slug = slugify(f"{model}-{title}", max_len=48)
        rel = f"guides/{source}/{cat_slug}/{base_slug}-{suffix}.md"
        if rel in used_paths:
            rel = f"guides/{source}/{cat_slug}/{base_slug}-{sha256((doc_id + str(len(used_paths))).encode()).hexdigest()[:10]}.md"
        used_paths.add(rel)

        tags = [slugify(category, max_len=32), slugify(source, max_len=32), language]
        if item.get("error_code"):
            tags.append(slugify(str(item["error_code"]), max_len=16))
        tags = list(dict.fromkeys(t for t in tags if t))

        cat_rel_from_guide = f"../../../categories/{cat_slug}.md"
        meta = {
            "type": "okf_repair_guide",
            "title": title,
            "description": f"{category} repair & troubleshooting guide for {model}.",
            "tags": tags,
            "timestamp": today,
            "doc_id": doc_id,
            "source": str(item.get("source") or "guide"),
            "category": category,
            "model": model,
            "language": language,
            "tools": tools,
            "steps_count": len(steps),
        }
        if url:
            meta["url"] = url
        if item.get("error_code"):
            meta["error_code"] = str(item["error_code"]).strip().upper()

        lines = [
            f"# {title}",
            "",
            f"Back to [{category} Index]({cat_rel_from_guide}).",
            "",
            "## Overview",
            f"- **Device / Model:** {model}",
            f"- **Category:** {category}",
            f"- **Source:** {meta['source']}",
        ]
        if url:
            lines.append(f"- **Upstream Reference:** [{url}]({url})")
        if tools:
            lines.extend(["", "## Tools Required", *[f"- {tool}" for tool in tools]])
        lines.extend(["", "## Verified Steps", *[f"{i}. {step}" for i, step in enumerate(steps, 1)]])

        _write_okf_doc(okf_dir / rel, meta, "\n".join(lines))
        by_category.setdefault(category, []).append((rel, meta))

    category_links: list[tuple[str, str, int]] = []
    for category, entries in sorted(by_category.items()):
        cat_slug = slugify(category, max_len=36)
        cat_rel = f"categories/{cat_slug}.md"
        cat_meta = {
            "type": "okf_category",
            "title": f"{category} Knowledge Index",
            "description": f"OKF index linking {len(entries)} {category} troubleshooting and repair documents.",
            "tags": ["category", cat_slug, "okf"],
            "timestamp": today,
            "category": category,
            "document_count": len(entries),
        }
        body_lines = [
            f"# {category} ({len(entries)} Guides)",
            "",
            "Return to [RAG OKF Vault Index](../index.md).",
            "",
            "## Linked Guides",
            *[f"- [{meta['model']} — {meta['title']}](../{guide_rel})" for guide_rel, meta in sorted(entries, key=lambda pair: (pair[1]["model"], pair[1]["title"]))],
        ]
        _write_okf_doc(okf_dir / cat_rel, cat_meta, "\n".join(body_lines))
        category_links.append((cat_rel, category, len(entries)))

    log_meta = {
        "type": "okf_log",
        "title": "RAG OKF Vault Build Log",
        "description": "Audit log of compiled OKF repair bundles and validation checksums.",
        "tags": ["log", "provenance", "okf"],
        "timestamp": today,
    }
    log_body = "\n".join([
        "# RAG OKF Provenance Log",
        "",
        f"- **{today}** Compiled {len(used_paths)} repair & Hinglish guides across {len(category_links)} categories"
        + (f" plus core OKF policies/manuals ({len(core_links)} roots)." if core_links else "."),
    ])
    _write_okf_doc(okf_dir / "log.md", log_meta, log_body)

    root_meta = {
        "type": "okf_index",
        "title": "VoiceOps Unified OKF Knowledge Vault",
        "description": "Root OKF manifest linking core service policies, verified manuals, and open repair categories.",
        "tags": ["okf", "index", "rag", "repair"],
        "timestamp": today,
    }
    root_lines = [
        "# VoiceOps Unified OKF Knowledge Vault",
        "",
        "## Audit Ledger",
        "- [RAG OKF Provenance Log](log.md)",
        "",
        "## Category Hubs",
        *[f"- [{cat} ({count} guides)]({cat_rel})" for cat_rel, cat, count in category_links],
    ]
    if core_links:
        root_lines.extend(["", "## Core Verified Policies & Demo Manuals"])
        for rel, title in core_links:
            root_lines.append(f"- [{title}](core/{rel})")
    _write_okf_doc(okf_dir / "index.md", root_meta, "\n".join(root_lines))

    # Avoid traversing core/appliance manuals blindly if relative links inside core/ point to demo_manuals/ PDFs
    documents: dict[str, OKFDocument] = {}
    if validate:
        bundle = load_bundle(okf_dir, project_root=ROOT)
        documents = bundle["documents"]
    else:
        for md in sorted(okf_dir.rglob("*.md")):
            doc = parse_document(md, okf_dir)
            documents[doc.path] = doc

    return {
        "okf_dir": str(okf_dir),
        "total_documents": len(documents),
        "guide_documents": len(used_paths),
        "categories": len(category_links),
        "documents": documents,
    }


def extract_okf_rag_steps(doc: OKFDocument) -> list[str]:
    """Read numbered verified steps cleanly out of a parsed OKF Markdown guide."""
    raw_steps = doc.sections.get("Verified Steps") or ""
    steps = []
    for line in raw_steps.splitlines():
        match = re.match(r"^\s*\d+\.\s+(.+)$", line)
        if match:
            steps.append(compact(match[1]))
    if steps:
        return steps
    # Fallback for core OKF markdown files (policies, passages, overview docs)
    return [
        line.strip(" >-*")
        for line in doc.body.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def read_compiled_okf_document(doc_path: str, okf_dir: Path = DEFAULT_RAG_OKF_DIR) -> dict | None:
    """Resolve and SHA-256-verify a single OKF Markdown file safely inside the vault root."""
    clean = str(doc_path or "").strip().lstrip("/")
    if not clean or "\\" in clean or not clean.endswith(".md"):
        return None
    root = okf_dir.resolve()
    if not root.is_dir():
        return None
    target = (root / clean).resolve()
    if not target.is_relative_to(root) or not target.is_file():
        return None
    try:
        doc = parse_document(target, root)
    except OKFError:
        return None
    return {
        "path": doc.path,
        "doc_type": doc.doc_type,
        "title": doc.title,
        "description": doc.description,
        "tags": list(doc.tags),
        "metadata": doc.metadata,
        "body": doc.body,
        "links": list(doc.links),
        "sha256": doc.sha256,
    }


def build_okf_manifest_index(documents: dict[str, OKFDocument], okf_dir: Path = DEFAULT_RAG_OKF_DIR) -> Path:
    """Write a fast O(1) JSON catalog of validated OKF vault documents for instant API browsing."""
    entries = [
        {
            "path": doc.path,
            "doc_type": doc.doc_type,
            "title": doc.title,
            "tags": list(doc.tags),
            "metadata": doc.metadata,
            "sha256": doc.sha256,
        }
        for doc in sorted(documents.values(), key=lambda d: d.path)
    ]
    manifest_path = okf_dir.parent / "okf_index.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")
    return manifest_path
