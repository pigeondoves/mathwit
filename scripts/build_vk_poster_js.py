import sys
import json
import sqlite3
from pathlib import Path

def load_cfg():
    cfg_file = sys.argv.pop(1) if len(sys.argv) > 1 else "config.json"
    return json.loads(Path(cfg_file).read_text(encoding="utf-8"))

def main():
    cfg = load_cfg()
    paths = cfg.get("paths")
    vp = cfg.get("vk_poster")
    klen = vp.get("match_key_len")

    conn = sqlite3.connect(paths.get("unified_sqlite"))
    rows = conn.execute("""
        SELECT post_id, checksum, action_hint
        FROM posts_catalog
        WHERE category != 'NOISE' AND action_hint != '' AND checksum != ''
        ORDER BY post_id
    """).fetchall()

    by_checksum = dict()
    for pid, csum, hint in rows:
        if csum not in by_checksum:
            by_checksum.update({csum: {"pid": pid, "hint": hint}})

    payload = {
        "byChecksum": by_checksum,
        "cfg": {
            "keyLen": klen,
            "readMs": vp.get("read_delay_ms"),
            "openMs": vp.get("open_form_delay_ms"),
            "typeMs": vp.get("type_delay_ms"),
            "afterSendMs": vp.get("after_send_delay_ms"),
            "betweenMs": vp.get("between_posts_delay_ms"),
            "batchSize": vp.get("batch_size"),
            "coffeeMs": vp.get("coffee_break_ms"),
            "maxPerSession": vp.get("max_per_session"),
            "scrollPx": vp.get("scroll_step_px"),
            "scrollMs": vp.get("scroll_delay_ms"),
            "maxEmptyScrolls": vp.get("max_empty_scrolls")
        }
    }

    js_code = vp.get("js_template").replace("__PAYLOAD__", json.dumps(payload, ensure_ascii=False))

    out_p = Path(paths.get("vk_poster_js"))
    out_p.write_text(js_code, encoding="utf-8")
    print(vp.get("msg_done").format(out=out_p, cnt=len(by_checksum), rows=len(rows)))

if __name__ == "__main__":
    main()
