import sys
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

def load_cfg():
    cfg_file = sys.argv[1] if len(sys.argv) > 1 else "config.json"
    return json.loads(Path(cfg_file).read_text(encoding="utf-8"))

def fetch_doc(srv, owner, repo, singular_kind, name):
    encoded_name = urllib.parse.quote(name, safe="")
    path = f"/api/data/{owner}/{repo}/doc/{singular_kind}/{encoded_name}"
    url = f"{srv['proto']}://{srv['host']}{path}"
    req = urllib.request.Request(url, headers={"User-Agent": srv["user_agent"]})
    try:
        with urllib.request.urlopen(req, timeout=srv["timeout_sec"]) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, dict):
                return (data.get("doc") or data.get("content") or data.get("text") or "").strip()
            if isinstance(data, str):
                return data.strip()
    except Exception:
        return ""
    return ""

def main():
    cfg = load_cfg()
    srv = cfg["server"]
    rep = cfg["report"]
    db_path = Path(cfg["paths"]["games_db"])
    db = json.loads(db_path.read_text(encoding="utf-8"))

    kind_map = {"definitions": "definition", "theorems": "theorem"}
    tasks = []
    for game_id, g in db.items():
        owner, repo = g.get("owner"), g.get("repo")
        inv = g.get("inventory", {})
        for plural_k, sing_k in kind_map.items():
            for item in inv.get(plural_k, []):
                if not item.get("hidden") and "doc" not in item:
                    tasks.append((owner, repo, sing_k, item))

    total = len(tasks)
    print(rep["msg_doc_start"].format(count=total), flush=True)

    step = max(1, total // 10)
    for idx, (owner, repo, sing_k, item) in enumerate(tasks, start=1):
        item["doc"] = fetch_doc(srv, owner, repo, sing_k, item.get("name", ""))
        if idx % step == 0 or idx == total:
            print(rep["msg_doc_prog"].format(curr=idx, total=total), flush=True)
        time.sleep(srv["delay_sec"])

    db_path.write_text(json.dumps(db, ensure_ascii=False, indent=2), encoding="utf-8")
    print(rep["msg_doc_done"].format(path=db_path))

if __name__ == "__main__":
    main()
