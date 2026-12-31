import re
import sys
import json
import sqlite3
from pathlib import Path

def load_cfg():
    cfg_file = sys.argv.pop(1) if len(sys.argv) > 1 else "config.json"
    return json.loads(Path(cfg_file).read_text(encoding="utf-8"))

def make_tag(raw_id):
    slug = re.sub(r"[^a-zA-Z0-9_]+", "_", raw_id.split("/").pop()).strip("_").lower()
    return f"#{slug}" if slug else ""

def build_game_url(gid, stype, ah):
    if stype == "official":
        return ah.get("official_url_tpl").format(game_id=gid)
    return ah.get("github_url_tpl").format(repo=gid)

def resolve_game_from_token(conn, raw_token):
    clean_tok = raw_token.strip("`").strip()
    if "/" in clean_tok:
        return clean_tok
    row = conn.execute("""
        SELECT g.game_id
        FROM inventory_items i
        JOIN levels l ON i.level_id = l.id
        JOIN games g ON l.game_id = g.game_id
        WHERE i.name = ? OR i.display_name = ?
        LIMIT 1
    """, (clean_tok, clean_tok)).fetchone()
    if row:
        return list(row).pop(0)
    return "hhu-adam/robo"

def format_level_label(w, lnum, fpath, stype, gid):
    w_clean = (w or "").strip()
    f_clean = Path(fpath).stem if (fpath or "").strip() else ""
    if stype == "official":
        if w_clean and lnum > 0:
            return f"{w_clean} / Level {lnum}"
        if w_clean:
            return w_clean
        if lnum > 0:
            return f"Level {lnum}"
    if w_clean and f_clean:
        return f"{w_clean} ({f_clean}.lean)"
    if w_clean:
        return w_clean
    if f_clean:
        return f"{f_clean}.lean"
    return gid.split("/").pop()

def find_target_level(conn, gid, stype, tokens):
    if tokens:
        ph = ",".join("?" for _ in tokens)
        row = conn.execute(f"""
            SELECT l.world, l.level_num, l.file_path
            FROM inventory_items i
            JOIN levels l ON i.level_id = l.id
            WHERE l.game_id = ? AND (i.name IN ({ph}) OR i.display_name IN ({ph}))
            ORDER BY l.level_num DESC, l.id DESC
            LIMIT 1
        """, (gid,) + tuple(tokens) + tuple(tokens)).fetchone()
        if row:
            return format_level_label(list(row).pop(0), list(row).pop(1), list(row).pop(2), stype, gid)

    fallback = conn.execute("""
        SELECT world, level_num, file_path
        FROM levels
        WHERE game_id = ?
        ORDER BY level_num DESC, id DESC
        LIMIT 1
    """, (gid,)).fetchone()
    if fallback:
        return format_level_label(list(fallback).pop(0), list(fallback).pop(1), list(fallback).pop(2), stype, gid)
    return gid.split("/").pop()

