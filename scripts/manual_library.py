"""Import, preview and approve a local PDF that the operator is authorized to use."""
import argparse
import json
from pathlib import Path

from voiceops.bookings import BookingStore
from voiceops.database import start_database, stop_database
from voiceops.manuals import ManualLibrary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    stage = commands.add_parser("import", help="Extract physical pages into an inactive draft")
    stage.add_argument("pdf", type=Path)
    preview = commands.add_parser("preview", help="Print the extracted pages and an editable review template")
    preview.add_argument("--output", type=Path, help="Write the review JSON to a new file")
    approve = commands.add_parser("approve", help="Activate reviewed passages and archive the previous revision")
    approve.add_argument("review_json", type=Path)
    for command in (stage, preview):
        command.add_argument("--model", required=True)
        command.add_argument("--revision", required=True)
    args = parser.parse_args()
    started = start_database()
    try:
        BookingStore().initialize()
        library = ManualLibrary()
        if args.command == "approve":
            review = json.loads(args.review_json.read_text(encoding="utf-8-sig"))
            state = library.approve(review["model_id"], review["revision"], review["passages"])
            print(f"{review['model_id']} revision {review['revision']} is {state}.")
            return
        if args.command == "import":
            details = library.stage_pdf(args.model, args.revision, args.pdf.read_bytes())
            warnings = [p["page"] for p in details["pages"] if p["warning"]]
            print(f"{details['model_id']} revision {details['revision']}: {details['state']}, {len(details['pages'])} physical pages.")
            if warnings:
                print("Unreadable physical pages:", ", ".join(map(str, warnings)))
            return
        review = library.preview(args.model, args.revision)
        if not review:
            parser.error("No imported PDF matches this model and revision.")
        review["passages"] = []
        encoded = json.dumps(review, indent=2, ensure_ascii=False)
        if args.output:
            with args.output.open("x", encoding="utf-8") as target:
                target.write(encoded + "\n")
            print(f"Saved review template to {args.output}.")
        else:
            print(encoded)
    finally:
        if started:
            stop_database()


if __name__ == "__main__":
    main()
