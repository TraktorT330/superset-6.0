# Licensed to the Apache Software Foundation (ASF) under one
# or more contributor license agreements.  See the NOTICE file
# distributed with this work for additional information
# regarding copyright ownership.  The ASF licenses this file
# to you under the Apache License, Version 2.0 (the
# "License"); you may not use this file except in compliance
# with the License.  You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing,
# software distributed under the License is distributed on an
# "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
# KIND, either express or implied.  See the License for the
# specific language governing permissions and limitations
# under the License.
"""
Утилита для построения Rison-ссылки на дашборд Superset с применёнными
native-фильтрами.

Зависимости: requests  (pip install requests)
"""
import json
import re
from urllib.parse import quote, urlparse

import requests


# ---------- Авторизация ----------

def _login(base: str, username: str, password: str) -> requests.Session:
    """Логинится в Superset, возвращает сессию с проставленным Bearer-токеном."""
    session = requests.Session()
    resp = session.post(
        f"{base}/api/v1/security/login",
        json={
            "username": username,
            "password": password,
            "provider": "db",      # поменять на "ldap", если используется LDAP
            "refresh": True,
        },
        timeout=10,
    )
    resp.raise_for_status()
    session.headers["Authorization"] = f"Bearer {resp.json()['access_token']}"
    return session


# ---------- Парсинг базового URL дашборда ----------

def _split_dashboard_url(dashboard_url: str) -> tuple[str, str]:
    """`http://host:8088/superset/dashboard/18/` → ('http://host:8088', '18')."""
    parsed = urlparse(dashboard_url)
    base = f"{parsed.scheme}://{parsed.netloc}"
    match = re.search(r"/superset/dashboard/([^/?#]+)", parsed.path)
    if not match:
        raise ValueError(f"Не похоже на URL дашборда: {dashboard_url}")
    return base, match.group(1)


# ---------- Функция 1: получить native-фильтры дашборда ----------

def get_dashboard_filters(
    dashboard_url: str,
    username: str,
    password: str,
) -> list[dict]:
    """
    Идёт в API дашборда, парсит json_metadata, возвращает список фильтров вида:
        [{'id': 'NATIVE_FILTER-...', 'name': '...', 'col': 'podgruppa',
          'filter_type': 'filter_select'}, ...]
    """
    base, dashboard_id = _split_dashboard_url(dashboard_url)
    session = _login(base, username, password)

    resp = session.get(f"{base}/api/v1/dashboard/{dashboard_id}", timeout=10)
    resp.raise_for_status()
    payload = resp.json()["result"]

    raw_meta = payload.get("json_metadata") or "{}"
    meta = json.loads(raw_meta)
    configs = meta.get("native_filter_configuration", []) or []

    result = []
    for cfg in configs:
        targets = cfg.get("targets") or []
        column = (
            targets[0].get("column", {}).get("name")
            if targets and isinstance(targets[0], dict)
            else None
        )
        result.append({
            "id":          cfg.get("id"),
            "name":        cfg.get("name"),
            "col":         column,
            "filter_type": cfg.get("filterType"),
        })
    return result


# ---------- Rison-кодирование ----------

_BAREWORD_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_\-./~]*$")


def _rison_str(s: str) -> str:
    if _BAREWORD_RE.match(s):
        return s
    return "'" + s.replace("!", "!!").replace("'", "!'") + "'"


def _rison(value) -> str:
    if value is True:
        return "!t"
    if value is False:
        return "!f"
    if value is None:
        return "!n"
    if isinstance(value, bool):
        return "!t" if value else "!f"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return _rison_str(value)
    if isinstance(value, list):
        return "!(" + ",".join(_rison(v) for v in value) + ")"
    if isinstance(value, dict):
        parts = []
        for k, v in value.items():
            key = k if _BAREWORD_RE.match(k) else _rison_str(k)
            parts.append(f"{key}:{_rison(v)}")
        return "(" + ",".join(parts) + ")"
    raise TypeError(f"Не умею кодировать {type(value).__name__} в Rison")


# ---------- Функция 2: собрать итоговую ссылку ----------

def build_filter_url(
    dashboard_url: str,
    filters_meta: list[dict],
    selections: dict[str, list],
) -> str:
    """
    filters_meta — результат `get_dashboard_filters`.
    selections   — словарь {filter_id_or_column: [значение, ...]}. Ключом
                   может быть либо id фильтра ('NATIVE_FILTER-...'), либо имя
                   колонки ('podgruppa') — что удобнее.
    Оператор фильтра — всегда IN.
    """
    base, dashboard_id = _split_dashboard_url(dashboard_url)

    by_id = {f["id"]: f for f in filters_meta if f.get("id")}
    by_col = {f["col"]: f for f in filters_meta if f.get("col")}

    payload = {}
    for key, values in selections.items():
        meta = by_id.get(key) or by_col.get(key)
        if not meta:
            raise KeyError(
                f"Фильтр для '{key}' не найден среди фильтров дашборда. "
                f"Доступные: ids={list(by_id)}, columns={list(by_col)}"
            )
        if not meta["col"]:
            raise ValueError(f"У фильтра {meta['id']} нет column.name в targets")

        payload[meta["id"]] = {
            "extraFormData": {
                "filters": [
                    {"col": meta["col"], "op": "IN", "val": list(values)}
                ]
            },
            "filterState": {
                "value": list(values),
                "excludeFilterValues": True,
            },
            "ownState": {},
        }

    rison_str = _rison(payload)
    encoded = quote(rison_str, safe=":,()!*'$+-_.~/")
    return f"{base}/superset/dashboard/{dashboard_id}/?native_filters={encoded}"


# ---------- Пример использования ----------

if __name__ == "__main__":
    DASHBOARD_URL = "http://95.30.251.66:8088/superset/dashboard/18/"
    USERNAME = "t330"      # ← подставить
    PASSWORD = "Ruslan333"      # ← подставить

    filters = get_dashboard_filters(DASHBOARD_URL, USERNAME, PASSWORD)
    for f in filters:
        print(f"  {f['id']:50s}  col={f['col']!r:30s}  name={f['name']!r}")

    selections = {
        "podgruppa": ["подгруппа 1.1"],
        # "gruppa":  ["группа 1", "группа 2"],   # пример с несколькими значениями
    }

    url = build_filter_url(DASHBOARD_URL, filters, selections)
    print()
    print(url)
