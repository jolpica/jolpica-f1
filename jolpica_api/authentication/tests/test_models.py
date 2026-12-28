import pytest
from django.core.exceptions import ValidationError

from jolpica_api.authentication.models import validate_allowed_origins


@pytest.mark.parametrize(
    "origins",
    [
        [],
        ["https://example.com"],
        ["http://localhost:3000", "https://a.co.uk"],
        ["http://a.com:443", "https://a.com:80"],
    ],
)
def test_allowed_origins_valid(origins):
    validate_allowed_origins(origins)


@pytest.mark.parametrize(
    "origins",
    [
        "https://example.com",
        ["https://example.com/"],
        ["example.com"],
        ["ftp://example.com"],
        ["https://Example.com"],
        ["https://a.com,https://b.com"],
        ["https://a.com:443"],
        ["http://a.com:80"],
        ["https://a.com\n"],
        [123],
        ["https://a.com", "https://a.com"],
    ],
)
def test_allowed_origins_invalid(origins):
    with pytest.raises(ValidationError):
        validate_allowed_origins(origins)
