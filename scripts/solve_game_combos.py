import re
import sys
import json
import sqlite3
import numpy as np
import onnxruntime as ort
from pathlib import Path
from transformers import AutoTokenizer
from huggingface_hub import hf_hub_download

def load_cfg():
    cfg_file = sys.argv.pop(1) if len(sys.argv) > 1 else "config.json"
    return json.loads(Path(cfg_file).read_text(encoding="utf-8"))

def mean_pool(last_hidden, mask, eps):
    mask_exp = np.expand_dims(mask, -1).astype(np.float32)
    summed = np.sum(last_hidden * mask_exp, axis=1)
    counts = np.clip(mask_exp.sum(axis=1), a_min=eps, a_max=None)
    return summed / counts

def normalize_rows(mat, eps, center=True):
    if center and list(mat.shape).pop(0) > 1:
        mat = mat - np.mean(mat, axis=0, keepdims=True)
    norm = np.linalg.norm(mat, axis=1, keepdims=True)
    return mat / np.clip(norm, a_min=eps, a_max=None)

def encode_texts(texts, tokenizer, session, max_len, eps):
    enc = tokenizer(texts, padding=True, truncation=True, max_length=max_len, return_tensors="np")
    inputs = {
        "input_ids": enc.get("input_ids").astype(np.int64),
        "attention_mask": enc.get("attention_mask").astype(np.int64)
    }
    in_names = list((i.name for i in session.get_inputs()))
    if "token_type_ids" in in_names:
        inputs.update({"token_type_ids": enc.get("token_type_ids", np.zeros_like(enc.get("input_ids"))).astype(np.int64)})
    out = list(session.run(None, inputs)).pop(0)
    pooled = mean_pool(out, enc.get("attention_mask"), eps)
    return normalize_rows(pooled, eps, center=True)

def build_game_profiles(conn, flt, camel_re, max_chars):
    games = conn.execute("SELECT game_id, source_type, title FROM games ORDER BY source_type, game_id").fetchall()
    kinds = flt.get("allowed_kinds")
    placeholders = ",".join("?" for _ in kinds)
    ign_pref = tuple(flt.get("ignore_prefixes"))
    ign_exact = set(flt.get("ignore_exact"))
    min_len = flt.get("min_name_len")

    profiles = list()
    for gid, stype, title in games:
        rows = conn.execute(f"""
            SELECT l.world, l.file_path, i.name, i.display_name, i.doc
            FROM inventory_items i
            JOIN levels l ON i.level_id = l.id
            WHERE l.game_id = ? AND i.kind IN ({placeholders})
        """, (gid,) + tuple(kinds)).fetchall()

        sym_set = set()
        text_chunks = list((f"{title} ({gid}):",))
        seen_worlds = set()

        for world, fpath, name, disp, doc in rows:
            for token in (name, disp):
                if token and len(token) >= min_len and token not in ign_exact and not any(token.startswith(pr) for pr in ign_pref):
                    sym_set.add(token)
                    human = re.sub(camel_re, " ", token).lower().strip()
                    if human:
                        text_chunks.append(human)
            if world and world not in seen_worlds:
                seen_worlds.add(world)
                text_chunks.append(re.sub(camel_re, " ", world).lower().strip())
            if doc:
                text_chunks.append(doc.strip())

        full_desc = " ".join(text_chunks)
        profiles.append({
            "game_id": gid,
            "source_type": stype,
            "title": title,
            "symbols": sym_set,
            "text": full_desc
        })
    return profiles

