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

def main():
    cfg = load_cfg()
    mq = cfg["mathlib_quests"]
    ua = mq["user_agent"]
    timeout = mq["timeout_sec"]
    imp_re = re.compile(mq["import_re"], re.MULTILINE)
    decl_re = re.compile(mq["decl_re"], re.MULTILINE)

    api_base = mq["api_host"]
    raw_base = mq["raw_host"]

    out_path = Path(mq["out_path"])
    out_db = json.loads(out_path.read_text(encoding="utf-8")) if out_path.exists() else {}
    repos = mq["repos"]
    print(mq["msg_start"].format(count=len(repos)), flush=True)

    for rinfo in repos:
        rid = rinfo["id"]
        if rid in out_db:
            continue
        branch = rinfo["branch"]
        prefix = rinfo["prefix"]
        tree_url = f"{api_base}/repos/{rid}/git/trees/{branch}?recursive=1"
        try:
            tree_data = json.loads(fetch_text(tree_url, ua, timeout))
            lean_files = [
                item["path"] for item in tree_data.get("tree", [])
                if item.get("type") == "blob" and item["path"].startswith(prefix) and item["path"].endswith(".lean")
            ]
            worlds = {}
            all_defs = set()
            for fpath in sorted(lean_files):
                rel = fpath[len(prefix):]
                parts = rel.split("/")
                world = parts[0] if len(parts) > 1 else rid
                raw_url = f"{raw_base}/{rid}/{branch}/{fpath}"
                code = fetch_text(raw_url, ua, timeout)
                imports = imp_re.findall(code)
                decls = decl_re.findall(code)
                all_defs.update(decls)
                worlds.setdefault(world, []).append({
                    "file": rel,
                    "imports": imports,
                    "definitions": decls
                })
                time.sleep(mq["delay_sec"])

            out_db[rid] = {
                "branch": branch,
                "worlds": worlds,
                "total_levels": len(lean_files),
                "unique_definitions": sorted(all_defs)
            }
            print(mq["msg_repo"].format(repo=rid, worlds=len(worlds), levels=len(lean_files), defs=len(all_defs)), flush=True)
        except Exception as err:
            print(mq["msg_err"].format(repo=rid, err=err), flush=True)

    out_path = Path(mq["out_path"])
    out_path.write_text(json.dumps(out_db, ensure_ascii=False, indent=2), encoding="utf-8")
    print(mq["msg_done"].format(path=out_path))

if __name__ == "__main__":
    main()
