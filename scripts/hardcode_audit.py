import ast
import re
import sys
import subprocess
from pathlib import Path

ALLOWED_NUMS = {-1, 0, 1, 2, 3, 4, 10, 15, 25, 100}
ALLOWED_STRINGS = {
    "utf-8", "empty", "ALL", "definitions", "theorems", "tactics", "hidden",
    "world", "level", "name", "displayName", "category", "altTitle", "worlds",
    "edges", "nodes", "levels", "statement", "title", "inventory", "from",
    "source", "to", "target", "input_ids", "attention_mask", "token_type_ids",
    "np", "CPUExecutionProvider", "index", "date", "text", "has_text",
    "completed_games", "paths", "model", "profile", "stopwords", "templates",
    "config.json", "__main__"
}

PATH_RE = re.compile(r"(?:[a-zA-Z0-9_.-]+/){2,}[a-zA-Z0-9_.-]+|\.(?:json|md|txt|onnx|py|gguf)$")
URL_RE = re.compile(r"https?://|\.com|\.org|\.ru|\.de")
CYRILLIC_RE = re.compile(r"[А-Яа-яЁё]")

def audit_file(filepath: Path) -> list[str]:
    if filepath.name == "hardcode_audit.py":
        return []
    source = filepath.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(filepath))
    errors = []

    for node in ast.walk(tree):
        # 1. Запрет на кириллицу, зашитые пути, файлы и домены в строках
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            val = node.value.strip()
            if CYRILLIC_RE.search(val):
                preview = val[:40] + ("..." if len(val) > 40 else "")
                errors.append(f"  [Строка {node.lineno}] Кириллица в коде: {preview!r} -> вынести в config.json")
                continue
            if val in ALLOWED_STRINGS or len(val) <= 2:
                continue
            if PATH_RE.search(val) or URL_RE.search(val):
                errors.append(f"  [Строка {node.lineno}] Зашитый путь/файл/URL: {val!r} -> вынести в config.json")

        # 2. Запрет на магические числа вне базовых индексов
        elif isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            if node.value not in ALLOWED_NUMS:
                errors.append(f"  [Строка {node.lineno}] Магическое число: {node.value!r} -> вынести в config.json")

        # 3. Запрет на крупные захардкоженные словари/множества/списки данных на уровне модуля
        elif isinstance(node, ast.Assign) and getattr(node, "col_offset", 0) == 0:
            if isinstance(node.value, (ast.Dict, ast.Set, ast.List)) and len(getattr(node.value, "keys", getattr(node.value, "elts", []))) >= 3:
                names = [t.id for t in node.targets if isinstance(t, ast.Name)]
                errors.append(f"  [Строка {node.lineno}] Хардкод структуры данных в переменной {names} -> перенести в config.json")

    return errors

def main():
    args = sys.argv[1:]
    if not args:
        targets = sorted(Path("scripts").glob("*.py"))
    else:
        targets = [Path(args[0])]

    all_errors = {}
    for t in targets:
        if t.exists() and t.suffix == ".py":
            errs = audit_file(t)
            if errs:
                all_errors[str(t)] = errs

    if all_errors:
        print("🛑 HARDCODE AUDIT FAILED! Запуск/коммит заблокирован:\n", file=sys.stderr)
        for fname, errs in all_errors.items():
            print(f"Файл: {fname}", file=sys.stderr)
            for e in errs:
                print(e, file=sys.stderr)
        sys.exit(1)

    print("✅ Hardcode audit пройден чисто.")
    if args and Path(args[0]).exists():
        cmd = [sys.executable] + args
        sys.exit(subprocess.call(cmd))

if __name__ == "__main__":
    main()
