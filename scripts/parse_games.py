import re
import json
from pathlib import Path

games_dir = Path("games")
out_path = Path("data/processed/levels.json")

# Регулярки под стандартные макросы Lean4 Game Server
re_world = re.compile(r'^\s*World\s+"([^"]+)"', re.MULTILINE)
re_level = re.compile(r'^\s*Level\s+(\d+)', re.MULTILINE)
re_title = re.compile(r'^\s*Title\s+"([^"]+)"', re.MULTILINE)
re_intro = re.compile(r'^\s*Introduction\s+"((?:[^"\\]|\\.)*)"', re.DOTALL)
re_tactics = re.compile(r'^\s*NewTactic\s+([^\n]+)', re.MULTILINE)
re_theorems = re.compile(r'^\s*(?:NewTheorem|NewDefinition|OnlyTactic)\s+([^\n]+)', re.MULTILINE)
re_statement = re.compile(r'^\s*Statement\b(.*?)(?:^\s*(?:Proof|Conclusion|NewTactic|NewTheorem|NewDefinition|Introduction)\b|\Z)', re.MULTILINE | re.DOTALL)

all_levels = []

for game_path in sorted(games_dir.iterdir()):
    if not game_path.is_dir() or game_path.name == "00_game_server":
        continue

    game_name = game_path.name
    # Ищем .lean файлы внутри Game/Levels или Levels
    lean_files = sorted(game_path.rglob("*.lean"))
    level_files = [
        f for f in lean_files
        if "Levels" in f.parts and f.name != "Levels.lean" and not f.name.endswith("World.lean")
    ]

    if not level_files:
        print(f"[WARN] В {game_name} не найдено стандартных файлов уровней")
        continue

    cum_tactics = set()
    cum_theorems = set()
    game_count = 0

    for lf in level_files:
        try:
            content = lf.read_text(encoding="utf-8")
        except Exception:
            continue

        # Пропускаем файлы-индексы миров, в которых нет Statement
        if "Statement" not in content:
            continue

        m_world = re_world.search(content)
        m_level = re_level.search(content)
        m_title = re_title.search(content)
        m_intro = re_intro.search(content)
        m_stmt = re_statement.search(content)

        world_id = m_world.group(1) if m_world else lf.parent.name
        level_num = int(m_level.group(1)) if m_level else 0
        title = m_title.group(1) if m_title else lf.stem
        intro = m_intro.group(1).strip() if m_intro else ""
        stmt = m_stmt.group(1).strip() if m_stmt else ""

        new_tactics = []
        for match in re_tactics.findall(content):
            new_tactics.extend([t.strip() for t in match.split() if t.strip() and not t.startswith("--")])

        new_theorems = []
        for match in re_theorems.findall(content):
            new_theorems.extend([t.strip() for t in match.split() if t.strip() and not t.startswith("--")])

        cum_tactics.update(new_tactics)
        cum_theorems.update(new_theorems)

        # Формируем текстовый "паспорт уровня" для будущего BERT-матчинга
        passport = (
            f"Game: {game_name} | World: {world_id} | Level: {title}\n"
            f"Concepts & Intro: {intro[:1000]}\n"
            f"Statement: {stmt[:600]}\n"
            f"Unlocked Tactics: {', '.join(sorted(cum_tactics))}\n"
            f"Unlocked Theorems/Defs: {', '.join(sorted(cum_theorems))}"
        )

        all_levels.append({
            "game": game_name,
            "world": world_id,
            "level_num": level_num,
            "title": title,
            "file": str(lf),
            "new_tactics": new_tactics,
            "new_theorems": new_theorems,
            "cum_tactics_count": len(cum_tactics),
            "cum_theorems_count": len(cum_theorems),
            "passport": passport
        })
        game_count += 1

    print(f"[OK] {game_name}: распарсено уровней — {game_count} (тактик: {len(cum_tactics)}, теорем/опр.: {len(cum_theorems)})")

out_path.write_text(json.dumps(all_levels, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"\nИТОГО в data/processed/levels.json сохранено уровней: {len(all_levels)}")
