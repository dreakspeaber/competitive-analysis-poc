"""One place that makes outbound HTTP clients, so tests can swap in a fake transport."""

import httpx


def client(timeout: float = 15.0) -> httpx.Client:
    return httpx.Client(timeout=timeout)
