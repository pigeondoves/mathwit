import re
import sys
import json
import sqlite3
from pathlib import Path

def load_cfg():
    cfg_file = sys.argv.pop(1) if len(sys.argv) > 1 else "config.json"
    return json.loads(Path(cfg_file).read_text(encoding="utf-8"))

def calc_post_checksum(s, vp):
    fnv = vp.get("fnv1a")
    cleaned = re.sub(vp.get("author_strip_re"), "", (s or "").strip(), flags=re.I)
    cleaned = re.sub(r"\s+", " ", cleaned).strip().lower()
    cleaned = re.sub(vp.get("strip_non_alnum_re"), "", cleaned)
    canon = cleaned[:vp.get("match_key_len")]
    if not canon:
        return ""
    h = fnv.get("offset_basis")
    for ch in canon:
        h ^= ord(ch)
        h = (h * fnv.get("prime")) & fnv.get("mask32")
    return f"{h:08x}"

def main():
    cfg = load_cfg()
    paths = cfg.get("paths")
    sym = cfg.get("symbolic")
    tiers = cfg.get("catalog_tiers")
    ood_tok = sym.get("ood_token")
    noise_tok = sym.get("noise_token")
    sig_re = cfg.get("nlp").get("clean_signature_re")

    posts = json.loads(Path(paths.get("posts")).read_text(encoding="utf-8"))
    ptypes = json.loads(Path(paths.get("post_types")).read_text(encoding="utf-8"))
    rm_list = json.loads(Path(paths.get("symbolic_json")).read_text(encoding="utf-8"))
    roadmap = dict((r.get("index"), r) for r in rm_list)
    ut_list = json.loads(Path(paths.get("uncovered_json")).read_text(encoding="utf-8"))
    unc_theories = dict((r.get("index"), r) for r in ut_list)

    specs_p = Path(paths.get("uncovered_specs"))
    specs = json.loads(specs_p.read_text(encoding="utf-8"))

    cat1_set = set(tiers.get("cat_1_core_ids"))
    cat3_set = set(tiers.get("cat_3_beyond_ids"))
    cat3_dom_override = {}
    for dom_name, id_list in tiers.get("cat3_domain_map", {}).items():
        for pid_int in id_list:
            cat3_dom_override.update({pid_int: dom_name})
    supp_map = tiers.get("supplemental_projects_map", {})

    for pid_str, sp in specs.items():
        pid_int = int(pid_str)
        if pid_int in cat3_set:
            sp.update({"tier": "CAT_3_BEYOND_MATHLIB"})
        elif pid_int in cat1_set:
            sp.update({"tier": "CAT_1_LEAN_CORE"})
        else:
            sp.update({"tier": "CAT_2_IN_MATHLIB"})
    specs_p.write_text(json.dumps(specs, ensure_ascii=False, indent=2), encoding="utf-8")

    conn = sqlite3.connect(paths.get("unified_sqlite"))
    conn.executescript("""
        DROP TABLE IF EXISTS posts_catalog;
        CREATE TABLE posts_catalog (
            post_id INTEGER PRIMARY KEY,
            date TEXT NOT NULL,
            category TEXT NOT NULL,
            theory_domain TEXT NOT NULL,
            truth_status TEXT NOT NULL,
            lean_spec TEXT NOT NULL,
            missing_mathlib TEXT NOT NULL,
            supplemental_projects TEXT NOT NULL,
            preview TEXT NOT NULL
        );
    """)

    for p in posts:
        if not p.get("has_text"):
            continue
        pid = p.get("index")
        pid_str = str(pid)
        req = ptypes.get(pid_str, list((ood_tok,)))
        clean_txt = re.sub(sig_re, "", p.get("text").strip()).replace("\n", " ").strip()

        if noise_tok in req:
            cat = "NOISE"
            domain = "NONE"
            status = ""
            lean = ""
            missing = ""
            supp_proj = ""
        else:
            rm = roadmap.get(pid, {})
            ut = unc_theories.get(pid, {})
            sp = specs.get(pid_str, {})
            has_ood = ood_tok in req
            has_comm = bool(rm.get("community_quests"))

            if not has_ood or has_comm:
                cat = "CAT_0_GAMES"
            elif pid in cat3_set:
                cat = "CAT_3_BEYOND_MATHLIB"
            elif pid in cat1_set:
                cat = "CAT_1_LEAN_CORE"
            else:
                cat = "CAT_2_IN_MATHLIB"

            domain = cat3_dom_override.get(pid, ut.get("theory_id", "GAMES_COVERED" if cat == "CAT_0_GAMES" else "PARTIAL_GAMES_MATHLIB"))
            status = sp.get("status", "")
            lean = sp.get("lean", "")
            missing = sp.get("missing", ", ".join(rm.get("missing_in_profile", ())))
            supp_proj = ", ".join(rm.get("community_quests", ())) if has_comm else supp_map.get(domain, "")

        conn.execute(
            "INSERT INTO posts_catalog (post_id, date, category, theory_domain, truth_status, lean_spec, missing_mathlib, supplemental_projects, preview) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (pid, p.get("date"), cat, domain, status, lean, missing, supp_proj, clean_txt)
        )

    conn.commit()
    total = conn.execute("SELECT COUNT(*) FROM posts_catalog").fetchone()
    print(tiers.get("msg_done").format(db=paths.get("unified_sqlite"), cnt=total))
    for row in conn.execute("""
        SELECT theory_domain, COUNT(*), supplemental_projects
        FROM posts_catalog
        WHERE category = 'CAT_3_BEYOND_MATHLIB'
        GROUP BY theory_domain, supplemental_projects
        ORDER BY COUNT(*) DESC
    """):
        print(f"  {row}")

if __name__ == "__main__":
    main()
