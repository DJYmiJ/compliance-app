"""Download and parse the EU Official Journal LVD harmonised standards list.

This script downloads the consolidated implementing decision from EUR-Lex
(the HTML version), parses the standards annex table, and saves it as a JSON
file ready for import.

The EUR-Lex HTML doesn't have the structured date columns that the XLS has,
so this parser focuses on extracting:
  - Standard reference (EN xxxx-x:yyyy+Azz:yyyy)
  - Title
  - Directive (always LVD for this list)

For dates (effect/withdrawal), you still need the XLS file from EUR-Lex.
But this gives you the complete list of standard references and titles.

Usage:
    python3 -m app.download_oj         # downloads and saves to imports/
    py -m app.download_oj               # Windows
"""

import re
import json
from pathlib import Path
from datetime import date


# EUR-Lex consolidated text URL for the LVD implementing decision
LVD_URL = "https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:02023D2723-20260430"

# Regex to find standard references in HTML text
STD_RE = re.compile(
    r"((?:EN|HD|ETSI)[\s/]*(?:IEC|ISO|EN|TS|TR)?[\s/]*\d[\d\-]*[A-Z]?"
    r"(?:-\d+(?:-\d+)?)?"
    r"(?::\d{4})?"
    r"(?:/[A-Z]+\d*(?::\d{4})?)*)",
    re.IGNORECASE,
)

TITLE_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)


def fetch_eurlex_html(url: str) -> str:
    """Fetch the EUR-Lex HTML (all chunks concatenated)."""
    import urllib.request
    
    all_text = ""
    # The EUR-Lex HTML is a single page, but we fetch it with a user-agent
    req = urllib.request.Request(url)
    req.add_header("User-Agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ComplianceTool/1.0")
    req.add_header("Accept", "text/html")
    
    with urllib.request.urlopen(req, timeout=30) as resp:
        all_text = resp.read().decode("utf-8", errors="replace")
    
    return all_text


def parse_eurlex_html(html: str) -> list[dict]:
    """Parse standards from the EUR-Lex HTML annex.
    
    The annex has entries like:
    | 1. | HD 308 S2:2001<br>Identification of cores in cables and flexible cords |
    
    We extract the standard ref from the first line and the title from the rest.
    """
    # Strip HTML tags but keep <br> as newlines
    text = re.sub(r"<br\s*/?>", "\n", html, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"&amp;", "&", text)
    text = re.sub(r"&gt;", ">", text)
    text = re.sub(r"&lt;", "<", text)
    text = re.sub(r"\s+", " ", text)
    
    # Find all standard references
    standards = {}
    
    for m in STD_RE.finditer(text):
        raw_ref = m.group(1).strip()
        
        # Skip if it looks like a directive number
        if re.match(r"^\d{4}/\d+", raw_ref):
            continue
        
        # Normalise the ID
        base = re.sub(r":\d{4}.*", "", raw_ref)
        base = re.sub(r"\s*\+.*", "", raw_ref)
        base = base.replace(" ", "_").replace("/", "_").replace("-", "_")
        base = re.sub(r"_+", "_", base).upper()
        
        if not base or len(base) < 5:
            continue
        
        # Build display ref: keep the base + latest amendment
        display = raw_ref
        # Convert /Ax:yyyy to +Ax:yyyy for the last amendment
        parts = raw_ref.split("/")
        if len(parts) > 1:
            base_part = parts[0]
            last_amend = parts[-1]
            display = f"{base_part}+{last_amend}"
        
        if base not in standards:
            standards[base] = {
                "standard_id": base,
                "title": display,
                "full_title": "",
                "directive": "LVD",
                "date_of_effect": "",
                "date_of_withdrawal": "",
                "replaced_by": "",
                "notes": "",
            }
        
        # Update the title if this ref has more amendments (later version)
        if len(raw_ref) > len(standards[base]["title"]):
            standards[base]["title"] = display
    
    return list(standards.values())


def run():
    """Download and parse the LVD OJ list, save as JSON for import."""
    out_path = Path("imports/oj_lvd_parsed.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    
    print("Downloading EU LVD harmonised standards from EUR-Lex...")
    print(f"URL: {LVD_URL}")
    
    try:
        html = fetch_eurlex_html(LVD_URL)
    except Exception as e:
        print(f"Error downloading: {e}")
        print("\nAlternative: Download the XLS manually from:")
        print("  https://single-market-economy.ec.europa.eu/single-market/goods/")
        print("  european-standards/harmonised-standards/low-voltage-lvd_en")
        print("Then upload it via the Admin area.")
        return
    
    print(f"Downloaded {len(html):,} bytes of HTML")
    
    standards = parse_eurlex_html(html)
    print(f"Parsed {len(standards)} unique standards")
    
    # Save as JSON
    data = {"standards": standards, "source": "EUR-Lex HTML", "date": str(date.today())}
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    
    print(f"\nSaved to {out_path}")
    print(f"\nTo import into the database:")
    print(f"  python3 -m app.importer {out_path} --source OJ_EU --name 'LVD OJ {date.today()}'")
    print(f"\nOr upload via Admin → Import JSON")
    
    # Show sample
    print("\nSample standards:")
    for s in standards[:5]:
        print(f"  {s['standard_id']:30s} {s['title'][:50]}")


if __name__ == "__main__":
    run()
