import json
import time
import urllib.request
from pathlib import Path

PROTO = "https"
HOST = "adam.math.hhu.de"
out_path = Path("data/processed/inventories.json")

def fetch_json(path):
    url = f"{PROTO}://{HOST}{path}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))

games = fetch_json("/api/games")
print(f"Найдено игр на сервере: {len(games)}")

db = {}
for g in games:
    owner = g.get("owner")
    repo = g.get("repo")
    if not owner or not repo:
        continue
    key = f"{owner}/{repo}"
    tile = g.get("tile", {})
    title = tile.get("title", repo)
    print(f"Забираем inventory для {key} ({title})...", flush=True)

    try:
        inv = fetch_json(f"/api/data/{owner}/{repo}/inventory")
        # Пробуем также забрать граф миров (если есть /worlds или берем первый уровень для сигнатур)
        db[key] = {
            "owner": owner,
            "repo": repo,
            "title": title,
            "worlds_count": tile.get("worlds", 0),
            "levels_count": tile.get("levels", 0),
            "inventory": inv
        }
        t_cnt = len(inv.get("theorems", []))
        tac_cnt = len(inv.get("tactics", []))
        def_cnt = len(inv.get("definitions", []))
        print(f"  [OK] theorems: {t_cnt}, tactics: {tac_cnt}, definitions: {def_cnt}")
    except Exception as e:
        print(f"  [ERR] {key}: {e}")
    time.sleep(0.2)

out_path.write_text(json.dumps(db, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"\nСохранено в {out_path} (игр: {len(db)})")
