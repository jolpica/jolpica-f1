"""Chronological keyset pagination for laps.

Laps are listed in race-weekend order: ``(session timestamp, session id, lap number, lap id)``. That key is unique, so
cursors never skip or repeat rows, and it does not depend on lap ids being allocated chronologically (backfilled laps
may have newer ids than the laps around them).

Offset pagination had to join and sort every lap to reach a deep page. Here the cursor carries the last key seen, and
laps are fetched a few sessions at a time (walking the ~2k sessions that have laps in key order), so the cost of a
page is independent of its depth: it only ever touches the laps of the sessions around the cursor.

Caching: a cursor URL addresses a position in the ordering, not a row count. Appending laps for new sessions only grows
the final page; inserting a lap into an old session changes only the pages covering that session.
"""

from __future__ import annotations

import base64
import binascii
import bisect
import datetime
import json
from typing import Any

from django.core.cache import cache
from django.db.models import DateTimeField, Exists, F, IntegerField, Max, OuterRef, Q, QuerySet, Value
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import BasePagination
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.utils.urls import replace_query_param

from jolpica.formula_one import models as f1
from jolpica_schemas.f1_api.alpha.metadata import CursorPaginatedResponse, CursorPaginationMetadata

# NULLs sort last, matching PostgreSQL's default ascending order.
_MAX_TIMESTAMP = datetime.datetime(9999, 12, 31, tzinfo=datetime.UTC)
_MAX_LAP_NUMBER = (
    32768  # above any smallint lap number; annotated as IntegerField so Django doesn't treat it as overflow
)

_TS, _SID, _NUM, _ID = "_sort_timestamp", "_sort_session_id", "_sort_number", "id"
_KEY_FIELDS = (_TS, _SID, _NUM, _ID)

_FIRST_WINDOW_SESSIONS = 2
_MAX_WINDOW_SESSIONS = 512
_SESSIONS_CACHE_SECONDS = 24 * 60 * 60

type _Key = tuple[datetime.datetime, int, int, int]


def _sort_ts() -> Coalesce:
    return Coalesce(
        "session_entry__session__timestamp",
        Value(_MAX_TIMESTAMP, output_field=DateTimeField()),
        output_field=DateTimeField(),
    )


