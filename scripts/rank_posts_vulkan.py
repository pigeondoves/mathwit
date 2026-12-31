import json
import numpy as np
from pathlib import Path
from huggingface_hub import hf_hub_download
from llama_cpp import Llama

posts_path = Path("data/processed/posts.json")
levels_path = Path("data/processed/levels.json")
out_json_path = Path("data/processed/ranked_memorial.json")
out_md_path = Path("data/processed/ROADMAP.md")

posts = json.loads(posts_path.read_text(encoding="utf-8"))
levels = json.loads(levels_path.read_text(encoding="utf-8"))

# Скачиваем GGUF-версию BAAI/bge-m3 (мультиязычная + математика + код)
REPO_ID = "gpustack/bge-m3-GGUF"
FILENAME = "bge-m3-Q8_0.gguf"

print(f"Проверяем/скачиваем {REPO_ID} ({FILENAME})...")
model_path = hf_hub_download(repo_id=REPO_ID, filename=FILENAME)

# n_gpu_layers=-1 выгружает все слои трансформера в видеопамять AMD через Vulkan
print("Инициализация модели на AMD Vulkan...")
llm = Llama(
    model_path=model_path,
    embedding=True,
    n_gpu_layers=-1,
    n_ctx=2048,
    verbose=False
)

def get_embeddings(texts, label=""):
    embs = []
    total = len(texts)
    for i, t in enumerate(texts):
        # Обрезаем слишком длинные тексты с запасом под контекст
        clean_t = t[:3500] if t.strip() else "empty"
        vec = np.array(llm.embed(clean_t), dtype=np.float32)
        # Если модель вернула поэлементные токены (2D), усредняем (mean pooling)
        if vec.ndim == 2:
            vec = vec.mean(axis=0)
        norm = np.linalg.norm(vec)
        if norm > 0:
            vec = vec / norm
        embs.append(vec)
        if (i + 1) % 100 == 0 or (i + 1) == total:
            print(f"  [{label}] {i + 1}/{total}")
    return np.vstack(embs)

print("Векторизуем паспорта 1010 уровней Lean 4...")
level_texts = [lvl["passport"] for lvl in levels]
level_embs = get_embeddings(level_texts, "Levels")

text_posts = [p for p in posts if p["has_text"]]
print("Векторизуем текстовые посты...")
post_texts = [p["text"] for p in text_posts]
post_embs = get_embeddings(post_texts, "Posts")

# Косинусное сходство через матричное умножение (векторы уже L2-нормализованы)
sim_matrix = np.matmul(post_embs, level_embs.T)

ranked_results = []
for idx, post in enumerate(text_posts):
    scores = sim_matrix[idx]
    top_indices = np.argsort(scores)[::-1][:3]
    matches = []
    for lvl_idx in top_indices:
        lvl = levels[int(lvl_idx)]
        matches.append({
            "score": round(float(scores[lvl_idx]), 4),
            "game": lvl["game"],
            "world": lvl["world"],
            "level_num": lvl["level_num"],
            "title": lvl["title"],
            "tactics_unlocked": lvl["cum_tactics_count"],
            "theorems_unlocked": lvl["cum_theorems_count"]
        })

    best = matches[0]
    if best["score"] >= 0.52:
        tier = "🟢 Выкупается играми"
    elif best["score"] >= 0.42:
        tier = "🟡 На границе игр / нужен базовый Mathlib"
    else:
        tier = "🔴 Хардкор Mathlib (вне базовых игр)"

    post["lean_match"] = {
        "tier": tier,
        "best_score": best["score"],
        "top_matches": matches
    }
    ranked_results.append(post)

ranked_results.sort(key=lambda x: x["lean_match"]["best_score"], reverse=True)
out_json_path.write_text(json.dumps(ranked_results, ensure_ascii=False, indent=2), encoding="utf-8")

md_lines = ["# Карта выкупаемости мемориала besttheorems (bge-m3 + AMD Vulkan)\n"]
for p in ranked_results:
    lm = p["lean_match"]
    m1 = lm["top_matches"][0]
    preview = p["text"].replace("\n", " ")
    if len(preview) > 140:
        preview = preview[:140] + "..."
    md_lines.append(f"### Пост #{p['index']} ({p['date']}) — {lm['tier']} (score: {lm['best_score']})")
    md_lines.append(f"> {preview}\n")
    md_lines.append(f"- **Точка входа:** `{m1['game']}` → Мир `{m1['world']}` → Уровень `{m1['title']}` (инвентарь: {m1['tactics_unlocked']} тактик, {m1['theorems_unlocked']} теорем)")
    if len(lm["top_matches"]) > 1:
        m2 = lm["top_matches"][1]
        md_lines.append(f"- **Альтернатива:** `{m2['game']}` → `{m2['world']}` (`{m2['title']}`, score: {m2['score']})")
    md_lines.append("")

out_md_path.write_text("\n".join(md_lines), encoding="utf-8")
print(f"\nГотово! Прогон завершен:\n1. {out_json_path}\n2. {out_md_path}")
