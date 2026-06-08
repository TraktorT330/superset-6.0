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
"""Custom periodic task: prune stale rows from the ``cache_keys`` table.

With ``STORE_CACHE_KEYS_IN_METADATA_DB = True`` Superset appends a row to the
``cache_keys`` table on every data-cache write, but never removes them on TTL
expiry, so the table grows unbounded. This task deletes rows older than a
retention window (defaults to 1 day, far beyond the data-cache TTL of 900s),
keeping the table bounded. Wired to Celery beat from ``superset_config.py``.

The task runs inside the Flask app context automatically (Superset installs an
``AppContextTask`` base), so ``db.session`` is usable directly.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from celery.utils.log import get_task_logger

from superset.extensions import celery_app, db

logger = get_task_logger(__name__)

# Keep this comfortably larger than the data-cache TTL so live entries are never
# pruned. Override per-schedule via the beat entry's ``kwargs``.
DEFAULT_RETENTION_DAYS = 1


@celery_app.task(name="cache_keys.prune")
def prune_cache_keys(retention_days: int = DEFAULT_RETENTION_DAYS) -> int:
    """Delete ``cache_keys`` rows older than ``retention_days``.

    :param retention_days: rows with ``created_on`` older than this are removed.
    :returns: number of rows deleted.
    """
    from superset.models.cache import CacheKey

    cutoff = datetime.now() - timedelta(days=retention_days)
    deleted = (
        db.session.query(CacheKey)
        .filter(CacheKey.created_on < cutoff)
        .delete(synchronize_session=False)
    )
    db.session.commit()
    logger.info(
        "cache_keys.prune: deleted %s row(s) older than %s (retention=%sd)",
        deleted,
        cutoff.isoformat(timespec="seconds"),
        retention_days,
    )
    return deleted
