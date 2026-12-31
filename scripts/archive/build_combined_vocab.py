import sys
import json
import sqlite3
from pathlib import Path

def load_cfg():
    cfg_file = sys.argv[1] if len(sys.argv) > 1 else "config.json"
    return json.loads(Path(cfg_file).read_text(encoding="utf-8"))

def main():
    cfg = load_cfg()
    paths = cfg["paths"]
    flt = cfg["sqlite_filter"]

    off_db = json.loads(Path(paths["games_db"]).read_text(encoding="utf-8"))
    official_defs = set()
    for g in off_db.values():
        for d in g.get("inventory", {}).get("definitions", []):
            if not d.get("hidden"):
                disp = d.get("displayName") or d.get("name")
                if disp:
                    official_defs.add(disp)

    conn = sqlite3.connect(paths["community_sqlite"])
    kinds = flt["allowed_kinds"]
    placeholders = ",".join("?" for _ in kinds)
    rows = conn.execute(
        f"SELECT DISTINCT name FROM inventory_items WHERE kind IN ({placeholders})",
        kinds
    ).fetchall()

    min_len = flt["min_name_len"]
    ign_pref = tuple(flt["ignore_prefixes"])
    ign_exact = set(flt["ignore_exact"])

    comm_defs = set()
    for (name,) in rows:
        if len(name) < min_len:
            continue
        if name in ign_exact or any(name.startswith(pr) for pr in ign_pref):
            continue
        comm_defs.add(name)

    combined = {
        "official_definitions": sorted(official_defs),
        "community_items": sorted(comm_defs),
        "all_allowed": sorted(official_defs | comm_defs)
    }
    out_p = Path(paths["combined_defs"])
    out_p.write_text(json.dumps(combined, ensure_ascii=False, indent=2), encoding="utf-8")
    print(flt["msg_built"].format(
        out=out_p,
        off=len(official_defs),
        comm=len(comm_defs),
        tot=len(combined["all_allowed"])
    ))

if __name__ == "__main__":
    main()
