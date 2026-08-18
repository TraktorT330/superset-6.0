# Миграция Superset 6.0 → 6.1 — что наложено поверх ванильного 6.1

> Документ восстановлен из фактов рабочего дерева (исходный чат миграции не сохранился).
> База сравнения — коммит `c83fb2bb` (**6.1.0 RC3**). Дельта = `git diff` + новые файлы.
> Сгенерировано: 2026-06-08.

Быстрая проверка дельты:

```bash
git diff --stat                       # отслеживаемые правки vs 6.1.0 RC3
git ls-files --others --exclude-standard   # новые файлы (superset_filter_link.py)
```

Затронуто: `docker-compose-non-dev.yml`, `docker/.env`,
`docker/pythonpath_dev/superset_config.py`, `superset/views/datasource/schemas.py`,
`superset/views/datasource/views.py`, **+ новый** `superset_filter_link.py`.

---

## 1. Стратегия деплоя: blue-green 6.1 рядом с живым 6.0

`docker-compose-non-dev.yml` переписан под отдельный проект `name: superset_61`. Стек 6.1
поднимается **параллельно** живому 6.0 (`superset_6`) на временных портах, валидируется, затем
происходит cutover на `:8088`. Метаданные засеяны из клона прод-БД 6.0 (`pg_restore`,
**Postgres 16 → 17**). Изоляция полная:

| Аспект | Ваниль 6.1 | Кастом (`superset_61`) |
|---|---|---|
| Проект compose | `superset` | **`superset_61`** |
| Контейнеры | `superset_app`, `superset_db`, … | те же со суффиксом **`_61`** |
| Тома | `superset_home`, `db_home`, `redis` | **`*_61`** (отдельные данные) |
| Порты на хосте | `8088` | redis `6383`, db `5439`, app `8091`, mcp `5009` (через `${*_HOST_PORT}`) |
| Образ | сборка из исходников | `superset-local:6.1-non-dev`, build-arg `INCLUDE_CHROMIUM=true` |
| Сервисы | стандартные | **+ `superset-mcp`** (`command: mcp`, контейнерный порт `5008`) |
| Монтирование | `./docker` | дополнительно `./docker/pythonpath_dev:/app/pythonpath` |

`docker/.env`: убраны комментарии-шаблоны; проставлены реальные
`DATABASE_PASSWORD`/`POSTGRES_PASSWORD` (в открытом виде), `SUPERSET_APP_ROOT=/`.

---

## 2. Патч бэкенда: лимит строк в панели Samples

Файлы `superset/views/datasource/schemas.py` и `views.py` — снятие хардкод-потолка
предпросмотра данных датасета (endpoint `/datasource/samples`):

- **`schemas.py`** — у поля `per_page` убрана жёсткая валидация `validate.Range(min=1, max=10000)`.
  Вместо неё `@validates("per_page")`, где верхняя граница берётся из конфигурируемого
  `SAMPLES_ROW_LIMIT` (потому что при отсутствии `per_page` в запросе он же подставляется как
  дефолт). Теперь предел предпросмотра управляется конфигом, а не зашит как 10000.
- **`views.py`** — `request.json` → `request.get_json(silent=True)`: endpoint больше не падает,
  когда клиент шлёт пустое тело или не указывает `Content-Type: application/json`.

> Связано с чатом про «неограниченный лимит строк» (сессия `a3c815a1`).

---

## 3. `docker/pythonpath_dev/superset_config.py` (+260 строк)

### Кэширование
- `CACHE_DEFAULT_TIMEOUT`: `300` → **`900`**.
- `STORE_CACHE_KEYS_IN_METADATA_DB = True` — ключи data-cache пишутся в таблицу `cache_keys`
  метадата-БД (можно инспектировать `cache_key`, `datasource_uid`, `cache_timeout` и точечно
  инвалидировать; ключ — по `datasource_uid`, не по chart id).
- Отдельный `THUMBNAIL_CACHE_CONFIG` (RedisCache, TTL 1 ч, префикс `development_superset_thumbs_`).

### Feature flags (явный словарь)
Включены, в частности: `EMBEDDED_SUPERSET`, `EMBEDDABLE_CHARTS`, `DASHBOARD_RBAC`,
`THUMBNAILS` + `PLAYWRIGHT_REPORTS_AND_THUMBNAILS`, `ALERT_REPORTS` (+ `_TABS`, `_SLACK_V2`),
`DRILL_TO_DETAIL`, `DRILL_BY`, `TAGGING_SYSTEM`, `HORIZONTAL_FILTER_BAR`,
`ENABLE_TEMPLATE_PROCESSING`, `ENABLE_SUPERSET_META_DB`, `DASHBOARD_VIRTUALIZATION`,
`ALLOW_FULL_CSV_EXPORT`, `ALLOW_ADHOC_SUBQUERY`, `ESTIMATE_QUERY_COST`,
`CHART_PLUGINS_EXPERIMENTAL`, `ENABLE_ADVANCED_DATA_TYPES`, `SQLLAB_BACKEND_PERSISTENCE`.
В конце файла дополнительно форсится `FEATURE_FLAGS["DATASET_FOLDERS"] = True`.

### Лимиты строк и payload
Значения с подробными RU-комментариями прямо в конфиге:

