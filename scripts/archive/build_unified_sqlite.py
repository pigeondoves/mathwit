import sys
import json
import sqlite3
from pathlib import Path

def load_cfg():
    cfg_file = sys.argv[1] if len(sys.argv) > 1 else "config.json"
    return json.loads(Path(cfg_file).read_text(encoding="utf-8"))

def init_unified_db(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS games (
            game_id TEXT PRIMARY KEY,
            source_type TEXT NOT NULL,
            title TEXT NOT NULL,
            branch TEXT NOT NULL,
            stage_status TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS levels (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            game_id TEXT NOT NULL,
            world TEXT NOT NULL,
            level_num INTEGER NOT NULL,
            file_path TEXT NOT NULL,
            UNIQUE(game_id, world, level_num, file_path)
        );
        CREATE TABLE IF NOT EXISTS inventory_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            level_id INTEGER NOT NULL,
            kind TEXT NOT NULL,
            name TEXT NOT NULL,
            display_name TEXT NOT NULL,
            doc TEXT NOT NULL,
            UNIQUE(level_id, kind, name)
        );
    """)
    conn.commit()

def migrate_official(conn, off_path, default_branch):
    off_db = json.loads(Path(off_path).read_text(encoding="utf-8"))
    for gid, g in off_db.items():
        title = g.get("title") or gid
        conn.execute(
            "INSERT OR REPLACE INTO games (game_id, source_type, title, branch, stage_status) VALUES (?, ?, ?, ?, ?)",
            (gid, "official", title, default_branch, "complete")
        )
        inv = g.get("inventory", {})
        for kind, key in (("definition", "definitions"), ("theorem", "theorems"), ("tactic", "tactics")):
            for item in inv.get(key, []):
                if item.get("hidden"):
                    continue
                name = item.get("name") or ""
                if not name:
                    continue
                disp = item.get("displayName") or name
                doc = item.get("doc") or ""
                world = item.get("world") or ""
                lvl_num = item.get("level") or 0
                fpath = ""

                conn.execute(
                    "INSERT OR IGNORE INTO levels (game_id, world, level_num, file_path) VALUES (?, ?, ?, ?)",
                    (gid, world, lvl_num, fpath)
                )
                lid = conn.execute(
                    "SELECT id FROM levels WHERE game_id = ? AND world = ? AND level_num = ? AND file_path = ?",
                    (gid, world, lvl_num, fpath)
                ).fetchone()[0]
                conn.execute(
                    "INSERT OR IGNORE INTO inventory_items (level_id, kind, name, display_name, doc) VALUES (?, ?, ?, ?, ?)",
                    (lid, kind, name, disp, doc)
                )
    conn.commit()

def migrate_community(conn, comm_sqlite_path):
    src = sqlite3.connect(comm_sqlite_path)
    for rid, branch, status in src.execute("SELECT repo_id, branch, stage_status FROM repos"):
        conn.execute(
            "INSERT OR REPLACE INTO games (game_id, source_type, title, branch, stage_status) VALUES (?, ?, ?, ?, ?)",
            (rid, "community", rid, branch, status)
        )
    lvl_rows = src.execute("SELECT id, repo_id, world, level_num, file_path FROM levels").fetchall()
    for old_lid, rid, world, lvl_num, fpath in lvl_rows:
        conn.execute(
            "INSERT OR IGNORE INTO levels (game_id, world, level_num, file_path) VALUES (?, ?, ?, ?)",
            (rid, world, lvl_num, fpath)
        )
        new_lid = conn.execute(
            "SELECT id FROM levels WHERE game_id = ? AND world = ? AND level_num = ? AND file_path = ?",
            (rid, world, lvl_num, fpath)
        ).fetchone()[0]
        items = src.execute("SELECT kind, name FROM inventory_items WHERE level_id = ?", (old_lid,)).fetchall()
        for kind, name in items:
            conn.execute(
                "INSERT OR IGNORE INTO inventory_items (level_id, kind, name, display_name, doc) VALUES (?, ?, ?, ?, ?)",
                (new_lid, kind, name, name, "")
            )
    conn.commit()

def main():
    cfg = load_cfg()
    paths = cfg["paths"]
    mq = cfg["mathlib_quests"]

    out_db = Path(paths["unified_sqlite"])
    if out_db.exists():
        out_db.unlink()

    conn = sqlite3.connect(out_db)
    init_unified_db(conn)
    migrate_official(conn, paths["games_db"], mq["default_branch"])
    migrate_community(conn, paths["community_sqlite"])

    off_r = conn.execute("SELECT COUNT(*) FROM games WHERE source_type = 'official'").fetchone()[0]
    comm_r = conn.execute("SELECT COUNT(*) FROM games WHERE source_type = 'community'").fetchone()[0]
    lvls = conn.execute("SELECT COUNT(*) FROM levels").fetchone()[0]
    items = conn.execute("SELECT COUNT(*) FROM inventory_items").fetchone()[0]
    print(mq["msg_unified_done"].format(db=out_db, off_r=off_r, comm_r=comm_r, lvls=lvls, items=items))

if __name__ == "__main__":
    main()
