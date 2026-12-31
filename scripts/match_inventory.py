import re
import sys
import json
import numpy as np
import onnxruntime as ort
from pathlib import Path
from collections import deque
from transformers import AutoTokenizer
from huggingface_hub import hf_hub_download

def load_cfg():
    cfg_file = sys.argv[1] if len(sys.argv) > 1 else "config.json"
    return json.loads(Path(cfg_file).read_text(encoding="utf-8"))

def get_prereq_worlds(game_info, target_world):
    edges = game_info.get("worlds", {}).get("edges", [])
    parents = {}
    for edge in edges:
        if isinstance(edge, list) and len(edge) >= 2:
            parents.setdefault(edge[1], []).append(edge[0])
        elif isinstance(edge, dict):
            src = edge.get("from") or edge.get("source")
            dst = edge.get("to") or edge.get("target")
            if src and dst:
                parents.setdefault(dst, []).append(src)
    visited = set()
    q = deque([target_world])
    while q:
        curr = q.popleft()
        if curr in visited:
            continue
        visited.add(curr)
        for p in parents.get(curr, []):
            if p not in visited:
                q.append(p)
    visited.discard(target_world)
    return visited

def build_all_tools(db, camel_re):
    all_items = []
    for game_id, g in db.items():
        g_title = g.get("title", game_id)
        nodes = g.get("worlds", {}).get("nodes", {})
        inv = g.get("inventory", {})
        for kind in ("definitions", "theorems"):
            for item in inv.get(kind, []):
                if item.get("hidden"):
                    continue
                w = item.get("world") or ""
                lvl = item.get("level") or 0
                w_node = nodes.get(w, {})
                lvls = w_node.get("levels", [])
                lvl_stmt = lvls[lvl - 1].get("statement", "") if (isinstance(lvls, list) and 1 <= lvl <= len(lvls)) else ""
                name = item.get("displayName") or item.get("name", "")
                human_name = re.sub(camel_re, " ", name).lower().strip()
                cat = item.get("category", "")
                sig = item.get("altTitle", "")
                doc = item.get("doc", "")
                w_title = w_node.get("title", w)
                desc = f"{g_title} | {w_title}: {human_name} ({cat}) {sig} {doc} {lvl_stmt}".strip()
                all_items.append({
                    "uid": f"{game_id}:{kind}:{item.get('name')}",
                    "game": game_id,
                    "kind": kind,
                    "world": w,
                    "level": lvl,
                    "name": name,
                    "desc": desc
                })
    return all_items

def get_unlocked_uids(db, profile):
    unlocked = set()
    def mark_game(game_id, allowed_worlds=None, current_world=None, max_lvl=None):
        g = db.get(game_id)
        if not g:
            return
        for kind in ("definitions", "theorems"):
            for item in g.get("inventory", {}).get(kind, []):
                if item.get("hidden"):
                    continue
                w = item.get("world") or ""
                lvl = item.get("level") or 0
                if allowed_worlds == "ALL" or (current_world and w == current_world and lvl <= max_lvl) or (allowed_worlds and w in allowed_worlds):
                    unlocked.add(f"{game_id}:{kind}:{item.get('name')}")

    for cg in profile.get("completed_games", []):
        mark_game(cg, allowed_worlds="ALL")
    if profile.get("target"):
        tg, tw, tl = profile["target"]
        mark_game(tg, allowed_worlds=get_prereq_worlds(db.get(tg, {}), tw), current_world=tw, max_lvl=tl)
    return unlocked

def extract_post_units(text, nlp_cfg, min_len):
    clean = re.sub(nlp_cfg["clean_signature_re"], "", text.strip()).strip()
    tag_re = nlp_cfg["hashtag_re"]
    tags = [t.lstrip("#").replace("_", " ") for t in re.findall(tag_re, clean)]
    no_tags = re.sub(tag_re, "", clean).strip()
    raw_sents = re.split(nlp_cfg["sentence_split_re"], no_tags)
    sents = [s.strip() for s in raw_sents if len(s.strip()) >= min_len]
    if no_tags and no_tags not in sents:
        sents.append(no_tags)
    units = list(dict.fromkeys(sents + tags))
    return clean, (units if units else [clean])

def encode_centered(texts, tokenizer, session, has_tti, m_cfg):
    out_list = []
    bs = m_cfg["batch_size"]
    ml = m_cfg["max_length"]
    eps = m_cfg["epsilon"]
    for i in range(0, len(texts), bs):
        batch = [t if t.strip() else "empty" for t in texts[i:i + bs]]
        enc = tokenizer(batch, padding=True, truncation=True, max_length=ml, return_tensors="np")
        inputs = {
            "input_ids": enc["input_ids"].astype(np.int64),
            "attention_mask": enc["attention_mask"].astype(np.int64)
        }
        if has_tti:
            inputs["token_type_ids"] = np.zeros_like(inputs["input_ids"], dtype=np.int64)
        res = session.run(None, inputs)[0]
        mask = np.expand_dims(inputs["attention_mask"], -1).astype(np.float32)
        emb = np.sum(res * mask, axis=1) / np.clip(mask.sum(axis=1), eps, None)
        out_list.append(emb)
    mat = np.vstack(out_list)
    mat = mat - mat.mean(axis=0, keepdims=True)
    return mat / np.clip(np.linalg.norm(mat, axis=1, keepdims=True), eps, None)

