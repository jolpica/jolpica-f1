from typing import Any

from django.utils import timezone
from rest_framework.pagination import CursorPagination, PageNumberPagination
from rest_framework.response import Response

from jolpica_schemas.f1_api.alpha.metadata import (
    CursorPaginatedResponse,
    CursorPaginationMetadata,
    PaginatedResponse,
    PaginationMetadata,
)


class StandardMetadataPagination(PageNumberPagination):
    page_size_query_param = None
    page_size = 100
    max_page_size = 100

    def get_paginated_response(self, data: Any) -> Response:
        metadata = PaginationMetadata(
            timestamp=timezone.now(),
            count=self.page.paginator.count,
            page_size=self.get_page_size(self.request),
            current_page=self.page.number,
            total_pages=self.page.paginator.num_pages,
            next_url=self.get_next_link(),
            previous_url=self.get_previous_link(),
        )
        return Response(PaginatedResponse(metadata=metadata, data=data).model_dump(mode="json", exclude_none=True))

    def get_paginated_response_schema(self, schema: dict[str, Any]) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "metadata": PaginationMetadata.model_json_schema(),
                "data": schema,
            },
            "required": ["metadata", "data"],
        }


class StandardMetadataCursorPagination(CursorPagination):
    """Keyset pagination for large tables, ordered by primary key ascending.

    Cost per page is independent of depth (no OFFSET, no COUNT). Ordering by the append-only primary key means
    a page's contents, and the cursor URL that addresses it, never change when new rows are added; only the final
    page grows. That makes every non-final page safe to cache for a long time.
    """

    ordering = "id"
    page_size = 100
    page_size_query_param = None
    max_page_size = 100
    cursor_query_param = "cursor"

    def get_paginated_response(self, data: Any) -> Response:
        metadata = CursorPaginationMetadata(
            timestamp=timezone.now(),
            page_size=self.get_page_size(self.request),
            next_url=self.get_next_link(),
            previous_url=self.get_previous_link(),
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
