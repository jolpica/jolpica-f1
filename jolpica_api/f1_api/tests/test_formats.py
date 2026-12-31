"""f1/alpha URLs pick their format from the path: `.../` is always HTML, `....json` is always JSON."""

from __future__ import annotations

import html
import json
import re
from collections.abc import Iterator
from typing import Any

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from jolpica.formula_one import models as f1
from jolpica_api.f1_api.formats import link_json_urls_to_html_pages, to_json_path, to_json_url

ROUND_ID = "round_0hYZFLEe"  # 2023 British Grand Prix

# HTML page paths; each one's JSON lives at to_json_path(path)
HTML_PATHS = [
    "/f1/alpha/",
    "/f1/alpha/schedules/",
    "/f1/alpha/schedules/2023/",
    f"/f1/alpha/results/{ROUND_ID}/",
    f"/f1/alpha/results/{ROUND_ID}/R/",
    "/f1/alpha/core/rounds/",
    f"/f1/alpha/core/rounds/{ROUND_ID}/",
    "/f1/alpha/core/seasons/",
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


def _api_urls(data: Any) -> list[str]:
    return [value for value in _iter_strings(data) if value.startswith("http://testserver/f1/alpha")]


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
    ["path", "expected"],
    [
        ("/f1/alpha/", "/f1/alpha.json"),
        ("/f1/alpha/core/seasons/", "/f1/alpha/core/seasons.json"),
        ("/f1/alpha/schedules/2023/", "/f1/alpha/schedules/2023.json"),
        ("/f1/alpha/schedules/2023.json", "/f1/alpha/schedules/2023.json"),
        ("/f1/alpha/schedules/2023.json/", "/f1/alpha/schedules/2023.json"),
    ],
)
def test_to_json_path(path: str, expected: str) -> None:
    assert to_json_path(path) == expected


def test_to_json_url_keeps_host_and_query() -> None:
    assert to_json_url("http://h/f1/alpha/core/rounds/?page=2&x=1") == "http://h/f1/alpha/core/rounds.json?page=2&x=1"


def test_link_json_urls_to_html_pages() -> None:
    page = (
        '<a href="http://h/f1/alpha/core/rounds.json?page=2&amp;x=1" rel="nofollow">'
        "http://h/f1/alpha/core/rounds.json?page=2&amp;x=1</a>"
        '<a href="http://h/f1/alpha.json">root</a>'
        '<a href="/f1/alpha/core/rounds.json">relative</a>'
        '<a href="http://other/f1/alpha/core/rounds.json">other host</a>'
        '<a href="http://h/data.jsonx">not json</a>'
    )
    assert link_json_urls_to_html_pages(page, origin="http://h/") == (
        '<a href="http://h/f1/alpha/core/rounds/?page=2&amp;x=1" rel="nofollow">'
        "http://h/f1/alpha/core/rounds.json?page=2&amp;x=1</a>"
        '<a href="http://h/f1/alpha/">root</a>'
        '<a href="/f1/alpha/core/rounds.json">relative</a>'
        '<a href="http://other/f1/alpha/core/rounds.json">other host</a>'
        '<a href="http://h/data.jsonx">not json</a>'
    )


@pytest.mark.django_db
@pytest.mark.parametrize("path", HTML_PATHS)
@pytest.mark.parametrize("accept", ["application/json", "text/html", "*/*"])
def test_format_comes_from_path_not_accept(api_client: APIClient, path: str, accept: str) -> None:
    html_response = api_client.get(path, HTTP_ACCEPT=accept)
    assert html_response.status_code == 200
    assert html_response["Content-Type"].startswith("text/html")

    json_response = api_client.get(to_json_path(path), HTTP_ACCEPT=accept)
    assert json_response.status_code == 200
    assert json_response["Content-Type"].startswith("application/json")


@pytest.mark.django_db
def test_format_query_param_is_ignored(api_client: APIClient) -> None:
    response = api_client.get("/f1/alpha/schedules/2023/", {"format": "json"})
    assert response["Content-Type"].startswith("text/html")

    response = api_client.get("/f1/alpha/schedules/2023.json", {"format": "api"})
    assert response["Content-Type"].startswith("application/json")


