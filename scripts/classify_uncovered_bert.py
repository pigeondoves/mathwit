import sys
import json
import numpy as np
import onnxruntime as ort
from pathlib import Path
from transformers import AutoTokenizer
from huggingface_hub import hf_hub_download

def load_cfg():
    cfg_file = sys.argv[1] if len(sys.argv) > 1 else "config.json"
    return json.loads(Path(cfg_file).read_text(encoding="utf-8"))

def mean_pool(last_hidden, mask, eps):
    mask_exp = np.expand_dims(mask, -1).astype(np.float32)
    summed = np.sum(last_hidden * mask_exp, axis=1)
    counts = np.clip(mask_exp.sum(axis=1), a_min=eps, a_max=None)
    return summed / counts

def normalize_rows(mat, eps, center=False):
    if center and mat.shape[0] > 1:
        mat = mat - np.mean(mat, axis=0, keepdims=True)
    norm = np.linalg.norm(mat, axis=1, keepdims=True)
    return mat / np.clip(norm, a_min=eps, a_max=None)

def encode_texts(texts, tokenizer, session, max_len, eps, center=False):
    enc = tokenizer(texts, padding=True, truncation=True, max_length=max_len, return_tensors="np")
    inputs = {
        "input_ids": enc["input_ids"].astype(np.int64),
        "attention_mask": enc["attention_mask"].astype(np.int64)
    }
    if "token_type_ids" in [i.name for i in session.get_inputs()]:
        inputs["token_type_ids"] = enc.get("token_type_ids", np.zeros_like(enc["input_ids"])).astype(np.int64)
    out = session.run(None, inputs)[0]
    pooled = mean_pool(out, enc["attention_mask"], eps)
    return normalize_rows(pooled, eps, center=center)

def main():
    cfg = load_cfg()
    paths = cfg["paths"]
    m_cfg = cfg["model"]
    bt = cfg["bert_theories"]
    ood_tok = cfg["symbolic"]["ood_token"]
    eps = m_cfg["epsilon"]
    plen = bt["preview_len"]
    do_center = bt.get("center_embeddings", False)

    recs = json.loads(Path(paths["symbolic_json"]).read_text(encoding="utf-8"))
    specs = json.loads(Path(paths["uncovered_specs"]).read_text(encoding="utf-8"))
    uncovered = [r for r in recs if r["required"] == [ood_tok] and not r["community_quests"]]

    model_id = m_cfg["repo_id"]
    onnx_file = hf_hub_download(repo_id=model_id, filename=m_cfg["onnx_file"])
    tokenizer = AutoTokenizer.from_pretrained(model_id)
    session = ort.InferenceSession(onnx_file, providers=["CPUExecutionProvider"])

    domains = bt["domains"]
    dom_anchors = [f"{d['name']}: {d['anchor']}" for d in domains]
    dom_embs = encode_texts(dom_anchors, tokenizer, session, m_cfg["max_length"], eps, center=do_center)

    post_texts = [r["text"] for r in uncovered]
    post_embs = encode_texts(post_texts, tokenizer, session, m_cfg["max_length"], eps, center=do_center)
    sims = np.matmul(post_embs, dom_embs.T)

    grouped = {d["id"]: [] for d in domains}
    classified_records = []

    for i, r in enumerate(uncovered):
        best_idx = int(np.argmax(sims[i]))
        best_score = float(sims[i][best_idx])
        dom = domains[best_idx]
        sp = specs.get(str(r["index"]), {})
        item = {
            "index": r["index"],
            "date": r["date"],
            "text": r["text"],
            "theory_id": dom["id"],
            "theory_name": dom["name"],
            "bert_score": round(best_score, 4),
            "status": sp.get("status", ""),
            "lean_spec": sp.get("lean", ""),
            "missing_mathlib": sp.get("missing", ", ".join(dom["missing_types"])),
            "mathlib_imports": dom["mathlib_imports"],
            "alt_games": dom["alt_games"]
        }
        grouped[dom["id"]].append(item)
        classified_records.append(item)

    md_lines = [bt["title"] + "\n"]
    for d in domains:
        items = grouped[d["id"]]
        md_lines.append(bt["fmt_sec"].format(name=d["name"], id=d["id"], count=len(items)))
        md_lines.append(bt["fmt_imp"].format(imports=", ".join(d["mathlib_imports"])))
        md_lines.append(bt["fmt_miss"].format(missing=", ".join(d["missing_types"])))
        md_lines.append(bt["fmt_alt"].format(alts=", ".join(d["alt_games"])))
        for it in sorted(items, key=lambda x: -x["bert_score"]):
            md_lines.append(bt["fmt_item"].format(
                index=it["index"],
                score=it["bert_score"],
                status=it["status"],
                preview=it["text"][:plen],
                lean=it["lean_spec"],
                missing=it["missing_mathlib"]
            ))
        md_lines.append("")

    out_md = Path(paths["uncovered_md"])
    out_md.write_text("\n".join(md_lines), encoding="utf-8")
    Path(paths["uncovered_json"]).write_text(json.dumps(classified_records, ensure_ascii=False, indent=2), encoding="utf-8")
    print(bt["msg_done"].format(cnt=len(uncovered), domains=len(domains), out=out_md))

if __name__ == "__main__":
    main()
