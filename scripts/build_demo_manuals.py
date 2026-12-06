"""Rebuild the two project-authored fixture PDFs without a PDF writing dependency."""
import json
from pathlib import Path
import textwrap

ROOT = Path(__file__).resolve().parents[1]


def render_pdf(model_id, revision, passages):
    def escape(text):
        return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    pages = [[(22, f"{model_id} dishwasher"), (14, "Operator-reviewed demo manual"),
              (12, f"Revision {revision}"), (12, "Fictional appliance. Project-authored examples for VoiceOps.")]]
    for passage in passages:
        while len(pages) < passage["page"]:
            pages.append([])
        page = pages[passage["page"] - 1]
        if not page:
            page.append((12, f"{model_id}   /   revision {revision}   /   page {passage['page']}"))
        page.append((20, passage["section"]))
        page.extend((12, line) for line in textwrap.wrap(passage["text"], width=76))

    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for page in pages:
        ref = len(objects) + 1
        kids.append(f"{ref} 0 R")
        lines = ["BT", "55 748 Td"]
        for size, text in page:
            lines.extend([f"/F1 {size} Tf", f"({escape(text)}) Tj", "0 -30 Td"])
        stream = ("\n".join(lines) + "\nET\n").encode("ascii")
        objects.extend([f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents {ref+1} 0 R >>".encode(),
                        f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"endstream"])
    objects[1] = f"<< /Type /Pages /Count {len(pages)} /Kids [{' '.join(kids)}] >>".encode()
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for i, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(f"{i} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(pdf)
    pdf.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode())
    pdf.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(pdf)


if __name__ == "__main__":
    for manifest in sorted((ROOT / "demo_manuals").glob("*.json")):
        spec = json.loads(manifest.read_text(encoding="utf-8"))
        manifest.with_suffix(".pdf").write_bytes(render_pdf(**spec))