def main():
    cfg = load_cfg()
    paths = cfg.get("paths")
    ah = cfg.get("action_hints")
    ood_tok = cfg.get("symbolic").get("ood_token")

    conn = sqlite3.connect(paths.get("unified_sqlite"))
    cols = list((list(r).pop(1) for r in conn.execute("PRAGMA table_info(posts_catalog)").fetchall()))
    if "action_hint" not in cols:
        conn.execute("ALTER TABLE posts_catalog ADD COLUMN action_hint TEXT NOT NULL DEFAULT ''")

    game_types = dict(conn.execute("SELECT game_id, source_type FROM games").fetchall())
    ptypes = json.loads(Path(paths.get("post_types")).read_text(encoding="utf-8"))
    roadmap = dict((r.get("index"), r) for r in json.loads(Path(paths.get("symbolic_json")).read_text(encoding="utf-8")))

    rows = conn.execute("""
        SELECT post_id, category, theory_domain, truth_status, missing_mathlib, supplemental_projects, game_combo
        FROM posts_catalog
        ORDER BY post_id
    """).fetchall()

    updated_cnt = 0
    for pid, cat, dom, status, missing, supp, combo in rows:
        if cat == "NOISE":
            conn.execute("UPDATE posts_catalog SET action_hint = ? WHERE post_id = ?", (ah.get("tag_noise"), pid))
            continue

        tags = list()
        cat_tag = ah.get("cat_tags").get(cat, "")
        if cat_tag:
            tags.append(cat_tag)
        if ah.get("marker_false") in status:
            tags.append(ah.get("tag_false"))
        elif ah.get("marker_theorem") in status:
            tags.append(ah.get("tag_theorem"))
        dom_tag = ah.get("domain_tags").get(dom, "")
        if dom_tag:
            tags.append(dom_tag)

        req_tokens = list((t for t in ptypes.get(str(pid), ()) if t != ood_tok))
        miss_tokens = list((t.strip() for t in missing.split(",") if t.strip()))
        all_tokens = req_tokens + miss_tokens

        lines = list((ah.get("header"),))

        if cat == "CAT_0_GAMES":
            rm = roadmap.get(pid, {})
            comm_list = rm.get("community_quests", ())
            off_list = rm.get("official_locations", ())
            if comm_list:
                gid = resolve_game_from_token(conn, list(comm_list).pop(0).split(" ").pop(0))
                stype = game_types.get(gid, "community")
                url = build_game_url(gid, stype, ah)
                lvl = find_target_level(conn, gid, stype, all_tokens)
                lines.append(ah.get("tpl_single_community").format(url=url, level=lvl))
                tags.append(make_tag(gid))
            elif off_list:
                raw_loc = list(off_list).pop(0)
                gid = resolve_game_from_token(conn, raw_loc.split(" ").pop(0))
                stype = game_types.get(gid, "official")
                url = build_game_url(gid, stype, ah)
                lvl = find_target_level(conn, gid, stype, all_tokens)
                lines.append(ah.get("tpl_single_official").format(url=url, level=lvl))
                tags.append(make_tag(gid))
            else:
                gid = "hhu-adam/robo"
                url = build_game_url(gid, "official", ah)
                lvl = find_target_level(conn, gid, "official", all_tokens)
                lines.append(ah.get("tpl_single_official").format(url=url, level=lvl))
                tags.append(make_tag(gid))

        elif cat in ("CAT_1_LEAN_CORE", "CAT_2_IN_MATHLIB"):
            games = list((g.strip() for g in combo.split("+") if g.strip()))
            lines.append(ah.get("tpl_combo_header"))
            for i, gid in enumerate(games, start=1):
                stype = game_types.get(gid, "official")
                url = build_game_url(gid, stype, ah)
                lvl = find_target_level(conn, gid, stype, all_tokens)
                lines.append(ah.get("tpl_combo_step").format(idx=i, url=url, level=lvl))
                t_game = make_tag(gid)
                if t_game and t_game not in tags:
                    tags.append(t_game)
            lines.append(ah.get("tpl_combo_footer"))

        elif cat == "CAT_3_BEYOND_MATHLIB":
            repos = list((r.strip().split(" ").pop(0) for r in supp.split(",") if r.strip()))
            urls = list()
            for r in repos:
                if r.startswith("http"):
                    urls.append(r)
                elif "/" in r:
                    urls.append(ah.get("github_url_tpl").format(repo=r))
                else:
                    urls.append(r)
                t_rep = make_tag(r)
                if t_rep and t_rep not in tags:
                    tags.append(t_rep)
            base_str = ", ".join(req_tokens) if req_tokens else ah.get("base_none")
            lines.append(ah.get("tpl_beyond").format(
                base=base_str,
                missing=missing,
                urls=", ".join(urls)
            ))

        lines.append(" ".join(dict.fromkeys(tags)))
        hint_text = "\n".join(lines)
        conn.execute("UPDATE posts_catalog SET action_hint = ? WHERE post_id = ?", (hint_text, pid))
        updated_cnt += 1

    conn.commit()
    print(ah.get("msg_done").format(cnt=updated_cnt, db=paths.get("unified_sqlite")))

    for sample_cat in ("CAT_0_GAMES", "CAT_1_LEAN_CORE", "CAT_2_IN_MATHLIB", "CAT_3_BEYOND_MATHLIB"):
        sample = conn.execute(
            "SELECT post_id, action_hint FROM posts_catalog WHERE category = ? LIMIT 1", (sample_cat,)
        ).fetchone()
        if sample:
            print(f"\n--- Sample [{sample_cat}] Post #{list(sample).pop(0)} ---")
            print(list(sample).pop(1))

if __name__ == "__main__":
    main()
