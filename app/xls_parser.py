"""Parse an Official Journal / designated-standards XLS/XLSX/ODS file.

Two-step process:
  1. preview_columns() — load the file, detect headers, return column info
  2. parse_with_mapping() — parse using the user's explicit column mapping

Handles BOTH standard numbering schemes:
  - IEC/CENELEC: EN IEC 62368-1:2018+A15:2021 (dash-separated, colon-year)
  - ETSI:        EN 302 885 V2.1.1 (space-separated, V-version)
"""

import re
from pathlib import Path
from datetime import datetime


# === Standard reference regexes ===
# Two different patterns for the two standard families:

# IEC/CENELEC format: EN [IEC/ISO] NNNN-N:YYYY/A1:YYYY
IEC_REF_RE = re.compile(
    r"((?:EN|HD)[\s/]*(?:IEC|ISO|EN|TS|TR)?[\s/]*\d[\d\-]*[A-Z]?"
    r"(?:-\d+(?:-\d+)?)?"
    r"(?:\s*\+\s*[A-Z]\d+(?::\d{4})?)*"
    r"(?::\d{4}(?:/[A-Z]+\d*(?::\d{4})?)?)?)",
    re.IGNORECASE,
)

# ETSI format: EN NNN NNN-N VV.V.V (e.g., EN 302 885 V2.1.1, EN 301 489-1 V2.2.3)
ETSI_REF_RE = re.compile(
    r"((?:ETSI\s+EN|EN)\s+(\d{3})\s+(\d{3,4})(-\d+)?(?:\s+V\d+\.\d+\.\d+)?)",
    re.IGNORECASE,
)

# Combined: try IEC first, then ETSI
STANDARD_REF_FIND_RE = IEC_REF_RE

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$|^\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}$")
OJ_REF_RE = re.compile(r"^(?:OJ\s|O\.J\.\s|\(EU\)\s|\(EC\)\s|S\.?I\.?\s|2014/|2011/|2012/)", re.IGNORECASE)
DIRECTIVE_RE = re.compile(r"^(?:\(?(?:EU|EC)\)?\s*\d{4}/\d+|S\.?I\.?\s*\d{4})", re.IGNORECASE)


# Map legislation references to directive IDs
DIRECTIVE_MAP = {
    "2014/35/EU": "LVD", "2014/30/EU": "EMC", "2014/53/EU": "RED",
    "2011/65/EU": "ROHS", "2006/42/EC": "MACHINERY", "2023/1230": "MACHINERY",
    "2012/19/EU": "WEEE", "2023/988": "GPSR", "2001/95/EC": "GPSR",
    # ATEX
    "2014/34/EU": "ATEX", "SI 2016/1107": "ATEX", "S.I. 2016 NO. 1107": "ATEX", "2016/1107": "ATEX",
    # TOYS
    "2009/48/EC": "TOYS", "SI 2011/1881": "TOYS", "S.I. 2011 NO. 1881": "TOYS", "2011/1881": "TOYS",
    # PPE
    "2016/425": "PPE", "SI 2018/390": "PPE", "S.I. 2018 NO. 390": "PPE", "2018/390": "PPE",
    # BATTERY
    "2023/1542": "BATTERY", "SI 2008/2164": "BATTERY", "2008/2164": "BATTERY",
    # PACKAGING
    "2025/40": "PACKAGING",
    # ECODESIGN
    "2024/1781": "ECODESIGN", "SI 2010/2617": "ECODESIGN", "2010/2617": "ECODESIGN",
    # CYBER
    "2024/2847": "CYBER",
    # AI ACT
    "2024/1689": "AI_ACT",
    "SI 2016/1101": "LVD", "S.I. 2016 NO. 1101": "LVD",
    "SI 2016/1091": "EMC", "S.I. 2016 NO. 1091": "EMC",
    "SI 2017/1206": "RED", "SI 2012/3032": "ROHS",
    "SI 2008/1597": "MACHINERY", "SI 2013/3113": "WEEE", "SI 2005/1803": "GPSR",
    "2016/1101": "LVD", "2016/1091": "EMC", "2017/1206": "RED",
    "2012/3032": "ROHS", "2008/1597": "MACHINERY",
    "2013/3113": "WEEE", "2005/1803": "GPSR",
}


