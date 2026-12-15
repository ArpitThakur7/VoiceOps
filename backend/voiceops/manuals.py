"""Versioned, operator-reviewed local evidence for appliance support."""
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
import json
import re
from uuid import NAMESPACE_URL, uuid5

from psycopg.types.json import Jsonb
from pypdf import PdfReader

from voiceops.config import ROOT
from voiceops.database import connect

DEMO_MANUALS = ROOT / "demo_manuals"
SOURCE = """p.passage_id, r.model_id, r.revision, r.sha256, p.page, p.section,
            p.text, p.error_code, p.steps"""
JOIN = "manual_passages p JOIN manual_revisions r ON p.revision_id=r.id"
NUMBERS = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "zero ten twenty thirty forty fifty sixty seventy eighty ninety".split()
# These frequent caller words are context rather than evidence of a particular fault.
FILLER = set("""a an the is on off this that my its i me our you what why how which can
could should has have had do does did please says shows show model dishwasher manual
machine appliance question problem help about error code for to be am are was do of
it at in as there any if with and or just need like when will not stop see would
something make now display panel screen button cycle mode settings e ast er aster""".split())


def compact(text):
    return " ".join(text.split())


def key(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _number_words(number):
    if number < 20:
        return NUMBERS[number]
    if number < 100:
        return (TENS[number // 10] + " " + (NUMBERS[number % 10] if number % 10 else "")).strip()
    if number < 1000:
        return (NUMBERS[number // 100] + " hundred " + (_number_words(number % 100) if number % 100 else "")).strip()
    return " ".join(NUMBERS[int(d)] for d in str(number))


@lru_cache(maxsize=128)
def _model_pattern(model):
    # Match complete model identifiers and their spoken suffix when uniquely identifiable.
    words = re.findall(r"[a-z]+|\d+", model.lower())
    if not words:
        raise ValueError("Model needs a letter or number.")
    parts = []
    for word in words:
        if word.isdigit():
            digits = " ".join(NUMBERS[int(d)] for d in word)
            spoken = [word, digits, digits.replace("zero", "oh")]
            if len(word) <= 6 and not word.startswith("0"):
                spoken.append(_number_words(int(word)))
            parts.append("(?:" + "|".join(re.escape(t).replace(r"\ ", r"[\s-]*") for t in spoken) + ")")
        else:
            parts.append({"d": "(?:d|dee)", "b": "(?:b|bee)", "c": "(?:c|see)"}.get(word, re.escape(word)))
    sep = r"[\s-]*"
    # D100 by itself is an identifiable suffix. A bare 100 or a brand is ambiguous.
    if len(parts) > 2 and words[-1].isdigit() and words[-2].isalpha():
        prefix = "(?:" + sep.join(parts[:-2]) + sep + ")?"
        pattern = prefix + sep.join(parts[-2:])
    else:
        pattern = sep.join(parts)
    return re.compile(r"\b" + pattern + r"\b", re.I)


_SPOKEN_NUMBERS = {_number_words(i): str(i) for i in range(100)}
_SPOKEN_NUMBERS.update({" ".join([NUMBERS[i], NUMBERS[j]]): f"{i}{j}" for i in range(10) for j in range(10)})
_SPOKEN_NUMBERS.update({"oh " + NUMBERS[i]: "0" + str(i) for i in range(10)})
_SPOKEN = "|".join(re.escape(n) for n in sorted(_SPOKEN_NUMBERS, key=len, reverse=True))
_CODE = re.compile(r"\b([efhiuc])[\s-]*(\d{1,4})\b", re.I)
_SPOKEN_CODE = re.compile(r"\b([efhiuc]|ee|eff)\s+(" + _SPOKEN + r")\b", re.I)


def extract_code(text):
    text = compact(text.lower().replace("-", " "))
    match = _CODE.search(text)
    if match:
        return match[1].upper() + match[2]
    match = _SPOKEN_CODE.search(text)
    if match:
        prefix = {"ee": "E", "eff": "F"}.get(match[1], match[1].upper())
        return prefix + _SPOKEN_NUMBERS[match[2]]
    match = re.search(r"\b(?:error|code)\s+([a-z]{1,4})\s*(\d{1,4})\b", text)
    return (match[1] + match[2]).upper() if match else None


def _pages(pdf_bytes):
    reader = PdfReader(BytesIO(pdf_bytes))
    pages = []
    for page_no, page in enumerate(reader.pages, 1):
        text = page.extract_text(extraction_mode="layout").strip()
        pages.append({"page": page_no, "text": text,
                      "warning": None if compact(text) else "No readable text; OCR or a text-based PDF is required."})
    if not pages:
        raise ValueError("PDF has no physical pages.")
    return pages


def _labels(model, revision):
    model, revision = compact(model), compact(revision)
    if not key(model) or not revision:
        raise ValueError("A model identifier and revision are required.")
    return model, revision


def _stage(conn, model, revision, pdf_bytes):
    model, revision = _labels(model, revision)
    checksum = sha256(pdf_bytes).hexdigest()
    model_key = key(model)
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 7))", (model_key,))
    row = conn.execute("""SELECT id, model_id, revision, sha256, state, pages FROM manual_revisions
                          WHERE model_key=%s AND revision=%s""", (model_key, revision)).fetchone()
    if row:
        if row["sha256"] != checksum:
            raise ValueError("Different PDF bytes already use this model and revision. Supply a new revision.")
        return row
    return conn.execute("""INSERT INTO manual_revisions(model_key,model_id,revision,sha256,pdf,pages)
                           VALUES (%s,%s,%s,%s,%s,%s) RETURNING id, model_id, revision, sha256, state, pages""",
                        (model_key, model, revision, checksum, pdf_bytes, Jsonb(_pages(pdf_bytes)))).fetchone()


def _review(row, passages):
    if not isinstance(passages, list) or not passages:
        raise ValueError("Approval needs at least one reviewed passage.")
    seen = set()
    result = []
    for passage in passages:
        page = passage["page"]
        if type(page) is not int or not 1 <= page <= len(row["pages"]):
            raise ValueError("Passage requires a valid physical page number.")
        section, text = compact(passage["section"]), compact(passage["text"])
        steps = passage.get("steps")
        evidence = row["pages"][page - 1]
        if not section or not text or evidence["warning"] or text not in compact(evidence["text"]):
            raise ValueError(f"Page {page}: the reviewed text must quote one contiguous passage on a readable page.")
        if not isinstance(steps, list) or not steps:
            raise ValueError(f"Page {page}: supply at least one reviewed spoken step.")
        steps = [compact(step) for step in steps]
        if any(not step or step not in text for step in steps) or len(steps) != len(set(steps)):
            raise ValueError(f"Page {page}: each step must be a distinct verbatim excerpt of the passage.")
        code = passage.get("error_code")
        if code:
            code = compact(code).upper()
            if not re.fullmatch(r"[A-Z]{1,4}\d{1,4}", code) or not re.search(r"\b" + code + r"\b", text, re.I):
                raise ValueError(f"Page {page}: the error code must appear in the reviewed passage.")
        context = [row["model_id"], row["revision"], row["sha256"], page, section, text]
        passage_id = uuid5(NAMESPACE_URL, json.dumps(context, ensure_ascii=False)).hex
        if passage_id in seen:
            raise ValueError("Duplicate reviewed passage.")
        seen.add(passage_id)
        result.append({"passage_id": passage_id, "page": page, "section": section, "text": text,
                       "error_code": code or None,
                       "steps": [{"id": f"{passage_id}.{i}", "text": step} for i, step in enumerate(steps, 1)]})
    return result


def _approve(conn, model, revision, passages):
    model_key = key(model)
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 7))", (model_key,))
    row = conn.execute("SELECT id,model_id,revision,sha256,state,pages FROM manual_revisions WHERE model_key=%s AND revision=%s FOR UPDATE",
                       (model_key, revision)).fetchone()
    if not row:
        raise ValueError("Import this model and revision before approving it.")
    reviewed = _review(row, passages)
    digest = sha256(json.dumps(reviewed, sort_keys=True).encode()).hexdigest()
    if row["state"] != "draft":
        saved = conn.execute("SELECT review_hash FROM manual_revisions WHERE id=%s", (row["id"],)).fetchone()["review_hash"]
        if saved != digest:
            raise ValueError("Approved evidence is immutable. Submit changes under a new revision.")
        return row["state"]
    for item in reviewed:
        conn.execute("""INSERT INTO manual_passages(passage_id,revision_id,page,section,text,error_code,steps)
                        VALUES (%s,%s,%s,%s,%s,%s,%s)""", (item["passage_id"], row["id"], item["page"],
                     item["section"], item["text"], item["error_code"], Jsonb(item["steps"])))
    conn.execute("UPDATE manual_revisions SET state='archived' WHERE model_key=%s AND state='active'", (model_key,))
    conn.execute("UPDATE manual_revisions SET state='active',review_hash=%s WHERE id=%s", (digest, row["id"]))
    return "active"


@lru_cache(maxsize=1)
def _demo_fixtures():
    return [(json.loads(p.read_text(encoding="utf-8")), p.with_suffix(".pdf").read_bytes())
            for p in sorted(DEMO_MANUALS.glob("*.json"))]


def initialize_manuals(conn):
    # The booking migration chain already holds the transaction-scoped migration lock.
    if conn.execute("SELECT 1 FROM schema_migrations WHERE version=7").fetchone():
        return
    conn.execute("""
        CREATE TABLE manual_revisions (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, model_key text NOT NULL,
            model_id text NOT NULL, revision text NOT NULL, sha256 text NOT NULL, pdf bytea NOT NULL,
            pages jsonb NOT NULL, state text NOT NULL DEFAULT 'draft' CHECK(state IN ('draft','active','archived')),
            review_hash text, UNIQUE(model_key,revision));
        CREATE UNIQUE INDEX manual_active_revision ON manual_revisions(model_key) WHERE state='active';
        CREATE TABLE manual_passages (
            passage_id text PRIMARY KEY, revision_id bigint NOT NULL REFERENCES manual_revisions(id),
            page integer NOT NULL CHECK(page>0), section text NOT NULL, text text NOT NULL,
            error_code text, steps jsonb NOT NULL,
            terms tsvector GENERATED ALWAYS AS (
                setweight(to_tsvector('english',section),'A') || setweight(to_tsvector('english',text),'B')
            ) STORED);
        CREATE INDEX manual_passages_revision ON manual_passages(revision_id,error_code);
        CREATE INDEX manual_passages_fts ON manual_passages USING GIN(terms);
    """)
    fixtures = _demo_fixtures()
    if not fixtures:
        raise RuntimeError("Missing project-authored demo manuals.")
    for spec, pdf in fixtures:
        _stage(conn, spec["model_id"], spec["revision"], pdf)
        _approve(conn, spec["model_id"], spec["revision"], spec["passages"])
    conn.execute("INSERT INTO schema_migrations(version) VALUES (7)")


def upgrade_demo_display_manual(conn):
    if conn.execute("SELECT 1 FROM schema_migrations WHERE version=9").fetchone():
        return
    model = "Aster D100"
    model_key = key(model)
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 7))", (model_key,))
    active = conn.execute("""SELECT revision,sha256 FROM manual_revisions
        WHERE model_key=%s AND state='active'""", (model_key,)).fetchone()
    original = sha256((DEMO_MANUALS / "aster-d100.pdf").read_bytes()).hexdigest()
    existing = conn.execute("SELECT 1 FROM manual_revisions WHERE model_key=%s AND revision='1.1'",
                            (model_key,)).fetchone()
    if active and active["revision"] == "1.0" and active["sha256"] == original and not existing:
        manifest = DEMO_MANUALS / "revisions/aster-d100-1.1.json"
        spec = json.loads(manifest.read_text(encoding="utf-8"))
        _stage(conn, model, spec["revision"], manifest.with_suffix(".pdf").read_bytes())
        _approve(conn, model, spec["revision"], spec["passages"])
    conn.execute("INSERT INTO schema_migrations(version) VALUES (9)")


