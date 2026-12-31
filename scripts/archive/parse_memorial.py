import re
import json
from pathlib import Path

raw_path = Path("data/raw/vk_besttheorems_raw.txt")
out_path = Path("data/processed/posts.json")

raw_text = raw_path.read_text(encoding="utf-8")
blocks = raw_text.split("\n----------------------------------------\n")

posts = []
header_re = re.compile(r"^=== #(\d+) \| ([^ ]+) ===")

for block in blocks:
    block = block.strip()
    if not block:
        continue

    lines = block.splitlines()
    m = header_re.match(lines[0])
    if not m:
        continue

    index = int(m.group(1))
    vk_id = m.group(2)
    date_str = ""
    link_str = ""
    images = []
    body_lines = []
    in_images = False

    for line in lines[1:]:
        if line.startswith("Дата: ") and not date_str:
            date_str = line.replace("Дата: ", "", 1).strip()
        elif line.startswith("Ссылка: ") and not link_str:
            link_str = line.replace("Ссылка: ", "", 1).strip()
        elif line == "Картинки:":
            in_images = True
        elif in_images:
            if line.strip().startswith("http"):
                images.append(line.strip())
        else:
            body_lines.append(line)

    text = "\n".join(body_lines).strip()
    if text == "[Без текста — возможно, только картинка/репост]":
        text = ""

    posts.append({
        "index": index,
        "vk_id": vk_id,
        "date": date_str,
        "link": link_str,
        "text": text,
        "has_text": bool(text),
        "images": images,
        "lean_match": None  # зарезервировано под будущий матчинг с уровнями Lean 4
    })

out_path.write_text(json.dumps(posts, ensure_ascii=False, indent=2), encoding="utf-8")

with_text = sum(1 for p in posts if p["has_text"])
with_imgs = sum(1 for p in posts if p["images"])
print(f"Готово! Сохранено постов: {len(posts)}")
print(f"С текстом: {with_text} | С картинками: {with_imgs} | Только картинки: {len(posts) - with_text}")
