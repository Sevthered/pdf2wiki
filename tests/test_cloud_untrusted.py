# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The answers of the cloud API are untrusted input. A redirect is never followed, a presigned URL
never reaches the log, and a malformed answer is a `CloudError` with a message, not a traceback."""

import http.server
import io
import json
import os
import sys
import threading
import zipfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from pdf2wiki.config import Config
from pdf2wiki.convert import cloud
from pdf2wiki.convert.cloud import CloudError

DEAD = "https://127.0.0.1:9/bucket/obj?Signature=SECRETSIG&Expires=1"  # nothing listens there


@pytest.fixture(autouse=True)
def _no_proxy_no_sleep(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "*")
    monkeypatch.setattr(cloud.time, "sleep", lambda s: None)


@pytest.fixture
def pdf(tmp_path):
    import pymupdf

    p = tmp_path / "book.pdf"
    with pymupdf.open() as d:
        d.new_page().insert_text((72, 100), "real text of the book " * 5)
        d.save(p)
    return str(p)


def _zip(**members):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in (members or {"full.md": "# Book\n"}).items():
            z.writestr(name.replace("__", "."), data)
    return buf.getvalue()


def _bad_lzma():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_LZMA) as z:
        z.writestr("full.md", "# Book\n" * 200)
    data = bytearray(buf.getvalue())
    data[50:70] = b"\xff" * 20
    return bytes(data)


def _convert(
    pdf, tmp_path, monkeypatch, *, submit=None, poll=None, zbytes=None, merge=False, **cloud_cfg
):
    """Run a whole conversion against canned answers. A part that is None gets a good answer."""
    good = {"file_name": "book.pdf", "state": "done", "full_zip_url": "https://cdn.example/r.zip"}

    def api(url, token, method="GET", body=None, timeout=60):
        if method == "POST":
            return submit if submit else {"batch_id": "B", "file_urls": ["https://up.example/x"]}
        return {"extract_result": [good]} if poll is None else poll

    def put(url, pdf_path, timeout=300):
        cloud._require_https(url, "upload")  # the first step of the real function

    monkeypatch.setattr(cloud, "_api", api)
    monkeypatch.setattr(cloud, "_put_file", put)
    monkeypatch.setattr(
        cloud, "_fetch", lambda *a, **k: (200, _zip() if zbytes is None else zbytes)
    )
    cfg = Config()
    cfg.mineru_cloud.token = cloud_cfg.get("token", "t")
    cfg.mineru_cloud.poll_timeout = 1
    run = cloud.convert_book_cloud_merge if merge else cloud.convert_book_cloud
    return run(pdf, "book", str(tmp_path / "out"), cfg=cfg)


# ---------- redirects ----------


@pytest.fixture
def server(monkeypatch):
    """A server that answers each request with a redirect to its own `/internal`. The https check
    is off for these tests, because the first URL passes it in a real attack."""
    hits = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def _any(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            hits.append((self.command, self.path, len(body)))
            data = json.dumps({"code": 0, "data": {}}).encode()
            self.send_response(200 if self.path == "/internal" else 307)
            self.send_header("Location", "/internal?Signature=SECRETSIG")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_PUT = do_POST = _any

        def log_message(self, *a):
            pass

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, args=(0.01,), daemon=True).start()
    monkeypatch.setattr(cloud, "_require_https", lambda u, what: u)
    yield f"http://127.0.0.1:{httpd.server_port}", hits
    httpd.shutdown()
    httpd.server_close()


def test_the_upload_does_not_follow_a_redirect(server, pdf):
    base, hits = server
    with pytest.raises(CloudError, match="redirect") as e:
        cloud._put_file(f"{base}/up", pdf)
    assert [h[:2] for h in hits] == [("PUT", "/up")]
    assert not e.value.transient and "SECRETSIG" not in str(e.value)


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_the_api_call_does_not_follow_a_redirect(server, method):
    base, hits = server
    with pytest.raises(CloudError, match="redirect"):
        cloud._api(f"{base}/api", "TOKEN", method=method, body={} if method == "POST" else None)
    assert [h[:2] for h in hits] == [(method, "/api")]


def test_the_download_does_not_follow_a_redirect(server, pdf, tmp_path, monkeypatch):
    base, hits = server
    done = {"file_name": "book.pdf", "state": "done", "full_zip_url": f"{base}/r.zip"}

    def api(url, token, method="GET", body=None, timeout=60):
        if method == "POST":
            return {"batch_id": "B", "file_urls": [f"{base}/up"]}
        return {"extract_result": [done]}

    monkeypatch.setattr(cloud, "_api", api)
    monkeypatch.setattr(cloud, "_put_file", lambda *a, **k: None)
    cfg = Config()
    cfg.mineru_cloud.token = "t"
    ok, log = cloud.convert_book_cloud(pdf, "book", str(tmp_path / "out"), cfg=cfg)
    assert ok is False and "redirect" in log and "SECRETSIG" not in log
    assert [h[:2] for h in hits] == [("GET", "/r.zip")]  # and no retry: it is permanent


@pytest.fixture
def answer(monkeypatch):
    """Start a server that gives one fixed answer. Returns its URL and a list that counts the bytes
    of the body that it could send."""
    servers = []

    def start(status, headers, body=b"", repeat=1):
        sent = []

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def _any(self):
                self.close_connection = True
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.end_headers()
                try:
                    for _ in range(repeat):
                        self.wfile.write(body)
                        sent.append(len(body))
                except OSError:  # the client closed the connection
                    pass

            do_GET = do_PUT = do_POST = _any

            def log_message(self, *a):
                pass

        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        httpd.daemon_threads = True
        threading.Thread(target=httpd.serve_forever, args=(0.01,), daemon=True).start()
        servers.append(httpd)
        return f"http://127.0.0.1:{httpd.server_port}", sent

    monkeypatch.setattr(cloud, "_require_https", lambda u, what: u)
    yield start
    for httpd in servers:
        httpd.shutdown()
        httpd.server_close()


@pytest.mark.parametrize("target", ["https://[bad/x", "/caf\xe9", "", "//"])
def test_a_malformed_redirect_is_refused_too(answer, pdf, target):
    base, _ = answer(302, {"Location": target})
    with pytest.raises(CloudError, match="redirect"):
        cloud._api(base, "t")
    with pytest.raises(CloudError, match="redirect"):
        cloud._put_file(base, pdf)


@pytest.mark.parametrize("status", [302, 200, 500])
def test_a_large_answer_does_not_fill_the_memory(answer, pdf, status):
    base, sent = answer(status, {"Location": "/x"}, b"x" * 1024 * 1024, repeat=300)
    with pytest.raises(CloudError):
        cloud._api(base, "t")
    assert sum(sent) < 100 * 1024 * 1024


@pytest.mark.parametrize(("status", "charset"), [(200, "idna"), (500, "undefined"), (200, "x\xe9")])
def test_an_odd_charset_is_not_a_traceback(answer, pdf, status, charset):
    base, _ = answer(status, {"Content-Type": f"text/html; charset={charset}"}, b"<p>caf\xe9</p>")
    with pytest.raises(CloudError):
        cloud._api(base, "t")
    if status != 200:
        with pytest.raises(CloudError):
            cloud._put_file(base, pdf)


@pytest.mark.parametrize("host", ["a..b", "x" * 64 + ".example", "\ud800.example"])
def test_a_url_with_a_bad_host_is_a_cloud_error(pdf, host):
    with pytest.raises(CloudError) as e:
        cloud._put_file(f"https://{host}/x?Signature=SECRETSIG", pdf)
    assert "SECRETSIG" not in str(e.value)


# ---------- secrets in the log ----------


SIGNED = "https://oss.example/up/x.pdf?Expires=1&Signature=SECRETSIG"


@pytest.mark.parametrize(
    ("status", "body"),
    [
        (200, '{"code":0,"data":{"file_urls":["' + SIGNED + '"]}'),  # the last brace is missing
        (200, json.dumps({"code": 1, "msg": f"bad {SIGNED} here"})),
        (500, f"<a href='{SIGNED}'>"),
        (500, json.dumps({"u": SIGNED}).replace("/", "\\/")),
    ],
)
def test_a_signature_in_the_text_of_the_server_stays_out(monkeypatch, status, body):
    monkeypatch.setattr(cloud, "_fetch", lambda *a, **k: (status, body.encode()))
    with pytest.raises(CloudError) as e:
        cloud._api("https://x.example/a", "t")
    assert "SECRETSIG" not in str(e.value)


def test_the_token_stays_out_when_the_server_quotes_it(pdf, tmp_path, monkeypatch):
    for status, body in [
        (401, "bad header Authorization: Bearer SECRET-TOKEN"),
        (401, "bad header SECRET-\u200bTOKEN"),  # the invisible character is dropped later
        (200, '{"code": 1, "msg": "no such token: SECRET-TOKEN"}'),
    ]:
        monkeypatch.setattr(
            cloud, "_fetch", lambda *a, r=(status, body), **k: (r[0], r[1].encode())
        )
        with pytest.raises(CloudError) as e:
            cloud._api("https://x.example/a", "SECRET-TOKEN")
        assert "SECRET-TOKEN" not in str(e.value) and "<secret>" in str(e.value)
    monkeypatch.setenv("MINERU_API_TOKEN", "SECRET-TOKEN")
    item = {"file_name": "book.pdf", "state": "failed", "err_msg": "token SECRET-TOKEN"}
    _, log = _convert(pdf, tmp_path, monkeypatch, poll={"extract_result": [item]}, token="")
    assert "SECRET-TOKEN" not in log and "token <secret>" in log


@pytest.mark.parametrize(
    "text",
    [
        "Cannot PUT /up/x.pdf?Expires=1&Signature=SECRETSIG%2B",
        "x ht\u200btps://oss.example/up/x.pdf?Expires=1&Signature=SECRETSIG%2B",
        "https%3A%2F%2Foss.example%2Fup%3FSignature%3DSECRETSIG%252B",
        "<SignatureProvided>SECRETSIG+</SignatureProvided>",
        "<Q>Expires=1&amp;Signature=SECRETSIG%2B</Q>",
        "/x?Id=SECRETSIG%2B&More=SECRETSIG",
        "SECRETSIG%2b",
        "SECRETSIG&#43;",
        "SECRETSIG\\u002b",
    ],
)
def test_the_upload_signature_stays_out_in_every_form(pdf, monkeypatch, text):
    monkeypatch.setattr(cloud, "_fetch", lambda *a, **k: (404, text.encode()))
    with pytest.raises(CloudError) as e:
        cloud._put_file("https://oss.example/up/x.pdf?Expires=1&Signature=SECRETSIG%2B", pdf)
    assert "SECRETSIG" not in str(e.value) and "HTTP 404" in str(e.value)


def test_an_upload_error_names_the_code_of_the_storage(pdf, monkeypatch):
    body = "<?xml version='1.0'?><Error><Code>SignatureDoesNotMatch</Code><Message>m</Message>"
    monkeypatch.setattr(cloud, "_fetch", lambda *a, **k: (403, body.encode()))
    with pytest.raises(CloudError, match="HTTP 403 SignatureDoesNotMatch"):
        cloud._put_file("https://oss.example/x?Signature=SECRETSIG", pdf)


def test_the_token_in_a_url_stays_out(answer):
    base, _ = answer(302, {"Location": "https://h.example/login/SECRET-TOKEN"})
    with pytest.raises(CloudError) as e:
        cloud._api(f"{base}/batch/SECRET-TOKEN", "SECRET-TOKEN")
    assert "SECRET-TOKEN" not in str(e.value) and "redirect to https://h.example" in str(e.value)


def test_an_error_text_in_several_chunks_is_whole(answer):
    parts = [b'{"msg":', b'"quota used up"}']
    body = b"".join(b"%x\r\n%s\r\n" % (len(p), p) for p in parts) + b"0\r\n\r\n"
    base, _ = answer(500, {"Transfer-Encoding": "chunked"}, body)
    with pytest.raises(CloudError, match="quota used up"):
        cloud._api(base, "t")


def test_a_chinese_file_name_in_a_gbk_answer_is_found(monkeypatch):
    raw = '{"code": 0, "data": {"extract_result": [{"file_name": "\u6587.pdf"}]}}'.encode("gbk")
    monkeypatch.setattr(cloud, "_fetch", lambda *a, **k: (200, raw))
    assert cloud._find_result(cloud._api("https://x.example/a", "t"), "\u6587.pdf")


def test_a_pdf_that_is_gone_does_not_blame_the_passes(pdf, tmp_path, monkeypatch):
    real = cloud._load_cloud_content_list

    def load(folder):
        if folder.endswith("vlm"):
            os.remove(pdf)  # the last moment before pdf2wiki reads the table of contents
        return real(folder)

    monkeypatch.setattr(cloud, "_load_cloud_content_list", load)
    blocks = [{"type": "text", "text": "x", "page_idx": 0, "bbox": [0, 0, 9, 9]}]
    zbytes = _zip(full__md="# Book\n", x_content_list__json=json.dumps(blocks))
    ok, log = _convert(pdf, tmp_path, monkeypatch, zbytes=zbytes, merge=True)
    last = log.splitlines()[-1]
    assert ok is False and "cannot open PDF" in last and "elete" not in last


def _convert_and_remove_pdf_in(step, pdf, tmp_path, monkeypatch):
    """A cloud merge that loses its PDF at the start of `step`, a function of the merge module."""
    from pdf2wiki.convert import merge as cm

    real = getattr(cm, step)

    def gone(*a, **k):
        os.remove(pdf)
        return real(*a, **k)

    monkeypatch.setattr(cm, step, gone)
    blocks = [{"type": "text", "text": "x", "page_idx": 0, "bbox": [0, 0, 9, 9]}]
    zbytes = _zip(full__md="# Book\n", x_content_list__json=json.dumps(blocks))
    return _convert(pdf, tmp_path, monkeypatch, zbytes=zbytes, merge=True)


def test_a_pdf_that_is_gone_before_the_merge_does_not_blame_the_passes(pdf, tmp_path, monkeypatch):
    # after the table of contents, and before pdf2wiki opens the PDF for its text layer
    ok, log = _convert_and_remove_pdf_in("detect_watermarks", pdf, tmp_path, monkeypatch)
    last = log.splitlines()[-1]
    assert ok is False and "cannot open PDF" in last and "elete" not in last


@pytest.mark.skipif(os.name == "nt", reason="Windows does not remove an open file")
def test_a_pdf_that_is_gone_during_the_merge_does_no_harm(pdf, tmp_path, monkeypatch):
    # the merge reads the text layer too, so the PDF is open already (#192)
    ok, log = _convert_and_remove_pdf_in("merge", pdf, tmp_path, monkeypatch)
    assert ok is True, log


def test_a_normal_message_is_not_changed():
    text = "Is the file OK? No: a=b, 50% done. See https://mineru.net/doc"
    assert cloud._plain(text) == text


@pytest.mark.parametrize(("status", "transient"), [(403, False), (503, True)])
@pytest.mark.parametrize("length", ["999", str(10**12)])
def test_a_status_survives_an_error_body_that_cannot_be_read(answer, status, transient, length):
    base, _ = answer(status, {"Content-Length": length}, b"cut short")
    with pytest.raises(CloudError, match=f"HTTP {status}") as e:
        cloud._api(base, "t")
    assert e.value.transient is transient


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "utf-32", "gbk"])
def test_json_in_another_encoding_is_still_read(monkeypatch, encoding):
    raw = '{"code": 0, "data": {"id": "B", "msg": "\u6587"}}'.encode(encoding)
    monkeypatch.setattr(cloud, "_fetch", lambda *a, **k: (200, raw))
    assert cloud._api("https://x.example/a", "t")["id"] == "B"


def test_a_full_disk_does_not_tell_the_user_to_delete_the_passes(pdf, tmp_path, monkeypatch):
    import errno

    from pdf2wiki.convert import merge

    def full(*a, **k):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(merge, "collect_images", full)
    blocks = [{"type": "text", "text": "x", "page_idx": 0, "bbox": [0, 0, 9, 9]}]
    zbytes = _zip(full__md="# Book\n", x_content_list__json=json.dumps(blocks))
    ok, log = _convert(pdf, tmp_path, monkeypatch, zbytes=zbytes, merge=True)
    last = log.splitlines()[-1]
    assert ok is False and "No space left on device" in last and "elete" not in last


@pytest.mark.parametrize("password", ["p/HUNTER2", "p?HUNTER2", "p#HUNTER2", "HUNTER2"])
def test_a_password_that_is_not_escaped_stays_out(password):
    assert "HUNTER2" not in cloud._redact_url(f"https://user:{password}@host/api")
    assert cloud._redact_url("https://user:x@host:8443/api?k=1") == "https://host:8443/api"


def test_an_upload_error_keeps_the_signature_out(pdf):
    import traceback

    with pytest.raises(CloudError) as e:
        cloud._put_file(DEAD, pdf, timeout=5)
    assert e.value.transient
    assert "127.0.0.1:9/bucket/obj" in str(e.value) and "refused" in str(e.value)  # still useful
    assert "SECRETSIG" not in "".join(traceback.format_exception(e.value))


def test_a_download_error_keeps_the_signature_out(pdf, tmp_path, monkeypatch, capsys):
    done = {"file_name": "book.pdf", "state": "done", "full_zip_url": DEAD}

    def api(url, token, method="GET", body=None, timeout=60):
        if method == "POST":
            return {"batch_id": "B", "file_urls": [DEAD]}
        return {"extract_result": [done]}

    monkeypatch.setattr(cloud, "_api", api)
    monkeypatch.setattr(cloud, "_put_file", lambda *a, **k: None)
    cfg = Config()
    cfg.mineru_cloud.token = "t"
    ok, log = cloud.convert_book_cloud(pdf, "book", str(tmp_path / "out"), cfg=cfg)
    out = capsys.readouterr()
    assert ok is False and "result download" in log
    assert "SECRETSIG" not in log + out.out + out.err  # the retry lines too


def test_an_api_error_keeps_the_credentials_of_the_base_url_out():
    with pytest.raises(CloudError) as e:
        cloud._api("https://user:HUNTER2@127.0.0.1:9/api?k=SECRETSIG", "TOKEN", timeout=5)
    assert "127.0.0.1:9/api" in str(e.value)
    for secret in ("HUNTER2", "SECRETSIG", "TOKEN"):
        assert secret not in str(e.value)


def test_a_certificate_error_still_says_why():
    import ssl

    import requests

    cert = ssl.SSLCertVerificationError(1, "certificate verify failed: self-signed certificate")
    err = requests.exceptions.SSLError("https://h/x?Signature=SECRETSIG")
    err.__cause__ = cert
    why = cloud._why(err)
    assert "self-signed certificate" in why and "SECRETSIG" not in why


# ---------- malformed answers ----------


@pytest.mark.parametrize(
    "body",
    ["<html>busy</html>", "", "[]", "null", "7", '{"code": 0}', "[" * 200_000],
    ids=["html", "empty", "list", "null", "number", "no-data", "deep"],
)
def test_a_malformed_api_answer_is_a_cloud_error(monkeypatch, body):
    monkeypatch.setattr(cloud, "_fetch", lambda *a, **k: (200, body.encode()))
    with pytest.raises(CloudError) as e:
        cloud._api("https://x.example/a", "t")
    # an HTML page in place of JSON is a gateway hiccup: it must not end a paid parse
    assert e.value.transient is (body[:1] in ("<", ""))


@pytest.mark.parametrize(
    "answer",
    [
        {"submit": {"batch_id": "B", "file_urls": [7]}},
        {"submit": {"batch_id": "B", "file_urls": ["https://[bad/x"]}},
        {"submit": {"batch_id": "B", "file_urls": None}},
        {"submit": ["x"]},
        {"poll": []},
        {"poll": {"extract_result": "x"}},
        {
            "poll": {
                "extract_result": [{"file_name": "book.pdf", "state": "done", "full_zip_url": 7}]
            }
        },
        {"zbytes": b"not a zip"},
        {"zbytes": b""},
        {"zbytes": _zip()[:-30]},
        {"zbytes": _zip().replace(b"# Book", b"# Hook")},  # a bad CRC
        {"zbytes": _zip(full__md=b"\xff\xfe\xff")},
        {"zbytes": _zip(**{"full.md/": b""})},  # a folder in place of the file
        {"zbytes": _zip(**{"full.md": b"x", ".done/": b""})},
        {"zbytes": _zip(**{"full.md": b"x", "a/../.DONE": b"ok"})},  # a forged cache marker
        {"zbytes": _bad_lzma()},
    ],
    ids=lambda a: next(iter(a)),
)
def test_a_malformed_answer_ends_the_run_with_a_message(pdf, tmp_path, monkeypatch, answer):
    ok, log = _convert(pdf, tmp_path, monkeypatch, **answer)  # must not raise
    assert ok is False and "FAILED (mineru.net Cloud)" in log


@pytest.mark.parametrize("result", [None, [], ["x", None], [{"file_name": "book.pdf"}]])
def test_an_answer_that_is_not_ready_is_polled_again(pdf, tmp_path, monkeypatch, result):
    ticks = iter(range(100))
    monkeypatch.setattr(cloud.time, "monotonic", lambda: next(ticks) / 10)
    ok, log = _convert(pdf, tmp_path, monkeypatch, poll={"extract_result": result})
    assert ok is False and "timed out" in log


def test_a_null_progress_is_not_an_error(pdf, tmp_path, monkeypatch):
    ticks = iter(range(100))
    monkeypatch.setattr(cloud.time, "monotonic", lambda: next(ticks) / 10)
    item = {"file_name": "book.pdf", "state": "running", "extract_progress": None}
    _, log = _convert(pdf, tmp_path, monkeypatch, poll={"extract_result": [item]})
    assert "state=running ?/?" in log


@pytest.mark.parametrize(
    "blocks", ["{", "{}", "[7]", '[{"page_idx": null}]', '[{"page_idx": "x"}]']
)
def test_a_malformed_block_list_is_a_message_that_names_the_cache(
    pdf, tmp_path, monkeypatch, blocks
):
    # the pass is cached at this point, so the user must know which folder to delete
    zbytes = _zip(full__md="# Book\n", x_content_list__json=blocks)
    ok, log = _convert(pdf, tmp_path, monkeypatch, zbytes=zbytes, merge=True)
    assert ok is False and "_cloud_pipeline" in log.splitlines()[-1]


@pytest.mark.parametrize("text", [7, "a\ud800b", ["x"], {"a": 1}])
def test_a_block_with_a_bad_field_is_a_message_that_names_the_cache(
    pdf, tmp_path, monkeypatch, text
):
    blocks = [{"type": "text", "text": text, "page_idx": 0, "bbox": [0, 0, 9, 9]}]
    zbytes = _zip(full__md="# Book\n", x_content_list__json=json.dumps(blocks))
    ok, log = _convert(pdf, tmp_path, monkeypatch, zbytes=zbytes, merge=True)
    last = log.splitlines()[-1]
    assert ok is False and "_cloud_pipeline" in last and "_cloud_vlm" in last
    assert "Error" in last and ".py:" in last  # enough to report a bug of pdf2wiki


def test_a_folder_in_place_of_the_block_list_is_a_message(pdf, tmp_path, monkeypatch):
    zbytes = _zip(**{"full.md": b"x", "x_content_list.json/": b""})
    ok, log = _convert(pdf, tmp_path, monkeypatch, zbytes=zbytes, merge=True)
    assert ok is False and "_cloud_pipeline" in log.splitlines()[-1]


def test_text_from_the_server_cannot_control_the_terminal(pdf, tmp_path, monkeypatch):
    item = {"file_name": "book.pdf", "state": "failed", "err_msg": "a\x1b[2Jb\nc" + "x" * 5000}
    ok, log = _convert(pdf, tmp_path, monkeypatch, poll={"extract_result": [item]})
    last = log.splitlines()[-1]
    assert ok is False and "\x1b" not in log and "a[2Jb c" in last and len(last) < 500
