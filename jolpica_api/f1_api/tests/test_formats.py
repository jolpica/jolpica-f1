"""f1/alpha URLs pick their format from the path: `...` is always JSON, `....html` is always HTML."""

from __future__ import annotations

import html
import json
import re
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from jolpica.formula_one import models as f1
from jolpica_api.f1_api.formats import to_html_path, to_html_url, to_json_path, to_json_url

ROUND_ID = "round_0hYZFLEe"  # 2023 British Grand Prix

# JSON paths; each one's HTML page lives at to_html_path(path)
JSON_PATHS = [
    "/f1/alpha",
    "/f1/alpha/schedules",
    "/f1/alpha/schedules/2023",
    f"/f1/alpha/results/{ROUND_ID}",
    f"/f1/alpha/results/{ROUND_ID}/R",
    "/f1/alpha/core/rounds",
    f"/f1/alpha/core/rounds/{ROUND_ID}",
    "/f1/alpha/core/seasons",
]

ANCHOR_RE = re.compile(r'<a href="([^"]*)" rel="nofollow">([^<]*)</a>')


def _iter_strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _iter_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _iter_strings(item)


def _is_api_url(value: str) -> bool:
    return value.startswith("http://testserver/f1/alpha")


def _api_urls(data: Any) -> list[str]:
    return [value for value in _iter_strings(data) if _is_api_url(value)]


def _map_api_urls(value: Any, func: Callable[[str], str]) -> Any:
    if isinstance(value, str):
        return func(value) if _is_api_url(value) else value
    if isinstance(value, dict):
        return {key: _map_api_urls(item, func) for key, item in value.items()}
    if isinstance(value, list):
        return [_map_api_urls(item, func) for item in value]
    return value


def _is_html_url(url: str) -> bool:
    return to_html_url(url) == url


def _html_response_body(content: str) -> Any:
    """Parse the JSON body shown on a browsable API page."""
    match = re.search(
        # The response headers sit in a <span class="meta nocode"> that ends with a blank line before the body
        r'<div class="response-info"[^>]*>\s*<pre class="prettyprint"><span class="meta nocode">.*?\n\n</span>(.*?)</pre>',
        content,
        re.DOTALL,
    )
    assert match is not None
    return json.loads(html.unescape(re.sub(r"<[^>]+>", "", match.group(1))))


def _drop_timestamp(data: Any) -> Any:
    if isinstance(data, dict) and isinstance(data.get("metadata"), dict):
        data["metadata"].pop("timestamp", None)
    return data


@pytest.mark.parametrize(
    ["path", "html_path"],
    [
        ("/f1/alpha", "/f1/alpha.html"),
        ("/f1/alpha/core/seasons", "/f1/alpha/core/seasons.html"),
        ("/f1/alpha/schedules/2023", "/f1/alpha/schedules/2023.html"),
    ],
)
def test_path_conversion(path: str, html_path: str) -> None:
    assert to_html_path(path) == html_path
    assert to_html_path(html_path) == html_path
    assert to_json_path(html_path) == path
    assert to_json_path(path) == path


def test_url_conversion_keeps_host_and_query() -> None:
    json_url = "http://h/f1/alpha/core/rounds?page=2&x=1"
    html_url = "http://h/f1/alpha/core/rounds.html?page=2&x=1"
    assert to_html_url(json_url) == html_url
    assert to_json_url(html_url) == json_url


@pytest.mark.django_db
@pytest.mark.parametrize("path", JSON_PATHS)
@pytest.mark.parametrize("accept", ["application/json", "text/html", "*/*"])
def test_format_comes_from_path_not_accept(api_client: APIClient, path: str, accept: str) -> None:
    json_response = api_client.get(path, HTTP_ACCEPT=accept)
    assert json_response.status_code == 200
    assert json_response["Content-Type"].startswith("application/json")

    html_response = api_client.get(to_html_path(path), HTTP_ACCEPT=accept)
    assert html_response.status_code == 200
    assert html_response["Content-Type"].startswith("text/html")


@pytest.mark.django_db
def test_format_query_param_is_ignored(api_client: APIClient) -> None:
    response = api_client.get("/f1/alpha/schedules/2023", {"format": "api"})
    assert response["Content-Type"].startswith("application/json")

    response = api_client.get("/f1/alpha/schedules/2023.html", {"format": "json"})
    assert response["Content-Type"].startswith("text/html")