def main():
    cfg = load_cfg()
    paths = cfg["paths"]
    m_cfg = cfg["model"]
    rep = cfg["report"]

    db = json.loads(Path(paths["games_db"]).read_text(encoding="utf-8"))
    posts = json.loads(Path(paths["posts"]).read_text(encoding="utf-8"))

    all_tools = build_all_tools(db, cfg["nlp"]["camel_split_re"])
    unlocked_uids = get_unlocked_uids(db, cfg["profile"])
    active_indices = [i for i, t in enumerate(all_tools) if t["uid"] in unlocked_uids]
    print(rep["msg_stats"].format(total=len(all_tools), unlocked=len(active_indices)), flush=True)

    tokenizer = AutoTokenizer.from_pretrained(m_cfg["repo_id"])
    model_file = hf_hub_download(repo_id=m_cfg["repo_id"], filename=m_cfg["onnx_file"])
    session = ort.InferenceSession(model_file, providers=["CPUExecutionProvider"])
    has_tti = any(inp.name == "token_type_ids" for inp in session.get_inputs())

    all_tool_embs = encode_centered([t["desc"] for t in all_tools], tokenizer, session, has_tti, m_cfg)
    active_tool_embs = all_tool_embs[active_indices]
    active_tools = [all_tools[i] for i in active_indices]

    text_posts = [p for p in posts if p["has_text"]]
    parsed_posts = []
    unique_units = set()
    for p in text_posts:
        clean_txt, units = extract_post_units(p["text"], cfg["nlp"], m_cfg["min_clause_len"])
        parsed_posts.append((p, clean_txt, units))
        unique_units.update(units)

    unit_list = sorted(unique_units)
    unit_embs = encode_centered(unit_list, tokenizer, session, has_tti, m_cfg)

    sim_active = np.matmul(unit_embs, active_tool_embs.T)
    sim_global = np.matmul(unit_embs, all_tool_embs.T)

    unit_stats = {}
    for ui, unit in enumerate(unit_list):
        aj = int(np.argmax(sim_active[ui]))
        gj = int(np.argmax(sim_global[ui]))
        gtool = all_tools[gj]
        unit_stats[unit] = {
            "active_score": float(sim_active[ui, aj]),
            "active_tool": active_tools[aj]["name"],
            "global_score": float(sim_global[ui, gj]),
            "global_tool": f"{gtool['name']} ({gtool['game']}:{gtool['world']})"
        }

    ood_thr = m_cfg["ood_threshold"]
    unl_thr = m_cfg["unlocked_threshold"]

    results = []
    for p, clean_txt, units in parsed_posts:
        scored = [(unit_stats[u]["active_score"], unit_stats[u]["global_score"], u, unit_stats[u]) for u in units]
        scored.sort(key=lambda x: x[0])
        b_active, b_global, b_unit, b_info = scored[0]
        g_min = min(x[1] for x in scored)

        if g_min < ood_thr:
            status = rep["badge_ood"]
        elif b_active >= unl_thr:
            status = rep["badge_ok"]
        else:
            status = rep["badge_lock"]

        results.append({
            "index": p["index"],
            "date": p["date"],
            "status": status,
            "text": clean_txt,
            "bottleneck_active": round(b_active, 4),
            "bottleneck_global": round(g_min, 4),
            "weakest_clause": b_unit,
            "closest_active_tool": b_info["active_tool"],
            "closest_global_tool": b_info["global_tool"]
        })

    results.sort(key=lambda x: (x["bottleneck_active"], x["bottleneck_global"]), reverse=True)
    out_md = Path(paths["out_md"])
    prof = cfg["profile"]
    lines = [
        rep["title"],
        f"{rep['lbl_completed']} `{', '.join(prof['completed_games'])}`",
        f"{rep['lbl_target']} `{prof['target'][0]}` -> `{prof['target'][1]}` -> `{prof['target'][2]}`\n",
        rep["sec_top"]
    ]
    plen = rep["preview_len"]
    for r in results[:rep["top_n"]]:
        preview = r["text"].replace("\n", " ")[:plen]
        lines.append(rep["fmt_post"].format(status=r["status"], index=r["index"], score=r["bottleneck_active"], gscore=r["bottleneck_global"], preview=preview))
        lines.append(rep["fmt_weakest"].format(term=r["weakest_clause"], tool=r["closest_active_tool"], score=r["bottleneck_active"], gtool=r["closest_global_tool"], gscore=r["bottleneck_global"]))

    lines.append("\n" + rep["sec_bottom"])
    for r in results[-rep["bottom_n"]:]:
        preview = r["text"].replace("\n", " ")[:plen]
        lines.append(rep["fmt_post"].format(status=r["status"], index=r["index"], score=r["bottleneck_active"], gscore=r["bottleneck_global"], preview=preview))
        lines.append(rep["fmt_weakest"].format(term=r["weakest_clause"], tool=r["closest_active_tool"], score=r["bottleneck_active"], gtool=r["closest_global_tool"], gscore=r["bottleneck_global"]))

    out_md.write_text("\n".join(lines), encoding="utf-8")
    Path(paths["out_json"]).write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(rep["msg_done"].format(path=out_md))


if __name__ == "__main__":
    main()