def _map_directive(raw_directive: str) -> str:
    if not raw_directive:
        return ""
    s = str(raw_directive).strip().upper()
    if s in DIRECTIVE_MAP:
        return DIRECTIVE_MAP[s]
    for key, val in DIRECTIVE_MAP.items():
        if key.upper() == s:
            return val
    for key, val in DIRECTIVE_MAP.items():
        if key.upper() in s:
            return val
    if "ATEX" in s or "EXPLOSIV" in s: return "ATEX"
    if "TOY" in s: return "TOYS"
    if "PPE" in s or "PROTECTIV" in s: return "PPE"
    if "BATTER" in s: return "BATTERY"
    if "PACKAG" in s or "PPWR" in s: return "PACKAGING"
    if "ECODESIGN" in s or "ESPR" in s: return "ECODESIGN"
    if "CYBER" in s or "CRA" in s: return "CYBER"
    if "AI ACT" in s or "ARTIFICIAL INTELLIGENCE" in s: return "AI_ACT"
    if "LOW VOLTAGE" in s or "LVD" in s: return "LVD"
    if "EMC" in s or "ELECTROMAGNETIC" in s: return "EMC"
    if "RADIO" in s or "RED" in s: return "RED"
    if "ROHS" in s or "HAZARDOUS SUBSTANCES" in s: return "ROHS"
    if "MACHINER" in s: return "MACHINERY"
    if "WEEE" in s or "WASTE ELECTRICAL" in s: return "WEEE"
    if "GPSR" in s or "GENERAL PRODUCT SAFETY" in s: return "GPSR"
    return s


FIELDS = [
    ("standard_ref", "Standard reference number"),
    ("title", "Title of the standard"),
    ("date_effect", "Date of start of presumption of conformity"),
    ("date_withdrawal", "Date of withdrawal (end of presumption of conformity)"),
    ("directive", "Legislation / Directive reference"),
    ("replaced_by", "Replaced by / successor"),
    ("notes", "Notes / restriction"),
]


def _looks_like_ref_line(line: str) -> bool:
    """Check if a line looks like a standard reference (IEC or ETSI format)."""
    s = line.strip()
    if not s:
        return False
    if DIRECTIVE_RE.match(s):
        return False
    return bool(IEC_REF_RE.match(s) or ETSI_REF_RE.match(s))


def _build_display_ref(raw_lines: list[str]) -> str:
    """Build a display reference from multiple OJ lines.
    
    Handles both IEC format (EN 60335-1:2012+A15:2021) and
    ETSI format (EN 302 885 V2.1.1).
    """
    ref_lines = []
    for line in raw_lines:
        line = line.strip().rstrip(",").strip()
        if not line:
            continue
        if _looks_like_ref_line(line):
            ref_lines.append(line)
    
    if not ref_lines:
        return ""
    
    last_line = ref_lines[-1]
    display = last_line
    
    # IEC format: EN 60335-1:2012/A15:2021 -> EN 60335-1:2012+A15:2021
    m = re.match(
        r'^((?:EN|HD)[\s/]*(?:IEC|ISO|EN|TS|TR)?[\s/]*\d[\d\-]*[A-Z]?'
        r'(?:-\d+(?:-\d+)?)?'
        r':\d{4})'
        r'(.*)$',
        display, re.IGNORECASE
    )
    if m:
        base = m.group(1).strip()
        suffix = m.group(2).strip()
        if suffix:
            suffix = suffix.replace("/", "+")
            display = f"{base}{suffix}"
        return display
    
    # ETSI format: already has V-version, keep as-is
    return display


def _extract_standard_refs(text: str) -> list[tuple[str, str, str]]:
    """Find standard references in text (handles both IEC and ETSI formats).
    
    Returns list of (normalised_id, display_ref, latest_raw) tuples.
    """
    s = str(text or "").strip()
    if not s or DIRECTIVE_RE.match(s):
        return []
    
    raw_lines = re.split(r'[\n\r]+', s)
    raw_lines = [l.strip().rstrip(",").strip() for l in raw_lines if l.strip()]
    if not raw_lines:
        return []
    
    display_ref = _build_display_ref(raw_lines)
    
    # Try to find a ref from the ref-like lines
    for line in raw_lines:
        line = line.strip().rstrip(",").strip()
        if not line:
            continue
        
        # Try ETSI format first (EN 302 885 V2.1.1)
        etsi_match = ETSI_REF_RE.match(line)
        if etsi_match:
            full_ref = etsi_match.group(1).strip()
            # Normalise: EN 302 885 -> EN_302_885, keep V version in display
            # The ID should be EN_301_489_1 (without V version)
            base_parts = re.match(r'((?:ETSI\s+)?EN)\s+(\d{3})\s+(\d{3,4})(-\d+)?', full_ref, re.IGNORECASE)
            if base_parts:
                prefix = "EN"  # strip ETSI prefix for ID consistency
                num1 = base_parts.group(2)
                num2 = base_parts.group(3)
                part = base_parts.group(4) or ""
                norm_id = f"{prefix}_{num1}_{num2}{part}".replace("-", "_").upper()
                norm_id = re.sub(r'_+', '_', norm_id)
                return [(norm_id, display_ref or full_ref, full_ref)]
        
        # Try IEC format (EN IEC 62368-1:2018)
        iec_match = IEC_REF_RE.match(line)
        if iec_match:
            full_ref = iec_match.group(1).strip()
            # Normalise: EN IEC 62368-1:2018 -> EN_IEC_62368_1
            norm_id = _normalise_ref(full_ref)
            if norm_id:
                return [(norm_id, display_ref or full_ref, full_ref)]
    
    return []


