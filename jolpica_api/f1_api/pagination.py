from typing import Any

from django.utils import timezone
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response

from jolpica_schemas.f1_api.alpha.metadata import PaginatedResponse, PaginationMetadata

from .formats import to_json_url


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
            next_url=self._get_json_link(self.get_next_link()),
            previous_url=self._get_json_link(self.get_previous_link()),
        )
        return Response(PaginatedResponse(metadata=metadata, data=data).model_dump(mode="json", exclude_none=True))

    @staticmethod
    def _get_json_link(link: str | None) -> str | None:
        # Page links in the response body always point at the .json URL. The HTML page controls
        # (get_html_context) keep using the HTML URL.
        return to_json_url(link) if link is not None else None

    def get_paginated_response_schema(self, schema: dict[str, Any]) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "metadata": PaginationMetadata.model_json_schema(),
                "data": schema,
            },
            "required": ["metadata", "data"],
        }
