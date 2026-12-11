"""Open Knowledge Format (OKF) bundle validation and PostgreSQL provenance sync."""
from dataclasses import dataclass
from datetime import date, datetime
from hashlib import sha256
from pathlib import Path
import re
from uuid import NAMESPACE_URL, uuid5

from psycopg.types.json import Jsonb
import yaml

from voiceops.config import ROOT
from voiceops.manuals import _approve, _stage, compact, key

OKF_ROOT = ROOT / "knowledge"
REQUIRED_FIELDS = ("type", "title", "description", "tags", "timestamp")
LINK_RE = re.compile(r"\[[^\]]+\]\(([^)#\s]+(?:#[^)\s]*)?)\)")


class OKFError(ValueError):
    """Raised when an OKF bundle violates structure, link, or provenance rules."""


@dataclass(frozen=True)
class OKFDocument:
    """Validated Markdown + YAML frontmatter document inside an OKF bundle."""
    path: str
    doc_type: str
    title: str
    description: str
    tags: tuple[str, ...]
    metadata: dict
    body: str
    sections: dict[str, str]
    links: tuple[str, ...]
    sha256: str


def _json_safe(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, list):
        return [_json_safe(item) for item in value]
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    return value


def _split_frontmatter(raw: str, rel: str) -> tuple[dict, str]:
    normalized = raw.replace("\r\n", "\n")
    if not normalized.startswith("---\n"):
        raise OKFError(f"{rel}: missing YAML frontmatter delimiter.")
    end = normalized.find("\n---\n", 4)
    if end == -1:
        raise OKFError(f"{rel}: unterminated YAML frontmatter.")
    try:
        loaded = yaml.safe_load(normalized[4:end])
    except yaml.YAMLError as err:
        raise OKFError(f"{rel}: invalid YAML frontmatter: {err}") from err
    if not isinstance(loaded, dict):
        raise OKFError(f"{rel}: YAML frontmatter must be a mapping.")
    body = normalized[end + 5:].strip()
    if not body:
        raise OKFError(f"{rel}: document body cannot be empty.")
    return _json_safe(loaded), body


def _parse_sections(body: str) -> dict[str, str]:
    sections: dict[str, list[str]] = {}
    current = None
    for line in body.splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
            sections.setdefault(current, [])
        elif current is not None:
            sections[current].append(line)
    return {name: "\n".join(lines).strip() for name, lines in sections.items()}


def _numbered_items(text: str) -> list[str]:
    items = []
    for line in text.splitlines():
        match = re.match(r"^\s*\d+\.\s+(.+)$", line)
        if match:
            items.append(compact(match[1]))
    return items


def _passage_text(text: str) -> str:
    lines = [re.sub(r"^\s*>\s?", "", line) for line in text.splitlines()]
    return compact(" ".join(lines))


def _resolve_links(path: Path, body: str, bundle_root: Path, rel: str) -> tuple[str, ...]:
    resolved = []
    root = bundle_root.resolve()
    for target in LINK_RE.findall(body):
        if "://" in target or target.startswith("#"):
            continue
        clean = target.split("#", 1)[0]
        if not clean.endswith(".md"):
            continue
        candidate = (path.parent / clean).resolve()
        if not candidate.is_relative_to(root):
            raise OKFError(f"{rel}: link escapes OKF bundle root: {target}")
        if not candidate.is_file():
            raise OKFError(f"{rel}: broken OKF link: {target}")
        resolved.append(candidate.relative_to(root).as_posix())
    return tuple(dict.fromkeys(resolved))


def parse_document(path: Path, bundle_root: Path) -> OKFDocument:
    """Parse and validate a single OKF Markdown file."""
    root = bundle_root.resolve()
    rel = path.resolve().relative_to(root).as_posix()
    raw_bytes = path.read_bytes()
    raw = raw_bytes.decode("utf-8")
    meta, body = _split_frontmatter(raw, rel)
    for field in REQUIRED_FIELDS:
        if field not in meta or meta[field] in (None, ""):
            raise OKFError(f"{rel}: missing required OKF field '{field}'.")
    tags = meta["tags"]
    if not isinstance(tags, list) or not tags or any(not isinstance(t, str) or not t.strip() for t in tags):
        raise OKFError(f"{rel}: 'tags' must be a non-empty list of strings.")
    return OKFDocument(
        path=rel,
        doc_type=str(meta["type"]).strip(),
        title=str(meta["title"]).strip(),
        description=str(meta["description"]).strip(),
        tags=tuple(t.strip() for t in tags),
        metadata=meta,
        body=body,
        sections=_parse_sections(body),
        links=_resolve_links(path, body, bundle_root, rel),
        sha256=sha256(raw_bytes.replace(b"\r\n", b"\n")).hexdigest(),
    )