@pytest.mark.django_db
@pytest.mark.parametrize("path", ["/f1/alpha/schedules/2023/", "/f1/alpha/schedules/2023.json"])
def test_no_vary_accept(api_client: APIClient, path: str) -> None:
    response = api_client.get(path)
    vary = [value.strip().lower() for value in response.get("Vary", "").split(",")]
    assert "accept" not in vary


@pytest.mark.django_db
@pytest.mark.parametrize(
    ["path", "params"],
    [("/f1/alpha/schedules/1800/", {}), ("/f1/alpha/core/rounds/", {"page": 9999})],
)
def test_errors_follow_path_format(api_client: APIClient, path: str, params: dict[str, Any]) -> None:
    html_response = api_client.get(path, params, HTTP_ACCEPT="application/json")
    assert html_response.status_code == 404
    assert html_response["Content-Type"].startswith("text/html")

    json_response = api_client.get(to_json_path(path), params, HTTP_ACCEPT="text/html")
    assert json_response.status_code == 404
    assert json_response["Content-Type"].startswith("application/json")


@pytest.mark.django_db
@pytest.mark.parametrize("path", HTML_PATHS)
def test_html_and_json_show_the_same_body_with_json_links(api_client: APIClient, path: str) -> None:
    json_body = api_client.get(to_json_path(path)).json()
    html_body = _html_response_body(api_client.get(path).content.decode())

    assert _drop_timestamp(html_body) == _drop_timestamp(json_body)

    urls = _api_urls(json_body)
    assert urls, "expected the response to link to other f1/alpha endpoints"
    for url in urls:
        assert to_json_url(url) == url, f"{url} is not a .json URL"


@pytest.mark.django_db
@pytest.mark.parametrize("path", HTML_PATHS)
def test_html_page_json_links_open_html_pages(api_client: APIClient, path: str) -> None:
    content = api_client.get(path).content.decode()

    anchors = [(href, text) for href, text in ANCHOR_RE.findall(content) if "/f1/alpha" in text]
    assert anchors
    for href, text in anchors:
        text, href = html.unescape(text), html.unescape(href)
        # The link shows the .json URL from the response, but opens the HTML page for it
        assert text == to_json_url(text)
        assert to_json_url(href) == text
        assert not href.split("?")[0].endswith(".json")

    json_button = re.search(r'href="([^"]*)"[^>]*>JSON</a>', content)
    assert json_button is not None
    assert json_button.group(1) == to_json_path(path)


@pytest.mark.django_db
def test_pagination_links_are_json(api_client: APIClient) -> None:
    assert f1.Round.objects.count() > 100, "needs more than one page of rounds"

    json_body = api_client.get("/f1/alpha/core/rounds.json").json()
    assert json_body["metadata"]["next_url"] == "http://testserver/f1/alpha/core/rounds.json?page=2"

    content = api_client.get("/f1/alpha/core/rounds/").content.decode()
    assert _drop_timestamp(_html_response_body(content)) == _drop_timestamp(json_body)
    # The HTML page controls stay on HTML pages
    assert 'href="http://testserver/f1/alpha/core/rounds/?page=2"' in content

    json_body = api_client.get("/f1/alpha/core/rounds.json", {"page": 2}).json()
    assert json_body["metadata"]["previous_url"] == "http://testserver/f1/alpha/core/rounds.json"


@pytest.mark.django_db
def test_schema_documents_json_paths(api_client: APIClient) -> None:
    schema = api_client.get(reverse("f1-api-schema"), {"format": "json"}).json()
    alpha_paths = [path for path in schema["paths"] if path.startswith("/f1/alpha/")]

    assert "/f1/alpha/schedules/{year}.json" in alpha_paths
    assert all(path.endswith(".json") for path in alpha_paths)
    assert schema["paths"]["/f1/alpha/schedules/{year}.json"]["get"]["operationId"] == "alpha_schedules_retrieve"