def _looks_like_date(val) -> bool:
    if isinstance(val, datetime):
        return True
    s = str(val or "").strip()
    return bool(s and DATE_RE.match(s))


def _parse_date(val) -> str:
    if val is None or val == "":
        return ""
    if isinstance(val, datetime):
        return val.strftime("%Y-%m-%d")
    s = str(val).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d.%m.%Y", "%d-%m-%Y",
                "%Y/%m/%d", "%d/%m/%y", "%m/%d/%Y"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return s


def _normalise_ref(ref: str) -> str:
    s = ref.strip()
    # Remove edition/version suffixes
    s = re.sub(r":\d{4}.*", "", s)    # IEC :2018/A1:2023
    s = re.sub(r"\s+V\d+\.\d+\.\d+.*", "", s)  # ETSI V2.1.1
    s = re.sub(r"\s*\+.*", "", s)     # +A1 amendments
    s = s.replace(" ", "_").replace("/", "_").replace("-", "_")
    s = re.sub(r'_+', '_', s)
    return s.upper()


def _load_rows(path: Path):
    suffix = path.suffix.lower()
    if suffix == ".ods":
        try:
            from odf.opendocument import load as ods_load
            from odf.table import TableRow, TableCell
        except ImportError:
            raise ValueError("ODS format requires 'odfpy'. Install: pip install odfpy")
        doc = ods_load(str(path))
        rows_out = []
        for row in doc.spreadsheet.getElementsByType(TableRow):
            cells = []
            for cell in row.getElementsByType(TableCell):
                repeat = int(cell.getAttribute("numbercolumnsrepeated") or "1")
                val = ""
                if cell.childNodes:
                    val = "".join(str(n) for n in cell.childNodes if str(n).strip())
                for _ in range(min(repeat, 20)):
                    cells.append(val)
            rows_out.append(cells)
        return rows_out

    import openpyxl
    wb = openpyxl.load_workbook(str(path), data_only=True, read_only=True)
    ws = wb.active
    rows_out = [list(row) for row in ws.iter_rows(values_only=True)]
    wb.close()
    return rows_out


def _guess_columns(headers: list[str], sample_rows: list[list]) -> dict:
    guesses = {}

    for i, h in enumerate(headers):
        h_lower = (h or "").strip().lower()

        if any(kw in h_lower for kw in ["withdrawal", "end of presumption", "cessation",
                                         "end of legal effect", "date of end"]):
            if "with restriction" not in h_lower and "date_withdrawal" not in guesses:
                guesses["date_withdrawal"] = i
            continue

        if any(kw in h_lower for kw in ["start of presumption", "date of effect",
                                         "date of designation", "date of start",
                                         "date of publication", "start of legal effect"]):
            if "restriction" not in h_lower and "date_effect" not in guesses:
                guesses["date_effect"] = i
            continue

        if any(kw in h_lower for kw in ["reference number", "reference of the standard",
                                         "reference of harmonised", "designation of",
                                         "standard reference", "reference and title"]):
            guesses["standard_ref"] = i
            if "and title" in h_lower or "title" in h_lower:
                guesses["title"] = i
            continue

        if "title" in h_lower and "standard" in h_lower:
            if "title" not in guesses:
                guesses["title"] = i
            continue
        if h_lower.strip() == "title":
            if "title" not in guesses:
                guesses["title"] = i
            continue

        if any(kw in h_lower for kw in ["legislation", "directive"]):
            guesses["directive"] = i
            continue

        if any(kw in h_lower for kw in ["replaced by", "superseded"]):
            guesses["replaced_by"] = i
            continue

    if "standard_ref" not in guesses:
        best_col = -1
        best_score = 0
        for i in range(len(headers)):
            score = 0
            for row in sample_rows[:100]:
                if i < len(row):
                    s = str(row[i] or "").strip()
                    if s and (IEC_REF_RE.search(s) or ETSI_REF_RE.search(s)):
                        score += 1
            if score > best_score:
                best_score = score
                best_col = i
        if best_col >= 0:
            guesses["standard_ref"] = best_col

    return guesses


