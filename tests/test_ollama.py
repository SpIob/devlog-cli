"""Tests for the Ollama HTTP client (``devlog._ollama``).

These tests exercise real HTTP round-trips against the threaded
localhost fake-Ollama server from ``conftest.py`` — no mocks — so
request shapes, JSON parsing, error mapping, and timeouts are all
verified against actual sockets. The fake server keys its responses
off request content (an unknown model name 404s exactly like the real
Ollama server).
"""

from __future__ import annotations

import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from devlog import _ollama

# ---------------------------------------------------------------------------
# Inline stub servers for malformed-response scenarios the shared fake
# Ollama (conftest) cannot express: raw non-object JSON bodies and a
# connection dropped mid-body. Real HTTP round-trips, no mocks.
# ---------------------------------------------------------------------------


@contextmanager
def _raw_body_server(handler_cls):
    """Serve *handler_cls* on a random localhost port for one test."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def _static_body_handler(body: bytes):
    """Handler that answers every POST with exactly *body* and HTTP 200."""

    class _StaticBodyHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", "0")))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return _StaticBodyHandler


class _TruncatingHandler(BaseHTTPRequestHandler):
    """Announces 1000 bytes, sends 19, closes: a connection dropped mid-body."""

    def log_message(self, *args):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", "0")))
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", "1000")
        self.end_headers()
        self.wfile.write(b'{"response": "trunc')
        self.close_connection = True


class TestGenerate:
    def test_posts_to_api_generate_and_returns_response_text(self, ollama_server):
        out = _ollama.generate("summarize this", model="llama3", host=ollama_server.url)
        assert out == "You shipped the importers."
        assert ollama_server.last_path == "/api/generate"
        sent = ollama_server.last_payload
        assert sent is not None
        assert sent["prompt"] == "summarize this"
        assert sent["model"] == "llama3"
        assert sent["stream"] is False

    def test_connection_refused_raises_ollama_unavailable(self):
        # Port 1 on localhost: nothing listens there.
        with pytest.raises(_ollama.OllamaUnavailable):
            _ollama.generate("hi", model="llama3", host="http://127.0.0.1:1")

    def test_http_error_status_raises_ollama_error(self, ollama_server):
        with pytest.raises(_ollama.OllamaError) as excinfo:
            _ollama.generate("x", model="missing-model", host=ollama_server.url)
        assert "404" in str(excinfo.value)


class TestEmbed:
    def test_posts_to_api_embed_and_returns_vectors(self, ollama_server):
        vectors = _ollama.embed(["hello world"], model="nomic-embed-text", host=ollama_server.url)
        # One vector per input, all floats, deterministic across calls.
        assert len(vectors) == 1
        assert all(isinstance(x, float) for x in vectors[0])
        again = _ollama.embed(["hello world"], model="nomic-embed-text", host=ollama_server.url)
        assert vectors == again
        assert ollama_server.last_path == "/api/embed"
        sent = ollama_server.last_payload
        assert sent is not None
        assert sent["input"] == ["hello world"]
        assert sent["model"] == "nomic-embed-text"

    def test_missing_embeddings_key_raises_ollama_error(self, ollama_server):
        with pytest.raises(_ollama.OllamaError):
            _ollama.embed(["__broken__"], model="nomic-embed-text", host=ollama_server.url)

    def test_connection_refused_raises_ollama_unavailable(self):
        with pytest.raises(_ollama.OllamaUnavailable):
            _ollama.embed(["x"], model="nomic-embed-text", host="http://127.0.0.1:1")


class TestNonObjectJsonBody:
    """A 200 body of ``null``/``5``/``true`` parses to a non-dict: valid
    JSON, but generate()/embed() would crash with TypeError on the key
    membership test. Must be rejected as a malformed OllamaError."""

    @pytest.mark.parametrize("body", [b"null", b"5", b"true", b'"a string"'])
    def test_generate_rejects_non_object_body_as_ollama_error(self, body):
        with _raw_body_server(_static_body_handler(body)) as url:
            with pytest.raises(_ollama.OllamaError) as excinfo:
                _ollama.generate("hi", model="llama3", host=url)
        assert "malformed" in str(excinfo.value)
        assert "/api/generate" in str(excinfo.value)

    @pytest.mark.parametrize("body", [b"null", b"5", b"true"])
    def test_embed_rejects_non_object_body_as_ollama_error(self, body):
        with _raw_body_server(_static_body_handler(body)) as url:
            with pytest.raises(_ollama.OllamaError) as excinfo:
                _ollama.embed(["x"], model="nomic-embed-text", host=url)
        assert "malformed" in str(excinfo.value)
        assert "/api/embed" in str(excinfo.value)


class TestDroppedConnection:
    """A connection dropped mid-response raises http.client.IncompleteRead
    (a subclass of HTTPException, not OSError) — it must map to the
    OllamaUnavailable error contract, not escape as a raw exception."""

    def test_truncated_generate_response_raises_ollama_unavailable(self):
        with _raw_body_server(_TruncatingHandler) as url:
            with pytest.raises(_ollama.OllamaUnavailable) as excinfo:
                _ollama.generate("hi", model="llama3", host=url)
        assert "dropped mid-response" in str(excinfo.value)

    def test_truncated_embed_response_raises_ollama_unavailable(self):
        with _raw_body_server(_TruncatingHandler) as url:
            with pytest.raises(_ollama.OllamaUnavailable):
                _ollama.embed(["x"], model="nomic-embed-text", host=url)


class TestErrorHierarchy:
    def test_ollama_unavailable_is_an_ollama_error(self):
        assert issubclass(_ollama.OllamaUnavailable, _ollama.OllamaError)


class TestDefaultHost:
    def test_defaults_to_local_ollama_port(self, monkeypatch):
        monkeypatch.delenv("DEVLOG_OLLAMA_HOST", raising=False)
        assert _ollama.default_host() == "http://127.0.0.1:11434"

    def test_env_var_overrides_host(self, monkeypatch):
        monkeypatch.setenv("DEVLOG_OLLAMA_HOST", "http://10.0.0.5:11434")
        assert _ollama.default_host() == "http://10.0.0.5:11434"


class TestProxyBypass:
    def test_request_ignores_proxy_env_vars(self, monkeypatch, ollama_server):
        # A proxied environment must not break localhost Ollama calls:
        # the opener is built with ProxyHandler({}) (no proxies).
        proxy = "http://192.0.2.1:9999"  # TEST-NET-1: nothing there
        for var in ("http_proxy", "HTTP_PROXY", "ALL_PROXY", "all_proxy"):
            monkeypatch.setenv(var, proxy)
        assert (
            _ollama.generate("ping", model="llama3", host=ollama_server.url)
            == "You shipped the importers."
        )