def _extract_passage(doc: OKFDocument) -> dict:
    meta = doc.metadata
    page = meta.get("page")
    section = compact(str(meta.get("section") or ""))
    if type(page) is not int or page < 1 or not section:
        raise OKFError(f"{doc.path}: manual_passage requires integer 'page' >= 1 and 'section'.")
    passage_raw = doc.sections.get("Verified Passage", "")
    steps_raw = doc.sections.get("Spoken Steps", "")
    text = _passage_text(passage_raw)
    steps = _numbered_items(steps_raw)
    if not text or not steps:
        raise OKFError(f"{doc.path}: manual_passage requires '## Verified Passage' and numbered '## Spoken Steps'.")
    hi_raw = doc.sections.get("Localized Steps (hi)", "")
    localized_hi = _numbered_items(hi_raw) if hi_raw else []
    if localized_hi and len(localized_hi) != len(steps):
        raise OKFError(f"{doc.path}: '## Localized Steps (hi)' must match '## Spoken Steps' count.")
    code = meta.get("error_code")
    return {
        "page": page, "section": section,
        "error_code": str(code).strip().upper() if code else None,
        "text": text, "steps": steps, "localized_hi": localized_hi,
        "model_id": compact(str(meta.get("model_id") or "")),
        "revision": compact(str(meta.get("revision") or "")),
        "appliance": compact(str(meta.get("appliance") or "")).lower() or None,
    }


def _extract_branch(doc: OKFDocument) -> dict:
    meta = doc.metadata
    model_id = compact(str(meta.get("model_id") or ""))
    revision = compact(str(meta.get("revision") or ""))
    prompt = compact(str(meta.get("prompt") or ""))
    groups = meta.get("match_groups")
    choices = meta.get("choices")
    if not model_id or not revision or not prompt:
        raise OKFError(f"{doc.path}: troubleshooting_branch requires model_id, revision, and prompt.")
    if not isinstance(groups, list) or not groups or any(not isinstance(g, list) or not g for g in groups):
        raise OKFError(f"{doc.path}: troubleshooting_branch requires non-empty 'match_groups'.")
    if not isinstance(choices, list) or not choices:
        raise OKFError(f"{doc.path}: troubleshooting_branch requires non-empty 'choices'.")
    normalized_choices = []
    for choice in choices:
        if not isinstance(choice, dict) or not isinstance(choice.get("aliases"), list) or not choice["aliases"]:
            raise OKFError(f"{doc.path}: each branch choice requires non-empty 'aliases'.")
        target = choice.get("target_section")
        normalized_choices.append({
            "aliases": [str(a).strip().lower() for a in choice["aliases"] if str(a).strip()],
            "target_section": compact(str(target)) if target else None,
        })
    return {
        "id": uuid5(NAMESPACE_URL, f"okf-branch:{doc.path}").hex,
        "model_id": model_id,
        "model_key": key(model_id),
        "revision": revision,
        "title": doc.title,
        "prompt": prompt,
        "prompt_hi": compact(str(meta["prompt_hi"])) if meta.get("prompt_hi") else None,
        "match_groups": [[str(term).strip().lower() for term in group] for group in groups],
        "when_none": [str(term).strip().lower() for term in (meta.get("when_none") or [])],
        "exclude_if_error_code": bool(meta.get("exclude_if_error_code", True)),
        "choices": normalized_choices,
        "source_path": doc.path,
        "sha256": doc.sha256,
    }


