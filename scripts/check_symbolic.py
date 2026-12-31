import re
import sys
import json
import sqlite3
from pathlib import Path
from collections import deque

def load_cfg():
    cfg_file = sys.argv[1] if len(sys.argv) > 1 else "config.json"
    return json.loads(Path(cfg_file).read_text(encoding="utf-8"))

def get_prereq_worlds(game_info, target_world):
    edges = game_info.get("worlds", {}).get("edges", [])
    parents = {}
    for edge in edges:
        if isinstance(edge, list) and len(edge) >= 2:
            parents.setdefault(edge[1], []).append(edge[0])
        elif isinstance(edge, dict):
            src = edge.get("from") or edge.get("source")
            dst = edge.get("to") or edge.get("target")
            if src and dst:
                parents.setdefault(dst, []).append(src)
    visited = set()
    q = deque([target_world])
    while q:
        curr = q.popleft()
        if curr in visited:
            continue
        visited.add(curr)
        for p in parents.get(curr, []):
            if p not in visited:
                q.append(p)
    visited.discard(target_world)
    return visited

def index_official(db, profile):
    unlocked = set()
    locations = {}

    def is_open(w, lvl, allowed_worlds, current_world, max_lvl):
        if allowed_worlds == "ALL" or not w:
            return True
        if current_world and w == current_world and lvl <= max_lvl:
            return True
        if allowed_worlds and w in allowed_worlds:
            return True
        return False

    completed = set(profile.get("completed_games", []))
    target = profile.get("target")
    t_game, t_world, t_lvl = target if target else (None, None, None)
    t_prereqs = get_prereq_worlds(db.get(t_game, {}), t_world) if t_game else set()

    for gid, g in db.items():
        for d in g.get("inventory", {}).get("definitions", []):
            if d.get("hidden"):
                continue
            disp = d.get("displayName") or d.get("name")
            if not disp:
                continue
            w = d.get("world") or ""
            lvl = d.get("level") or 0
            locations.setdefault(disp, []).append(f"{gid} ({w or gid}, lvl {lvl})")

            if gid in completed:
                unlocked.add(disp)
            elif gid == t_game and is_open(w, lvl, t_prereqs, t_world, t_lvl):
                unlocked.add(disp)

    return unlocked, locations

def index_community_sqlite(sqlite_path, cmap, flt):
    quest_hits = {}
    if not cmap.get("enabled"):
        return quest_hits

    conn = sqlite3.connect(sqlite_path)
    kinds = flt["allowed_kinds"]
    placeholders = ",".join("?" for _ in kinds)
    query = f"""
        SELECT l.game_id, l.world, l.level_num, l.file_path, i.name
        FROM inventory_items i
        JOIN levels l ON i.level_id = l.id JOIN games g ON l.game_id = g.game_id
        WHERE g.source_type = 'community' AND i.kind IN ({placeholders})
        ORDER BY l.game_id, l.level_num, l.file_path
    """
    min_len = flt["min_name_len"]
    ign_pref = tuple(flt["ignore_prefixes"])
    ign_exact = set(flt["ignore_exact"])

    for repo_id, world, lvl_num, fpath, name in conn.execute(query, kinds):
        if len(name) < min_len or name in ign_exact or any(name.startswith(pr) for pr in ign_pref):
            continue
        loc = f"{repo_id} -> {fpath}" if lvl_num == 0 else f"{repo_id} ({world}, lvl {lvl_num})"
        lst = quest_hits.setdefault(name, [])
        if loc not in lst:
            lst.append(loc)
    return quest_hits

