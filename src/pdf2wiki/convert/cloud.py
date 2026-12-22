# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Fully-managed mineru.net Cloud converter (`--mineru-cloud`).

No GPU and no local MinerU: the PDF is uploaded to the OpenDataLab cloud (mineru.net Precision API),
parsed there, and the result Markdown + images are pulled back. Output layout matches the local
converter (`<out>/<slug>/<slug>.md` + `images/`), so phase5 consumes it unchanged.

Two shapes:
  * single-backend (`convert_book_cloud`): one cloud pass; accept its `full.md` verbatim. `--cloud-model
    pipeline` (default, code-safe) | `vlm` (indent/tables but corrupts code) | `MinerU-HTML`.
  * dual-pass merge (`convert_book_cloud_merge`, `--cloud-model merge`): run BOTH `pipeline` and `vlm` in
    the cloud, pull back each `content_list.json`, and feed them into our existing pure-Python `merge()`
    locally — clean code (pipeline tokens) AND indentation/tables/Mermaid (vlm), fully GPU-less. Gate-
    verified 2026-07-23 on a real book. See "How `merge` works" in docs/how-to/convert-in-the-cloud.md.

⚠ DATA EGRESS: this uploads the source PDF to a third-party cloud. Only reachable behind the explicit
`--mineru-cloud` opt-in, and it logs the upload loudly. Do not use for material you cannot send offsite.