class ManualLibrary:
    def __init__(self, connect=connect):
        self.connect = connect

    def stage_pdf(self, model_id, revision, pdf_bytes):
        with self.connect() as conn:
            return _stage(conn, model_id, revision, pdf_bytes)

    def preview(self, model_id, revision):
        with self.connect() as conn:
            return conn.execute("""SELECT model_id,revision,sha256,state,pages FROM manual_revisions
                                   WHERE model_key=%s AND revision=%s""", (key(model_id), revision)).fetchone()

    def approve(self, model_id, revision, passages):
        with self.connect() as conn:
            return _approve(conn, model_id, revision, passages)

    def models(self):
        with self.connect() as conn:
            return [row["model_id"] for row in conn.execute(
                "SELECT model_id FROM manual_revisions WHERE state='active' ORDER BY model_key")]

    def model_appliance(self, model_id):
        with self.connect() as conn:
            row = conn.execute(
                "SELECT appliance FROM manual_revisions WHERE model_key=%s AND state='active'",
                (key(model_id),),
            ).fetchone()
            return row["appliance"] if row else None

    def matching_branch(self, model_id, question):
        with self.connect() as conn:
            rows = conn.execute(
                """SELECT b.prompt, b.prompt_hi, b.match_groups, b.when_none,
                          b.exclude_if_error_code, b.choices
                   FROM manual_branches b
                   JOIN manual_revisions r ON r.model_key=b.model_key AND r.revision=b.revision
                   WHERE b.model_key=%s AND r.state='active'
                   ORDER BY b.source_path""",
                (key(model_id),),
            ).fetchall()
        has_code = bool(extract_code(question))
        for row in rows:
            if row["exclude_if_error_code"] and has_code:
                continue
            if not all(any(re.search(r"\b" + re.escape(t) + r"\b", question, re.I) for t in group)
                       for group in row["match_groups"]):
                continue
            if any(re.search(r"\b" + re.escape(t) + r"\b", question, re.I) for t in row["when_none"]):
                continue
            return {"prompt": row["prompt"], "prompt_hi": row["prompt_hi"], "choices": row["choices"]}
        return None

    def step_translations(self, passage_id, language="hi"):
        with self.connect() as conn:
            passage = conn.execute("SELECT steps FROM manual_passages WHERE passage_id=%s", (passage_id,)).fetchone()
            if not passage:
                return {}
            step_map = {step["id"]: step["text"] for step in passage["steps"]}
            rows = conn.execute(
                "SELECT step_id, text FROM manual_step_translations WHERE step_id = ANY(%s) AND language=%s",
                (list(step_map), language),
            ).fetchall()
            return {step_map[row["step_id"]]: row["text"] for row in rows if row["step_id"] in step_map}

    def okf_documents(self):
        with self.connect() as conn:
            return conn.execute(
                "SELECT path, doc_type, title, tags, metadata, sha256, updated_at FROM okf_documents ORDER BY path"
            ).fetchall()

    def okf_document(self, path):
        with self.connect() as conn:
            return conn.execute(
                "SELECT path, doc_type, title, tags, metadata, body, sha256, updated_at FROM okf_documents WHERE path=%s",
                (path,),
            ).fetchone()

    def resolve_models(self, utterance):
        matches = []
        for model in self.models():
            for hit in _model_pattern(model).finditer(utterance):
                # Bare suffixes are useful in speech. An explicit unfamiliar brand
                # immediately before a suffix must never resolve to our model.
                before = re.search(r"([a-z0-9\u0900-\u097F]+)\s+$", utterance[:hit.start()].casefold())
                first_word = re.match(r"[a-z0-9]+", model.lower()).group()
                alias_only = not hit.group().lower().startswith(first_word)
                context = FILLER | {
                    "actually", "sorry", "mean", "called", "instead", "and", "or", "number", "no", "wrong", "new", "it's",
                    "mera", "meri", "mere", "aapka", "humara", "yeh", "ye", "woh", "iska",
                    "मेरा", "मेरी", "मेरे", "यह", "वह", "इसका", "मॉडल", "नंबर", "डिशवॉशर", "मशीन", "उपकरण",
                }
                if alias_only and before and before[1] not in context and not extract_code(before[1]):
                    continue
                matches.append(model)
                break
        return matches

    def active_passages(self, model_id):
        with self.connect() as conn:
            return conn.execute(f"""SELECT {SOURCE} FROM {JOIN}
                                  WHERE r.model_key=%s AND r.state='active' ORDER BY p.page,p.passage_id""",
                                (key(model_id),)).fetchall()

    def passage(self, passage_id):
        with self.connect() as conn:
            return conn.execute(f"SELECT {SOURCE} FROM {JOIN} WHERE p.passage_id=%s", (passage_id,)).fetchone()

    def pdf(self, passage_id):
        with self.connect() as conn:
            row = conn.execute(f"SELECT r.pdf FROM {JOIN} WHERE p.passage_id=%s", (passage_id,)).fetchone()
            return bytes(row["pdf"]) if row else None

    def search_manual(self, model_id, question, error_code=None):
        models = self.resolve_models(model_id or "")
        if len(models) != 1:
            return {"status": "clarify", "sources": []}
        model = models[0]
        question = _model_pattern(model).sub(" ", question)
        code = (extract_code(error_code) or compact(error_code).upper()) if error_code else extract_code(question)
        with self.connect() as conn:
            base = f"SELECT {SOURCE} FROM {JOIN} WHERE r.model_key=%s AND r.state='active'"
            if code:
                rows = conn.execute(base + " AND p.error_code=%s ORDER BY p.page,p.passage_id LIMIT 3",
                                    (key(model), code)).fetchall()
            else:
                words = [w for w in re.findall(r"[a-z]+", question.lower()) if w not in FILLER and len(w) > 1]
                rows = []
                if words:
                    query = " | ".join(dict.fromkeys(words))
                    rows = conn.execute(base + """ AND p.terms @@ to_tsquery('english',%s)
                                        ORDER BY ts_rank_cd(p.terms,to_tsquery('english',%s)) DESC,
                                                 p.page,p.passage_id LIMIT 3""", (key(model), query, query)).fetchall()
        return {"status": "found" if rows else "unsupported", "sources": rows}
