"""Parse a EUR-Lex LVD harmonised standards annex (HTML or text) into importable rows.

Usage:

    python3 -m app.parse_oj path/to/annex.html --source OJ_EU --name "LVD 2025-07"

The EUR-Lex implementing decision (EU) 2023/2723 (and amendments) lists every
harmonised LVD standard with its edition number. This parser extracts:

    EN <number>:<year>  <title>

and classifies each as a Part 1 or Part 2 standard, then imports them using
the existing importer logic (inheriting tests from the nearest Part 1).

How to get the source text:
    1. Go to: https://eur-lex.europa.eu/eli/dec_impl/2023/2723/oj
    2. Download the HTML version of the consolidated text (link: "HTML English")
    3. Save it and run this parser on it.

Each amendment (2024/1198, 2024/2764, 2025/1457, 2025/1488) should be parsed
too — they add/remove/restrict standards. The importer upserts by standard_id
so re-imports are safe.
"""

import argparse
import re
import sys
from pathlib import Path

# Recognise standard reference patterns: EN, EN IEC, EN ISO, HD, etc.
STANDARD_RE = re.compile(
    r"(HD\s+\d[\d\-]*S?\d*|EN\s+(?:IEC\s+|ISO\s+)?\d[\d\-]*):?(\d{4})"
    r"(?:/[A-Z]+\d*(?::\d{4})?)?",
    re.IGNORECASE,
)


def parse_text(text: str) -> list[dict]:
    """Extract standard references from EUR-Lex HTML/text.

    Returns rows: {standard_id, directive, title, full_title, scope, inherits_from}
    """
    # Strip HTML tags if present
    text = re.sub(r"<[^>]+>", " ", text)
    # Normalise whitespace
    text = re.sub(r"\s+", " ", text)

    rows = []
    seen = set()

    for match in STANDARD_RE.finditer(text):
        ref = match.group(0).strip()
        # Normalise into an ID we can use
        base = re.sub(r":\d{4}.*", "", ref)  # drop edition/amendment
        base = re.sub(r"\s+", "_", base.strip())  # EN 60335-1 -> EN_60335-1

        std_id = base.upper()

        if std_id in seen:
            continue
        seen.add(std_id)

        # Extract surrounding text as the title/scope (up to next standard ref)
        start = match.end()
        # Find next standard reference or paragraph end
        rest = text[start:start + 400]
        next_ref = STANDARD_RE.search(rest)
        title_text = rest[: next_ref.start() if next_ref else 200].strip().rstrip("-").strip()
        # Clean up
        title_text = re.sub(r"^\s*[-–—]\s*", "", title_text)
        if len(title_text) < 10:
            title_text = ref

        # Determine if Part 2 (inherits Part 1)
        is_part2 = bool(re.search(r"-\s*2[-_]", ref))
        inherits = None
        if is_part2:
            # Derive Part 1: EN 60335-2-9 -> EN 60335-1
            p1 = re.sub(r"-\s*2[-_]\d+", "-1", ref)
            p1 = re.sub(r":\d{4}.*", "", p1)
            inherits = re.sub(r"\s+", "_", p1.strip()).upper()

        rows.append({
            "standard_id": std_id,
            "directive": "LVD",
            "title": ref.split(":")[0].strip(),
            "full_title": title_text[:300],
            "scope": title_text[:300],
            "inherits_from": inherits,
        })

    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description="Parse a EUR-Lex LVD standards annex.")
    parser.add_argument("file", help="Path to the EUR-Lex HTML or text file")
    parser.add_argument("--source", default="OJ_EU", help="Source tag")
    parser.add_argument("--name", default=None, help="Revision name")
    parser.add_argument("--out", default=None, help="Write parsed CSV instead of importing")
    args = parser.parse_args(argv)

    path = Path(args.file)
    if not path.exists():
        print(f"ERROR: file not found: {path}", file=sys.stderr)
        sys.exit(1)

    text = path.read_text(encoding="utf-8", errors="replace")
    rows = parse_text(text)

    if not rows:
        print("No standards found in the file. Check the format.")
        sys.exit(1)

    if args.out:
        import csv
        out = Path(args.out)
        with out.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=["standard_id", "directive", "title", "full_title", "scope", "inherits_from"])
            w.writeheader()
            w.writerows(rows)
        print(f"Wrote {len(rows)} standards to {out}")
        return

    # Import into the DB
    from .database import SessionLocal, init_db
    from .importer import import_rows
    import datetime

    init_db()
    name = args.name or f"{args.source} parse {datetime.date.today()}"
    db = SessionLocal()
    try:
        n = import_rows(rows, args.source, name, db)
        print(f"Imported {n} standards from {path.name} (source={args.source}).")
    finally:
        db.close()


if __name__ == "__main__":
    main()