| Параметр | Значение | Смысл |
|---|---|---|
| `ROW_LIMIT` | `500000` | дефолт строк чарта, когда `row_limit` не задан/`0` |
| `SQL_MAX_ROW` | `5_000_000` | жёсткий потолок строк любого запроса (чарты + SQL Lab) |
| `DISPLAY_MAX_ROW` | `10_000_000` | сколько строк UI SQL Lab готов отрисовать |
| `SAMPLES_ROW_LIMIT` | `100000` | дефолт предпросмотра датасета (см. п.2) |
| `TABLE_VIZ_MAX_ROW_SERVER` | `5_000_000` | потолок для Table-чарта с серверной пагинацией |
| `NATIVE_FILTER_DEFAULT_ROW_LIMIT` | `10` | число значений в выпадашке нативного фильтра |
| `FILTER_SELECT_ROW_LIMIT` | `1000` | макс. значений в автодополнении select-фильтра |
| `SUPERSET_DASHBOARD_POSITION_DATA_LIMIT` | `655350` | макс. размер `position_json` дашборда |
| `SQLLAB_PAYLOAD_MAX_MB` | `50000` | макс. payload SQL Lab |
| `SUPERSET_META_DB_LIMIT` | `None` | без лимита для meta-DB |
| `SQLLAB_CTAS_NO_LIMIT` | `True` | CTAS без неявного лимита |

### Локализация
- `DISPLAY_TIMEZONE = "Asia/Yekaterinburg"`.
- `D3_FORMAT` — разделитель тысяч = пробел (RU-стиль).

### Визуальное и гео
- Два кастомных каталога цветов: `CUSTOM_COLOR_SCHEME`, `TESLA_COLOR_SCHEME`
  → `EXTRA_CATEGORICAL_COLOR_SCHEMES`.
- Кастомный `DECKGL_BASE_MAP` (тайлы OpenStreetMap + стили mapbox).

### Доп. гранулярность времени
`TIME_GRAIN_ADDONS` `PT2S` / `PT15S` с выражениями `TIME_GRAIN_ADDON_EXPRESSIONS` для
`clickhousedb` (`intDiv`) и `postgresql` (`floor(extract(epoch …))`).

### Jinja-макросы
`format_user_greeting`, `custom_where` (= `generate_where_clause`), `my_crazy_macro` —
зарегистрированы в `JINJA_CONTEXT_ADDONS`.

### SQL_QUERY_MUTATOR — подпись запросов пользователем (добавлено 2026-08-18)
Каждый SQL, уходящий во внешние БД (SQL Lab, чарты, алерты), префиксуется комментарием
`-- superset: user=<username> id=<user_id>` — пользователь виден в `system.query_log` /
`system.processes` ClickHouse (поиск виновника, `KILL QUERY`) и в `query.executed_sql`
метабазы. Нюанс: пользователь берётся через `superset.utils.core.get_username()/get_user_id()`
(читают `g.user`), потому что `security_manager.current_user` (FAB) возвращает `None`
вне активной flask-login-сессии (Celery-воркер, часть API-контекстов).

### MCP / AI-сайдкар (блок «6.1.0 upgrade additions»)
```python
HASH_ALGORITHM = "md5"
MCP_DEV_USERNAME = "admin"
MCP_AUTH_ENABLED = False
MCP_SERVICE_HOST = "0.0.0.0"
MCP_SERVICE_PORT = 5008
SUPERSET_WEBSERVER_ADDRESS = "http://superset:8088"
```
`WEBDRIVER_BASEURL` переведён на `http://superset:8088` (thumbnails/alert-отчёты по внутренней сети).
`ALERT_REPORTS_NOTIFICATION_DRY_RUN` переключён в `False` (отчёты реально отправляются).

---

## 4. Новый файл `superset_filter_link.py` (корень репо)

Отдельная **утилита-скрипт** — в приложение Superset не импортируется (нигде нет `import`).
Назначение: программно строить Rison-ссылку на дашборд с применёнными native-фильтрами.

- логин через `POST /api/v1/security/login` (provider `db`, Bearer-токен);
- `get_dashboard_filters()` — читает `native_filter_configuration` из `json_metadata` дашборда;
- `build_filter_url()` — собирает `…/superset/dashboard/<id>/?native_filters=<rison>`
  (оператор `IN`, `filterState.excludeFilterValues = True`);
- самописный Rison-энкодер (`_rison`).

> Прямое продолжение чата `a3c815a1` про «прокидывание фильтра через URL в Rison-формате».

---

## 5. ⚠️ Безопасность — осознанные послабления

Для прод-деплоя в конфиге намеренно ослаблена защита (нужно для embedding/интеграций, но это
повышает риски — держать под контролем доступа на уровне сети/реверс-прокси):

- `WTF_CSRF_ENABLED = False`, `TALISMAN_ENABLED = False`, `HTML_SANITIZATION = False`.
- `ENABLE_CORS = True` c `origins: ["*"]`, `allow_headers: ["*"]`, `supports_credentials: True`.
- `SUPERSET_SECRET_KEY = TEST_NON_DEV_SECRET` — тестовый ключ (заменить на стойкий случайный).
- `HASH_ALGORITHM = "md5"`.

**Секреты в репозитории (вынести/ротировать):**
- пароль БД в открытом виде в `docker/.env`;
- **боевые логин и пароль зашиты в `superset_filter_link.py` (блок `__main__`)** — убрать,
  перенести в переменные окружения, сменить пароль.

---

## 6. Рекомендации
1. Заменить `SUPERSET_SECRET_KEY` на стойкий случайный (`openssl rand -base64 42`).
2. Вынести креды из `superset_filter_link.py` и пароль БД из `.env` в секрет-стор / env.
3. Если CSRF/CORS-послабления нужны только для embed — сузить `origins` до конкретных доменов.
4. Хранить этот файл в ветке `deploy-6.1` как живую документацию деплоя.