def load_bundle(bundle_root: Path = OKF_ROOT, project_root: Path = ROOT) -> dict:
    """Traverse and validate a full OKF knowledge directory."""
    root = bundle_root.resolve()
    index_path = root / "index.md"
    log_path = root / "log.md"
    if not index_path.is_file() or not log_path.is_file():
        raise OKFError("OKF bundle requires root index.md and log.md files.")
    documents: dict[str, OKFDocument] = {}
    queue = ["index.md"]
    while queue:
        rel = queue.pop(0)
        if rel in documents:
            continue
        doc = parse_document(root / rel, root)
        documents[rel] = doc
        queue.extend(link for link in doc.links if link not in documents)
    on_disk = {p.resolve().relative_to(root).as_posix() for p in root.rglob("*.md")}
    orphans = sorted(on_disk - set(documents))
    if orphans:
        raise OKFError(f"Unlinked OKF files not reachable from index.md: {', '.join(orphans)}")
    manuals = []
    branches = []
    policies = []
    for doc in documents.values():
        if doc.doc_type == "appliance_manual":
            meta = doc.metadata
            model_id = compact(str(meta.get("model_id") or ""))
            revision = compact(str(meta.get("revision") or ""))
            appliance = compact(str(meta.get("appliance") or "")).lower()
            pdf_rel = str(meta.get("pdf") or "").strip()
            if not model_id or not revision or not appliance or not pdf_rel:
                raise OKFError(f"{doc.path}: appliance_manual requires model_id, appliance, revision, and pdf.")
            pdf_path = (project_root / pdf_rel).resolve()
            if not pdf_path.is_relative_to(project_root.resolve()) or not pdf_path.is_file():
                raise OKFError(f"{doc.path}: referenced PDF not found inside project: {pdf_rel}")
            passages = []
            for link in doc.links:
                child = documents[link]
                if child.doc_type == "manual_passage":
                    parsed = _extract_passage(child)
                    if parsed["model_id"] != model_id or parsed["revision"] != revision:
                        raise OKFError(f"{child.path}: model_id/revision does not match {doc.path}.")
                    passages.append(parsed)
                elif child.doc_type == "troubleshooting_branch":
                    branch = _extract_branch(child)
                    if branch["model_key"] != key(model_id) or branch["revision"] != revision:
                        raise OKFError(f"{child.path}: model_id/revision does not match {doc.path}.")
                    branches.append(branch)
            if not passages:
                raise OKFError(f"{doc.path}: appliance_manual must link at least one manual_passage.")
            manuals.append({
                "model_id": model_id, "model_key": key(model_id), "appliance": appliance,
                "revision": revision, "pdf_path": pdf_path, "passages": passages,
            })
        elif doc.doc_type == "service_policy":
            policies.append(doc)
    return {"documents": documents, "manuals": manuals, "branches": branches, "policies": policies}


def initialize_okf(conn):
    """Apply schema migration 10 for OKF documents, declarative branches, and step localizations."""
    if conn.execute("SELECT 1 FROM schema_migrations WHERE version=10").fetchone():
        return
    conn.execute("""
        ALTER TABLE manual_revisions ADD COLUMN IF NOT EXISTS appliance text;
        CREATE TABLE okf_documents (
            path text PRIMARY KEY, doc_type text NOT NULL, title text NOT NULL,
            tags text[] NOT NULL, metadata jsonb NOT NULL, body text NOT NULL,
            sha256 text NOT NULL, updated_at timestamptz NOT NULL DEFAULT clock_timestamp());
        CREATE TABLE manual_branches (
            id text PRIMARY KEY, model_key text NOT NULL, revision text NOT NULL,
            title text NOT NULL, prompt text NOT NULL, prompt_hi text,
            match_groups jsonb NOT NULL, when_none text[] NOT NULL,
            exclude_if_error_code boolean NOT NULL DEFAULT true,
            choices jsonb NOT NULL, source_path text NOT NULL, sha256 text NOT NULL);
        CREATE INDEX manual_branches_model ON manual_branches(model_key, revision);
        CREATE TABLE manual_step_translations (
            step_id text NOT NULL, language text NOT NULL, text text NOT NULL,
            PRIMARY KEY(step_id, language));
        INSERT INTO schema_migrations(version) VALUES (10);
    """)


