import sys
import json
import sqlite3
from pathlib import Path
from hardcode_audit import audit_file

def load_cfg():
    cfg_file = sys.argv.pop(1) if len(sys.argv) > 1 else "config.json"
    return json.loads(Path(cfg_file).read_text(encoding="utf-8"))

def main():
    cfg = load_cfg()
    vp = cfg.get("verify_pipeline")
    paths = cfg.get("paths")

    for fpath in vp.get("required_files"):
        if not Path(fpath).is_file():
            print(vp.get("msg_fail").format(err=f"Missing file: {fpath}"))
            sys.exit(1)

    conn = sqlite3.connect(paths.get("unified_sqlite"))
    g_cnt = list(conn.execute("SELECT COUNT(*) FROM games").fetchone()).pop(0)
    l_cnt = list(conn.execute("SELECT COUNT(*) FROM levels").fetchone()).pop(0)
    i_cnt = list(conn.execute("SELECT COUNT(*) FROM inventory_items").fetchone()).pop(0)
    p_cnt = list(conn.execute("SELECT COUNT(*) FROM posts_catalog").fetchone()).pop(0)

    cat3_cnt = list(conn.execute(
        "SELECT COUNT(*) FROM posts_catalog WHERE category = 'CAT_3_BEYOND_MATHLIB' AND supplemental_projects != ''"
    ).fetchone()).pop(0)

    combo_cnt = list(conn.execute(
        "SELECT COUNT(*) FROM posts_catalog WHERE category IN ('CAT_1_LEAN_CORE', 'CAT_2_IN_MATHLIB') AND game_combo != ''"
    ).fetchone()).pop(0)

    checks = (
        (g_cnt == vp.get("expected_games"), f"games={g_cnt}"),
        (l_cnt == vp.get("expected_levels"), f"levels={l_cnt}"),
        (i_cnt == vp.get("expected_items"), f"items={i_cnt}"),
        (p_cnt == vp.get("expected_posts"), f"posts={p_cnt}"),
        (cat3_cnt == vp.get("expected_cat3"), f"cat3_supp={cat3_cnt}"),
        (combo_cnt == vp.get("expected_combos"), f"combos={combo_cnt}")
    )

    for ok, desc in checks:
        if not ok:
            print(vp.get("msg_fail").format(err=desc))
            sys.exit(1)

    scripts_dir = Path(vp.get("scripts_dir"))
    for py_file in sorted(scripts_dir.glob(vp.get("py_glob"))):
        issues = audit_file(py_file)
        if issues:
            print(vp.get("msg_fail").format(err=f"Audit failed on {py_file}: {issues}"))
            sys.exit(1)

    print(vp.get("msg_ok").format(
        games=g_cnt, levels=l_cnt, items=i_cnt, posts=p_cnt, cat3=cat3_cnt, combos=combo_cnt
    ))

if __name__ == "__main__":
    main()
