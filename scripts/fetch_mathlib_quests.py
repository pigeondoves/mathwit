import re
import sys
import json
import time
import urllib.request
from pathlib import Path

def load_cfg():
    cfg_file = sys.argv[1] if len(sys.argv) > 1 else "config.json"
    return json.loads(Path(cfg_file).read_text(encoding="utf-8"))

def fetch_text(url, ua, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": ua})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")

def parse_lean_inventory(code, regexes):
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
    mq = cfg["mathlib_quests"]
    ua = mq["user_agent"]
    timeout = mq["timeout_sec"]
    api_base = mq["api_host"]
    raw_base = mq["raw_host"]

    regexes = {
        "imp": re.compile(mq["import_re"], re.MULTILINE),
        "decl": re.compile(mq["decl_re"], re.MULTILINE),
        "new_def": re.compile(mq["new_def_re"], re.MULTILINE),
        "new_thm": re.compile(mq["new_thm_re"], re.MULTILINE),
        "stmt": re.compile(mq["stmt_re"], re.MULTILINE),
        "world": re.compile(mq["world_re"], re.MULTILINE),
        "level": re.compile(mq["level_re"], re.MULTILINE),
    }

    out_path = Path(mq["out_path"])
    existing = json.loads(out_path.read_text(encoding="utf-8")) if out_path.exists() else {}
    skip_dirs = tuple(mq.get("skip_prefixes", []))
    skip_files = set(mq.get("skip_files", []))

    target_repos = list(existing.keys()) if existing else [r["id"] for r in mq["repos"]]
    print(mq["msg_start"].format(count=len(target_repos)), flush=True)

    out_db = {}
    for rid in target_repos:
        branch = existing.get(rid, {}).get("branch", mq["default_branch"])
        tree_url = f"{api_base}/repos/{rid}/git/trees/{branch}?recursive=1"
        try:
            tree_data = json.loads(fetch_text(tree_url, ua, timeout))
            lean_files = [
                item["path"] for item in tree_data.get("tree", [])
                if item.get("type") == "blob"
                and item["path"].endswith(".lean")
                and not any(item["path"].startswith(sp) for sp in skip_dirs)
                and item["path"] not in skip_files
            ]
            worlds = {}
            all_defs, all_thms, all_stmts = set(), set(), set()

            for fpath in sorted(lean_files):
                parts = fpath.split("/")
                folder_world = parts[-2] if len(parts) > 1 else rid
                raw_url = f"{raw_base}/{rid}/{branch}/{fpath}"
                code = fetch_text(raw_url, ua, timeout)
                parsed = parse_lean_inventory(code, regexes)
                w_key = parsed["world_decl"] or folder_world
                all_defs.update(parsed["definitions"])
                all_thms.update(parsed["new_theorems"])
                all_stmts.update(parsed["statements"])

                worlds.setdefault(w_key, []).append({
                    "file": fpath,
                    "level": parsed["level_num"],
                    "imports": parsed["imports"],
                    "definitions": parsed["definitions"],
                    "new_theorems": parsed["new_theorems"],
                    "statements": parsed["statements"]
                })
                time.sleep(mq["delay_sec"])

            out_db[rid] = {
                "branch": branch,
                "worlds": worlds,
                "total_levels": len(lean_files),
                "unique_definitions": sorted(all_defs),
                "unique_new_theorems": sorted(all_thms),
                "unique_statements": sorted(all_stmts)
            }
            print(mq["msg_repo"].format(repo=rid, worlds=len(worlds), levels=len(lean_files), defs=len(all_defs)), flush=True)
        except Exception as err:
            print(mq["msg_err"].format(repo=rid, err=err), flush=True)

    out_path.write_text(json.dumps(out_db, ensure_ascii=False, indent=2), encoding="utf-8")
    print(mq["msg_done"].format(path=out_path))

if __name__ == "__main__":
    main()
