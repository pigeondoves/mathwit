import re
import sys
import json
import sqlite3
from difflib import SequenceMatcher
from pathlib import Path

def load_cfg():
    cfg_file = sys.argv.pop(1) if len(sys.argv) > 1 else "config.json"
    return json.loads(Path(cfg_file).read_text(encoding="utf-8"))

def norm_text(s):
    return re.sub(r"\s+", " ", (s or "").strip()).lower()

def main():
    cfg = load_cfg()
    paths = cfg.get("paths")
    vm = cfg.get("vk_match")
    pref_len = vm.get("prefix_len")
    min_sim = vm.get("min_similarity")

    raw_snap = json.loads(Path(paths.get("vk_snapshot")).read_text(encoding="utf-8"))
    by_vk = dict()
    for item in raw_snap:
        vk_id = item.get("vk_id", "").strip()
        if not vk_id:
            continue
        cur = by_vk.get(vk_id)
        if cur is None:
            by_vk.update({vk_id: dict(item)})
        elif item.get("has_text") and not cur.get("has_text"):
            by_vk.update({vk_id: dict(item)})

    dom_tot = len(by_vk)
    text_items = list((v for v in by_vk.values() if v.get("has_text") and v.get("text_prefix")))
    dom_txt = len(text_items)
    dom_media = dom_tot - dom_txt

    conn = sqlite3.connect(paths.get("unified_sqlite"))
    cols = list((list(r).pop(1) for r in conn.execute("PRAGMA table_info(posts_catalog)").fetchall()))
    if "vk_id" not in cols:
        conn.execute("ALTER TABLE posts_catalog ADD COLUMN vk_id TEXT NOT NULL DEFAULT ''")
    conn.execute("UPDATE posts_catalog SET vk_id = ''")

    db_rows = conn.execute("""
        SELECT post_id, category, preview, action_hint
        FROM posts_catalog
        ORDER BY post_id
    """).fetchall()

    used_pids = set()
    hints_map = dict()
    matched_cnt = 0

    for item in text_items:
        vk_id = item.get("vk_id")
        v_norm = norm_text(item.get("text_prefix"))
        v_head = v_norm[:pref_len]

        best_row = None
        best_score = 0.0

        for pid, cat, prev, hint in db_rows:
            if pid in used_pids:
                continue
            p_norm = norm_text(prev)
            if v_head and p_norm.startswith(v_head):
                best_row = (pid, cat, prev, hint)
                best_score = 1.0
                break
            score = SequenceMatcher(None, v_norm, p_norm[:len(v_norm) + pref_len]).ratio()
            if score > best_score:
                best_score = score
                best_row = (pid, cat, prev, hint)

        if best_row and best_score >= min_sim:
            pid, cat, prev, hint = best_row
            used_pids.add(pid)
            matched_cnt += 1
            conn.execute("UPDATE posts_catalog SET vk_id = ? WHERE post_id = ?", (vk_id, pid))
            if cat != "NOISE" and hint:
                hints_map.update({vk_id: hint})

    conn.commit()
    out_p = Path(paths.get("vk_hints_map"))
    out_p.write_text(json.dumps(hints_map, ensure_ascii=False, indent=2), encoding="utf-8")

    print(vm.get("msg_done").format(
        dom_tot=dom_tot,
        dom_txt=dom_txt,
        dom_media=dom_media,
        matched=matched_cnt,
        exported=len(hints_map)
    ))

    unmatched = list((v.get("vk_id") + ": " + v.get("text_prefix")[:pref_len] for v in text_items if v.get("vk_id") not in hints_map))
    if unmatched:
        print("Unmatched or NOISE items:")
        for u in unmatched:
            print("  -", u)

if __name__ == "__main__":
    main()