@pytest.mark.django_db
@pytest.mark.parametrize(
    "path", ["/f1/alpha/schedules/2023/", "/f1/alpha/schedules/2023.json", "/f1/alpha/schedules/2023.api"]
)
def test_other_urls_are_not_found(api_client: APIClient, path: str) -> None:
    # No trailing slash is appended, and only the .html suffix exists
    assert api_client.get(path).status_code == 404


@pytest.mark.django_db
@pytest.mark.parametrize("path", ["/f1/alpha/schedules/2023", "/f1/alpha/schedules/2023.html"])
def test_no_vary_accept(api_client: APIClient, path: str) -> None:
    response = api_client.get(path)
    vary = [value.strip().lower() for value in response.get("Vary", "").split(",")]
    assert "accept" not in vary


@pytest.mark.django_db
@pytest.mark.parametrize(
    ["path", "params"],
    [("/f1/alpha/schedules/1800", {}), ("/f1/alpha/core/rounds", {"page": 9999})],
)
def test_errors_follow_path_format(api_client: APIClient, path: str, params: dict[str, Any]) -> None:
    json_response = api_client.get(path, params, HTTP_ACCEPT="text/html")
    assert json_response.status_code == 404
    assert json_response["Content-Type"].startswith("application/json")

    html_response = api_client.get(to_html_path(path), params, HTTP_ACCEPT="application/json")
    assert html_response.status_code == 404
    assert html_response["Content-Type"].startswith("text/html")


@pytest.mark.django_db
@pytest.mark.parametrize("path", JSON_PATHS)
def test_links_follow_the_page_format(api_client: APIClient, path: str) -> None:
    json_body = api_client.get(path).json()
    html_body = _html_response_body(api_client.get(to_html_path(path)).content.decode())

    json_urls = _api_urls(json_body)
    assert json_urls, "expected the response to link to other f1/alpha endpoints"
    assert not any(_is_html_url(url) for url in json_urls), json_urls
    assert all(_is_html_url(url) for url in _api_urls(html_body)), _api_urls(html_body)

    # Apart from the link format, both pages show the same body
    assert _drop_timestamp(_map_api_urls(html_body, to_json_url)) == _drop_timestamp(json_body)


@pytest.mark.django_db
@pytest.mark.parametrize("path", JSON_PATHS)
def test_html_page_links_open_html_pages(api_client: APIClient, path: str) -> None:
    content = api_client.get(to_html_path(path)).content.decode()

    anchors = [(href, text) for href, text in ANCHOR_RE.findall(content) if "/f1/alpha" in text]
    assert anchors
    for href, text in anchors:
        assert html.unescape(href) == html.unescape(text)
        assert _is_html_url(html.unescape(href))

    json_button = re.search(r'href="([^"]*)"[^>]*>JSON</a>', content)
    assert json_button is not None
    assert json_button.group(1) == path


@pytest.mark.django_db
def test_breadcrumbs_link_to_html_pages(api_client: APIClient) -> None:
    content = api_client.get("/f1/alpha/schedules/2023.html").content.decode()
    breadcrumbs = re.search(r'<ul class="breadcrumb">(.*?)</ul>', content, re.DOTALL)
    assert breadcrumbs is not None

    assert re.findall(r'href="([^"]*)"', breadcrumbs.group(1)) == [
        "/f1/alpha.html",
        "/f1/alpha/schedules.html",
        "/f1/alpha/schedules/2023.html",
    ]


@pytest.mark.django_db
def test_pagination_links_follow_the_page_format(api_client: APIClient) -> None:
    assert f1.Round.objects.count() > 100, "needs more than one page of rounds"

    json_body = api_client.get("/f1/alpha/core/rounds").json()
    assert json_body["metadata"]["next_url"] == "http://testserver/f1/alpha/core/rounds?page=2"

    html_body = _html_response_body(api_client.get("/f1/alpha/core/rounds.html").content.decode())
    assert html_body["metadata"]["next_url"] == "http://testserver/f1/alpha/core/rounds.html?page=2"

    json_body = api_client.get("/f1/alpha/core/rounds", {"page": 2}).json()
    assert json_body["metadata"]["previous_url"] == "http://testserver/f1/alpha/core/rounds"


@pytest.mark.django_db
def test_schema_documents_json_paths(api_client: APIClient) -> None:
    schema = api_client.get(reverse("f1-api-schema"), {"format": "json"}).json()
    alpha_paths = [path for path in schema["paths"] if path.startswith("/f1/alpha/")]

    assert "/f1/alpha/schedules/{year}" in alpha_paths
    assert not any(path.endswith(("/", ".html")) for path in alpha_paths)
    assert schema["paths"]["/f1/alpha/schedules/{year}"]["get"]["operationId"] == "alpha_schedules_retrieve"
