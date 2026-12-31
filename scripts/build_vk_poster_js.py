import re
import sys
import json
import sqlite3
from pathlib import Path

def load_cfg():
    cfg_file = sys.argv.pop(1) if len(sys.argv) > 1 else "config.json"
    return json.loads(Path(cfg_file).read_text(encoding="utf-8"))

def norm_key(s, max_len, strip_re):
    cleaned = re.sub(r"\s+", " ", (s or "").strip()).lower()
    cleaned = re.sub(strip_re, "", cleaned)
    return cleaned[:max_len]

def main():
    cfg = load_cfg()
    paths = cfg.get("paths")
    vp = cfg.get("vk_poster")
    klen = vp.get("match_key_len")
    strip_re = vp.get("strip_non_alnum_re")

    conn = sqlite3.connect(paths.get("unified_sqlite"))
    rows = conn.execute("""
        SELECT post_id, vk_id, preview, action_hint
        FROM posts_catalog
        WHERE category != 'NOISE' AND action_hint != ''
        ORDER BY post_id
    """).fetchall()

    by_vk_id = dict()
    by_text_key = dict()

    for pid, vk_id, prev, hint in rows:
        entry = {"pid": pid, "hint": hint}
        if vk_id:
            by_vk_id.update({vk_id: entry})
        tk = norm_key(prev, klen, strip_re)
        if tk:
            by_text_key.update({tk: entry})

    payload = {
        "byVkId": by_vk_id,
        "byTextKey": by_text_key,
        "cfg": {
            "keyLen": klen,
            "readMs": vp.get("read_delay_ms"),
            "openMs": vp.get("open_form_delay_ms"),
            "typeMs": vp.get("type_delay_ms"),
            "afterSendMs": vp.get("after_send_delay_ms"),
            "betweenMs": vp.get("between_posts_delay_ms"),
            "batchSize": vp.get("batch_size"),
            "coffeeMs": vp.get("coffee_break_ms"),
            "scrollPx": vp.get("scroll_step_px"),
            "scrollMs": vp.get("scroll_delay_ms"),
            "maxEmptyScrolls": vp.get("max_empty_scrolls")
        }
    }

    js_code = vp.get("js_template").replace("__PAYLOAD__", json.dumps(payload, ensure_ascii=False))

    out_p = Path(paths.get("vk_poster_js"))
    out_p.write_text(js_code, encoding="utf-8")
    print(vp.get("msg_done").format(out=out_p, cnt=len(rows)))

if __name__ == "__main__":
    main()