class LapChronologicalCursorPagination(BasePagination):
    page_size = 100
    cursor_query_param = "cursor"

    request: Request
    _page: list[f1.Lap]
    _next_key: _Key | None
    _previous_key: _Key | None

    # Cursor encoding

    @staticmethod
    def _encode(direction: str, key: _Key) -> str:
        payload = json.dumps([direction, key[0].isoformat(), key[1], key[2], key[3]], separators=(",", ":"))
        return base64.urlsafe_b64encode(payload.encode()).decode().rstrip("=")

    @staticmethod
    def _decode(token: str) -> tuple[str, _Key]:
        try:
            raw = json.loads(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)))
            direction, ts, sid, num, lap_id = raw
            parsed = datetime.datetime.fromisoformat(ts)
        except (ValueError, TypeError, binascii.Error) as ex:
            raise ValidationError({"cursor": "Invalid cursor"}) from ex
        ints = (sid, num, lap_id)
        if direction not in ("n", "p") or parsed.tzinfo is None or not all(type(v) is int for v in ints):
            raise ValidationError({"cursor": "Invalid cursor"})
        return direction, (parsed, sid, num, lap_id)

    # Querying

    @staticmethod
    def _after(key: _Key, *, forward: bool) -> Q:
        """Rows strictly after (forward) or before `key`, as an expanded row comparison."""
        op = "gt" if forward else "lt"
        terms = [
            Q(
                **{f"{field}": value for field, value in zip(_KEY_FIELDS[:i], key[:i], strict=True)},
                **{f"{field}__{op}": key[i]},
            )
            for i, field in enumerate(_KEY_FIELDS)
        ]
        return Q(*terms, _connector=Q.OR)

    @staticmethod
    def _sessions_with_laps() -> list[tuple[datetime.datetime, int]]:
        """All `(timestamp, id)` of sessions that have laps, in chronological order (~2k entries).

        Computing this needs a scan of the lap index (a few hundred ms), so it is cached under a key containing the
        newest lap id: adding laps changes the key and refreshes it. (If laps are only deleted the list can contain a
        session that is now empty, which merely costs one empty window.)
        """
        newest_lap_id = f1.Lap.objects.aggregate(newest=Max("id"))["newest"]
        cache_key = f"lap-pagination:sessions-with-laps:{newest_lap_id}"
        cached = cache.get(cache_key)
        if cached is not None:
            return cached
        has_laps = f1.Lap.objects.filter(session_entry__session_id=OuterRef("pk"))
        sessions = list(
            f1.Session.objects.filter(Exists(has_laps))
            .annotate(**{_TS: Coalesce("timestamp", Value(_MAX_TIMESTAMP, output_field=DateTimeField()))})
            .order_by(_TS, "id")
            .values_list(_TS, "id")
        )
        cache.set(cache_key, sessions, _SESSIONS_CACHE_SECONDS)
        return sessions

    def _fetch(self, queryset: QuerySet[f1.Lap], key: _Key | None, *, forward: bool, limit: int) -> list[f1.Lap]:
        """Return up to `limit` laps after/before `key`, in traversal order, walking sessions window by window."""
        sign = "" if forward else "-"
        sessions = self._sessions_with_laps()
        if key is not None:
            position = (key[0], key[1])
            sessions = (
                sessions[bisect.bisect_left(sessions, position) :]
                if forward
                else sessions[: bisect.bisect_right(sessions, position)][::-1]
            )
        elif not forward:
            sessions = sessions[::-1]
        session_ids = [session_id for _, session_id in sessions]

        laps = queryset.annotate(
            **{
                _TS: _sort_ts(),
                _SID: F("session_entry__session_id"),
                _NUM: Coalesce("number", Value(_MAX_LAP_NUMBER), output_field=IntegerField()),
            }
        )
        if key is not None:
            laps = laps.filter(self._after(key, forward=forward))
        ordering = [f"{sign}{field}" for field in _KEY_FIELDS]

        rows: list[f1.Lap] = []
        start, window = 0, _FIRST_WINDOW_SESSIONS
        while len(rows) < limit and start < len(session_ids):
            ids = session_ids[start : start + window]
            rows.extend(laps.filter(session_entry__session_id__in=ids).order_by(*ordering)[: limit - len(rows)])
            start += window
            window = min(window * 4, _MAX_WINDOW_SESSIONS)
        return rows

    @staticmethod
    def _key_of(lap: f1.Lap) -> _Key:
        return (getattr(lap, _TS), getattr(lap, _SID), getattr(lap, _NUM), lap.id)

    # DRF pagination API

    def paginate_queryset(self, queryset: QuerySet[f1.Lap], request: Request, view: Any = None) -> list[f1.Lap]:
        self.request = request
        token = request.query_params.get(self.cursor_query_param)
        direction, key = self._decode(token) if token else ("n", None)
        forward = direction == "n"

        rows = self._fetch(queryset, key, forward=forward, limit=self.page_size + 1)
        has_more = len(rows) > self.page_size
        page = rows[: self.page_size]
        if not forward:
            page.reverse()
        self._page = page

        if page:
            first, last = self._key_of(page[0]), self._key_of(page[-1])
            # Going forward, a previous page exists only if we were given a cursor; going back, a next page always does.
            has_next = has_more if forward else True
            has_previous = (key is not None) if forward else has_more
            self._next_key = last if has_next else None
            self._previous_key = first if has_previous else None
        else:
            self._next_key = self._previous_key = None
        return page

    def _url(self, direction: str, key: _Key | None) -> str | None:
        if key is None:
            return None
        return replace_query_param(
            self.request.build_absolute_uri(), self.cursor_query_param, self._encode(direction, key)
        )

    def get_paginated_response(self, data: Any) -> Response:
        metadata = CursorPaginationMetadata(
            timestamp=timezone.now(),
            page_size=self.page_size,
            next_url=self._url("n", self._next_key),
            previous_url=self._url("p", self._previous_key),
        )
        return Response(
            CursorPaginatedResponse(metadata=metadata, data=data).model_dump(mode="json", exclude_none=True)
        )

    def get_paginated_response_schema(self, schema: dict[str, Any]) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "metadata": CursorPaginationMetadata.model_json_schema(),
                "data": schema,
            },
            "required": ["metadata", "data"],
        }
