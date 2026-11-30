import logging

import httpx

import bede_core.main  # noqa: F401  (importing configures logging)


def test_request_urls_are_not_logged(caplog):
    """URLs carry secrets: the Telegram bot token and signed calendar links."""
    caplog.set_level(logging.INFO)
    transport = httpx.MockTransport(lambda request: httpx.Response(200))
    with httpx.Client(transport=transport) as client:
        client.get("https://example.com/feed?Signature=s3cret")

    assert "s3cret" not in caplog.text
