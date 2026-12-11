# Voice-guided manual support

Say “My dishwasher is an Aster D100. It shows E24.” Open the citation in the transcript to read the reviewed passage or open its physical PDF page. During the reply, say “Actually, my model is Aster D200.” The D100 manual describes a delay timer. The D200 manual describes a rinse aid reminder. Both appliances are fictional.

Say “That worked,” “I tried it but it did not work,” or “Skip that step.” VoiceOps offers one reviewed step at a time. A request for a person transfers the troubleshooting context to the operator inbox. Replay keeps the passage ID, model, page, document checksum, revision, and selected step for each cited reply.

## Import a manual

From the VoiceOps directory, use a local PDF you have permission to use. Keep source documents and review files for third-party manuals outside Git. The example uses the included fictional manual under a new review revision.

```powershell
.\.venv\Scripts\python.exe scripts\manual_library.py import demo_manuals\aster-d100.pdf --model "Aster D100" --revision "review-2"
.\.venv\Scripts\python.exe scripts\manual_library.py preview --model "Aster D100" --revision "review-2" --output runtime\review-2.json
```

Inspect the extracted physical pages. Populate the empty `passages` array with the page, section, contiguous quoted text, optional error code and ordered verbatim steps. See [the D100 review](../demo_manuals/aster-d100.json) for a complete example. Keep table rows and numbered procedures together. Scans with empty text need a readable source or OCR before those pages can be reviewed.

```powershell
.\.venv\Scripts\python.exe scripts\manual_library.py approve runtime\review-2.json
```

Approval activates the entire review for the model. Previous citations still resolve to the original PDF. A change to the approved steps or PDF needs a new revision. Restarting VoiceOps preserves imported manuals.

## Author and sync in Open Knowledge Format (OKF)

VoiceOps also stores reviewed manuals, clarification branches, Hindi step localizations, and demo service policies in a Git-native Open Knowledge Format bundle under [`knowledge/`](../knowledge/index.md):

- `knowledge/index.md` and `knowledge/log.md` track the bundle manifest and dated change history.
- `knowledge/policies/diagnostic-visit.md` defines the demo service policy and localized wording.
- `knowledge/appliances/<model>/index.md` links `manual_passage` Markdown files (`## Verified Passage`, `## Spoken Steps`, optional `## Localized Steps (hi)`) and declarative `troubleshooting_branch` rules (`match_groups`, `when_none`, `prompt`, `prompt_hi`, `choices`).

Validate or sync an OKF directory into PostgreSQL using the same PDF excerpt and SHA-256 verification gates:

```powershell
.\.venv\Scripts\python.exe scripts\manual_library.py validate-okf
.\.venv\Scripts\python.exe scripts\manual_library.py sync-okf
```

Database initialization syncs `knowledge/` automatically on startup without overwriting immutable approved revisions.

## Measure retrieval

The frozen suite covers exact codes, paraphrases, ambiguous models, unsupported questions and revision changes. It creates an isolated database schema. To compare the optional local CPU encoder with PostgreSQL full-text retrieval, run the following after setup.

```powershell
.\.venv\Scripts\python.exe scripts\setup_manual_encoder.py
.\.venv\Scripts\python.exe scripts\evaluate_manuals.py --hybrid
```

The encoder download is needed once for the comparison. The normal studio uses PostgreSQL. On the 40-query fixture it passed 39 cases and found the correct passage in the top three for 23 of 24 answerable questions. The hybrid passed 40 cases. It gained one paraphrase, below the two-case threshold for adoption. Both returned zero wrong-model, stale or unapproved passages. [Per-query measurements](../evaluations/manual-results-v1.json)

With the local studio running and idle, run `scripts/evaluate_manual_calls.py` with the project Python to exercise eight synthetic calls. The runner writes per-call evidence under `runtime/manual-audio`. Its lookup-interruption case deliberately holds the demo manual table briefly to reproduce the race.
