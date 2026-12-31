import re
import sys
import json
import time
import sqlite3
import urllib.request
from pathlib import Path

def load_cfg():
    cfg_file = sys.argv[1] if len(sys.argv) > 1 else "config.json"
    return json.loads(Path(cfg_file).read_text(encoding="utf-8"))

def init_db(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS repos (
            repo_id TEXT PRIMARY KEY,
            branch TEXT NOT NULL,
            stage_status TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS levels (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            repo_id TEXT NOT NULL,
            world TEXT NOT NULL,
            level_num INTEGER NOT NULL,
            file_path TEXT NOT NULL,
            UNIQUE(repo_id, file_path)
        );
        CREATE TABLE IF NOT EXISTS inventory_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            level_id INTEGER NOT NULL,
            kind TEXT NOT NULL,
            name TEXT NOT NULL,
            UNIQUE(level_id, kind, name)
        );
    """)
    conn.commit()

def insert_repo_data(conn, rid, branch, worlds, status):
    conn.execute(
        "INSERT OR REPLACE INTO repos (repo_id, branch, stage_status) VALUES (?, ?, ?)",
        (rid, branch, status)
    )
    for wname, lvls in worlds.items():
        for lvl in lvls:
            fpath = lvl["file"]
            lnum = lvl.get("level", 0)
            conn.execute(
                "INSERT OR IGNORE INTO levels (repo_id, world, level_num, file_path) VALUES (?, ?, ?, ?)",
                (rid, wname, lnum, fpath)
            )
            cur = conn.execute("SELECT id FROM levels WHERE repo_id = ? AND file_path = ?", (rid, fpath))
            lid = cur.fetchone()[0]
            for kind, key in (("import", "imports"), ("definition", "definitions"), ("theorem", "new_theorems"), ("statement", "statements")):
                for val in lvl.get(key, []):
                    conn.execute(
                        "INSERT OR IGNORE INTO inventory_items (level_id, kind, name) VALUES (?, ?, ?)",
                        (lid, kind, val)
                    )
    conn.commit()

def fetch_text(url, ua, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": ua})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")

def parse_lean(code, regexes):
    imports = regexes["imp"].findall(code)
    defs = set(regexes["decl"].findall(code))
    for line in regexes["new_def"].findall(code):
        defs.update(line.split())
    thms = set()
    for line in regexes["new_thm"].findall(code):
        thms.update(line.split())
    stmts = sorted(set(regexes["stmt"].findall(code)))
    w_m = regexes["world"].search(code)
    l_m = regexes["level"].search(code)
    return {
        "world_decl": w_m.group(1) if w_m else "",
        "level_num": int(l_m.group(1)) if l_m else 0,
        "imports": imports,
        "definitions": sorted(defs),
        "new_theorems": sorted(thms),
        "statements": stmts
    }

def main():
    cfg = load_cfg()
    paths = cfg["paths"]
    mq = cfg["mathlib_quests"]

    db_path = Path(paths["community_sqlite"])
    conn = sqlite3.connect(db_path)
    init_db(conn)

    json_path = Path(paths["community_quests"])
    if json_path.exists():
        existing_json = json.loads(json_path.read_text(encoding="utf-8"))
        for rid, info in existing_json.items():
            row = conn.execute("SELECT stage_status FROM repos WHERE repo_id = ?", (rid,)).fetchone()
            if not row:
                insert_repo_data(conn, rid, info.get("branch", mq["default_branch"]), info.get("worlds", {}), "migrated")

    regexes = {
        "imp": re.compile(mq["import_re"], re.MULTILINE),
        "decl": re.compile(mq["decl_re"], re.MULTILINE),
        "new_def": re.compile(mq["new_def_re"], re.MULTILINE),
        "new_thm": re.compile(mq["new_thm_re"], re.MULTILINE),
        "stmt": re.compile(mq["stmt_re"], re.MULTILINE),
        "world": re.compile(mq["world_re"], re.MULTILINE),
        "level": re.compile(mq["level_re"], re.MULTILINE),
    }

    skip_dirs = tuple(mq.get("skip_prefixes", []))
    skip_subs = tuple(mq.get("skip_substrings", []))
    skip_files = set(mq.get("skip_files", []))

    for rinfo in mq["repos"]:
        rid = rinfo["id"]
        row = conn.execute("SELECT stage_status FROM repos WHERE repo_id = ?", (rid,)).fetchone()
        if row:
            continue

        branch = rinfo.get("branch", mq["default_branch"])
        prefix = rinfo.get("prefix", "")
        tree_url = f"{mq['api_host']}/repos/{rid}/git/trees/{branch}?recursive=1"
        try:
            tree_data = json.loads(fetch_text(tree_url, mq["user_agent"], mq["timeout_sec"]))
            lean_files = [
                item["path"] for item in tree_data.get("tree", [])
                if item.get("type") == "blob"
                and item["path"].startswith(prefix)
                and item["path"].endswith(".lean")
                and not any(item["path"].startswith(sp) for sp in skip_dirs)
                and not any(ss in item["path"] for ss in skip_subs)
                and item["path"] not in skip_files
            ]
            worlds = {}
            all_defs = set()
            for fpath in sorted(lean_files):
                parts = fpath.split("/")
                folder_world = parts[-2] if len(parts) > 1 else rid
                raw_url = f"{mq['raw_host']}/{rid}/{branch}/{fpath}"
                code = fetch_text(raw_url, mq["user_agent"], mq["timeout_sec"])
                parsed = parse_lean(code, regexes)
                w_key = parsed["world_decl"] or folder_world
                all_defs.update(parsed["definitions"])
                worlds.setdefault(w_key, []).append({
                    "file": fpath,
                    "level": parsed["level_num"],
                    "imports": parsed["imports"],
                    "definitions": parsed["definitions"],
                    "new_theorems": parsed["new_theorems"],
                    "statements": parsed["statements"]
                })
                time.sleep(mq["delay_sec"])

            insert_repo_data(conn, rid, branch, worlds, "fetched")
            print(mq["msg_repo"].format(repo=rid, worlds=len(worlds), levels=len(lean_files), defs=len(all_defs)), flush=True)
        except Exception as err:
            print(mq["msg_err"].format(repo=rid, err=err), flush=True)

    r_cnt = conn.execute("SELECT COUNT(*) FROM repos").fetchone()[0]
    l_cnt = conn.execute("SELECT COUNT(*) FROM levels").fetchone()[0]
    i_cnt = conn.execute("SELECT COUNT(*) FROM inventory_items").fetchone()[0]
    print(mq["msg_sqlite_done"].format(db=db_path, repos=r_cnt, levels=l_cnt, items=i_cnt))

if __name__ == "__main__":
    main()
