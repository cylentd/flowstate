import pytest

from looks_browser_fixture import fixture_url


@pytest.mark.parametrize("origin", ["https://outside.invalid:443", "http://127.0.0.1",
                                    "http://127.0.0.1:18081", "http://127.0.0.1:18080@outside.invalid"])
def test_fixture_url_rejects_other_origins(origin):
    with pytest.raises(ValueError, match="fixture origin"):
        fixture_url(origin + "/index.html")
