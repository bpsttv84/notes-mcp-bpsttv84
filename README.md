# Notes MCP Server — ДЗ 16

**Студент:** TARAS TARAN (`bpsttv84` на GitHub)
**Тема:** Notes (рекомендована з ТЗ — SQLite-backed CRUD без external API)
**Stack:** Python 3.10+, офіційний пакет `mcp>=1.2.0`, transport `stdio`, Claude Desktop як клієнт.

## Що експортує сервер

### Tools (4)

| Tool | Required args | Optional args | Призначення |
|---|---|---|---|
| `create_note` | `title: str` | `body: str`, `tags: list[str]` | Створити нотатку; теги lowercase + dedup |
| `search_notes` | `query: str` | `limit: int = 10` (cap 100), `tag: str` | Substring у title/body + опційно фільтр по тегу |
| `update_note` | `note_id: int` | `title: str`, `body: str`, `tags: list[str]` | Часткове оновлення; lazy перевірка існування |
| `delete_note` | `note_id: int` | — | Жорстке видалення |

### Resources (2)

| URI | Content | Логіка |
|---|---|---|
| `notes://all` | JSON array усіх нотаток (newest first) | `SELECT * FROM notes ORDER BY updated DESC` |
| `notes://stats` | total, tag histogram, recent 5, db_path | Aggregate over SQLite |

Всі tools і resources — **реальна логіка над SQLite** (`notes.db`), без stubs / mocks.

## Setup

### Передумови
- Python 3.10+ (тестовано на 3.12.10)
- Claude Desktop (Windows: Microsoft Store version OR standalone installer)

### Встановлення

```powershell
cd hw16-notes-mcp           # використовуйте ASCII-шлях: pywin32 (залежність mcp) не вантажить DLL з кириличного шляху
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
# Smoke test (optional):
python -c "from server import mcp; import asyncio; print(asyncio.run(mcp.list_tools()))"
```

### Підключення до Claude Desktop

1. Відкрити Claude Desktop config:
   - **Windows (Store version):** `%LOCALAPPDATA%\Packages\Claude_pzs8sxrjxfjjc\LocalCache\Roaming\Claude\claude_desktop_config.json`
   - **Windows (Standalone):** `%APPDATA%\Claude\claude_desktop_config.json`
   - **macOS:** `~/Library/Application Support/Claude/claude_desktop_config.json`
2. Додати блок `mcpServers.notes` (див. [claude_desktop_config.json](claude_desktop_config.json)).
   Якщо файл уже містить інші `mcpServers` — мержити ключі, не перезаписувати.
3. **Повністю закрити Claude Desktop** (System Tray → Exit, бо просте закриття вікна залишає процес у трей).
4. Запустити Claude Desktop знову → у меню чату має з'явитися індикатор MCP "notes" з 4 tools та 2 resources.

### Розташування DB

За замовчуванням `notes.db` поряд із `server.py`. Через env `NOTES_DB_PATH` можна перенаправити (у config у нас `C:\Users\taran\notes-mcp.db` — щоб DB не лежала в репозиторії).

## Три приклади діалогів

Скріншоти у [examples/](examples/) — нижче їх текстова реконструкція.

### 1. Створення з тегами (`create_note` з required + optional)

```
User: Створи нотатку "Підготовка до ДЗ-16" з тегами homework і mcp,
      body: "MCP сервер для notes з 4 tools і 2 resources".

Claude: [calls create_note(title="Підготовка до ДЗ-16",
         body="MCP сервер для notes з 4 tools і 2 resources",
         tags=["homework","mcp"])]
        → {"id": 1, "title": "Підготовка до ДЗ-16", ...}

        Створив нотатку #1. Теги: homework, mcp.
```

Демонструє: **обов'язкове поле** `title` + **обидва опційні** (`body`, `tags`).

### 2. Пошук з фільтром тегу (`search_notes` з optional `tag`)

```
User: Покажи всі мої нотатки з тегом homework.

Claude: [calls search_notes(query="", tag="homework", limit=10)]
        → [{"id": 1, "title": "Підготовка до ДЗ-16", ...}]

        Знайшов 1 нотатку: "Підготовка до ДЗ-16" з тегами [homework, mcp],
        оновлена 2026-05-29.
```

Демонструє: **optional argument** з custom branch у логіці (tag-only без query).

### 3. Робота через resource (`notes://stats`)

```
User: Скільки в мене всього нотаток і які теги найчастіші?

Claude: [reads resource notes://stats]
        → {"total_notes": 3, "tag_counts": {"homework": 2, "mcp": 1, ...},
           "recent": [...]}

        У тебе зараз 3 нотатки. Найчастіші теги:
        - homework (2 нотатки)
        - mcp (1 нотатка)
        Найновіша: "Підготовка до ДЗ-16" (2026-05-29).
```

Демонструє: **resource з реальною агрегаційною логікою** (не plain SELECT).

## Known limitations

- **Single-user / local storage.** Без auth, без shared DB. Кілька клієнтів зі стандартним шляхом `notes.db` будуть писати в одну й ту саму базу.
- **Substring search, не full-text.** `search_notes` робить `LOWER(title/body) LIKE %q%`. На сотнях нотаток OK, на тисячах варто перейти на FTS5.
- **Tags — comma-separated string у SQLite.** Простота над нормалізацією. Якщо тег містить кому, він зламає split — тому нормалізація прибирає пробіли і lowercase, але кому не екранує.
- **Без soft-delete.** `delete_note` — жорстке `DELETE FROM`. Прибрана нотатка повертається лише з бекапа.
- **Без транзакцій між викликами.** Кожен tool — окрема commit. Для multi-step операцій (update + delete) клієнт повинен сам контролювати порядок.
- **Resource caching.** Claude Desktop може кешувати `notes://all` між викликами; якщо потрібна свіжа дата — попросити «refresh» або викликати окремий `search_notes`.
- **Безпека шляху.** `NOTES_DB_PATH` приймається з env як є. Не запускайте сервер з недовіреним env.

## Файли в репозиторії

```
notes-mcp-bpsttv84/
├── server.py                      # MCP сервер (FastMCP)
├── requirements.txt               # mcp>=1.2.0
├── claude_desktop_config.json     # приклад для копіювання у користувацький config
├── README.md                      # цей файл
└── examples/                      # 3 скріни діалогів у Claude Desktop
    ├── 01-create-note.png
    ├── 02-search-by-tag.png
    └── 03-stats-resource.png
```

`notes.db` і `.venv/` — у `.gitignore` (не комітяться).