def main():
    cfg = load_cfg()
    paths = cfg["paths"]
    sym = cfg["symbolic"]
    cmap = cfg.get("community_mapping", {})
    flt = cfg["sqlite_filter"]
    ood_tok = sym["ood_token"]
    noise_tok = sym["noise_token"]

    db = json.loads(Path(paths["games_db"]).read_text(encoding="utf-8"))
    posts = json.loads(Path(paths["posts"]).read_text(encoding="utf-8"))
    ptypes = json.loads(Path(paths["post_types"]).read_text(encoding="utf-8"))

    unlocked, locations = index_official(db, cfg["profile"])
    quest_hits = index_community_sqlite(paths["unified_sqlite"], cmap, flt)
    sig_re = cfg["nlp"]["clean_signature_re"]

    ok_list, lock_list, quest_list, ood_partial = [], [], [], []
    full_records = []
    noise_cnt = 0

    for p in posts:
        if not p["has_text"]:
            continue
        idx_str = str(p["index"])
        req = ptypes.get(idx_str, [ood_tok])
        if noise_tok in req:
            noise_cnt += 1
            continue

        clean_txt = re.sub(sig_re, "", p["text"].strip()).replace("\n", " ").strip()
        has_ood = ood_tok in req
        game_defs = [r for r in req if r != ood_tok]
        missing = [r for r in game_defs if r not in unlocked]

        matched_quests = []
        for r in game_defs:
            if r in quest_hits:
                matched_quests.append(f"`{r}` -> {quest_hits[r][0]}")

        rec = {
            "index": p["index"],
            "date": p["date"],
            "text": clean_txt,
            "required": req,
            "missing_in_profile": missing,
            "unlock_hints": {m: locations.get(m, [])[:2] for m in missing},
            "community_quests": matched_quests
        }
        full_records.append(rec)

        if not has_ood and not missing:
            ok_list.append(rec)
        elif not has_ood and missing:
            lock_list.append(rec)
        elif matched_quests:
            quest_list.append(rec)
        elif game_defs:
            ood_partial.append(rec)

    ood_total = sum(1 for r in full_records if ood_tok in r["required"])
    prof = cfg["profile"]
    plen = sym["preview_len"]

    lines = [
        sym["title"],
        f"{sym['lbl_completed']} `{', '.join(prof['completed_games'])}`",
        f"{sym['lbl_target']} `{prof['target'][0]}` -> `{prof['target'][1]}` -> `{prof['target'][2]}`",
        sym["lbl_summary"].format(ok=len(ok_list), lock=len(lock_list), ood=ood_total, noise=noise_cnt) + "\n",
        sym["sec_ok"]
    ]
    for r in ok_list:
        lines.append(sym["fmt_post"].format(index=r["index"], date=r["date"], preview=r["text"][:plen]))
        lines.append(sym["fmt_req"].format(req=", ".join(r["required"])))

    lines.append("\n" + sym["sec_lock"])
    for r in lock_list:
        lines.append(sym["fmt_post"].format(index=r["index"], date=r["date"], preview=r["text"][:plen]))
        lines.append(sym["fmt_req"].format(req=", ".join(r["required"])))
        miss_fmt = "; ".join([f"`{m}` -> {', '.join(r['unlock_hints'][m])}" for m in r["missing_in_profile"]])
        lines.append(sym["fmt_missing"].format(missing=miss_fmt))

    if cmap.get("enabled"):
        lines.append("\n" + cmap["sec_quest"])
        for r in quest_list:
            lines.append(sym["fmt_post"].format(index=r["index"], date=r["date"], preview=r["text"][:plen]))
            lines.append(sym["fmt_req"].format(req=", ".join(r["required"])))
            lines.append(cmap["fmt_quest_hit"].format(quests="; ".join(r["community_quests"][:3])))

    lines.append("\n" + sym["sec_ood"])
    for r in ood_partial:
        lines.append(sym["fmt_post"].format(index=r["index"], date=r["date"], preview=r["text"][:plen]))
        lines.append(sym["fmt_req"].format(req=", ".join(r["required"])))

    out_md = Path(paths["symbolic_md"])
    out_md.write_text("\n".join(lines), encoding="utf-8")
    Path(paths["symbolic_json"]).write_text(json.dumps(full_records, ensure_ascii=False, indent=2), encoding="utf-8")
    print(sym["msg_done"].format(path=out_md, ok=len(ok_list), lock=len(lock_list), ood=ood_total, noise=noise_cnt))

if __name__ == "__main__":
    main()