def preview_columns(path: str | Path) -> dict:
    path = Path(path)
    all_rows = _load_rows(path)
    if not all_rows:
        raise ValueError("The file appears to be empty.")

    header_row_idx = 0
    for i, row in enumerate(all_rows[:10]):
        non_empty = sum(1 for c in row if str(c or "").strip())
        if non_empty >= 2:
            header_row_idx = i
            break

    headers = [str(c or "").strip() for c in all_rows[header_row_idx]]
    sample = all_rows[header_row_idx + 1: header_row_idx + 11]
    guesses = _guess_columns(headers, sample)

    columns = []
    for i, h in enumerate(headers):
        samples = []
        for row in sample:
            if i < len(row):
                val = str(row[i] or "").strip()
                if val:
                    samples.append(val[:80])
        columns.append({"index": i, "header": h or f"(Column {i})", "samples": samples[:5]})

    return {"headers": headers, "columns": columns, "guesses": guesses,
            "num_rows": len(all_rows) - header_row_idx - 1, "header_row_idx": header_row_idx}


def parse_with_mapping(path: str | Path, mapping: dict, header_row_idx: int = 0) -> list[dict]:
    path = Path(path)
    all_rows = _load_rows(path)
    if not all_rows:
        return []

    data_rows = all_rows[header_row_idx + 1:]
    ref_col = mapping.get("standard_ref")
    title_col = mapping.get("title")
    eff_col = mapping.get("date_effect")
    wd_col = mapping.get("date_withdrawal")
    dir_col = mapping.get("directive")
    repl_col = mapping.get("replaced_by")

    best_entries = {}

    for row in data_rows:
        if not row:
            continue

        search_text = ""
        if ref_col is not None and ref_col < len(row):
            search_text = str(row[ref_col] or "")
        if not search_text.strip() and title_col is not None and title_col < len(row):
            search_text = str(row[title_col] or "")

        refs = _extract_standard_refs(search_text)
        if not refs:
            continue

        num_lines = len([l for l in re.split(r'[\n\r]+', search_text) if l.strip()])

        title_text = ""
        if title_col is not None and title_col < len(row):
            title_text = str(row[title_col] or "").strip()
        elif ref_col is not None and ref_col < len(row):
            title_text = str(row[ref_col] or "").strip()

        eff_date = ""
        if eff_col is not None and eff_col < len(row) and _looks_like_date(row[eff_col]):
            eff_date = _parse_date(row[eff_col])

        wd_date = ""
        if wd_col is not None and wd_col < len(row) and _looks_like_date(row[wd_col]):
            wd_date = _parse_date(row[wd_col])

        directive = ""
        if dir_col is not None and dir_col < len(row):
            d = str(row[dir_col] or "").strip()
            if d:
                directive = _map_directive(d)

        replaced_by_id = ""
        if repl_col is not None and repl_col < len(row):
            rb = str(row[repl_col] or "").strip()
            refs_rb = _extract_standard_refs(rb)
            if refs_rb:
                replaced_by_id = refs_rb[0][0]

        for std_id, display_ref, raw_ref in refs:
            descriptive_title = ""
            if title_text and title_text != search_text:
                descriptive_title = title_text
            elif title_text:
                desc_lines = []
                for line in re.split(r'[\n\r]+', title_text):
                    line = line.strip()
                    if not line:
                        continue
                    if _looks_like_ref_line(line):
                        continue
                    desc_lines.append(line)
                descriptive_title = " ".join(desc_lines) if desc_lines else ""

            entry = {
                "standard_id": std_id,
                "title": display_ref or raw_ref,
                "full_title": descriptive_title or "",
                "directive": directive,
                "date_of_effect": eff_date,
                "date_of_withdrawal": wd_date,
                "replaced_by": replaced_by_id,
                "notes": "",
            }
            if std_id not in best_entries or num_lines > best_entries[std_id][1]:
                best_entries[std_id] = (entry, num_lines)

    return [v[0] for v in best_entries.values()]
