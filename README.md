# Memorial: Формализация и символьно-векторный аудит математических задач на Lean 4

Репозиторий сопоставляет архив из **153 постов** математического сообщества (`data/raw/vk_besttheorems_raw.txt`) с реальным инвентарём **24 игр и учебных тренажёров Lean 4** (14 официальных игр `lean4game` + 10 комьюнити-тренажёров и курсов `Mathlib4`).

## Структура проекта

- `config.json` — единый реестр путей, параметров ONNX BERT-модели (`paraphrase-multilingual-MiniLM-L12-v2`), словарей и шаблонов отчётов (нулевой хардкод в скриптах).
- `data/inventories/lean_games.sqlite` — **единая база данных SQLite**, содержащая:
  - `games` и `levels` — 24 игры/тренажёра и 459 уровней (`official` и `community`);
  - `inventory_items` — 3643 элемента доступного инструментария (`definition`, `theorem`, `tactic`, `statement`, `import`);
  - `posts_catalog` — полный каталог всех 153 постов с разметкой по категориям (`CAT_0_GAMES`, `CAT_1_LEAN_CORE`, `CAT_2_IN_MATHLIB`, `CAT_3_BEYOND_MATHLIB`, `NOISE`), доменами `Mathlib`, формализациями на Lean 4, связками игр (`game_combo`) и восполняющими исследовательскими репозиториями (`supplemental_projects`).
- `data/memorial/` — очищенные посты (`posts.json`), символьные сигнатуры (`post_types.json`) и формализации непокрытых постов на Lean 4 (`uncovered_lean_specs.json`).
- `data/reports/` — актуальные отчёты (`SYMBOLIC_ROADMAP.md`, `UNCOVERED_THEORIES.md`, `GAME_COMBOS_ROADMAP.md` и их JSON-версии).
- `scripts/` — рабочий пайплайн обработки, классификации, расчёта синергии игр и аудита кода (`hardcode_audit.py`).

## Рабочий пайплайн

3. `check_symbolic.py` — символьная верификация `Required ⊆ ActiveInventory` и генерация `SYMBOLIC_ROADMAP.md`.
4. `classify_uncovered_bert.py` — ONNX BERT-классификация непокрытых постов по разделам `Mathlib` (`UNCOVERED_THEORIES.md`).
5. `populate_posts_catalog.py` — сборка таблицы `posts_catalog` в `lean_games.sqlite` с привязкой восполняющих проектов.
6. `solve_game_combos.py` — гибридный решатель комбинаций игр (`Greedy Set Cover + ONNX MiniLM`) для выкупа задач (`GAME_COMBOS_ROADMAP.md`).
7. `hardcode_audit.py` — обязательная проверка всех скриптов на отсутствие хардкода перед запуском и коммитом.
