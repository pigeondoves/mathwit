import json
import time
import urllib.request
from pathlib import Path

PROTO = "https"
HOST = "adam.math.hhu.de"
inv_path = Path("data/processed/inventories.json")
out_path = Path("data/processed/games_db.json")

def fetch_json(path):
    url = f"{PROTO}://{HOST}{path}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))

db = json.loads(inv_path.read_text(encoding="utf-8"))

for key, info in db.items():
    owner, repo = info["owner"], info["repo"]
    print(f"Добираем граф миров (/game) для {key}...", flush=True)
    try:
        game_data = fetch_json(f"/api/data/{owner}/{repo}/game")
        info["worlds"] = game_data.get("worlds", {})
        nodes_cnt = len(info["worlds"].get("nodes", {}))
        edges_cnt = len(info["worlds"].get("edges", []))
        print(f"  [OK] миров: {nodes_cnt}, ребер графа: {edges_cnt}")
    except Exception as e:
        print(f"  [ERR] {key}: {e}")
    time.sleep(0.2)

out_path.write_text(json.dumps(db, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"\nГотово! Полная база игр сохранена в {out_path}")
