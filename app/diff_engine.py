"""Standards change-detection engine.

When a new Official Journal / designated standards list is uploaded, this module
compares it against the current database to identify:

  - NEW: standards not previously in the database
  - UPDATED: standards where the version/dates have changed
  - WITHDRAWN: standards that now have a new/earlier withdrawal date
  - UNCHANGED: standards with no changes

This turns a 700-standard review into a focused look at what actually changed.
"""

import re
from sqlalchemy.orm import Session
from . import dbmodels


def _canonical_id(sid: str) -> str:
    """Reduce a standard ID to its canonical form for fuzzy matching.
    
    EN_IEC_62368_1, EN_62368_1 -> EN62368_1
    EN_IEC_60335_1, EN_60335_1 -> EN60335_1
    """
    s = sid.upper().replace("IEC", "").replace("ISO", "")
    s = re.sub(r"_+", "_", s)
    return s


def find_existing_standard(db: Session, sid: str) -> dbmodels.Standard | None:
    """Find an existing standard by exact ID or fuzzy (IEC/ISO-agnostic) match."""
    # Exact match first
    std = db.get(dbmodels.Standard, sid)
    if std:
        return std
    
    # Fuzzy: try matching with/without IEC/ISO prefix
    canonical = _canonical_id(sid)
    all_stds = db.query(dbmodels.Standard).all()
    for s in all_stds:
        if _canonical_id(s.id) == canonical:
            return s
    
    return None


def compute_diff(db: Session, new_rows: list[dict]) -> dict:
    """Compare newly-parsed rows against the current database.

    Uses fuzzy ID matching so EN 62368-1 matches EN_IEC_62368_1.
    """
    existing = {s.id: s for s in db.query(dbmodels.Standard).all()}
    existing_canonical = {}
    for s in existing.values():
        existing_canonical[_canonical_id(s.id)] = s

    result = {
        "new": [],
        "version_changed": [],
        "newly_withdrawn": [],
        "date_changed": [],
        "unchanged_count": 0,
        "summary": {},
        "removed": [],
    }

    new_canonical_map = {}  # canonical -> new_entry

    for new_entry in new_rows:
        std_id = new_entry["standard_id"]
        canon = _canonical_id(std_id)
        new_canonical_map[canon] = new_entry

        old = existing.get(std_id) or existing_canonical.get(canon)

        if old is None:
            result["new"].append({
                "standard_id": std_id,
                "title": new_entry.get("title", std_id),
                "full_title": new_entry.get("full_title", ""),
                "date_of_effect": new_entry.get("date_of_effect", ""),
                "date_of_withdrawal": new_entry.get("date_of_withdrawal", ""),
                "directive": new_entry.get("directive", ""),
            })
            continue

        changes = []

        old_title = old.title or ""
        new_title = new_entry.get("title", "")
        if old_title and new_title and old_title != new_title:
            changes.append("version")

        old_wd = old.date_of_withdrawal or ""
        new_wd = new_entry.get("date_of_withdrawal", "")
        if new_wd and not old_wd:
            result["newly_withdrawn"].append({
                "standard_id": std_id,
                "title": new_title or old_title,
                "full_title": new_entry.get("full_title", old.full_title or ""),
                "old_title": old_title,
                "new_title": new_title,
                "date_of_withdrawal": new_wd,
                "replaced_by": new_entry.get("replaced_by", ""),
            })
            continue

        old_eff = old.date_of_effect or ""
        new_eff = new_entry.get("date_of_effect", "")
        if old_eff != new_eff:
            changes.append("effect_date")

        if old_wd != new_wd and new_wd:
            changes.append("withdrawal_date")

        if changes:
            result["version_changed"].append({
                "standard_id": std_id,
                "title": new_title or old_title,
                "full_title": new_entry.get("full_title", old.full_title or ""),
                "old_title": old_title,
                "new_title": new_title,
                "old_effect": old_eff,
                "new_effect": new_eff,
                "old_withdrawal": old_wd,
                "new_withdrawal": new_wd,
                "changes": changes,
            })
        else:
            result["unchanged_count"] += 1

    # Standards in DB but not in new file
    for std_id, old_std in existing.items():
        if old_std.source != "OJ_upload":
            continue
        canon = _canonical_id(std_id)
        if canon not in new_canonical_map:
            result["removed"].append({
                "standard_id": std_id,
                "title": old_std.title or std_id,
            })

    result["summary"] = {
        "new": len(result["new"]),
        "version_changed": len(result["version_changed"]),
        "newly_withdrawn": len(result["newly_withdrawn"]),
        "removed": len(result["removed"]),
        "unchanged": result["unchanged_count"],
        "total_in_file": len(new_rows),
        "total_in_db": len(existing),
    }

    return result