def sync_okf_bundle(conn, bundle_root: Path = OKF_ROOT, project_root: Path = ROOT) -> dict:
    """Validate an OKF knowledge bundle and sync manuals, branches, and translations."""
    bundle = load_bundle(bundle_root, project_root)
    active_passages_by_rev: dict[tuple[str, str], dict[str, str]] = {}
    for manual in bundle["manuals"]:
        pdf_bytes = manual["pdf_path"].read_bytes()
        _stage(conn, manual["model_id"], manual["revision"], pdf_bytes)
        passages_payload = [
            {k: p[k] for k in ("page", "section", "error_code", "text", "steps")}
            for p in manual["passages"]
        ]
        _approve(conn, manual["model_id"], manual["revision"], passages_payload)
        conn.execute(
            "UPDATE manual_revisions SET appliance=%s WHERE model_key=%s AND (revision=%s OR appliance IS NULL)",
            (manual["appliance"], manual["model_key"], manual["revision"]),
        )
        rev_row = conn.execute(
            "SELECT id FROM manual_revisions WHERE model_key=%s AND revision=%s",
            (manual["model_key"], manual["revision"]),
        ).fetchone()
        passage_rows = conn.execute(
            "SELECT passage_id, page, section, steps FROM manual_passages WHERE revision_id=%s",
            (rev_row["id"],),
        ).fetchall()
        section_map = {row["section"]: row["passage_id"] for row in passage_rows}
        active_passages_by_rev[(manual["model_key"], manual["revision"])] = section_map
        by_key = {(row["page"], row["section"]): row for row in passage_rows}
        for spec in manual["passages"]:
            if not spec["localized_hi"]:
                continue
            stored = by_key[(spec["page"], spec["section"])]
            for step_obj, translated in zip(stored["steps"], spec["localized_hi"]):
                conn.execute(
                    """INSERT INTO manual_step_translations(step_id, language, text) VALUES (%s, 'hi', %s)
                       ON CONFLICT (step_id, language) DO UPDATE SET text=excluded.text""",
                    (step_obj["id"], translated),
                )
    synced_branch_ids = []
    for branch in bundle["branches"]:
        sections = active_passages_by_rev.get((branch["model_key"], branch["revision"]), {})
        resolved_choices = []
        for choice in branch["choices"]:
            target_section = choice["target_section"]
            if target_section is None:
                passage_id = None
            else:
                passage_id = sections.get(target_section)
                if not passage_id:
                    raise OKFError(
                        f"{branch['source_path']}: target_section '{target_section}' not found in "
                        f"{branch['model_id']} rev {branch['revision']}."
                    )
            resolved_choices.append({"aliases": choice["aliases"], "passage_id": passage_id})
        synced_branch_ids.append(branch["id"])
        conn.execute(
            """INSERT INTO manual_branches
               (id, model_key, revision, title, prompt, prompt_hi, match_groups, when_none,
                exclude_if_error_code, choices, source_path, sha256)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (id) DO UPDATE SET
                 model_key=excluded.model_key, revision=excluded.revision, title=excluded.title,
                 prompt=excluded.prompt, prompt_hi=excluded.prompt_hi, match_groups=excluded.match_groups,
                 when_none=excluded.when_none, exclude_if_error_code=excluded.exclude_if_error_code,
                 choices=excluded.choices, source_path=excluded.source_path, sha256=excluded.sha256""",
            (branch["id"], branch["model_key"], branch["revision"], branch["title"], branch["prompt"],
             branch["prompt_hi"], Jsonb(branch["match_groups"]), branch["when_none"],
             branch["exclude_if_error_code"], Jsonb(resolved_choices), branch["source_path"], branch["sha256"]),
        )
    if synced_branch_ids:
        conn.execute("DELETE FROM manual_branches WHERE NOT (id = ANY(%s))", (synced_branch_ids,))
    else:
        conn.execute("DELETE FROM manual_branches")
    doc_paths = list(bundle["documents"])
    for rel, doc in bundle["documents"].items():
        conn.execute(
            """INSERT INTO okf_documents(path, doc_type, title, tags, metadata, body, sha256, updated_at)
               VALUES (%s,%s,%s,%s,%s,%s,%s,clock_timestamp())
               ON CONFLICT (path) DO UPDATE SET
                 doc_type=excluded.doc_type, title=excluded.title, tags=excluded.tags,
                 metadata=excluded.metadata, body=excluded.body, sha256=excluded.sha256,
                 updated_at=clock_timestamp()""",
            (rel, doc.doc_type, doc.title, list(doc.tags), Jsonb(doc.metadata), doc.body, doc.sha256),
        )
    conn.execute("DELETE FROM okf_documents WHERE NOT (path = ANY(%s))", (doc_paths,))
    return {
        "documents": len(doc_paths),
        "manuals": len(bundle["manuals"]),
        "branches": len(bundle["branches"]),
        "policies": len(bundle["policies"]),
    }