def main():
    cfg = load_cfg()
    paths = cfg.get("paths")
    m_cfg = cfg.get("model")
    flt = cfg.get("sqlite_filter")
    gc = cfg.get("game_combos")
    ood_tok = cfg.get("symbolic").get("ood_token")
    camel_re = cfg.get("nlp").get("camel_split_re")
    eps = m_cfg.get("epsilon")

    conn = sqlite3.connect(paths.get("unified_sqlite"))
    cols = list((list(r).pop(1) for r in conn.execute("PRAGMA table_info(posts_catalog)").fetchall()))
    if "game_combo" not in cols:
        conn.execute("ALTER TABLE posts_catalog ADD COLUMN game_combo TEXT NOT NULL DEFAULT ''")

    profiles = build_game_profiles(conn, flt, camel_re, gc.get("max_game_doc_chars"))
    ptypes = json.loads(Path(paths.get("post_types")).read_text(encoding="utf-8"))

    target_cats = gc.get("target_categories")
    ph = ",".join("?" for _ in target_cats)
    post_rows = conn.execute(f"""
        SELECT post_id, category, theory_domain, lean_spec, missing_mathlib, preview
        FROM posts_catalog
        WHERE category IN ({ph})
        ORDER BY post_id
    """, tuple(target_cats)).fetchall()

    model_id = m_cfg.get("repo_id")
    onnx_file = hf_hub_download(repo_id=model_id, filename=m_cfg.get("onnx_file"))
    tokenizer = AutoTokenizer.from_pretrained(model_id)
    session = ort.InferenceSession(onnx_file, providers=list(("CPUExecutionProvider",)))

    game_texts = list((g.get("text") for g in profiles))
    game_embs = encode_texts(game_texts, tokenizer, session, m_cfg.get("max_length"), eps)

    post_queries = list((f"{list(r).pop(2)} {list(r).pop(4)} {list(r).pop()}" for r in post_rows))
    post_embs = encode_texts(post_queries, tokenizer, session, m_cfg.get("max_length"), eps)
    vec_sims = np.matmul(post_embs, game_embs.T)

    w_sym = gc.get("symbolic_weight")
    w_vec = gc.get("vector_weight")
    top_k = gc.get("top_k_games")
    hundred = int(10 * 10)
    one_f = float(1)

    post_results = list()
    post_top_sets = list()

    for idx, row in enumerate(post_rows):
        pid, cat, dom, lean, miss, prev = row
        req_tags = set(r for r in ptypes.get(str(pid), ()) if r != ood_tok)
        miss_tokens = set(t.strip() for t in miss.split(",") if len(t.strip()) >= flt.get("min_name_len"))
        target_syms = req_tags | miss_tokens

        chosen_indices = list()
        covered_syms = set()
        cum_vec = np.zeros(list(game_embs.shape).pop(1), dtype=np.float32)

        for _ in range(top_k):
            best_g = None
            best_gain = -one_f
            for g_i, g_prof in enumerate(profiles):
                if g_i in chosen_indices:
                    continue
                new_syms = covered_syms | (target_syms & g_prof.get("symbols"))
                sym_cov = (len(new_syms) / len(target_syms)) if target_syms else float(vec_sims[idx, g_i] > 0)
                cand_vec = cum_vec + game_embs[g_i]
                cand_norm = float(np.linalg.norm(cand_vec))
                vec_score = float(np.dot(post_embs[idx], cand_vec / max(cand_norm, eps)))
                total_score = w_sym * sym_cov + w_vec * max(vec_score, 0.0)
                if total_score > best_gain:
                    best_gain = total_score
                    best_g = g_i
            if best_g is not None:
                chosen_indices.append(best_g)
                covered_syms |= (target_syms & profiles[best_g].get("symbols"))
                cum_vec = cum_vec + game_embs[best_g]

        combo_names = list((profiles[g_i].get("game_id") for g_i in chosen_indices))
        combo_str = " + ".join(combo_names)
        pct = min(hundred, max(0, int(round(best_gain * hundred))))

        conn.execute("UPDATE posts_catalog SET game_combo = ? WHERE post_id = ?", (combo_str, pid))
        post_results.append({
            "pid": pid,
            "cat": cat,
            "dom": dom,
            "pct": pct,
            "preview": prev,
            "combo": combo_str
        })
        post_top_sets.append(set(combo_names))

    conn.commit()

    # Глобальный жадный маршрут (Greedy Set Cover)
    uncovered_post_ids = set(range(len(post_top_sets)))
    selected_global = list()
    greedy_lines = list()
    tot_posts = len(post_top_sets)

    for step in range(1, gc.get("greedy_steps") + 1):
        best_game = None
        best_hits = set()
        for g_prof in profiles:
            gid = g_prof.get("game_id")
            if gid in selected_global:
                continue
            hits = set(i for i in uncovered_post_ids if gid in post_top_sets[i])
            if len(hits) > len(best_hits):
                best_hits = hits
                best_game = (gid, g_prof.get("source_type"))
        if not best_game or not best_hits:
            break
        selected_global.append(list(best_game).pop(0))
        uncovered_post_ids -= best_hits
        cov_cnt = tot_posts - len(uncovered_post_ids)
        cov_pct = round(cov_cnt * hundred / max(tot_posts, 1), 1)
        greedy_lines.append(gc.get("fmt_greedy").format(
            step=step, game=list(best_game).pop(0), stype=list(best_game).pop(1), cov=cov_cnt, tot=tot_posts, pct=cov_pct
        ))

    md_lines = list((gc.get("title"), gc.get("sec_greedy")))
    md_lines.extend(greedy_lines)
    md_lines.append(gc.get("sec_posts"))
    for pr in sorted(post_results, key=lambda x: (-x.get("pct"), x.get("pid"))):
        md_lines.append(gc.get("fmt_post").format(
            pid=pr.get("pid"), cat=pr.get("cat"), dom=pr.get("dom"),
            score=pr.get("pct"), preview=pr.get("preview"), combo=pr.get("combo")
        ))

    out_md = Path(paths.get("combos_md"))
    out_md.write_text("\n".join(md_lines), encoding="utf-8")
    print(gc.get("msg_done").format(cnt=tot_posts, out=out_md))

if __name__ == "__main__":
    main()
