import subprocess
from pathlib import Path

PROTO = "https"
HOST = "github.com"

# Список игр Lean 4 Game Server в формате (папка_назначения, owner, repo)
GAMES = [
    ("01_robo_logic",     "hhu-adam",             "Robo"),
    ("02_nng4",           "hhu-adam",             "NNG4"),
    ("03_set_theory",     "DJiku",                "SetTheoryGame"),
    ("04_group_theory",   "mpenciak",             "GroupTheoryGame"),
    ("05_linear_algebra", "hhu-adam",             "LinearAlgebraGame"),
    ("06_real_analysis",  "AlexKontorovich",      "RealAnalysisGame"),
    ("00_game_server",    "leanprover-community", "lean4game"),
]

games_dir = Path("games")
games_dir.mkdir(exist_ok=True)

for folder, owner, repo in GAMES:
    target = games_dir / folder
    if target.exists():
        print(f"[SKIP] {folder} уже существует")
        continue

    url = f"{PROTO}://{HOST}/{owner}/{repo}.git"
    print(f"[CLONE] {owner}/{repo} -> {target} ...")
    res = subprocess.run(
        ["git", "clone", "--depth", "1", url, str(target)],
        capture_output=True,
        text=True
    )
    if res.returncode == 0:
        print(f"  [OK] {folder} скачан")
    else:
        print(f"  [ERR] Не удалось скачать {owner}/{repo}: {res.stderr.strip().splitlines()[-1] if res.stderr else 'unknown'}")