Uses `requests` (a core dependency), lazy-imported only to keep import time low. It is required here
because the OSS pre-signed upload URL is signed with NO Content-Type header, and urllib auto-adds one
→ SignatureDoesNotMatch; requests sends the raw body without it. Token is read from config, then env
MINERU_API_TOKEN, then a token_file; it is never written to disk or logged.
"""

import contextlib
import glob
import hashlib
import json
import os
import random
import re
import shutil
import time
import traceback
import zipfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from io import BytesIO
from types import ModuleType
from typing import Any
from urllib.parse import urlparse

from .. import bookmeta
from ..slug import check_slug


class CloudError(RuntimeError):
    """A mineru.net Cloud request failed. Raised loud (fail-fast) — never silently degraded.

    `transient` marks a failure worth retrying (network drop, HTTP 429/5xx) vs a permanent one
    (4xx, API error code, page-limit) that must fail fast — Backoff-Retries: classify, don't blindly
    retry every error.
    """

    def __init__(self, msg: str, *, transient: bool = False) -> None:
        super().__init__(msg)
        self.transient = transient


def _redact_url(u: str) -> str:
    """Drop the query string from a URL before logging it — a mineru.net presigned upload/download
    URL carries its signature there and is itself a capability credential (Log-Redaction). A
    `user:password@` before the host is dropped too."""
    try:
        p = urlparse(u)
        if "@" in u.replace(p.netloc, "", 1):
            return "<url>"  # an unescaped `/`, `?` or `#` in a password splits it: show nothing
        host = p.netloc.rpartition("@")[2]
        return _plain(f"{p.scheme}://{host}{p.path}" if host else p.path)
    except Exception:
        return "<url>"


# A query (`?key=value...`) inside other text, with or without a URL before it, also percent-encoded.
_QUERY = re.compile(r"""(?:\?|%3f)[^\s"'<>]*?(?:=|%3d)[^\s"'<>]*""", re.IGNORECASE)


def _plain(text: Any, secrets: Iterable[str] = ()) -> str:
    """Text from a server as one line of at most 200 printable characters, for a message. A server
    can quote the request, so each of `secrets` and the query of any URL are taken out."""
    line = " ".join(str(text)[:20_000].split())
    line = "".join(c for c in line if c.isprintable())  # first: such a character can split a secret
    line = _QUERY.sub("?...", line)  # before the secrets: the `<` below would end a query early
    for secret in secrets:
        if len(secret) >= 8:  # a shorter value is no secret, and would only damage the message
            line = line.replace(secret, "<secret>")
    return line[:200]


def _origin_of(url: str) -> str:
    """scheme://host of a URL that the server chose. Its path can hold a token too."""
    p = urlparse(_redact_url(url))
    return f"{p.scheme}://{p.netloc}" if p.netloc else "another path"


def _why(e: BaseException) -> str:
    """The reason of a failed `requests` call, without the text of the exception: that text holds
    the full URL, and a presigned URL is a credential. The cause below it (`Connection refused`, a
    failed certificate check) comes from the system and holds no URL."""
    found = [e]
    for x in found:  # grows while it runs: the causes, breadth first
        if len(found) > 50:
            break
        # the exceptions of requests are an OSError too, and their text holds the URL
        library = type(x).__module__.partition(".")[0] in ("requests", "urllib3")
        if isinstance(x, OSError) and x.strerror and not library:
            return f"{type(e).__name__} ({_plain(x.strerror)})"
        below = (x.__cause__, x.__context__, getattr(x, "reason", None), *x.args)
        found += [y for y in below if isinstance(y, BaseException) and y not in found]
    return type(e).__name__


def _require_https(u: str, what: str) -> str:
    """Refuse a non-HTTPS URL before we send the Bearer token or the PDF over it. A config override
    or a MITM'd/poisoned API response could downgrade to http:// and leak the credential/data
    (JSON-Web-Token: token is only Base64, must travel over TLS; SSRF-in-APIs: don't blindly follow
    a server-supplied URL). The calls do not follow a redirect, so this first URL is the only one."""
    try:
        scheme = urlparse(u).scheme
    except (ValueError, AttributeError, TypeError) as e:  # `https://[bad`, or not a string
        raise CloudError(f"the {what} URL from the server is not valid") from e
    if scheme != "https":
        raise CloudError(
            f"refusing to use non-HTTPS {what} URL ({_plain(scheme) or 'no'}-scheme): the "
            f"Bearer token / PDF must not travel unencrypted"
        )
    return u


# Limits for the result of one cloud pass. A real book is far below each of them: the ZIP holds the
# Markdown, the JSON sidecars and the page images. They stop a broken or hostile response from
# filling the memory (the download) or the disk (the extraction).
MAX_DOWNLOAD_BYTES = 2 * 1024**3
MAX_ANSWER_BYTES = 16 * 1024**2  # a JSON answer
MAX_UNZIPPED_BYTES = 8 * 1024**3
MAX_MEMBERS = 100_000


def _safe_extract(zbytes: bytes, dest_dir: str) -> None:
    """Extract a mineru.net result ZIP, rejecting any member whose path escapes dest_dir (zip-slip).
    The archive is downloaded from a server-supplied URL — untrusted input (Unsafe-Consumption-of-APIs);
    `extractall` on a `../`-prefixed or absolute member would otherwise overwrite arbitrary files.

    The member count and the sum of the declared sizes are checked before anything is written.
    The declared size is a safe bound: `zipfile` never reads more than it for a member, and a member
    with more data fails its CRC check. A damaged archive is a CloudError too."""
    try:
        _extract(zbytes, dest_dir)
    except CloudError:
        raise
    except Exception as e:  # each compression method and each bad name has its own exception
        raise CloudError(f"cannot extract the result zip: {type(e).__name__}: {_plain(e)}") from e


def _extract(zbytes: bytes, dest_dir: str) -> None:
    """The checks and the extraction of `_safe_extract`."""
    with zipfile.ZipFile(BytesIO(zbytes)) as z:
        infos = z.infolist()
        if len(infos) > MAX_MEMBERS:
            raise CloudError(
                f"refusing a result zip with {len(infos)} members (limit {MAX_MEMBERS})"
            )
        total = sum(i.file_size for i in infos)
        if total > MAX_UNZIPPED_BYTES:
            raise CloudError(
                f"refusing a result zip of {total} bytes uncompressed (limit {MAX_UNZIPPED_BYTES})"
            )
        os.makedirs(dest_dir, exist_ok=True)
        dest_real = os.path.realpath(dest_dir)
        for name in z.namelist():
            target = os.path.realpath(os.path.join(dest_dir, name))
            if target.casefold() == os.path.join(dest_real, ".done").casefold():
                raise CloudError("refusing a result zip with a `.done` member: that is the marker")
            if target != dest_real and not target.startswith(dest_real + os.sep):
                raise CloudError(
                    f"refusing to extract unsafe zip member '{_plain(name)}' (escapes {dest_dir})"
                )
        z.extractall(dest_dir)


def _pdf_sha256(path: str) -> str:
    """The SHA-256 of a file, read in 1 MiB parts."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for part in iter(lambda: f.read(1024 * 1024), b""):
            h.update(part)
    return h.hexdigest()


def _settings_sha256(settings: dict[str, Any]) -> str:
    """A stable hash of the request settings of a cloud pass."""
    return hashlib.sha256(json.dumps(settings, sort_keys=True).encode("utf-8")).hexdigest()


def _read_marker(marker: str) -> str | tuple[str, str] | None:
    """Read a `.done` marker of a cloud pass.

    Returns `"legacy"` for the exact `ok` of pdf2wiki 0.4.3 and earlier, the pair (PDF hash,
    settings hash) for a current marker, and None for anything else: an empty file (a crash
    between open and write), a damaged file or an unreadable one. None is never trusted.
    """
    try:
        with open(marker, encoding="utf-8") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError):
        return None
    if text.strip() == "ok":
        return "legacy"
    words = text.split()
    if len(words) == 4 and words[0] == "sha256" and words[2] == "settings":
        return (words[1], words[3])
    return None


def _read_capped(resp: Any, limit: int, what: str) -> bytes:
    """Read a streamed response body, refusing it past `limit` bytes. A declared Content-Length
    above the limit is refused before the body is read. The response is closed in every case."""
    try:
        declared = resp.headers.get("Content-Length")
        # isdigit() alone accepts '²', which int() refuses: a malformed header is ignored
        if declared and declared.isascii() and declared.isdigit() and int(declared) > limit:
            raise CloudError(f"refusing {what}: {declared} bytes declared (limit {limit})")
        buf = bytearray()
        for chunk in resp.iter_content(chunk_size=1024 * 1024):
            buf += chunk
            if len(buf) > limit:
                raise CloudError(f"refusing {what}: more than {limit} bytes")
        # bytes, not the bytearray: BytesIO shares a bytes object but copies a bytearray, so the
        # two copies exist only for this return, not for the whole extraction
        return bytes(buf)
    finally:
        with contextlib.suppress(Exception):
            resp.close()


def _retry(
    what: str,
    fn: Callable[[], Any],
    *,
    tries: int,
    base_delay: float,
    say: Callable[[str], None],
) -> Any:
    """Call fn(); on a *transient* CloudError retry up to `tries` times with exponential backoff +
    full jitter. Permanent CloudErrors re-raise immediately. Backoff-Retries + MicroProfile-Fault-
    Tolerance (jitter so parallel retries don't synchronize; retry can worsen an outage → bounded)."""
    for attempt in range(1, tries + 1):
        try:
            return fn()
        except CloudError as e:
            if not (getattr(e, "transient", False) and attempt < tries):
                raise
            delay = min(30.0, base_delay * (2 ** (attempt - 1)))
            delay = random.uniform(0, delay)  # noqa: S311 - retry backoff jitter, not cryptographic
            say(
                f"  transient {what} error (attempt {attempt}/{tries}), retrying in {delay:.1f}s: {e}"
            )
            time.sleep(delay)


def _requests() -> ModuleType:
    try:
        import requests
    except ModuleNotFoundError as e:
        raise CloudError(
            "the 'requests' package is missing (it is a pdf2wiki dependency) — reinstall pdf2wiki, "
            "or: pip install requests."
        ) from e
    return requests


def _fetch(method: str, url: str, what: str, *, limit: int, **kw: Any) -> tuple[int, bytes]:
    """Send one request and return the status and the body. Every request of this module goes
    through here, because each answer is untrusted:

    - A redirect is refused. Its target can be `http://` or an internal address, and `requests`
      would send the PDF there again. The API and the presigned URLs need no redirect.
    - No password of `~/.netrc` is sent. `requests` adds one for a host that has an entry, and the
      server chooses the host. It would also replace the API token.
    - The body of a 200 answer has at most `limit` bytes. Of any other body, only the start is read,
      and a problem there never hides the status.
    - Every failure is a CloudError whose text holds no URL query. `from None` keeps the original
      exception, which holds the full URL, out of a traceback too.
    """
    requests = _requests()
    try:
        with requests.Session() as session:
            # allow_redirects=False is not enough: requests still parses the target, and reads the
            # whole body of the redirect into the memory
            session.get_redirect_target = lambda resp: None
            r = session.request(
                method,
                url,
                stream=True,
                allow_redirects=False,
                auth=lambda request: request,  # adds nothing, but stops the look at `~/.netrc`
                **kw,
            )
            if 300 <= r.status_code < 400:
                target = _origin_of(r.headers.get("Location") or "")
                r.close()
                raise CloudError(
                    f"{what} -> HTTP {r.status_code}: a redirect to {target}, and pdf2wiki does "
                    "not follow it"
                )
            if r.status_code != 200:
                return r.status_code, _start_of_body(r)
            return 200, _read_capped(r, limit, what)
    except requests.RequestException as e:
        raise CloudError(f"{what} unreachable: {_why(e)}", transient=True) from None
    except ValueError as e:  # a host name that urllib3 refuses, a header that it cannot decode
        raise CloudError(f"{what}: the URL or the answer is not valid ({_why(e)})") from None


def _start_of_body(r: Any) -> bytes:
    """At least the first 64 KiB of an error body, or as much of it as can be read."""
    start = b""
    with contextlib.suppress(Exception):
        for chunk in r.iter_content(chunk_size=8 * 1024):  # a chunk can be much shorter
            start += chunk
            if len(start) >= 64 * 1024:
                break
    with contextlib.suppress(Exception):
        r.close()
    return start


def _text(body: bytes) -> str:
    """The body as text for a message. The charset that the server declares is not used: it can be
    one that Python cannot decode with."""
    return body.decode("utf-8", errors="replace")


def _json(body: bytes) -> Any:
    """The JSON value of a body. `json` finds UTF-8, UTF-16 and UTF-32 by itself. GB 18030 holds GBK
    and GB 2312, which a Chinese service can use. A file name must survive, because the poll looks
    for it. With any other encoding, only text that is not ASCII is damaged."""
    try:
        return json.loads(body)
    except ValueError:
        pass
    with contextlib.suppress(ValueError):
        return json.loads(body.decode("gb18030"))
    return json.loads(_text(body))


@dataclass
class TokenSource:
    """One place a token is configured. `load()` returns the stripped token ("" when the source
    holds nothing) and raises OSError or ValueError when a token_file cannot be read or decoded.
    It is lazy on purpose: a source after the winning one is never opened."""

    label: str
    load: Callable[[], str]


def token_sources(cfg: Any) -> list[TokenSource]:
    """Every place a token is configured, in resolution order. `_resolve_token` and
    `pdf2wiki doctor` both read this list, so their order cannot drift. Never print `load()`."""
    c = cfg.mineru_cloud
    found: list[TokenSource] = []
    inline = c.token.strip()
    if inline:
        found.append(TokenSource("config inline [mineru_cloud].token", lambda: inline))
    env = os.environ.get("MINERU_API_TOKEN", "").strip()
    if env:
        found.append(TokenSource("env MINERU_API_TOKEN", lambda: env))
    if c.token_file:
        path = os.path.expanduser(c.token_file)

        def read_file() -> str:
            with open(path, encoding="utf-8") as f:
                return f.read().strip()

        found.append(TokenSource(f"token_file {path}", read_file))
    return found


@dataclass
class TokenRead:
    """The result of loading one TokenSource. `cause` says why a read failed, so a caller can
    advise: "missing", "permission", "decode" or "other". All are empty after a good read."""

    value: str = ""
    error: str = ""
    cause: str = ""
    length: int | None = None  # characters in the token; None when the read failed


def read_token(src: TokenSource) -> TokenRead:
    """Load one source without raising. The one place that turns a read failure into text."""
    try:
        value = src.load()
        return TokenRead(value, length=len(value))
    except FileNotFoundError as e:
        return TokenRead(error=str(e.strerror or e), cause="missing")
    except PermissionError as e:
        return TokenRead(error=str(e.strerror or e), cause="permission")
    except UnicodeDecodeError as e:  # a token_file that is not UTF-8
        # Never str(e): it quotes the byte that failed, and that byte is part of the secret.
        return TokenRead(error=f"not UTF-8 text (at byte offset {e.start})", cause="decode")
    except (OSError, ValueError) as e:
        return TokenRead(error=str(getattr(e, "strerror", None) or e), cause="other")


def _resolve_token(cfg: Any) -> str:
    problems = ""
    for src in token_sources(cfg):
        r = read_token(src)
        if r.error:
            problems += f" ({src.label}: cannot read: {r.error})"
        elif r.value:
            return r.value
    raise CloudError(
        "no mineru.net token: set [mineru_cloud].token, or env MINERU_API_TOKEN, or "
        f"[mineru_cloud].token_file{problems}. Create one at https://mineru.net/apiManage/token"
    )


def _transient_status(code: int) -> bool:
    """HTTP 429 (rate limit) and 5xx are worth retrying; other 4xx are permanent (Backoff-Retries)."""
    return code == 429 or 500 <= code < 600


def _api(
    url: str,
    token: str,
    method: str = "GET",
    body: dict[str, Any] | None = None,
    timeout: int = 60,
) -> Any:
    """One JSON API call to mineru.net. Returns the `data` payload; raises CloudError on HTTP/API error.
    Network drops and 429/5xx are flagged transient (retryable); other errors are permanent."""
    call = f"{method} {_plain(_redact_url(url), [token])}"  # the server chose the batch id in it
    headers = {"Authorization": f"Bearer {token}"}
    status, raw = _fetch(
        method, url, call, limit=MAX_ANSWER_BYTES, headers=headers, json=body, timeout=timeout
    )
    if status != 200:
        raise CloudError(
            f"{call} -> HTTP {status}: {_plain(_text(raw), [token])}",
            transient=_transient_status(status),
        )
    try:
        payload = _json(raw)
    except RecursionError:
        raise CloudError(f"{call} -> an answer that is nested too deep") from None
    except ValueError:
        # A gateway sends an HTML page with status 200 at times: that must not end a paid parse.
        # The text stays out of the message: a damaged answer can hold a presigned URL.
        raise CloudError(
            f"{call} -> an answer of {len(raw)} bytes that is not JSON", transient=True
        ) from None
    if not isinstance(payload, dict):
        raise CloudError(f"{call} -> unexpected answer: {type(payload).__name__}, not an object")
    if payload.get("code") != 0:  # API-level error (bad request, quota) = permanent
        raise CloudError(
            f"{call} -> API code {_plain(payload.get('code'), [token])}: "
            f"{_plain(payload.get('msg'), [token])}"
        )
    if "data" not in payload:
        raise CloudError(f"{call} -> unexpected answer: no `data`")
    return payload["data"]


def _find_result(data: Any, name: str) -> dict[str, Any] | None:
    """The entry of file `name` in a poll answer. None while the server does not list it yet."""
    results = data.get("extract_result") if isinstance(data, dict) else data
    if not isinstance(data, dict) or not isinstance(results, (list, type(None))):
        raise CloudError("unexpected poll response shape: `extract_result` is not a list")
    items = (x for x in results or [] if isinstance(x, dict))
    return next((x for x in items if x.get("file_name") == name), None)


def _put_file(upload_url: str, pdf_path: str, timeout: int = 300) -> None:
    """Upload the PDF to a mineru.net pre-signed URL. PUT with NO Content-Type (the URL is signed
    without one; adding one breaks the OSS signature)."""
    _require_https(upload_url, "upload")
    what = f"upload PUT to {_redact_url(upload_url)}"
    with open(pdf_path, "rb") as f:
        status, raw = _fetch(
            "PUT", upload_url, what, limit=MAX_ANSWER_BYTES, data=f, timeout=timeout
        )
    if status != 200:
        # Only the error code of the storage, not its text: that quotes the signature in many forms.
        code = re.search(r"<Code>([A-Za-z]{1,60})</Code>", _text(raw))
        raise CloudError(
            f"{what} -> HTTP {status} {code[1] if code else ''}".rstrip(),
            transient=_transient_status(status),
        )


def _run_cloud_pass(
    pdf_path: str,
    model_version: str,
    token: str,
    cfg: Any,
    dest_dir: str,
    say: Callable[[str], None],
    timeout: int | None = None,
) -> str:
    """Run ONE cloud parse pass (submit → presigned PUT → poll → download → unzip). Extracts the whole
    result ZIP (full.md + *_content_list.json + images/ + *.json) into `dest_dir` and returns it.
    Raises CloudError on any failure (fail-fast, loud)."""
    c = cfg.mineru_cloud
    name = os.path.basename(pdf_path)

    # Step 0: resume — a completed pass writes a `.done` sentinel; skip the whole upload/poll/download
    # if it and the extracted artifacts are already present (Idempotent-Message-Handling: check before
    # doing work). Cheap and avoids re-uploading + re-paying for a pass that already succeeded.
    done_marker = os.path.join(dest_dir, ".done")
    # The cache key (#146): the PDF that was uploaded and every request setting that changes the
    # result. A pass is reused only when both are the same.
    settings: dict[str, Any] = {
        "model_version": model_version,
        "enable_formula": True,
        "enable_table": True,
        "language": c.language,
        "extra_formats": list(c.extra_formats),
    }
    try:
        digest = _pdf_sha256(pdf_path) if os.path.exists(pdf_path) else None
    except OSError as e:  # a folder, or no read permission: a CloudError, as every other failure
        raise CloudError(f"cannot read PDF '{pdf_path}': {e}") from e
    key = (digest, _settings_sha256(settings)) if digest else None
    existing = (
        glob.glob(f"{dest_dir}/full.md")
        + glob.glob(f"{dest_dir}/*/full.md")
        + glob.glob(f"{dest_dir}/*_content_list.json")
        + glob.glob(f"{dest_dir}/*/*_content_list.json")
    )
    if os.path.exists(done_marker) and existing:
        recorded = _read_marker(done_marker)
        if recorded == "legacy":  # written by pdf2wiki 0.4.3 or earlier: exactly "ok", no hash
            say(
                f"[{model_version}] reusing cached cloud pass in {dest_dir} (.done has no PDF hash, "
                "so pdf2wiki cannot check that it is the same PDF — delete the folder to force a "
                "new pass)"
            )
            return dest_dir
        if key is not None and recorded == key:
            say(
                f"[{model_version}] reusing cached cloud pass in {dest_dir} (.done present, same "
                "PDF and settings) — no re-upload"
            )
            return dest_dir
        if key is None:  # never delete a paid pass because the PDF path is wrong
            raise CloudError(f"cannot read PDF '{pdf_path}' to compare it with the cached pass")
        why = "the PDF or the request settings changed" if recorded else ".done is not valid"
        say(f"[{model_version}] {why} since the cached pass in {dest_dir} — running it again")
    if os.path.lexists(dest_dir):
        # a stale pass, or a pass that stopped before `.done`: clear it BEFORE the upload, so a
        # failure here costs no paid pass and no download
        try:
            shutil.rmtree(dest_dir)
        except OSError as e:
            raise CloudError(f"cannot clear the cached pass folder {dest_dir}: {e}") from e

    _require_https(c.base_url, "API base")
    say(
        f"⚠ mineru.net Cloud: uploading '{name}' to a THIRD-PARTY cloud "
        f"(model_version={model_version}, lang={c.language}). Data leaves this machine."
    )

    # Step 1: request a pre-signed upload URL for this file (retry transient network/5xx).
    body: dict[str, Any] = {"files": [{"name": name, "is_ocr": False}], **settings}
    if not body["extra_formats"]:
        del body["extra_formats"]  # the API body is unchanged: the key is sent only when set
    sub = _retry(
        "submit",
        lambda: _api(f"{c.base_url}/file-urls/batch", token, method="POST", body=body),
        tries=c.retries,
        base_delay=c.retry_base_delay,
        say=say,
    )
    try:  # treat the API response as untrusted input
        batch_id = sub["batch_id"]
        upload_url = sub["file_urls"][0]
    except (KeyError, IndexError, TypeError) as e:
        raise CloudError(
            f"unexpected submit response shape ({model_version}): {type(e).__name__}"
        ) from e

    # Step 2: upload the bytes (retry transient; _put_file enforces https on the presigned URL).
    _retry(
        "upload",
        lambda: _put_file(upload_url, pdf_path),
        tries=c.retries,
        base_delay=c.retry_base_delay,
        say=say,
    )
    say(f"[{model_version}] uploaded; batch={_plain(batch_id, [token])}; polling…")

    # Step 3: poll until this file is done (or failed). Tolerate a bounded run of transient poll
    # errors (a network blip mid-poll must NOT fail an otherwise-healthy parse) — Backoff-Retries.
    deadline = time.monotonic() + (timeout or c.poll_timeout)
    zip_url: str | None = None
    transient_fails = 0
    while time.monotonic() < deadline:
        try:
            data = _api(f"{c.base_url}/extract-results/batch/{batch_id}", token)
        except CloudError as e:
            if e.transient and transient_fails < c.poll_max_transient:
                transient_fails += 1
                say(
                    f"  [{model_version}] transient poll error ({transient_fails}/{c.poll_max_transient}), "
                    f"backing off: {e}"
                )
                time.sleep(min(30, 6 * transient_fails))
                continue
            raise
        transient_fails = 0
        item = _find_result(data, name)
        if item:
            state = item.get("state")
            if state == "done":
                zip_url = item.get("full_zip_url")
                if not zip_url:
                    raise CloudError(f"cloud reported done but no full_zip_url ({model_version})")
                break
            if state == "failed":
                raise CloudError(
                    f"cloud parse failed for '{name}' ({model_version}): {_plain(item.get('err_msg'), [token])}"
                )
            prog = item.get("extract_progress")
            if not isinstance(prog, dict):
                prog = {}
            done, total = prog.get("extracted_pages", "?"), prog.get("total_pages", "?")
            say(
                f"  [{model_version}] state={_plain(state, [token])} {_plain(done, [token])}/{_plain(total, [token])}"
            )
        time.sleep(6)
    if not zip_url:
        raise CloudError(
            f"timed out after {timeout or c.poll_timeout}s waiting for batch {_plain(batch_id, [token])} ({model_version})"
        )
    _require_https(zip_url, "result-download")

    # Step 4: download the result ZIP (retry transient) and extract it with zip-slip guarding.
    what = f"result download from {_redact_url(zip_url)} ({model_version})"

    def _download() -> bytes:
        status, raw = _fetch("GET", zip_url, what, limit=MAX_DOWNLOAD_BYTES, timeout=300)
        if status != 200:
            raise CloudError(f"{what} -> HTTP {status}", transient=_transient_status(status))
        return raw

    zbytes = _retry("download", _download, tries=c.retries, base_delay=c.retry_base_delay, say=say)
    _safe_extract(zbytes, dest_dir)
    pdf_hash, settings_hash = key or (_pdf_sha256(pdf_path), _settings_sha256(settings))
    with open(done_marker, "w", encoding="utf-8") as f:
        # mark complete only after a successful extract — guards partial reuse. The key lets a
        # later run tell a new PDF or new settings from the same ones (#146)
        f.write(f"sha256 {pdf_hash}\nsettings {settings_hash}\n")
    return dest_dir


def _check_pages(pdf_path: str, max_pages: int) -> int:
    import pymupdf

    try:
        with pymupdf.open(pdf_path) as doc:
            pages = int(doc.page_count)
    except Exception as e:
        raise CloudError(f"cannot open PDF '{pdf_path}': {e}") from e
    if pages > max_pages:
        raise CloudError(
            f"{pages} pages exceeds mineru.net's {max_pages}-page limit per file. Split the PDF "
            f"into <= {max_pages}-page parts and convert each (cloud chunking is not automated)."
        )
    return pages


def convert_book_cloud(
    pdf_path: str,
    slug: str,
    out_root: str,
    *,
    cfg: Any = None,
    model_version: str | None = None,
    timeout: int | None = None,
) -> tuple[bool, str]:
    """Convert one book via a SINGLE mineru.net Cloud pass. Returns (ok, log_text).

    Accepts the cloud's `full.md` verbatim. Output: <out_root>/<slug>/<slug>.md plus images/ — the same
    layout the local converter produces (mineru.net already emits `![](images/<hash>.jpg)` refs).
    For dual-backend merge quality see convert_book_cloud_merge (`--cloud-model merge`).
    Raises InvalidSlugError, before any work, for a slug that is not one safe folder name.
    """
    from ..config import load_config
    from .merge import NUL, CoverageError

    check_slug(slug, "slug")  # before the upload, and before any folder is made under out_root
    cfg = cfg or load_config()
    c = cfg.mineru_cloud
    model_version = model_version or c.model_version
    # it names the cache folder below, and [mineru_cloud].model_version comes from a TOML file
    check_slug(model_version, "cloud model")

    lines: list[str] = []

    def say(msg: str) -> None:
        print(msg)
        lines.append(str(msg))

    try:
        token = _resolve_token(cfg)
        pages = _check_pages(pdf_path, c.max_pages)
        work = os.path.join(os.path.expanduser(out_root), slug)
        if os.path.isdir(work):
            bookmeta.clear_sidecars(work)  # never leave an earlier run's sidecars beside the new md
        say(f"single cloud pass ({pages}p, model_version={model_version})")
        if os.path.exists(os.path.join(work, "_cloud", ".done")):
            # 0.4.3 and earlier cached every single pass here, whatever the model: its model is
            # unknown, so it cannot be used for this run (#146)
            say(
                f"note: {work}/_cloud holds a cloud pass from pdf2wiki 0.4.3 or earlier. Its model "
                "is unknown, so pdf2wiki does not use it. Delete that folder when you no longer "
                "need it."
            )
        # one folder per model (#146): a `vlm` run must not reuse a cached `pipeline` pass. The
        # names match the merge passes, so a single pass and a merge share a pass of one model.
        pass_dir = _run_cloud_pass(
            pdf_path,
            model_version,
            token,
            cfg,
            os.path.join(work, f"_cloud_{model_version}"),
            say,
            timeout=timeout,
        )

        md_member = next(
            (n for n in (glob.glob(f"{pass_dir}/full.md") + glob.glob(f"{pass_dir}/*/full.md"))),
            None,
        )
        if not md_member:
            raise CloudError(f"result has no full.md under {pass_dir}")
        try:
            with open(md_member, encoding="utf-8") as f:
                md_text = f.read()
        except (IsADirectoryError, UnicodeDecodeError) as e:
            raise CloudError(
                f"cannot read {_member(md_member, pass_dir)} as UTF-8 text. {_REDO.format(pass_dir)}"
            ) from e
        # the same coverage gate as the other modes: no page with real text may be lost. It runs before
        # the write, because a short book on the disk looks complete to every later step.
        if _content_lists(pass_dir):
            blocks = _load_cloud_content_list(pass_dir)
            _check_coverage(pdf_path, pages, blocks, pass_dir, say)
        else:
            say(
                "⚠ WARNING: the result has no *_content_list.json, so pdf2wiki cannot check it for a "
                "lost page"
            )
        if NUL in md_text:
            md_text = _mark_unreadable_text(md_text, pdf_path, say)
        os.makedirs(work, exist_ok=True)
        with open(os.path.join(work, f"{slug}.md"), "w", encoding="utf-8") as f:
            f.write(md_text)
        n_img = 0
        for img in glob.glob(f"{pass_dir}/**/images/*", recursive=True):
            if os.path.isfile(img):
                dest = os.path.join(work, "images", os.path.basename(img))
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest, "wb") as out, open(img, "rb") as src:
                    out.write(src.read())
                n_img += 1
        bookmeta.write_for_pdf(pdf_path, work, say)
        say(f"wrote {work}/{slug}.md ({len(md_text)} chars), {n_img} images")
        return True, "\n".join(lines)
    except (CloudError, CoverageError) as e:
        say(f"FAILED (mineru.net Cloud): {e}")
        return False, "\n".join(lines)


def _mark_unreadable_text(md: str, pdf_path: str, say: Callable[[str], None]) -> str:
    """`mark_unreadable` for the one Markdown file of a single pass. It has no pages, so the marks are
    written only when the PDF shows each glyph that has no character, on all its pages."""
    import pymupdf

    from .merge import NUL, REPLACEMENT, UnreadableGlyphs, left_note, marked_note, unreadable_glyphs

    seen: dict[int, UnreadableGlyphs] = {}
    try:
        with pymupdf.open(pdf_path) as doc:
            for p in range(doc.page_count):
                if any(g := unreadable_glyphs(doc[p])):
                    seen[p] = g
    except Exception as e:  # moved, changed or damaged: the pass is good, and phase 5 drops them
        say(f"unreadable characters: PDF not checked: {_plain(e)}")
        seen = {}
    count = md.count(NUL)
    if seen and not any(g.blank for g in seen.values()):
        say(marked_note(count, seen))
        return md.replace(NUL, REPLACEMENT)
    if not seen or any(g.shown for g in seen.values()):
        say(left_note(count, [p for p, g in seen.items() if g.shown]))
    return md


# The pass is cached before its files are read, so a second run would stop at the same file.
_REDO = "Delete the folder {} to run the pass again."


def _member(path: str, pass_dir: str) -> str:
    """The name of a file of the result ZIP for a message. The server chose it."""
    return _plain(os.path.relpath(path, pass_dir))


def _content_lists(pass_dir: str) -> list[str]:
    """The block lists of a cloud pass."""
    found = glob.glob(f"{pass_dir}/*_content_list.json")
    found += glob.glob(f"{pass_dir}/*/*_content_list.json")
    return [p for p in found if not p.endswith("_content_list_v2.json")]


def _check_coverage(
    pdf_path: str,
    pages: int,
    blocks: list[dict[str, Any]],
    pass_dir: str,
    say: Callable[[str], None],
) -> None:
    """Raise CoverageError when a page with real text produced no block (#150)."""
    from .merge import CoverageError, coverage_gaps

    try:
        gaps = coverage_gaps(pdf_path, 0, pages - 1, blocks)
    except Exception as e:  # moved or changed since the upload: the pass is good
        raise CloudError(f"cannot open PDF '{pdf_path}' again: {_plain(e)}") from e
    covered = len({b["abs_page"] for b in blocks})
    say(f"coverage: {covered}/{pages} pages produced blocks; text-bearing gaps={len(gaps)}")
    if gaps:
        raise CoverageError(
            f"FAILED coverage: {len(gaps)} text-bearing page(s) produced no blocks: {gaps} "
            "(the first page is 0). The cloud dropped them, so no book was written. The unchecked "
            f"result is in {pass_dir}. A new run uses it again: delete that folder to send the PDF again."
        )


def _load_cloud_content_list(pass_dir: str) -> list[dict[str, Any]]:
    """Load a cloud pass's `*_content_list.json` and adapt it to what merge() consumes:
    inject `abs_page` (cloud page_idx is already whole-doc absolute — no per-chunk offset) and
    `_imgdir` (this pass's extraction dir, for collect_images). Returns the block list.
    Raises CloudError for a file that is not a JSON list of blocks."""
    cl = _content_lists(pass_dir)
    if not cl:
        raise CloudError(f"no *_content_list.json under {pass_dir}")
    imgdir = os.path.dirname(cl[0])
    try:
        with open(cl[0], encoding="utf-8") as f:
            blocks: list[dict[str, Any]] = json.load(f)
        if not isinstance(blocks, list):
            raise TypeError("not a list")
        for b in blocks:
            b["abs_page"] = int(b.get("page_idx", 0))
            b["_imgdir"] = imgdir
    # A folder with that name. ValueError: not JSON, or not UTF-8. The others: a block or a page
    # number of the wrong type
    except (
        IsADirectoryError,
        ValueError,
        TypeError,
        AttributeError,
        OverflowError,
        RecursionError,
    ) as e:
        raise CloudError(
            f"{_member(cl[0], pass_dir)} is not a list of blocks ({type(e).__name__}). {_REDO.format(pass_dir)}"
        ) from e
    return blocks


def convert_book_cloud_merge(
    pdf_path: str, slug: str, out_root: str, *, cfg: Any = None, timeout: int | None = None
) -> tuple[bool, str]:
    """Convert one book via TWO mineru.net Cloud passes (pipeline + vlm) merged locally with our
    base-driven merge. Returns (ok, log_text). GPU-less, no local MinerU — full dual-backend quality
    (clean code from pipeline tokens, indentation/tables/Mermaid from vlm). See
    "How `merge` works" in docs/how-to/convert-in-the-cloud.md.
    Raises InvalidSlugError, before any work, for a slug that is not one safe folder name.
    """
    check_slug(slug, "slug")  # before the upload, and before any folder is made under out_root
    import pymupdf

    from ..config import load_config
    from .block import Block
    from .merge import (
        CoverageError,
        collect_images,
        detect_watermarks,
        mark_unreadable,
        merge,
        normalize_chapters_from_toc,
        render,
        scrub_watermarks,
        text_layer_lines,
        textlayer_indent,
        toc_chapters,
        watermark_forms,
    )

    cfg = cfg or load_config()
    c = cfg.mineru_cloud

    lines: list[str] = []
    passes: list[str] = []  # the folders of the two passes, once both are complete

    def say(msg: str) -> None:
        print(msg)
        lines.append(str(msg))

    try:
        token = _resolve_token(cfg)
        pages = _check_pages(pdf_path, c.max_pages)
        work = os.path.join(os.path.expanduser(out_root), slug)
        if os.path.isdir(work):
            bookmeta.clear_sidecars(work)  # never leave an earlier run's sidecars beside the new md
        say(f"cloud dual-pass merge ({pages}p): 2 API calls (pipeline + vlm) + local merge")

        # Two cloud passes, kept in separate extraction dirs (distinct image hashes, distinct content_list).
        base_dir = _run_cloud_pass(
            pdf_path,
            "pipeline",
            token,
            cfg,
            os.path.join(work, "_cloud_pipeline"),
            say,
            timeout=timeout,
        )
        base = _load_cloud_content_list(base_dir)  # code tokens (byte-clean, flat)

        # the same coverage gate as the local merge (#150): no page with real text may be lost.
        # It needs the pipeline pass only, so it runs before the paid vlm pass, as on the local path
        _check_coverage(pdf_path, pages, base, base_dir, say)

        hyb_dir = _run_cloud_pass(
            pdf_path, "vlm", token, cfg, os.path.join(work, "_cloud_vlm"), say, timeout=timeout
        )
        hybrid = _load_cloud_content_list(hyb_dir)  # indentation + tables/Mermaid (corrupts code)

        try:
            with pymupdf.open(pdf_path) as doc:  # PDF is local (we uploaded it) → ToC available
                toc_ch = toc_chapters(doc)
        except Exception as e:  # moved or changed since the upload: the two passes are good
            raise CloudError(f"cannot open PDF '{pdf_path}' again: {_plain(e)}") from e
        passes = [base_dir, hyb_dir]
        wm = detect_watermarks(base, pages)
        if wm:
            say(f"watermark(s) auto-detected: {[w[:50] for w in wm]}")
        try:
            doc = pymupdf.open(pdf_path)
        except Exception as e:  # moved or changed since the upload: the two passes are good
            raise CloudError(f"cannot open PDF '{pdf_path}' again: {_plain(e)}") from e
        with doc:
            final, stats = merge(
                base,
                hybrid,
                wm,
                tiny_px2=cfg.convert.tiny_px2,
                lines_at=text_layer_lines(doc, say),
            )
            say(f"text-layer indent: {textlayer_indent(final, doc, say)}")
            mark_unreadable(final, doc, say)
        if toc_ch:
            final, toc_stats = normalize_chapters_from_toc(final, toc_ch)
            say(f"chapter normalize from ToC: {toc_stats}")

        os.makedirs(work, exist_ok=True)
        # copies base(pipeline) images; rewrites img_path -> images/<hash>.jpg
        collect_images(final, work, say)
        md = "\n\n".join(render(Block.from_dict(b)) for b in final)
        md = scrub_watermarks(md, watermark_forms(wm))  # never inside a code block (#151)
        with open(os.path.join(work, f"{slug}.md"), "w", encoding="utf-8") as f:
            f.write(md)
        with open(os.path.join(work, "blocks.json"), "w", encoding="utf-8") as f:
            json.dump(final, f, indent=1, default=str)
        bookmeta.write_for_pdf(pdf_path, work, say)
        say(f"graft stats: {stats}")
        say(f"wrote {work}/{slug}.md ({len(md)} chars)")
        return True, "\n".join(lines)
    except (CloudError, CoverageError) as e:
        say(f"FAILED (mineru.net Cloud merge): {e}")
        return False, "\n".join(lines)
    except Exception as e:
        if not passes:  # before the merge: not a problem of the two results
            raise
        if isinstance(e, OSError):  # a full disk or a missing permission: the two passes are good
            say(f"FAILED (mineru.net Cloud merge): cannot write the book to {work}: {_plain(e)}")
            return False, "\n".join(lines)
        # The fields of a block are not checked one by one, so a wrong type stops the merge or the
        # write somewhere below. The place is in the message, because it can be a bug of pdf2wiki.
        at = traceback.extract_tb(e.__traceback__)[-1]
        where = f"{os.path.basename(at.filename)}:{at.lineno}"
        say(
            f"FAILED (mineru.net Cloud merge): cannot merge the two results: {type(e).__name__} at "
            f"{where}: {_plain(e)}. A result can be damaged: delete the folders "
            f"{' and '.join(passes)} to run the passes again."
        )
        return False, "\n".join(lines)
