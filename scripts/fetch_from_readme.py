import re
import subprocess
from pathlib import Path

readme_path = Path("games/00_game_server/README.md")
text = readme_path.read_text(encoding="utf-8")

# Ищем все пары owner/repo из ссылок на GitHub в README.md
matches = re.findall(r"github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)", text)

# Исключаем служебные репозитории самого движка
skip_repos = {"lean4game", "GameSkeleton", "GameServer", "Robo-Images"}
seen = set()
games_dir = Path("games")

PROTO = "https"
HOST = "github.com"

for owner, repo in matches:
    repo_clean = repo.replace(".git", "")
    key = f"{owner}/{repo_clean}"
    if key in seen or repo_clean in skip_repos:
        continue
    seen.add(key)

    # Проверяем, не скачан ли уже этот репо под другим именем папки
    already = False
    for existing in games_dir.iterdir():
        git_cfg = existing / ".git" / "config"
        if git_cfg.exists() and key.lower() in git_cfg.read_text(encoding="utf-8").lower():
            print(f"[SKIP] {key} уже есть в {existing.name}")
            already = True
            break
    if already:
        continue

    target = games_dir / f"game_{repo_clean.lower()}"
    url = f"{PROTO}://{HOST}/{owner}/{repo_clean}.git"
    print(f"[CLONE] {key} -> {target} ...")
    res = subprocess.run(["git", "clone", "--depth", "1", url, str(target)], capture_output=True, text=True)
    if res.returncode == 0:
        print(f"  [OK] {repo_clean} скачан")
    else:
        print(f"  [ERR] {key}: {res.stderr.strip().splitlines()[-1] if res.stderr else 'err'}")
