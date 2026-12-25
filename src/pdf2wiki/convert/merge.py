# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Dual-pass production converter — pipeline skeleton + hybrid table/image graft.

The MinerU pipeline pass over the whole range gives byte-perfect code/text/structure from the
PDF's embedded text layer (the skeleton). The hybrid/VLM pass runs ONLY on 'rich' pages
(tables/figures/code), grouped into contiguous runs, and its table/image blocks are grafted into
the skeleton by page + bbox (IoU, with a containment fallback). Mermaid diagram transcriptions
ride inside hybrid image blocks' `content`.

Fidelity rules learned from real books:
- pipeline tokens are the truth for code — a VLM re-OCR of native text hallucinates tokens;
- hybrid wins for table grids (the text stream cannot reconstruct grid geometry) and LaTeX;
- code blocks where the two passes diverge are flagged with an HTML comment for downstream
  reconciliation, never silently trusted.
"""

import ast
import contextlib
import difflib
import glob
import hashlib
import itertools
import json
import os
import re
import shutil
import signal
import subprocess
import textwrap
import threading
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, NamedTuple
from urllib.parse import urlparse

from .. import bookmeta
from ..config import USER_CONFIG
from ..slug import check_slug
from ..stop import Stopped
from . import mineru_cli
from .block import NUMBERED_CAPTION, Block

if TYPE_CHECKING:
    from .code_reader import ReadCode, Reading  # that module uses this one

# ---------- environment ----------


def _mineru_env() -> dict[str, str]:
    env = dict(os.environ, MINERU_MODEL_SOURCE=os.environ.get("MINERU_MODEL_SOURCE", "huggingface"))
    env.update(mineru_cli.TELEMETRY_OFF)
    # WSL2: GPU userspace libs live here and must be visible to non-interactive subprocesses
    if os.path.isdir("/usr/lib/wsl/lib"):
        env["PATH"] = "/usr/lib/wsl/lib:" + env.get("PATH", "")
    return env


def _clean_cwd(workdir: str) -> str:
    """Clean cwd for all MinerU subprocesses: prevents any local helper .py (e.g. profile.py,
    inspect.py) from shadowing a stdlib module that vllm/torch import at runtime — that failure
    mode is cryptic and costs hours."""
    d = os.path.expanduser(workdir)
    os.makedirs(d, exist_ok=True)
    return d


# ---------- helpers ----------


def iou(a: list[float] | None, b: list[float] | None) -> float:
    if not a or not b:
        return 0.0
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[2], b[2]), min(a[3], b[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    inter = (x1 - x0) * (y1 - y0)
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua else 0.0


def overlap_coef(a: list[float] | None, b: list[float] | None) -> float:
    """Intersection / smaller-box-area. Unlike IoU, insensitive to one box being much wider than
    the other: pipeline's code bbox often includes a right-margin annotation-callout column that
    hybrid's tighter code-only crop excludes, so true matches can sit at IoU~0.2-0.29 (just under
    the 0.3 threshold) despite hybrid's box being fully inside pipeline's."""
    if not a or not b:
        return 0.0
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[2], b[2]), min(a[3], b[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    inter = (x1 - x0) * (y1 - y0)
    aa = (a[2] - a[0]) * (a[3] - a[1])
    ab = (b[2] - b[0]) * (b[3] - b[1])
    small = min(aa, ab)
    return inter / small if small else 0.0


def detect_watermarks(base: list[dict[str, Any]], npages: int) -> set[str]:
    """Book-adaptive: find short text lines that repeat on most pages (per-page DRM watermark).
    No assumption about wording; returns an empty set for books without a watermark."""
    pages_of: defaultdict[str, set[Any]] = defaultdict(set)
    for b in base:
        t = b.get("text")
        if isinstance(t, str):
            s = t.strip()
            if 0 < len(s) < 200:
                # bucket by ABSOLUTE page: page_idx is chunk-relative (resets every pipeline
                # segment), so on a multi-chunk book distinct-page counts capped at the seg size
                # and never met the 60% threshold -> the DRM footer survived on every page.
                pages_of[s].add(b.get("abs_page"))
    thresh = max(3, int(0.6 * npages))  # must appear on >=60% of pages
    return {s for s, pgs in pages_of.items() if len(pgs) >= thresh}


def prescan(pdf: str, start: int, end: int) -> list[int]:
    import pymupdf

    rich: list[int] = []
    with pymupdf.open(pdf) as d:
        for i in range(start, end + 1):
            p = d[i]
            try:
                nt = len(p.find_tables().tables)
            except Exception:
                nt = 0
            fig = len(p.get_images()) > 0 or len(p.get_drawings()) > 20
            if nt > 0 or fig:
                rich.append(i)
    return rich


def group_runs(pages: list[int], gap: int) -> list[tuple[int, int]]:
    if not pages:
        return []
    runs: list[tuple[int, int]] = []
    a, prev = pages[0], pages[0]
    for pg in pages[1:]:
        if pg - prev <= gap + 1:
            prev = pg
        else:
            runs.append((a, prev))
            a = prev = pg
    runs.append((a, prev))
    return runs


def cap_runs(runs: list[tuple[int, int]], maxlen: int) -> list[tuple[int, int]]:
    """Split any run longer than maxlen pages so a single VLM pass can't grow unbounded (OOM/time)
    and so a failure's blast radius + resume granularity stay small."""
    out: list[tuple[int, int]] = []
    for a, b in runs:
        while b - a + 1 > maxlen:
            out.append((a, a + maxlen - 1))
            a += maxlen
        out.append((a, b))
    return out


def coverage_gaps(pdf: str, start: int, end: int, base: list[dict[str, Any]]) -> list[int]:
    """Return pages in [start,end] that have real text in the PDF but produced ZERO base blocks —
    i.e. silently dropped by the scrape. Genuinely blank pages (no text) are not gaps."""
    import pymupdf

    covered = {b.get("abs_page") for b in base}
    gaps: list[int] = []
    with pymupdf.open(pdf) as d:
        for p in range(start, end + 1):
            if p in covered:
                continue
            if len(d[p].get_text().strip()) > 50:  # had text, produced nothing -> dropped
                gaps.append(p)
    return gaps


# ---------- MinerU passes ----------


class PassFailed(RuntimeError):
    pass


class MinerUFailed(PassFailed):
    """MinerU ran and gave no result. Only this cause can be the offload server (#167)."""


class UnsupportedMinerU(RuntimeError):
    """`why` is the reason alone, so `convert_book` can name the exact install command."""

    def __init__(self, message: str, why: str) -> None:
        super().__init__(message)
        self.why = why


# (path, mtime) -> (major, minor), or None when the binary gave no version. The mtime makes a
# reinstall in the same venv count as a new binary.
_VERSIONS: dict[tuple[str, int], tuple[int, int] | None] = {}
_VERSION_LINES: dict[tuple[str, int], str] = {}  # the `mineru --version` line, for the pass marker


def _probe_key(mineru_bin: str) -> tuple[str, int]:
    try:
        return mineru_bin, os.stat(mineru_bin).st_mtime_ns
    except OSError:
        return mineru_bin, -1


def require_supported_mineru(mineru_bin: str, env: dict[str, str], clean_cwd: str) -> None:
    """Refuse a MinerU that pdf2wiki cannot drive (`mineru_cli.unsupported`), with the fix.
    `run_mineru` calls it before a pass that is not cached, so a book whose passes are all done
    needs no MinerU. The version is read once per binary. A binary that gives no version (or a
    probe that times out) is let through: the pass then fails, and `run_mineru` reads MinerU's own
    error in its log."""
    key = _probe_key(mineru_bin)
    if key not in _VERSIONS:
        try:
            r = subprocess.run(  # noqa: S603 - list-form argv, no shell; binary from the config
                [mineru_bin, "--version"],
                capture_output=True,
                text=True,
                timeout=120,
                env=env,
                cwd=clean_cwd,
                check=False,
            )
            found = mineru_cli.read_version(f"{r.stdout}\n{r.stderr}")
            _VERSIONS[key] = found[0] if found else None
            if found:
                _VERSION_LINES[key] = found[1]
        except (OSError, subprocess.TimeoutExpired):
            _VERSIONS[key] = None
    v = _VERSIONS[key]
    why = mineru_cli.unsupported(v) if v else None
    if why:
        raise UnsupportedMinerU(f"{mineru_bin}: {why}. Install: {mineru_cli.fix(None)}", why)


def sha256_file(path: str) -> str:
    """The SHA-256 of a file, read in 1 MiB parts."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for part in iter(lambda: f.read(1024 * 1024), b""):
            h.update(part)
    return h.hexdigest()


@dataclass
class PassCache:
    """The cache state of one book's MinerU passes (#145).

    A pass is reused only when its `.done` key is the same as the key of this run: the PDF hash,
    the pass kind, the pass arguments and the pages. pdf2wiki's version and merge code are NOT in
    the key, so a merge-only run after a code change reuses every pass. The MinerU version is
    recorded but never compared, so a cached pass needs no MinerU. `legacy` collects the passes
    reused from a `.done` of pdf2wiki 0.4.3 or earlier, and `versions` the MinerU versions that
    made the passes of this book.
    """

    pdf_sha256: str | None
    legacy: list[str] = field(default_factory=list)
    versions: set[str] = field(default_factory=set)

    @classmethod
    def for_pdf(cls, pdf: str) -> "PassCache":
        """A cache for `pdf`. A PDF that cannot be read gets no hash: then a cached pass is reused
        unchecked and never deleted, because a wrong path must not cost a GPU pass."""
        try:
            return cls(sha256_file(pdf))
        except OSError:
            return cls(None)

    def notes(self) -> list[str]:
        out = []
        if self.legacy:
            names = ", ".join(os.path.basename(p) for p in self.legacy[:10])
            more = f" and {len(self.legacy) - 10} more" if len(self.legacy) > 10 else ""
            out.append(
                f"note: {len(self.legacy)} cached pass(es) come from pdf2wiki 0.4.3 or earlier and "
                f"have no key ({names}{more}). pdf2wiki cannot check that they are from this PDF "
                "and these settings, so a new edition under the same name is not detected. Delete "
                "a pass folder to make it run again."
            )
        if len(self.versions) > 1:
            out.append(
                "warning: this book mixes passes from more than one MinerU version: "
                + "; ".join(sorted(self.versions))
                + ". Delete the older pass folders to make them run again."
            )
        return out


_PASS_KEY = ("pdf_sha256", "pass", "args", "pages")


def _pass_key(
    pdf_sha256: str | None, backend: str, extra: list[str], a: int, b: int
) -> dict[str, Any]:
    """The fields that decide whether a cached pass is reused. The local hybrid engine and an
    offload server run the same VLM, so they are one kind, and the server URL is not in it."""
    args: list[str] = []
    it = iter(extra)
    for arg in it:
        if arg == "-u":  # hybrid-http-client server URL: a deployment detail, recorded only
            next(it, None)
            continue
        args.append(arg)
    # D3: only these two run the same VLM; any other backend is its own kind
    kind = "hybrid" if backend in ("hybrid-engine", "hybrid-http-client") else backend
    return {"pdf_sha256": pdf_sha256, "pass": kind, "args": args, "pages": [a, b]}


def _read_pass_marker(path: str) -> str | dict[str, Any] | None:
    """`"legacy"` for the exact `ok` of pdf2wiki 0.4.3 and earlier, the marker for a valid key,
    else None. None is never trusted: an empty file (a crash between open and write), a damaged
    file or an unreadable one."""
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError):
        return None
    if text.strip() == "ok":
        return "legacy"
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("cache") != 2:
        return None
    if not all(k in data for k in _PASS_KEY):
        return None
    if not isinstance(data.get("recorded", {}), dict):  # damaged: never trusted, never a crash
        return None
    return data


def _version_number(line: str) -> str:
    """`3.4` from a `mineru --version` line: major.minor, so two formats of one install (with or
    without the patch number) compare equal, and the mixed-version warning is not raised falsely."""
    m = re.search(r"(\d+)\.(\d+)", line)
    return f"{m.group(1)}.{m.group(2)}" if m else ""


def _server_origin(url: str) -> str:
    """scheme://host:port of a server URL: no user, password, path or query in a .done file or in
    a message. Empty when the URL cannot be read."""
    try:
        return _origin(url)
    except ValueError:  # a URL that cannot be parsed (an unclosed IPv6 bracket): record nothing
        return ""


def _origin(url: str) -> str:
    u = urlparse(url)
    if not u.netloc:  # `localhost:30000` with no scheme: urlparse reads the host as the scheme
        u = urlparse("//" + url)
    if "@" in url.replace(u.netloc, "", 1):  # an unescaped `/`, `?` or `#` in a password splits
        raise ValueError("the user part of the URL is not escaped")  # it: no part is safe to show
    host = u.hostname or ""
    if ":" in host:  # IPv6: keep the brackets, or the port cannot be told from the address
        host = f"[{host}]"
    elif "%" in host:  # `TOKEN%40host`: the `@` is escaped too, so the token is in the host
        raise ValueError("the host of the URL is escaped")
    try:
        port = u.port
    except ValueError:  # a port that is not a number: record the host only, never fail the pass
        port = None
    prefix = f"{u.scheme}://" if u.scheme else ""
    return prefix + host + (f":{port}" if port else "")


def _remove_path(path: str) -> None:
    if os.path.islink(path) or os.path.isfile(path):
        os.unlink(path)
    elif os.path.isdir(path):
        shutil.rmtree(path)


class _StopGate:
    """Holds back a stop while MinerU starts (#166).

    A signal handler that raises inside `subprocess.Popen`, after the fork but before `proc` is
    assigned, has no process to kill: MinerU runs on in its own session and keeps the GPU. While
    `held()`, the handlers only record the signal; on the way out the stop is raised, and `proc`
    is set by then. (Not `pthread_sigmask`: a child inherits the blocked mask through exec, so
    MinerU and its workers would start deaf to SIGTERM and SIGHUP.)
    """

    def __init__(self, armed: bool) -> None:
        self.armed = armed  # False off the main thread: no handler is set there
        self.holding = False
        self.pending: int | None = None

    def record(self, signum: int, _frame: Any) -> None:
        if self.pending is None or self.pending == signal.SIGINT:  # a stop outranks a Ctrl-C
            self.pending = signum

    def stop(self, signum: int, frame: Any) -> None:
        if self.holding:
            self.record(signum, frame)
            return
        raise Stopped(signum)

    @contextlib.contextmanager
    def held(self, raise_pending: bool = True) -> Any:
        """Record the stop signals while the body runs; then raise the one recorded, if any.
        `raise_pending=False` drops it: for the kill of MinerU when a stop is already on its way."""
        if not self.armed:
            yield
            return
        self.holding = True
        old_int = None
        try:
            if signal.getsignal(signal.SIGINT) is signal.default_int_handler:  # Ctrl-C: same race
                old_int = signal.signal(signal.SIGINT, self.record)
            yield
        finally:
            # restore Ctrl-C while still holding: a SIGTERM now is recorded, not raised before the
            # restore, which would leave Ctrl-C recorded and never raised for the rest of the run
            if old_int is not None:
                signal.signal(signal.SIGINT, old_int)
            self.holding = False
            pending, self.pending = self.pending, None
            if raise_pending and pending == signal.SIGINT:
                raise KeyboardInterrupt
            if raise_pending and pending is not None:
                raise Stopped(pending)


@contextlib.contextmanager
def _signals_raise() -> Any:
    """While a pass runs, turn SIGTERM and SIGHUP into an exception. Without it, Python ends at
    once and MinerU (in its own session) keeps the GPU and keeps writing. With it, the handler
    around the wait kills MinerU's process group first. Only the main thread can set handlers.
    Yields the gate that holds a stop back while MinerU starts."""
    if threading.current_thread() is not threading.main_thread():
        yield _StopGate(armed=False)
        return

    gate = _StopGate(armed=True)
    sigs = [s for s in (signal.SIGTERM, getattr(signal, "SIGHUP", None)) if s is not None]
    # a signal that is ignored stays ignored: `nohup` sets SIGHUP to SIG_IGN so that a conversion
    # survives a lost ssh session, and a lost session must not kill hours of GPU work
    sigs = [s for s in sigs if signal.getsignal(s) is not signal.SIG_IGN]
    old = {s: signal.signal(s, gate.stop) for s in sigs}
    try:
        yield gate
    finally:
        # a stop that comes during the restore is recorded, so it cannot leave a handler unrestored
        # (a later SIGTERM would then raise where nothing kills MinerU); raised once all are back
        gate.holding = True
        for s, h in old.items():
            # None: a handler that was not set from Python; the default is the closest restore
            signal.signal(s, signal.SIG_DFL if h is None else h)
        gate.holding = False
        pending, gate.pending = gate.pending, None
        if pending is not None:
            raise Stopped(pending)


def _kill_group(proc: subprocess.Popen[bytes]) -> None:
    """SIGKILL MinerU's whole process group (its vllm/torch workers too) and reap it."""
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    proc.wait()


def _changed(marker: dict[str, Any], key: dict[str, Any], cache: PassCache) -> list[str]:
    """The key fields that differ. With no PDF hash (the PDF cannot be read), the PDF is not
    compared: it cannot be, and the caller must then never replace the pass."""
    changed = [k for k in _PASS_KEY if marker.get(k) != key[k]]
    if cache.pdf_sha256 is None:
        changed = [k for k in changed if k != "pdf_sha256"]
    return changed


def _content_lists(folder: str) -> list[str]:
    # escaped: a `[` in a real path (`~/books [2026]`) is not a glob class
    return glob.glob(os.path.join(glob.escape(folder), "*", "*", "*content_list.json"))


def _cached(
    outdir: str,
    key: dict[str, Any],
    cache: PassCache,
    pdf: str,
    tag: str,
    say: Callable[[str], None],
) -> bool:
    """True if the pass in `outdir` can be reused for `key` (#145). Says why it cannot."""
    done = f"{outdir}/.done"
    if not os.path.exists(done):
        return False
    if not _content_lists(outdir):
        say(f"  [{tag}] .done has no content list: running the pass again")
        return False
    marker = _read_pass_marker(done)
    if marker == "legacy":  # pdf2wiki 0.4.3 and earlier: no key to compare (D2)
        cache.legacy.append(outdir)
        return True
    if not isinstance(marker, dict):
        say(f"  [{tag}] .done is not valid: running the pass again")
        return False
    changed = _changed(marker, key, cache)
    if not changed:
        version = (marker.get("recorded") or {}).get("mineru")
        if isinstance(version, str) and version:
            cache.versions.add(version)
        return True
    if cache.pdf_sha256 is None:  # never run (and so never replace) a paid pass blind
        raise PassFailed(
            f"FAILED pass [{tag}]: cannot read PDF '{pdf}' to run the pass again "
            f"({', '.join(changed)} changed); the cached pass in {outdir} is kept"
        )
    say(f"  [{tag}] {', '.join(changed)} changed since the cached pass: running it again")
    return False


def _swap_in(new: str, outdir: str, tag: str) -> None:
    """Replace the pass in `outdir` with the complete pass in `new`. The old pass goes only now."""
    try:
        if os.path.lexists(outdir):
            _remove_path(outdir)
        os.rename(new, outdir)
    except OSError as e:
        raise PassFailed(
            f"FAILED pass [{tag}]: the new pass is complete in {new} but cannot replace {outdir}: "
            f"{e}. The next run uses it."
        ) from e
    if os.path.exists(f"{new}.log"):  # the new pass's log replaces the old one only now
        with contextlib.suppress(OSError):  # the pass is in place: a log move never fails it
            os.replace(f"{new}.log", f"{outdir}.log")


def _adopt_finished_new(
    outdir: str, new: str, key: dict[str, Any], cache: PassCache, tag: str
) -> None:
    """A run killed after its new pass wrote .done, but before the swap, left a complete pass in
    `new`. Use it if its key is this run's key. Anything else in `new` is cleared before a run."""
    if cache.pdf_sha256 is None:  # the PDF cannot be read: never replace a cached pass blind
        return
    marker = _read_pass_marker(f"{new}/.done")
    if isinstance(marker, dict) and _content_lists(new) and not _changed(marker, key, cache):
        _swap_in(new, outdir, tag)


def _load_pass(outdir: str, a: int) -> tuple[list[dict[str, Any]], str]:
    path = sorted(_content_lists(outdir))[0]
    imgdir = os.path.dirname(path)
    with open(path, encoding="utf-8") as f:
        blocks: list[dict[str, Any]] = json.load(f)
    for blk in blocks:  # 0-based within run -> absolute page
        blk["abs_page"] = int(blk.get("page_idx", 0)) + a
        blk["_imgdir"] = imgdir  # per-pass images dir (pipeline is chunked -> dirs differ)
    return blocks, imgdir


def run_mineru(
    mineru_bin: str,
    pdf: str,
    a: int,
    b: int,
    backend: str,
    extra: list[str],
    outdir: str,
    clean_cwd: str,
    env: dict[str, str],
    label: str = "",
    timeout: int | None = None,
    cache: PassCache | None = None,
    say: Callable[[str], None] = print,
) -> tuple[list[dict[str, Any]], str]:
    """Run a MinerU pass (cached). Returns (content_list, images_dir) with page_idx made ABSOLUTE.

    A cached pass is reused only when its `.done` key matches this run (#145): see PassCache.
    Otherwise the new pass is built in `<outdir>.new`, and the old pass in `outdir` is not touched
    until the new one is complete: then the two are swapped. So a missing MinerU, a dead offload
    server, a crash, a kill or Ctrl-C never costs a cached GPU pass. A failed pass leaves its
    output in `<outdir>.new` to read, and the next run clears it. `cache` holds the book's PDF
    hash; a direct caller without one gets it here. `say` gets each line for the convert log.
    An empty `mineru_bin` means that no MinerU was found: a cached pass still works.

    `.done` is written only after the subprocess exits 0 AND a content_list.json exists — so a
    pass that crashed mid-write is NEVER reused as complete (safe resume). On failure: report the
    exact pass + pages + log path, then abort (hard-stop); completed passes stay cached, so a fixed
    re-run resumes past them. MinerU stderr is never suppressed — it goes to the per-pass log.
    """
    tag = label or backend
    cache = cache if cache is not None else PassCache.for_pdf(pdf)
    key = _pass_key(cache.pdf_sha256, backend, extra, a, b)
    new = f"{outdir}.new"
    _adopt_finished_new(outdir, new, key, cache, tag)
    if _cached(outdir, key, cache, pdf, tag, say):
        for leftover in (new, f"{new}.log"):  # a failed pass's output and log: not needed now
            if os.path.lexists(leftover):
                with contextlib.suppress(OSError):
                    _remove_path(leftover)
        return _load_pass(outdir, a)
    if not mineru_bin:
        raise PassFailed(
            f"FAILED pass [{tag}] pages {a}-{b}: the pass must run, but the mineru CLI is not found "
            f"on PATH and [mineru].binary is not set. Install: {mineru_cli.fix(None)}, or set "
            f"[mineru].binary in {USER_CONFIG}"
        )
    require_supported_mineru(mineru_bin, env, clean_cwd)
    probe = _probe_key(mineru_bin)  # the version this pass runs with, read before it runs
    try:
        if os.path.lexists(new):  # what a stopped or failed pass left: never read, so cleared
            _remove_path(new)
        os.makedirs(new)
    except OSError as e:
        raise PassFailed(f"FAILED pass [{tag}]: cannot prepare {new}: {e}") from e
    # MinerU runs with cwd=clean_cwd (stdlib-shadow-safe), NOT pdf2wiki's cwd — so any relative path
    # handed to it resolves against the wrong directory and its output lands where our glob can't see
    # it (remote mode passes a home-relative --out). Absolutize the paths MinerU receives; abspath is
    # idempotent for already-absolute (local) paths. See
    # docs/decisions/0005-remote-mode-path-and-connection-hardening.md.
    cmd = [
        mineru_bin,
        "-p",
        os.path.abspath(pdf),
        "-o",
        os.path.abspath(new),
        "-b",
        backend,
        "-s",
        str(a),
        "-e",
        str(b),
        *extra,
    ]
    shown = list(cmd)
    if "-u" in extra[:-1]:  # the server URL can hold a password or a key
        at = len(cmd) - len(extra) + list(extra).index("-u") + 1
        shown[at] = _server_origin(cmd[at]) or "<url>"
    say("  run: " + " ".join(shown[3:]))
    log_path = f"{new}.log"  # beside the new pass: the cached pass keeps its own log until the swap
    with open(log_path, "w", encoding="utf-8") as log, _signals_raise() as gate:
        # start_new_session=True puts MinerU in its own process group so a timeout can SIGKILL the
        # WHOLE group. MinerU spawns vllm/torch workers; a bare child-kill would orphan them and an
        # orphaned worker pins GPU VRAM, so the resumed pass OOMs (Timeouts-Pattern [!warning]: a
        # timeout must kill the underlying work, not just the wrapper). The signal handlers are in
        # place before Popen, and the gate holds a stop back until `proc` is set (#166), so no
        # SIGTERM, SIGHUP or Ctrl-C can leave MinerU running.
        proc: subprocess.Popen[bytes] | None = None
        try:
            with gate.held():
                proc = subprocess.Popen(  # noqa: S603 - list-form argv, no shell; cmd is built internally, not user text
                    cmd,
                    env=env,
                    cwd=clean_cwd,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
            rc = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired as e:
            if proc is not None:
                with gate.held():  # a stop now must not cut the kill short; it is raised after
                    _kill_group(proc)
            raise MinerUFailed(
                f"FAILED pass [{tag}] pages {a}-{b}: timed out after {timeout}s (process group killed). "
                f"log: {log_path} — completed passes are cached; re-run to resume from here."
            ) from e
        except BaseException as e:
            # Ctrl-C, SIGTERM and SIGHUP reach only pdf2wiki: MinerU has its own session. Stop it,
            # or it keeps the GPU and keeps writing. A second signal must not cut the kill short;
            # after a stop it adds nothing, after another error it is raised in its place.
            if proc is not None:
                with gate.held(raise_pending=not isinstance(e, (Stopped, KeyboardInterrupt))):
                    _kill_group(proc)
            raise
        if rc != 0:
            # click exits on the first unknown option, so the head of the log holds the error
            with open(log_path, encoding="utf-8", errors="replace") as f:
                if mineru_cli.NO_3X_CLI in f.read(64 * 1024):
                    why = "it rejects the MinerU 3.x options (MinerU 4 has another CLI)"
                    raise UnsupportedMinerU(
                        f"FAILED pass [{tag}]: {mineru_bin}: {why}. log: {log_path}. "
                        f"Install: {mineru_cli.fix(None)}",
                        why,
                    )
            raise MinerUFailed(
                f"FAILED pass [{tag}] pages {a}-{b} (exit {rc}). log: {log_path}, output: "
                f"{new} — completed passes are cached; fix root cause and re-run to resume from here."
            )
    if not _content_lists(new):
        raise MinerUFailed(
            f"FAILED pass [{tag}] pages {a}-{b}: exited 0 but produced no content_list.json. "
            f"log: {log_path}, output: {new}"
        )
    version = _version_number(_VERSION_LINES.get(probe, ""))
    if version:
        cache.versions.add(version)
    recorded: dict[str, str] = {"mineru": version, "backend": backend}
    if "-u" in extra and extra.index("-u") + 1 < len(extra):
        recorded["server"] = _server_origin(extra[extra.index("-u") + 1])
    with open(f"{new}/.done", "w", encoding="utf-8") as f:
        # mark complete only now — guards partial-write reuse. The key decides reuse (#145)
        json.dump({"cache": 2, **key, "recorded": recorded}, f, indent=1)
        f.write("\n")
    _swap_in(new, outdir, tag)
    return _load_pass(outdir, a)


def run_pipeline_chunks(
    mineru_bin: str,
    pdf: str,
    start: int,
    end: int,
    work: str,
    clean_cwd: str,
    env: dict[str, str],
    seg: int = 40,
    timeout: int | None = None,
    cache: PassCache | None = None,
    say: Callable[[str], None] = print,
) -> tuple[list[dict[str, Any]], str | None]:
    """Pipeline skeleton over [start,end] in fixed segments. A crash loses only the current
    segment; completed segments stay cached (.done) and resume on re-run. Blocks carry their own
    absolute page + images dir (set in run_mineru), so concatenation is order-independent."""
    cache = (
        cache if cache is not None else PassCache.for_pdf(pdf)
    )  # hash the PDF once, not per segment
    base: list[dict[str, Any]] = []
    first_img: str | None = None
    a = start
    while a <= end:
        b = min(a + seg - 1, end)
        blk, img = run_mineru(
            mineru_bin,
            pdf,
            a,
            b,
            "pipeline",
            ["-m", "txt"],
            f"{work}/base_{a}_{b}",
            clean_cwd,
            env,
            label=f"pipeline {a}-{b}",
            timeout=timeout,
            cache=cache,
            say=say,
        )
        base += blk
        first_img = first_img or img
        a = b + 1
    return base, first_img


# ---------- code fidelity ----------

RICH_TYPES = ("table", "image", "chart", "equation", "code")  # pages needing the hybrid/VLM pass

CALLOUT = re.compile(r"[①-⑳❶-❿⓪]")  # circled-digit code callouts used by some tech publishers


def strip_callouts(s: str) -> str:
    """Remove code-callout markers. Trailing standalone letters (e.g. " B") are ALSO callout
    markers in books that use circled digits — but in books that don't, a trailing bare letter is
    real code (Go's wrapped `..., r` parameter, `return b`, `package a`). So the letter strip is
    GATED on the block showing the circled-digit signature; circled digits themselves are never
    valid code and are always removed."""
    has_circled = bool(CALLOUT.search(s or ""))
    lines = []
    for ln in (s or "").split("\n"):
        ln = CALLOUT.sub("", ln)
        if has_circled:
            ln = re.sub(r"\s+[A-Za-z]\s*$", "", ln)  # trailing letter marker (e.g. " B")
        lines.append(ln.rstrip())
    return "\n".join(lines)


LINENUM = re.compile(r"^\s*(\d{1,4})(?:\s(.*))?$")


def strip_listing_numbers(s: str) -> str:
    """Remove publisher-printed listing line numbers (some publishers typeset them; the text
    layer captures them, the VLM omits them — polluting output and causing false divergence
    flags). Evidence-gated: strips ONLY when the leading integers cover most non-blank lines AND
    form a non-decreasing sequence — i.e. they demonstrably ARE line numbers, not code (a data
    matrix like `1 2 3` / `4 5 6` has too few rows or breaks monotonicity). Wrapped continuation
    lines (unnumbered) are preserved as-is."""
    lines = (s or "").split("\n")
    nums: list[int] = []
    nonblank = 0
    for ln in lines:
        if not ln.strip():
            continue
        nonblank += 1
        m = LINENUM.match(ln)
        if m:
            nums.append(int(m.group(1)))
    if len(nums) < 3 or nonblank == 0 or len(nums) < 0.6 * nonblank:
        return s
    if any(b < a for a, b in itertools.pairwise(nums)):
        return s
    out: list[str] = []
    for ln in lines:
        m = LINENUM.match(ln) if ln.strip() else None
        out.append((m.group(2) or "") if m else ln)
    return "\n".join(out)


CAPTION = re.compile(r"^\s*(Listing|Figure|Table)\s+\d")  # caption line bled into a code block
# A whole fence line, tag and all. Line-anchored (re.M) and greedy to end-of-line so a non-word info
# string (```c++, ```c#, ```java {hl}) is removed WHOLE — a `\w*` tag match left `++`/`#` behind in
# the compare stream, which flagged every C++ block as diverged. Anchoring also keeps a stray
# mid-line ``` in a markdown-about-markdown snippet from eating the rest of its line.
# Deliberately BACKTICK-only and indent-agnostic, matching both the old `` ```\w* `` and the
# `l.strip().startswith("```")` test in transplant_indent: MinerU emits only backtick fences, a `~~~`
# run is real content in console output / ASCII art (erasing it hid genuine VLM divergence), and a
# 4+-space-indented fence must still be stripped (leaving it in flagged correct blocks as diverged).
FENCE_LINE = re.compile(r"^[ \t]*`{3,}[^\n]*$", re.M)
FENCE_LINE_NL = re.compile(r"^[ \t]*`{3,}[^\n]*\n?", re.M)  # + its newline (no blank line left)


def norm_code(s: str) -> str:
    """Whitespace-insensitive normal form for comparing pipeline vs hybrid code. Removes the
    noise that causes false divergence flags: fences, merged captions, markdown-escaped `\\_`,
    and long base64/JWT/key blobs (collapsed to a placeholder so OCR l/1 O/0 confusions in
    illustrative tokens don't flag)."""
    s = FENCE_LINE.sub("", s or "")
    s = strip_listing_numbers(s)  # printed listing numbers: text layer has them, VLM omits them
    s = "\n".join(l for l in s.split("\n") if not CAPTION.match(l))
    s = strip_callouts(s).replace("\\", "")
    # collapse long base64/JWT/key blobs — but NOT `.` (dotted code identifiers like
    # `serialization.load_pem_private_key` must stay comparable so a `_`->`.` hallucination still flags).
    s = re.sub(r"[A-Za-z0-9_+/=\-]{30,}", "§B64§", s)
    return re.sub(r"\s+", "", s)


PLACEHOLDER = re.compile(r"\[\s*\.\.\.\s*\]|<[A-Za-z_][A-Za-z0-9_]*>")  # book elisions/placeholders
RUBY_MARK = re.compile(r"params\[:|=>|\.each do\b")
PY_MARK = re.compile(r"\b(def|class|import|from|async\s+def|lambda)\b")


def strip_fence(s: str) -> str:
    return FENCE_LINE_NL.sub("", s or "")


def indent_suspect(body: str) -> bool:
    """Hybrid's indentation is trusted unconditionally on a token match, but hybrid occasionally
    mis-indents even when tokens agree (e.g. dedents a try-body). Heuristic: for blocks that look
    like real (not illustrative/placeholder, not Ruby-with-`def`) Python, ast.parse after dedent
    must succeed — Python's grammar makes a wrong dedent/indent a SyntaxError far more often than
    not. Skips illustrative snippets (`[...]`, `<placeholder>`) and Ruby, which produced the only
    false positives seen in testing. Returns True only when the check is confidently meaningful
    AND fails — not a general "is this valid Python" linter."""
    b = strip_fence(body)
    if RUBY_MARK.search(b) or not PY_MARK.search(b) or PLACEHOLDER.search(b):
        return False
    try:
        ast.parse(textwrap.dedent(b))
        return False
    except (SyntaxError, ValueError):
        # ValueError: ast.parse raises "source code string cannot contain null bytes" on a NUL
        # in the code body — uncaught it escaped convert_book's handler and crashed the whole book.
        return True


def transplant_indent(hybrid_body: str, pipe_body: str) -> tuple[str, bool]:
    """Genuine divergence -> pipeline TOKENS are the truth (hybrid VLM hallucinates). Display
    pipeline content re-indented with hybrid's per-line leading whitespace when the two line up
    1:1; otherwise fall back to pipeline verbatim (correct tokens, flat).
    Returns (display_body, reindented_bool)."""
    hy = [l for l in (hybrid_body or "").split("\n") if not l.strip().startswith("```")]
    pi: list[str] = []
    for l in strip_listing_numbers(FENCE_LINE.sub("", pipe_body or "")).split("\n"):
        if CAPTION.match(l):
            continue
        # Unescape MARKDOWN-punct escapes ($ * ~ _ ` # @ % & !) — pipeline's md emitter escapes bare
        # specials from the text layer; inside code they render literally. A blanket backslash strip
        # corrupts real code escapes (`\n`->`n`), so keep `\n \t \d \s \" \\` etc.; the negative
        # lookbehind keeps a real `\\X`. Regex-structural metachars (. ( ) [ ] { } + ? | ^) left alone.
        # Mirrors phase5 code_unescape (universal net).
        pi.append(re.sub(r"(?<!\\)\\([$*~_`#@%&!])", r"\1", strip_callouts(l)))
    hy_ne = [l for l in hy if l.strip()]
    pi_ne = [l for l in pi if l.strip()]
    if pi_ne and len(hy_ne) == len(pi_ne):  # 1:1 -> hybrid indent + pipeline tokens
        it = iter(pi_ne)
        out: list[str] = []
        for l in hy:
            if l.strip():
                indent = l[: len(l) - len(l.lstrip())]
                out.append(indent + next(it).strip())
            else:
                out.append("")
        return "\n".join(out).strip("\n"), True
    # Line counts differ (e.g. hybrid dropped a REPL-echo line): the strict 1:1 path would fall
    # through to the flat pipeline body, which is fine for brace languages but BREAKS Python.
    # Fuzzy-align the pipeline tokens to hybrid's (correct) indentation and keep it only when the
    # result is valid Python structure; otherwise flat fallback (no regression).
    if pi_ne and hy_ne:
        recovered = _recover_hybrid_indent(hy_ne, pi_ne)
        if recovered is not None:
            return recovered, True
    return "\n".join(pi).strip("\n"), False  # fallback: pipeline verbatim


def _recover_hybrid_indent(hy_ne: list[str], pi_ne: list[str]) -> str | None:
    """Diverged block, mismatched line counts: align pipeline token lines (correct tokens) to
    hybrid lines (correct indentation) with difflib, re-apply hybrid's per-line leading
    whitespace, and accept the result ONLY if it is valid Python structure -- parseable either as
    a top-level snippet or as a function body (book code blocks are often a bare function body
    split off from their `def` header, so a lone `return`/`yield` must not disqualify it).
    Brace-language and unrecoverable blocks fail the parse gate -> None -> caller keeps the flat
    fallback. hy_ne/pi_ne are the non-empty lines."""
    hy_indent = [l[: len(l) - len(l.lstrip())] for l in hy_ne]
    hy_strip = [l.strip() for l in hy_ne]
    pi_strip = [l.strip() for l in pi_ne]
    out: list[str | None] = [None] * len(pi_ne)
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(
        None, pi_strip, hy_strip, autojunk=False
    ).get_opcodes():
        if tag in ("equal", "replace"):  # paired lines -> hybrid indent + pipeline tokens
            for k in range(min(i2 - i1, j2 - j1)):
                out[i1 + k] = hy_indent[j1 + k] + pi_strip[i1 + k]
    for idx in range(len(pi_ne)):  # pipeline-only lines (no hybrid match): infer from context
        if out[idx] is None:
            prev_val = out[idx - 1] if idx else None
            prev = prev_val if prev_val is not None else ""
            ind = prev[: len(prev) - len(prev.lstrip())]
            if prev.rstrip().endswith(":"):
                ind += "    "
            out[idx] = ind + pi_strip[idx]
    body = "\n".join(line if line is not None else "" for line in out)

    def parses(src: str) -> bool:
        try:
            ast.parse(src)
            return True
        except (SyntaxError, ValueError):
            return False

    if parses(textwrap.dedent(body)) or parses("def _f():\n" + textwrap.indent(body, "    ")):
        return body
    return None


# ---------- merge ----------
# Base (pipeline) is the authoritative skeleton: perfect code/text, best figure detection +
# captions (from the text layer). Hybrid contributes ONLY (a) correct table_body for tables,
# (b) Mermaid for diagrams, (c) cleaner LaTeX, (d) chart data, (e) code indentation when tokens
# verify. We never replace a base image with a hybrid one, never insert hybrid-only images.
DROP = ("header", "page_number", "footer")  # footer = per-page DRM watermark


# ---------- layout relabel: hybrid's layout wins where the pipeline mislabeled a region ----------
# The pipeline layout model can call a code listing or a figure an "equation" (its formula OCR then
# writes nonsense LaTeX, and the code or the figure is lost). It can also call a whole boxed
# exercise (prose, code, equations, margin notes) one "code" block. The hybrid VLM layout splits
# those regions correctly. This pass replaces such a pipeline block with the hybrid blocks inside
# it, BEFORE merge(). Code tokens then come from the PDF text layer, never from the VLM.

RELABEL_KINDS = ("text", "code", "equation", "image", "table", "chart", "list")
MONO_FONT = re.compile(
    r"consolas|courier|mono(?!type)|menlo|monaco|inconsolata|sourcecode|firacode|"
    r"codenewroman|cmtt|typewriter|lucidaconsole|lucida-console|nimbusmon|cursor|txtt|lettergothic",
    re.I,
)
INVISIBLE = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff"))
# Unicode spaces that a PDF can draw as code indentation: each counts as one column in the
# text-layer pool (see _pool_lead).
SPACES = dict.fromkeys(
    map(
        ord,
        "\u00a0\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u202f\u205f\u3000",
    ),
    " ",
)
ALGO_OPEN = re.compile(r"\s*<div\b[^>]*\bmineru-algorithm\b[^>]*>\s*$")
COMMENT_START = re.compile(r"\s*(#|//|/\*|--|;|%)")  # a code comment, in any font


class Row(NamedTuple):
    """One text-layer line. The center is in MinerU's 0-1000 page frame; x0 (the left edge of the
    text) and adv (the width of one character) are in points, and adv is 0 when they are not known."""

    x: float
    y: float
    text: str
    mono: float  # monospace share, 0..1
    block: int  # text-layer block number
    x0: float = 0
    adv: float = 0


LinesAt = Callable[[int, list[float]], list[Row]]


def _bb(d: dict[str, Any]) -> list[float] | None:
    return Block.from_dict(d).bbox


def _inside(inner: list[float] | None, outer: list[float] | None) -> float:
    """Share of `inner`'s area that lies inside `outer` (0 when either box is missing)."""
    if not inner or not outer:
        return 0.0
    x0, y0 = max(inner[0], outer[0]), max(inner[1], outer[1])
    x1, y1 = min(inner[2], outer[2]), min(inner[3], outer[3])
    area = (inner[2] - inner[0]) * (inner[3] - inner[1])
    if x1 <= x0 or y1 <= y0 or area <= 0:
        return 0.0
    return (x1 - x0) * (y1 - y0) / area


def _lead(text: str) -> int:
    """Width of the leading spaces of one code line."""
    t = text.translate(INVISIBLE).expandtabs(4)
    return len(t) - len(t.lstrip(" "))


def page_lines(
    doc: Any, pno: int, cache: dict[int, list[Row]], say: Callable[[str], None]
) -> list[Row]:
    """Every text-layer line of page `pno`, top to bottom. A rotated or unreadable page gives no
    lines (said once): MinerU's frame is the rotated page, so its centers would not line up."""
    if pno not in cache:
        rows: list[Row] = []
        if 0 <= pno < doc.page_count:
            try:
                pg = doc[pno]
                if pg.rotation:
                    say(f"text layer: page {pno} is rotated {pg.rotation}°, not used")
                else:
                    w, h = pg.rect.width, pg.rect.height
                    for bi, blk in enumerate(pg.get_text("dict")["blocks"]):
                        for ln in blk.get("lines", []):
                            spans = ln["spans"]
                            chars = sum(len(s["text"].strip()) for s in spans)
                            if not chars:
                                continue
                            mono = sum(
                                len(s["text"].strip())
                                for s in spans
                                if s.get("flags", 0) & 8 or MONO_FONT.search(s["font"])
                            )  # flag bit 3 = the font says it is monospaced
                            raw = "".join(s["text"] for s in spans).translate(INVISIBLE)
                            x0, y0, x1, y1 = ln["bbox"]
                            cx, cy = (x0 + x1) * 500 / w, (y0 + y1) * 500 / h
                            if not raw.strip():  # only zero-width characters
                                continue
                            adv = (x1 - x0) / len(raw)
                            rows.append(Row(cx, cy, raw.rstrip(), mono / chars, bi, x0, adv))
            except Exception as e:  # an unreadable page must not stop the book; said, not hidden
                say(f"text layer: page {pno} unreadable, skipped: {e!r}")
                rows = []
        rows.sort(key=lambda r: (round(r[1]), r[0]))  # content-stream order is not reading order
        cache[pno] = rows
    return cache[pno]


def _in_box(row: Row, bb: list[float], pad: float = 5) -> bool:
    return bb[0] - pad <= row[0] <= bb[2] + pad and bb[1] - pad <= row[1] <= bb[3] + pad


def text_layer_lines(doc: Any, say: Callable[[str], None]) -> LinesAt:
    """lines_at(page, box): the text-layer lines whose center is in the box. Each page is read once."""
    cache: dict[int, list[Row]] = {}

    def lines_at(p: int, bb: list[float]) -> list[Row]:
        return [r for r in page_lines(doc, p, cache, say) if _in_box(r, bb)]

    return lines_at


def _baselines(rows: list[Row], tol: float = 4) -> list[list[Row]]:
    """Rows top to bottom; the fragments on one baseline (center y within `tol`) left to right."""
    lines: list[tuple[float, list[Row]]] = []
    for r in sorted((Row(*r) for r in rows), key=lambda r: (r.y, r.x)):
        if lines and abs(lines[-1][0] - r.y) <= tol:
            lines[-1][1].append(r)
        else:
            lines.append((r.y, [r]))
    return [sorted(frags) for _, frags in lines]


UNKNOWN_GAP = "\x1f"  # whitespace for Python, so strip_listing_numbers removes it with the number


def _char_width(r: Row) -> float:
    """The width of one character, when each character of the row has it, else 0: a row with some
    proportional text, or with double-width (CJK) characters, only has an average."""
    wide = any(unicodedata.east_asian_width(c) in "WF" for c in r.text)
    return r.adv if r.mono == 1 and not wide else 0


def join_fragments(frags: list[Row], listing_width: float = 0) -> str:
    """One line from its fragments, with as many spaces in each gap as the page shows. A PDF can place
    parts of a line by position and draw no spaces, as after the `...` prompt of nested code. The
    character width is that of a fragment beside the gap, else `listing_width`. With no width, the
    gap has no length in characters: UNKNOWN_GAP."""
    out = frags[0].text
    for a, b in itertools.pairwise(frags):
        width = _char_width(a) or _char_width(b) or listing_width
        gap = b.x0 - a.x0 - len(a.text) * a.adv
        out += (" " * round(gap / width) if width else UNKNOWN_GAP) + b.text
    return out


def code_from_rows(rows: list[Row]) -> str:
    """A code body from text-layer rows. Listing numbers and callout markers go, as on the pipeline
    path."""
    body = "\n".join(
        " ".join(f.text if i == 0 else f.text.strip() for i, f in enumerate(frags))
        for frags in _baselines(rows)
    )
    return strip_callouts(strip_listing_numbers(body))


def _fence_lang(body: str | None) -> str:
    m = re.match(r"\s*```([\w+#-]*)", body or "")
    return m.group(1) if m else ""


def strip_algorithm_html(body: str | None) -> str:
    """A hybrid 'algorithm' code body is wrapped in <div class="mineru-algorithm">: drop that
    wrapper only (its first line and the last </div>). Any other HTML is code and stays."""
    lines = (body or "").strip("\n").split("\n")
    if lines and ALGO_OPEN.match(lines[0]):
        lines = lines[1:]
        if lines and lines[-1].strip() == "</div>":
            lines = lines[:-1]
    return "\n".join(lines).strip("\n")


def _annotations(
    rows: list[Row], page: int, bb: list[float], src: str, imgdir: str, label: str
) -> dict[str, Any]:
    """One text block from margin-note rows, grouped by their text-layer block."""
    groups: dict[int, list[str]] = {}
    for r in rows:
        groups.setdefault(r[4], []).append(r[2].strip())
    text = label + ": " + " · ".join(" ".join(v) for v in groups.values())
    return {
        "type": "text",
        "abs_page": page,
        "bbox": bb,
        "_relabel": src,
        "_imgdir": imgdir,
        "text": text,
    }


def _language(h: dict[str, Any]) -> str:
    sub = h.get("sub_type") if h.get("sub_type") not in ("algorithm", "code") else ""
    return _fence_lang(h.get("code_body")) or sub or ""


def _reading_order(parts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Top to bottom, but a note in the column to the right of a code part follows that code."""

    def key(h: dict[str, Any]) -> tuple[float, int, float]:
        hb = _bb(h) or [0.0, 0.0, 0.0, 0.0]
        if h["type"] != "code":
            for c in parts:
                cb = _bb(c)
                if c is h or c["type"] != "code" or not cb or hb[0] < cb[2] - 5:
                    continue
                if min(hb[3], cb[3]) - max(hb[1], cb[1]) > 0.5 * (hb[3] - hb[1]):
                    return (cb[1], 1, hb[0])
        return (hb[1], 0, hb[0])

    return sorted(parts, key=key)


def _indent_trusted(body: str) -> bool:
    """The text layer drew this body's indentation as spaces: some line is indented, and every
    indent is even. One stray space before a line (lead 1) is position noise, not indentation."""
    leads = [_lead(x) for x in body.split("\n") if x.strip()]
    nonzero = [n for n in leads if n]
    return bool(nonzero) and all(n % 2 == 0 for n in nonzero)


REPLACEMENT = chr(0xFFFD)  # what MinerU's text extraction writes for a character it cannot map
MATH_ALNUM = range(
    0x1D400, 0x1D800
)  # Mathematical Alphanumeric Symbols: math italic T, bold x, ...
_INLINE_MATH = re.compile(r"\$[^$]*\$")
# An inline formula opens with '$' and no space or '{'+letter after it, and closes with '$' and no
# space before it. Thus two prices ('costs $5 and x^2 for $10'), a shell line ("grep '^a' $IN | sed
# $OUT") and '${PATH}' are no formula. A brace and then a space, as in '${ \textbf { F } }$', is the
# start of a formula. The U+FFFD repair uses the same two guards.
_MATH_OPEN = r"\$(?!\s|\{\w)"
_MATH_CLOSE = r"(?<!\s)\$"
# math operators that a formula can hold without a LaTeX command: = + < > and their Unicode kin
_MATH_OPS = "=+<>" + "".join(
    map(chr, (0x2264, 0x2265, 0x2260, 0x2208, 0x2209, 0x2282, 0x2286, 0xD7, 0xB7, 0x2212))
)
# a guarded '$' span is math when it is one letter ('$U$') or holds a command (\in), '^', a
# subscript ('_{', '_1') or a math operator ('$a + b = b + a$'). Shell and PHP variables ($HOME,
# $DIR_NAME, $1) never count.
LATEX_SPAN = re.compile(
    _MATH_OPEN
    + r"(?:[A-Za-z]|[^$\n]*(?:\\[A-Za-z]|\^|_[{\d]|["
    + _MATH_OPS
    + r"])[^$\n]*)"
    + _MATH_CLOSE
)
_TAIL_FENCE = re.compile(r"\n[ \t]*```[ \t]*$")
_BRACED = re.compile(r"\{([^{}]*)\}")  # '\mathrm { s y m }': spaced letters, one word
_HYPHEN_END = re.compile(r"[A-Za-z][-" + chr(0xAD) + chr(0x2010) + r"]$")  # 'vec-' at a line end
# a numbered result title: '1.20 definition: ...', '7.65 example: ...' (number + LOWERCASE word, the
# style of books that number every result), or 'Theorem 3.1 ...' / 'Definition 2.4 ...'
RESULT_TITLE = re.compile(
    r"\s*(?:\d{1,2}\.\d{1,3}\s+[a-z]|(?i:theorem|definition|lemma|corollary|"
    r"proposition|example|exercise|notation)\s+\d)"
)
_LEAD_FENCE = re.compile(r"\s*```[^\n]*\n")
_WORD = re.compile(r"[A-Za-z]{3,}")
_HTML_TAG = re.compile(r"</?[A-Za-z][A-Za-z0-9]*\b[^<>]*>")


def _math_box(b: dict[str, Any], parts: list[dict[str, Any]], rows: list[Row]) -> bool:
    """A pipeline 'code' block that is really a boxed theorem, definition or example.

    All of these must be true: no text-layer row in the block is monospace; the block holds math
    (a LaTeX span in its body or in a hybrid part, a hybrid equation or table part, or a U+FFFD
    where the text layer has a mathematical alphanumeric); no line after the first is indented
    (indented lines are pseudocode); its lines are PROSE (median length
    >= 40: wrapped text, where pseudocode has short lines), or it opens with a numbered result
    title ('1.20 definition:', 'Theorem 3.1'); the hybrid text and the text layer hold the same
    words in both directions (>= 95 % of the words of 3+ letters of each are in the other), so a
    VLM that changes or skips a line never replaces the PDF's prose; and no number is changed.
    With no hybrid words to check, the box is refused.

    Real books need three allowances, none of which lets a changed or skipped line through. The
    second word check also takes the words inside the hybrid formulas (a LaTeX dim, a text
    'for all', and the spaced letters 's y m' of a LaTeX mathrm read as 'sym'). The text layer's line-end hyphens are joined
    ('vec-' + 'tor'). Numbers are compared digit by digit, because LaTeX spaces digits ('2 . 3 9')
    and the text layer runs a subscript into a superscript ('x12'). A number is changed only when
    one side has a digit that the other lacks AND the other side has one that the first lacks; a
    number on one side only (an equation tag that the VLM left out) is no change. The text-layer side
    of the word and number checks is the rows inside a hybrid part: a margin-note row in no part
    becomes the 'Box text' paragraph."""
    if not rows or any(r[3] >= 0.5 for r in rows):
        return False
    body = str(b.get("code_body") or "")
    lost_math = REPLACEMENT in body and any(ord(c) in MATH_ALNUM for r in rows for c in r[2])
    has_math = (
        bool(LATEX_SPAN.search(body))
        or lost_math
        or any(
            h["type"] in ("equation", "table") or LATEX_SPAN.search(h.get("text") or "")
            for h in parts
        )
    )
    if not has_math:
        return False
    head = _LEAD_FENCE.sub("", body, count=1) if body.lstrip().startswith("```") else body
    head = _TAIL_FENCE.sub("", head.rstrip())  # fence lines are no prose lines
    if any(x[:1] in (" ", "\t") for x in head.split("\n")[1:] if x.strip()):
        return False  # indented lines: pseudocode. A prose box is flush-left
    lens = sorted(len(x.strip()) for x in head.split("\n") if x.strip())
    titled = bool(RESULT_TITLE.match(head))
    if not lens or (lens[len(lens) // 2] < 40 and not titled):
        return False
    # the text-layer side of the word and number checks: the rows inside a hybrid part. A row in
    # no part (a margin note that the hybrid crop left out) becomes the 'Box text' paragraph
    boxes = [hb for hb in (_bb(h) for h in parts) if hb]
    in_parts = [r for r in rows if any(_in_box(r, hb) for hb in boxes)]
    # a math letter is its own word in the text layer: 'smare' with math s and m is 's m are'
    spaced = [
        unicodedata.normalize("NFKC", "".join(f" {c} " if ord(c) > 0xFFFF else c for c in r[2]))
        for r in in_parts
    ]
    # 'vec-' + 'tor' is 'vector', but only in one text-layer block: a margin column interleaves
    # with the main column by height
    columns: dict[int, list[str]] = {}
    for r, x in zip(in_parts, spaced, strict=True):
        columns.setdefault(r[4], []).append(x.strip())
    joined = ""
    for xs in columns.values():
        col = ""
        for x in xs:
            hyphen = _HYPHEN_END.search(col) and x[:1].islower()
            col = col[:-1] + x if hyphen else col + " " + x
        joined += " " + col
    layer_words = [w.lower() for w in _WORD.findall(joined)]
    hy_words: list[str] = []
    hy_raw: list[str] = []
    for h in parts:
        if h["type"] not in ("text", "list", "table", "equation"):
            continue
        raw = " ".join(
            [h.get("text") or "", h.get("table_body") or ""]
            + [str(x) for x in h.get("list_items") or []]
        )
        hy_raw.append(_HTML_TAG.sub(" ", raw))
        if h["type"] != "equation":
            hy_words += [
                w.lower() for w in _WORD.findall(_HTML_TAG.sub(" ", _INLINE_MATH.sub(" ", raw)))
            ]
    if not hy_words:
        return False  # nothing to check
    layer_set = set(layer_words)
    hy_all = {  # the hybrid words, with the words inside its formulas
        w.lower()
        for x in hy_raw
        for y in (x, _BRACED.sub(lambda m: " " + m.group(1).replace(" ", "") + " ", x))
        for w in _WORD.findall(y)
    }
    if sum(w in layer_set for w in hy_words) < 0.95 * len(hy_words):
        return False  # VLM words that the PDF does not have
    if sum(w in hy_all for w in layer_words) < 0.95 * len(layer_words):
        return False  # PDF words that the VLM skipped
    # numbers, also inside formulas: the VLM must not change 'n > 2' to 'n > 3'
    layer_nums = Counter(c for x in spaced for c in x if "0" <= c <= "9")
    hy_nums = Counter(c for x in hy_raw for c in x if "0" <= c <= "9")
    return not (layer_nums - hy_nums and hy_nums - layer_nums)


def relabel_from_hybrid(
    base: list[dict[str, Any]], hybrid: list[dict[str, Any]], lines_at: LinesAt
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Replace a mislabeled pipeline equation or code block with the hybrid blocks inside it.

    `lines_at(page, bbox)` gives the PDF text-layer rows inside a box. A row is code-like at a
    monospace share >= 0.5 and pure code at >= 0.95.

    - equation: hybrid has NO equation there, but a code, image, chart or table block.
    - code: hybrid splits the region into text AND code. A code region that hybrid reads as text
      only (serif pseudocode, a prose box) keeps the pipeline block, unless it is a math box
      (_math_box: a boxed theorem or definition). Then the hybrid parts replace it, and a hybrid
      heading in it becomes a bold title, never a heading.

    Only hybrid parts mostly INSIDE the pipeline block are adopted, each once, and the rows of a
    code part are clipped to the pipeline block: nothing outside the block can repeat. Every
    text-layer row of the pipeline block is placed by position. The relabel is refused when:
    a pure-code row is in no adopted code part, or a code-like row is in no adopted part; an
    adopted code part of a pipeline code block has no monospace row (the pipeline's tokens beat
    VLM-only code); a hybrid block of a kind that the relabel does not adopt (not in
    RELABEL_KINDS) lies in the region. Prose rows in no part (a margin column the hybrid crop left
    out) become one paragraph with a label: 'Code annotations' when the adopted parts hold code,
    'Figure text' when a pipeline equation became a figure, and 'Box text' when a math box became
    text. Rows in hybrid's header and footer boxes are dropped."""
    hy: dict[int, list[dict[str, Any]]] = {}
    chrome: dict[int, list[list[float]]] = {}  # running header/footer/page-number boxes
    other: dict[int, list[list[float]]] = {}  # a kind the relabel does not adopt (asides, ...)
    for h in hybrid:
        hb = _bb(h)
        if not hb:
            continue
        page_h = int(h.get("abs_page", 0))
        if h.get("type") in DROP:
            chrome.setdefault(page_h, []).append(hb)
        elif h.get("type") == "code" and not h.get("code_body"):
            continue  # an empty code block: merge() could not match it either
        elif h.get("type") in RELABEL_KINDS:
            hy.setdefault(page_h, []).append(h)
        else:
            other.setdefault(page_h, []).append(hb)
    st = dict(
        eq_to_code=0,
        eq_to_figure=0,
        code_split=0,
        box_to_text=0,
        refused=0,
        code_from_textlayer=0,
        code_hybrid_only=0,
    )
    out: list[dict[str, Any]] = []
    used: set[int] = set()
    for b in base:
        t, bb = b.get("type"), _bb(b)
        page = int(b.get("abs_page", 0))
        if t not in ("equation", "code") or not bb:
            out.append(b)
            continue
        cands = [
            h
            for h in hy.get(page, [])
            if id(h) not in used
            and _inside(_bb(h), bb)
            > (0.8 if h["type"] in ("code", "image", "chart", "table") else 0.95)
        ]  # code rows are clipped to bb below; text cannot be, so it must lie inside
        kinds = {h["type"] for h in cands}
        box = False
        if t == "equation":
            ok = bool(kinds & {"code", "image", "chart", "table"}) and "equation" not in kinds
        else:
            ok = "text" in kinds and "code" in kinds
            if not ok and kinds and kinds <= {"text", "equation", "list", "table"}:
                inside = [
                    r
                    for r in lines_at(page, bb)
                    if _in_box(r, bb, pad=0)
                    and r[2].strip()
                    and not any(_in_box(r, c, pad=0) for c in chrome.get(page, []))
                ]  # as in the row loop below: a running header the pipeline box swallowed
                ok = box = _math_box(b, cands, inside)
        if not ok:
            out.append(b)
            continue
        if any(_inside(o, bb) > 0.5 for o in other.get(page, [])):
            st["refused"] += 1  # its content would be lost
            out.append(b)
            continue
        parts = _reading_order(cands)
        boxes = [_bb(h) or bb for h in parts]
        code_boxes = [x for x, h in zip(boxes, parts, strict=True) if h["type"] == "code"]
        lost, notes = False, []
        for r in lines_at(page, bb):
            if not _in_box(r, bb, pad=0):
                continue  # a neighbour's line near the edge: its own block renders it
            if not r[2].strip() or any(_in_box(r, c, pad=0) for c in chrome.get(page, [])):
                continue  # a running header that the pipeline box swallowed
            if any(_in_box(r, cb) for cb in code_boxes):
                continue
            in_part = any(_in_box(r, x) for x in boxes)
            if r[3] >= 0.95 or (r[3] >= 0.5 and not in_part):
                lost = True
                break
            if r[3] < 0.5 and not in_part:
                notes.append(r)
        new: list[dict[str, Any]] = []
        n_tl = n_hy = 0
        for h, hbox in zip(parts, boxes, strict=True):
            if lost:
                break
            n = dict(h)
            n["_relabel"] = t
            if box and n.pop("text_level", None):  # a box title is bold, never a heading
                title = (n.get("text") or "").strip()
                if (
                    title
                    and "\n" not in title
                    and not title.startswith("*")
                    and not title.endswith("*")
                ):
                    n["text"] = f"**{title}**"
            if h["type"] != "code":
                new.append(n)
                continue
            rows = [r for r in lines_at(page, hbox) if r[2].strip() and _in_box(r, bb, pad=0)]
            spans: dict[int, tuple[float, float]] = {}  # text-layer block -> y range of its code
            for r in rows:
                if r[3] >= 0.5:
                    lo, hi = spans.get(r[4], (r[1], r[1]))
                    spans[r[4]] = (min(lo, r[1]), max(hi, r[1]))
            # a serif line BETWEEN code lines of one block is code, and so is a comment on the line
            # right after them; a prose sentence after them is not
            code = [
                r
                for r in rows
                if r[4] in spans
                and (
                    spans[r[4]][0] <= r[1] <= spans[r[4]][1]
                    or (spans[r[4]][1] < r[1] <= spans[r[4]][1] + 25 and COMMENT_START.match(r[2]))
                )
            ]
            others = [x for x, p in zip(boxes, parts, strict=True) if p is not h]
            inner = [r for r in rows if r not in code and not any(_in_box(r, x) for x in others)]
            n["sub_type"] = _language(h)
            if spans:
                n["code_body"] = code_from_rows(code)
                n["_tl_code"] = True
                n_tl += 1
            elif t == "code":
                lost = True  # VLM-only code never replaces the pipeline's text-layer tokens
                break
            else:
                n["code_body"] = strip_algorithm_html(h.get("code_body"))
                n["_hy_code_only"] = True
                n_hy += 1
            new.append(n)
            if spans and inner:
                new.append(
                    _annotations(inner, page, hbox, t, h.get("_imgdir", ""), "Code annotations")
                )
        if lost:
            st["refused"] += 1
            out.append(b)
            continue
        if notes:
            label = (
                "Code annotations"
                if "code" in kinds
                else "Figure text"
                if t == "equation"
                else "Box text"
            )
            new.append(_annotations(notes, page, bb, t, b.get("_imgdir", ""), label))
        used.update(id(h) for h in parts)
        st["code_from_textlayer"] += n_tl
        st["code_hybrid_only"] += n_hy
        if t == "equation":
            st["eq_to_code" if "code" in kinds else "eq_to_figure"] += 1
        else:
            st["box_to_text" if box else "code_split"] += 1
        attached = Block.from_dict(b).attached  # the new blocks do not have the texts of `b`
        out.extend(_text_of(b, x) for x in attached.pop("code_caption", []))
        out.extend(new)
        out.extend(_text_of(b, x) for texts in attached.values() for x in texts)
    return out, st


# ---------- U+FFFD repair from the PDF text layer ----------
# MinerU's text extraction writes U+FFFD for characters it cannot map: math italic letters such as
# U+1D447 lie above U+FFFF. Its inline-formula model turns only some of those spots into LaTeX.
# PyMuPDF reads the same text layer correctly. Each U+FFFD of a block is aligned to the text-layer
# rows inside the block box and replaced with the character there.

_FORMULA = chr(1)  # one opaque key character for a whole inline formula
_KEY_TOKEN = re.compile(
    _MATH_OPEN
    + r"(?=[^$]*[\\^_{}])[^$]*"
    + _MATH_CLOSE  # inline LaTeX
    + r"|\$\s*[A-Za-z0-9]\s*[;,.:]?\s*\$"  # a one-character formula: '$T ;$'
    r'|</?(?:sup|sub|br|span|i|b|em|strong|u)(?:\s+[A-Za-z-]+="[^"]*")*\s*/?>'  # inline tag
    r"|\\[\\$*_`#\[\]<>|~{}-]|\s+|.",  # markdown escape, space, one character
    re.S,
)
FFFD_FIELDS = ("text", "code_body")  # code: the original character, so it stays byte-exact
FFFD_LIST_FIELDS = ("list_items",)
FFFD_COUNT_ONLY = (  # captions
    *("table_body", "image_caption", "table_caption", "chart_caption", "code_caption"),
    *("image_footnote", "table_footnote", "chart_footnote", "code_footnote"),
)
# lie OUTSIDE the block box, so they never align; a table is HTML in another order


def _fold(c: str) -> str:
    """NFKC fold of one character (math italic T -> 'T', math bold 0 -> '0'). A character that
    does not fold to one character stays as it is."""
    n = unicodedata.normalize("NFKC", c)
    return n if len(n) == 1 else c


def _key(text: str) -> tuple[str, list[int]]:
    """Comparison key of a block string: an inline formula becomes one opaque mark, a markdown
    escape loses its backslash, whitespace and HTML tags go. Returns (key, text index of each key
    character, or -1 for a formula mark)."""
    key: list[str] = []
    idx: list[int] = []
    for m in _KEY_TOKEN.finditer(text):
        tok = m.group(0)
        if tok.isspace() or (len(tok) > 1 and tok[0] == "<" and tok[-1] == ">"):
            continue  # an HTML tag (<sup>) holds no characters of the text layer
        if len(tok) > 1 and tok[0] == "$":
            key.append(_FORMULA)
            idx.append(-1)
        elif len(tok) == 2 and tok[0] == "\\":
            key.append(tok[1])
            idx.append(m.start() + 1)
        else:
            key.append(tok)
            idx.append(m.start())
    return "".join(key), idx


def _is_lost(c: str) -> bool:
    return c == REPLACEMENT


def _is_above(c: str) -> bool:
    return ord(c) > 0xFFFF


def _run(seq: Sequence[str], start: int, step: int, stop: int, hit: Callable[[str], bool]) -> int:
    """Length of the run of characters for which `hit` is true, from `start` in direction `step`
    (1 or -1), never reaching `stop`."""
    n = 0
    while (start + step * n - stop) * step < 0 and hit(seq[start + step * n]):
        n += 1
    return n


def repair_fffd_string(text: str, ref: str, fold: bool = True) -> tuple[str, int, int]:
    """Replace each U+FFFD of `text` with the character that the text-layer string `ref` has at
    the aligned position. Only a character above U+FFFF (the kind MinerU's extraction loses) is
    ever put in, NFKC-folded when `fold` is true. A U+FFFD that does not align stays.
    Returns (new text, fixed, left)."""
    if REPLACEMENT not in (text or ""):
        return text, 0, 0
    a, a_idx = _key(text)
    orig = [c for c in ref if not c.isspace()]
    b = "".join(_fold(c) for c in orig)
    out = list(text)
    fixed = 0

    def put(i: int, j: int) -> None:
        nonlocal fixed
        ti = a_idx[i]
        if a[i] == REPLACEMENT and ti >= 0 and out[ti] == REPLACEMENT and ord(orig[j]) > 0xFFFF:
            out[ti] = b[j] if fold else orig[j]
            fixed += 1

    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op != "replace":
            continue
        if i2 - i1 == j2 - j1:  # one to one, but only when the counts agree
            if a[i1:i2].count(REPLACEMENT) == sum(map(_is_above, orig[j1:j2])):
                for k in range(i2 - i1):
                    put(i1 + k, j1 + k)
            continue
        # unequal lengths: an inline formula swallowed part of the stretch. A run of U+FFFD at the
        # start (or the end) of the stretch lines up with the start (or the end) of the text layer's,
        # but only when the text layer has a run of characters above U+FFFF of the SAME length
        # there. 'a <U+FFFD> b' against two math letters is ambiguous: it stays.
        n = _run(a, i1, 1, i2, _is_lost)
        if n and n == _run(orig, j1, 1, j2, _is_above):
            for k in range(n):
                put(i1 + k, j1 + k)
        m = _run(a, i2 - 1, -1, i1 + n - 1, _is_lost)
        if m and m == _run(orig, j2 - 1, -1, j1 + n - 1, _is_above):
            for k in range(m):
                put(i2 - 1 - k, j2 - 1 - k)
    new = "".join(out)
    return new, fixed, new.count(REPLACEMENT)


def _count_fffd(v: Any) -> int:
    if isinstance(v, list):
        return sum(str(x).count(REPLACEMENT) for x in v)
    return str(v or "").count(REPLACEMENT)


def repair_fffd(final: list[dict[str, Any]], lines_at: LinesAt) -> dict[str, int]:
    """repair_fffd_string over the text, code body and list items of every block that holds
    U+FFFD. `lines_at(page, bbox)` gives the text-layer rows in a box, as for relabel_from_hybrid.
    Tables, captions and equations are counted, never repaired: the LaTeX of an equation is not
    in the order of the text layer."""
    st = dict(blocks=0, fixed=0, left=0, left_in_table_caption_equation=0)
    for b in final:
        st["left_in_table_caption_equation"] += sum(_count_fffd(b.get(f)) for f in FFFD_COUNT_ONLY)
        if b.get("type") == "equation":
            st["left_in_table_caption_equation"] += _count_fffd(b.get("text"))
            continue
        fields = [f for f in FFFD_FIELDS if isinstance(b.get(f), str) and REPLACEMENT in b[f]]
        lists = [
            f
            for f in FFFD_LIST_FIELDS
            if isinstance(b.get(f), list) and any(REPLACEMENT in str(x) for x in b[f])
        ]
        if not fields and not lists:
            continue
        st["blocks"] += 1
        bb = _bb(b)
        if not bb or b.get("abs_page") is None:
            st["left"] += sum(_count_fffd(b.get(f)) for f in fields + lists)
            continue
        ref = " ".join(r[2] for r in lines_at(int(b["abs_page"]), bb))
        for f in fields:
            b[f], n, left = repair_fffd_string(b[f], ref, fold=(f != "code_body"))
            st["fixed"] += n
            st["left"] += left
        for f in lists:
            items: list[Any] = []
            for x in b[f]:
                if isinstance(x, str):
                    x, n, left = repair_fffd_string(x, ref)
                    st["fixed"] += n
                    st["left"] += left
                items.append(x)
            b[f] = items
    return st


# ---------- characters that the PDF does not give ----------
# A PDF can draw a glyph that has no character, because the font of the book did not have it. The text
# layer gives U+0000 or a noncharacter for it, and MinerU writes U+0000. The character is not in the
# PDF, so it cannot be restored. The page decides what to write. A glyph that prints as nothing stays
# U+0000, and phase 5 (illegal_codepoints) drops it. A glyph that the reader sees, such as a "missing
# glyph" box, becomes U+FFFD: to drop it would change `'<box>': 1` to `'': 1` with no sign.

NUL = chr(0)
MIN_INK = 48  # gray levels (of 255) between the darkest and the lightest pixel of a visible glyph
INK_DPI = 150


class UnreadableGlyphs(NamedTuple):
    """The glyphs with no character on one page: how many it shows, and how many print as nothing."""

    shown: int
    blank: int


def _ink(pix: Any, box: Any) -> bool:
    """Does the page picture show something in this box (in its pixels)?"""
    x0, x1 = max(0, int(box.x0)), min(pix.width, int(box.x1) + 1)
    y0, y1 = max(0, int(box.y0)), min(pix.height, int(box.y1) + 1)
    seen = b"".join(pix.samples[y * pix.stride + x0 : y * pix.stride + x1] for y in range(y0, y1))
    return bool(seen) and max(seen) - min(seen) >= MIN_INK


def unreadable_glyphs(page: Any) -> UnreadableGlyphs:
    """Count the glyphs of the page that have no character. The picture of the page is made one time,
    and only when there is such a glyph."""
    import pymupdf

    from ..phase5.illegal_codepoints import ILLEGAL  # lazy: keep phase 5 off the convert path

    boxes: list[Any] = []
    flags = pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    for blk in page.get_text("rawdict", flags=flags)["blocks"]:
        for ln in blk.get("lines", []):
            level = tuple(round(v, 3) for v in ln.get("dir", (1, 0))) == (1, 0)
            for s in ln["spans"]:
                for c in s["chars"]:
                    if ord(c["c"]) not in ILLEGAL:
                        continue
                    x0, y0, x1, y1 = c["bbox"]
                    if level:  # from the baseline up: the lines above and below can reach the box
                        y0, y1 = c["origin"][1] - 0.6 * s["size"], c["origin"][1]
                    # without the edges: the glyph at the side can reach into them
                    dx, dy = (x1 - x0) * 0.15, (y1 - y0) * 0.1
                    boxes.append(pymupdf.Rect(x0 + dx, y0 + dy, x1 - dx, y1 - dy))
    if not boxes:
        return UnreadableGlyphs(0, 0)
    pix = page.get_pixmap(dpi=INK_DPI, colorspace=pymupdf.csGRAY)
    # the text is in the frame of the page before /Rotate, the picture is in the frame after it
    to_pixels = page.rotation_matrix * pymupdf.Matrix(INK_DPI / 72, INK_DPI / 72)
    shown = sum(_ink(pix, (box * to_pixels).normalize()) for box in boxes)
    return UnreadableGlyphs(shown, len(boxes) - shown)


def mark_unreadable(final: list[dict[str, Any]], doc: Any, say: Callable[[str], None]) -> int:
    """Replace each U+0000 in the written text of the blocks with U+FFFD, in place, when the page
    shows each of its glyphs with no character. Returns the count. A block can run over a page break,
    so a page with no such glyph gives the decision to the next one. The log gives each U+0000 that
    is replaced, and each one that stays with no proof that it prints as nothing. This runs after the
    text-layer steps, because they compare the raw characters."""
    fields = (*FFFD_FIELDS, *FFFD_LIST_FIELDS, *FFFD_COUNT_ONLY, "content")
    pages: dict[int, UnreadableGlyphs | None] = {}

    def glyphs(p: int) -> UnreadableGlyphs | None:  # None: the page could not be read
        if p not in pages:
            pages[p] = UnreadableGlyphs(0, 0)
            if 0 <= p < doc.page_count:
                try:
                    pages[p] = unreadable_glyphs(doc[p])
                except Exception as e:  # said, never hidden: the characters stay as they are
                    say(f"unreadable characters: page {p + 1} not checked: {e!r}")
                    pages[p] = None
        return pages[p]

    marked: Counter[int] = Counter()
    left: Counter[int] = Counter()
    for b in final:
        found = {f: v if isinstance(v, list) else [v] for f in fields if (v := b.get(f))}
        n = sum(x.count(NUL) for v in found.values() for x in v if isinstance(x, str))
        if not n:
            continue
        p = int(b["abs_page"]) if b.get("abs_page") is not None else -1
        g = glyphs(p)
        if p >= 0 and g == (0, 0) and glyphs(p + 1) != (0, 0):
            p, g = p + 1, glyphs(p + 1)
        if g and g.shown and not g.blank:
            for f, v in found.items():
                new = [x.replace(NUL, REPLACEMENT) if isinstance(x, str) else x for x in v]
                b[f] = new if isinstance(b[f], list) else new[0]
            marked[p] += n
        elif not (g and g.blank and not g.shown):
            left[p] += n
    if marked:
        say(marked_note(marked.total(), marked))
    if left:
        say(left_note(left.total(), left))
    return marked.total()


def _page_list(pages: Iterable[int]) -> str:
    """` on page(s) 1, 5` for 0-based pages. A block with no page number has -1: it gives none."""
    known = [str(p + 1) for p in sorted(pages) if p >= 0]
    return f" on page(s) {', '.join(known)}" if known else ""


def marked_note(count: int, pages: Iterable[int]) -> str:
    return (
        f"warning: {count} unreadable character(s){_page_list(pages)}: the PDF shows a glyph but has "
        "no text for it, so the Markdown has U+FFFD in its place"
    )


def left_note(count: int, pages: Iterable[int]) -> str:
    return (
        f"warning: {count} unreadable character(s){_page_list(pages)} stay U+0000, and phase5 drops "
        "them: pdf2wiki could not tell if the PDF shows a glyph for each. Compare with the PDF."
    )


def watermark_forms(wm: set[str]) -> set[str]:
    """The watermarks as `detect_watermarks` read them, and as `mark_unreadable` can write them."""
    return wm | {w.replace(NUL, REPLACEMENT) for w in wm}


# ---------- code indentation from the text layer (#183) ----------
# The pipeline pass drops the leading whitespace of code lines, and the hybrid VLM guesses it. Its
# guess can be valid Python with the wrong nesting, which no parse check catches. A PDF draws code
# indentation as space glyphs in a monospace font, or places each line at its indented x position.
# Either way the text layer is the authority: align each code block's lines to the monospace lines
# of its page and the next one, and take their leading width.

MD_ESCAPE = re.compile(r"(?<!\\)\\([$*~_`#@%&!\[\]<>|-])")
LEGEND = re.compile(r"\s*#[A-Z]\s+\S")  # an annotation legend line under a listing: '#A Tier 1'
MIN_EQUAL_GLYPHS = 16  # a digits-only subset (page numbers) has equal widths too: not a code font
MAX_WIDE_SHARE = 0.2  # of the drawn characters: comments in a CJK language, not CJK prose

PoolEntry = tuple[str, int, bool]  # (match key, leading width, leading tab)


def _norm_line(s: str) -> str:
    """Match key: invisible characters, callout markers, markdown escapes and all whitespace go."""
    return re.sub(r"\s+", "", CALLOUT.sub("", MD_ESCAPE.sub(r"\1", s.translate(INVISIBLE))))


def _pool_lead(text: str) -> int:
    """Leading width of a text-layer line. A Unicode space (NBSP, en, em, ideographic) counts as one
    column, a tab as four. Only for the pool: `_lead` must not trust an NBSP-indented body, because
    the NBSP characters would reach the output."""
    t = text.translate(INVISIBLE).translate(SPACES).expandtabs(4)
    return len(t) - len(t.lstrip(" "))


def pool_entry(text: str) -> PoolEntry:
    """(match key, leading width, leading tab) for one text-layer line."""
    t = text.translate(INVISIBLE)
    return _norm_line(t), _pool_lead(t), "\t" in t[: len(t) - len(t.lstrip())]


def equal_widths(widths: Sequence[float]) -> bool:
    """True when the used glyphs (non-zero /Widths) of a font all have one advance: a monospace font
    that does not say so in its name or flags. A Type3 font has no name at all."""
    used = [w for w in widths if w > 0]
    return len(used) >= MIN_EQUAL_GLYPHS and max(used) - min(used) <= max(used) * 0.005


def drawn_equal_fonts(raw: dict[str, Any]) -> dict[str, dict[float, float]]:
    """The fonts whose ASCII glyphs on the page have one advance: span font name -> font size -> the
    width of a column in pt. The column is the median distance from one ASCII glyph to the next, so
    it holds the character spacing, which the box of a glyph does not. `raw` is the page as `rawdict` gives it. The /Widths of a font can hold a filler width
    for each code that the font does not use, and a double-width glyph such as a callout, so a
    monospace font can look proportional there. A Type0 font has no /Widths. The drawn glyphs show
    the real advance.

    Each character must have that advance at least once. It can also be drawn at another one: inline
    code in a justified paragraph can be narrower. A font with much double-width text is not a code
    font: a CJK body font gives each Latin letter one advance too. Only horizontal lines count: in a
    turned line, the box of a glyph is not its advance."""
    drawn: dict[str, list[tuple[str, float]]] = {}
    steps: dict[str, dict[float, list[float]]] = {}
    wide: Counter[str] = Counter()
    for blk in raw["blocks"]:
        for ln in blk.get("lines", []):
            if tuple(round(v, 3) for v in ln.get("dir", (1, 0))) != (1, 0):
                continue
            for s in ln["spans"]:
                if s["size"] <= 0:
                    continue
                last: float | None = None  # the origin of the glyph before, when it is ASCII
                for c in s["chars"]:
                    x, last = last, None
                    if "!" <= c["c"] <= "~":
                        last = c["origin"][0]
                        if x is not None:
                            sizes = steps.setdefault(s["font"], {})
                            sizes.setdefault(round(s["size"], 1), []).append(last - x)
                        w = (c["bbox"][2] - c["bbox"][0]) / s["size"]
                        drawn.setdefault(s["font"], []).append((c["c"], w))
                    elif unicodedata.east_asian_width(c["c"]) in ("W", "F"):
                        wide[s["font"]] += 1
    out: dict[str, dict[float, float]] = {}
    for font, glyphs in drawn.items():
        if wide[font] > MAX_WIDE_SHARE * (wide[font] + len(glyphs)):
            continue
        advance = Counter(round(w, 3) for _, w in glyphs).most_common(1)[0][0]
        equal = {c for c, w in glyphs if abs(w - advance) <= advance * 0.005}
        if len(equal) >= MIN_EQUAL_GLYPHS and all(c in equal for c, _ in glyphs):
            sizes = steps.get(font, {})
            out[font] = {size: sorted(v)[len(v) // 2] for size, v in sizes.items()}
    return out


def _equal_width_fonts(
    doc: Any, page: Any, say: Callable[[str], None]
) -> dict[str, dict[float, float]]:
    """Span font name, as PyMuPDF gives it, of each font of the page with equal widths -> font size
    -> the width of a column in pt. The widths are the glyphs that the page draws, or the declared
    /Widths of a simple font (no column width: not measured). PyMuPDF names a font with no /BaseFont
    'Type3 (<xref> 0 R)', and a named font without its subset prefix. A font that cannot be read is
    said and skipped: the other checks still work."""
    import pymupdf

    found: dict[str, dict[float, float]] = {}
    try:
        fonts = page.get_fonts(full=True)
    except Exception as e:  # said, never hidden: the other checks still work for the page
        say(f"text-layer indent: page fonts unreadable, declared widths not used: {e!r}")
        fonts = []
    for xref, _ext, _typ, base, *_ in fonts:
        try:
            kind, val = doc.xref_get_key(xref, "Widths")
            if kind == "xref":
                kind, val = "array", doc.xref_object(int(val.split()[0]), compressed=True)
            if kind != "array":
                continue
            widths = [float(x) for x in val.strip("[] \n").split()]
        except Exception as e:  # said, never hidden
            say(f"text-layer indent: font {xref} widths unreadable, skipped: {e!r}")
            continue
        if equal_widths(widths):
            found[base.split("+", 1)[-1] if base else f"Type3 ({xref} 0 R)"] = {}
    try:
        # without the images: to decode them again can take longer than all the rest
        flags = pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES
        found |= drawn_equal_fonts(page.get_text("rawdict", flags=flags))
    except Exception as e:  # said, never hidden: the other checks still work for the page
        say(f"text-layer indent: page glyphs unreadable, not used: {e!r}")
    return found


def body_margin(prose_x: Sequence[float], code_x: Sequence[float]) -> float:
    """The page's left text margin: the most common x (whole points) of its prose lines, else the
    leftmost code line. Code is set at a fixed inset from it, so a listing that runs over a page
    break keeps its depth on the next page, also when every line there is nested."""
    if prose_x:
        xs = [round(x) for x in prose_x]
        mode = max(set(xs), key=lambda v: (xs.count(v), -v))
        bucket = [x for x in prose_x if round(x) == mode]  # full precision: a rounded margin can
        return sum(bucket) / len(bucket)  # shift a half-glyph inset across pages
    return min(code_x) if code_x else 0


def x_lead(x: float, adv: float, margin: float) -> int:
    """The leading width that a line's position adds, in glyph advances from the page margin. A
    listing that draws its spaces starts every line at one x, so this part is the same for the
    whole listing and cancels in reindent_from_pool. No advance: no position information."""
    return round((x - margin) / adv) if adv > 0 else 0


def page_mono_lines(
    doc: Any, pno: int, cache: dict[int, list[PoolEntry]], say: Callable[[str], None]
) -> list[PoolEntry]:
    """A pool entry for every monospace text line of page `pno`, in content order. Monospace = a
    known code-font name, or a font whose glyphs all have one width. Leading width = the drawn
    leading spaces plus x_lead of the line's first span. A page that cannot be read gives an empty
    pool (said): this pass is optional, and the book must still finish."""
    if pno in cache:
        return cache[pno]
    out: list[PoolEntry] = []
    if 0 <= pno < doc.page_count:
        try:
            page = doc[pno]
            blocks = page.get_text("dict")["blocks"]
        except Exception as e:  # said, never hidden
            say(f"text-layer indent: page {pno} unreadable, skipped: {e!r}")
            cache[pno] = out
            return out
        equal = _equal_width_fonts(doc, page, say)
        positional = not page.rotation  # a rotated page stacks its lines along x
        rows: list[tuple[str, float | None, float, tuple[str, float]]] = []
        prose_x: list[float] = []
        for blk in blocks:
            for ln in blk.get("lines", []):
                spans = ln["spans"]
                chars = sum(len(s["text"].strip()) for s in spans)
                if not chars:
                    continue
                is_mono = [bool(MONO_FONT.search(s["font"]) or s["font"] in equal) for s in spans]
                mono = sum(len(s["text"].strip()) for s, m in zip(spans, is_mono, strict=True) if m)
                text = "".join(s["text"] for s in spans)
                if mono * 2 < chars:
                    if chars >= 20 and not LEGEND.match(text):  # a legend sits at the code inset
                        prose_x.append(ln["bbox"][0])
                    continue
                # x = the pen position of the line's first span, in any font and with its drawn
                # spaces: a code line can take one symbol ('@') from another font, and drawn spaces
                # must not count twice. A leading digits-only span in a font that is not monospace
                # is a line-number gutter, not code. The advance comes from a monospace span.
                k = 0
                while k < len(spans) - 1 and not is_mono[k] and spans[k]["text"].strip().isdigit():
                    k += 1
                x0 = spans[k].get("origin", spans[k]["bbox"])[0]
                ms = next(s for s, m in zip(spans, is_mono, strict=True) if m)
                mx = ms.get("origin", ms["bbox"])[0]
                adv = (ms["bbox"][2] - mx) / len(ms["text"]) if len(ms["text"]) > 1 else 0
                if not ms["text"].isascii():
                    # a double-width character makes the average more than one column
                    adv = equal.get(ms["font"], {}).get(round(ms["size"], 1), adv)
                horizontal = tuple(round(v, 3) for v in ln.get("dir", (1, 0))) == (1, 0)
                rows.append(
                    (
                        text,
                        x0 if positional and horizontal else None,
                        adv,
                        (ms["font"], round(ms["size"], 1)),
                    )
                )
        margin = body_margin(prose_x, [x for _, x, _, _ in rows if x is not None])
        by_font: dict[tuple[str, float], list[float]] = {}
        for _, _, a, f in rows:
            if a > 0:
                by_font.setdefault(f, []).append(a)
        advs = sorted(a for _, _, a, _ in rows if a > 0)
        page_adv = advs[len(advs) // 2] if advs else 0
        for text, x, _, f in rows:
            # the median advance of the line's font and size on the page, else the page median: the
            # measure of one line wobbles, and a margin far from the code multiplies the wobble
            same = sorted(by_font.get(f, []))
            adv = same[len(same) // 2] if same else page_adv
            key, lead, tab = pool_entry(text)
            out.append((key, lead + (x_lead(x, adv, margin) if x is not None else 0), tab))
    cache[pno] = out
    return out


def _parse_part(body: str) -> str:
    """What indent_suspect sees: markdown escapes undone (pipeline bodies still carry them) and the
    REPL output tail cut at the first bare `>>>` line (it never parses)."""
    out = []
    for ln in MD_ESCAPE.sub(r"\1", body or "").split("\n"):
        if ln.strip() == ">>>":
            break
        out.append(ln)
    return "\n".join(out)


def reindent_from_pool(
    body: str, pool: list[PoolEntry], skip_leading: bool = True
) -> tuple[str, str]:
    """The pure core of textlayer_indent. `body` = a code body (it can carry its own ``` fence);
    `pool` = text-layer entries in content order. Returns (new_body, verdict). The body changes
    only on a 'fixed' or '_unparsed' verdict. Verdicts:

    - fixed / same: every non-empty line matched one contiguous run of the pool, every such run has
      the same relative indentation, and that indentation is not flat;
    - partial: a line found no twin in such a run, so the text layer cannot vouch;
    - noindent: the run is flat, so the code is flat;
    - suspect: a Python-like block that parses as it is, but not with the text-layer indentation;
    - tabs: tab indentation in the text layer or the block, never rewritten as spaces;
    - empty: no code lines.

    'fixed' and 'same' get an '_unparsed' suffix when the block fails the parse check before AND
    after: the text-layer body is applied (no worse than before), but not vouched for.

    `skip_leading=False` for a body with VLM tokens: there a leading line with no twin can be a
    code line that the VLM changed, so it must block the match."""
    lines = (body or "").split("\n")
    idx = [i for i, ln in enumerate(lines) if ln.strip() and not ln.strip().startswith("```")]
    # Body-font text that the pipeline block swallowed keeps its place and does not block the
    # match: LEADING lines with no monospace twin anywhere in the pool (a wrapped caption tail, a
    # running header) and TRAILING legend lines ('#A Working memory tier'). Any other line must
    # match: a '#X axis' comment inside the code is code.
    have = {e[0] for e in pool}
    while skip_leading and idx and _norm_line(lines[idx[0]]) not in have:
        idx.pop(0)
    while idx and LEGEND.match(lines[idx[-1]]):
        idx.pop()
    if not idx:
        return body, "empty"
    want = [_norm_line(lines[i]) for i in idx]
    keys = [e[0] for e in pool]
    n = len(want)
    runs = [j for j in range(len(keys) - n + 1) if keys[j : j + n] == want]  # contiguous, in order
    if not runs:
        return body, "partial"
    shapes = set()
    for j in runs:
        w = [pool[j + k][1] for k in range(n)]
        shapes.add(tuple(x - min(w) for x in w))  # a shared margin (listing in a list) is not code
    if len(shapes) > 1:  # twins with different nesting: no way to tell which is this block
        return body, "partial"
    if any(pool[j + k][2] for j in runs for k in range(n)) or any(
        lines[i].startswith("\t") for i in idx
    ):
        return body, "tabs"  # Makefile recipes, gofmt: spaces would break them
    got = list(shapes.pop())
    if not any(got):
        return body, "noindent"
    new = list(lines)
    for k, i in enumerate(idx):
        new[i] = " " * got[k] + lines[i].strip()
    new_body = "\n".join(new)
    new_bad = indent_suspect(_parse_part(new_body))
    if new_bad and not indent_suspect(_parse_part(body)):
        return body, "suspect"
    return new_body, ("same" if new_body == body else "fixed") + ("_unparsed" if new_bad else "")


def textlayer_indent(
    final: list[dict[str, Any]], doc: Any, say: Callable[[str], None]
) -> dict[str, int]:
    """Re-indent every code block from the text layer of its page and the next one (a block can
    run over a page break). Sets `_ti` when the text layer gave the indentation, and `_tok_ok` when
    every line matched a text-layer run. Returns the verdict counts."""
    st = dict(
        fixed=0,
        same=0,
        fixed_unparsed=0,
        same_unparsed=0,
        partial=0,
        noindent=0,
        suspect=0,
        tabs=0,
        nomono=0,
        nopage=0,
    )
    cache: dict[int, list[PoolEntry]] = {}
    for d in final:
        b = Block.from_dict(d)
        if b.type != "code" or b.text_layer_indent:  # a reading has the indentation of the page
            continue
        if d.get("abs_page") is None:
            st["nopage"] += 1
            continue
        p = int(d["abs_page"])
        pool = page_mono_lines(doc, p, cache, say) + page_mono_lines(doc, p + 1, cache, say)
        if not pool:
            st["nomono"] += 1
            continue
        # VLM-only tokens: a leading line with no twin can be a VLM typo, never body-font text
        new, verdict = reindent_from_pool(
            b.code_body, pool, skip_leading=not b.raw.get("_hy_code_only")
        )
        if verdict == "empty":
            continue
        st[verdict] += 1
        if verdict in ("fixed", "same", "noindent") or verdict.endswith("_unparsed"):
            b.tokens_vouched = True  # every line matched a contiguous text-layer run
        if verdict in ("fixed", "same"):
            b.code_body = new
            b.text_layer_indent = True
        elif verdict.endswith("_unparsed"):
            b.code_body = new
            b.text_layer_indent = "unparsed"
    return st


SUB_SUP = re.compile(r"</?su[bp]>")  # the pipeline pass writes a raised `_` or `*` as <sup>_</sup>


def _word_key(line: str) -> str:
    """A code line without spaces, but one space stays between two word characters. Backslashes stay:
    in the text layer they are code, not markdown."""
    return re.sub(r"(?<!\w) | (?!\w)", "", " ".join(line.translate(INVISIBLE).split()))


def _is_subsequence(short: str, long: str) -> bool:
    it = iter(long)
    return all(c in it for c in short)


def _code_line_numbers(lines: list[str]) -> list[int]:
    """The indexes of the non-empty lines of a body, without the one fence that MinerU puts around it.
    A fence line inside is a line of the listing (a book about Markdown)."""
    idx = [i for i, ln in enumerate(lines) if ln.strip()]
    if len(idx) > 1 and all(FENCE_LINE.fullmatch(lines[i]) for i in (idx[0], idx[-1])):
        idx = idx[1:-1]
    return idx


def settle_by_text_layer(pipe_body: str, hybrid_body: str, rows: list[Row]) -> str | None:
    """The passes disagree, and one of them is wrong (#192). `rows` = the text-layer lines inside the
    box of the PIPELINE block. When they confirm the hybrid body, return the code: the characters of
    the PDF, with the indentation, blank lines and fence of the hybrid. Else None.

    - Each hybrid line must be a row, in order, and no row is left. Thus the code cannot lose a line
      of this block, or get a line of another one, when the passes split a listing differently.
    - The pipeline body must be the rows with characters missing, because that is its known error (a
      closing quote, a `/`, a `...` prompt), and <sup> tags. When it holds anything else, its box
      does not cover it (a listing that runs over a page break), and the swap would delete code."""
    # callouts go line by line: a circled digit on one line says nothing about `return b` on another
    widths = sorted(w for r in rows if (w := _char_width(Row(*r))))
    width = widths[len(widths) // 2] if widths else 0
    text = strip_listing_numbers("\n".join(join_fragments(f, width) for f in _baselines(rows)))
    want = [
        t
        for ln in text.split("\n")
        if (t := strip_callouts(ln.translate(INVISIBLE).translate(SPACES)).strip())
    ]
    if any(UNKNOWN_GAP in ln for ln in want):  # after the numbers and callouts, whose gaps go too
        return None
    out = hybrid_body.split("\n")
    idx = _code_line_numbers(out)
    if not want or len(want) != len(idx):
        return None
    for i, row in zip(idx, want, strict=True):
        line = strip_callouts(out[i].translate(INVISIBLE).translate(SPACES))
        if _word_key(row) != _word_key(line):
            line = MD_ESCAPE.sub(r"\1", line)
        if _word_key(row) != _word_key(line):
            return None
        out[i] = line[: len(line) - len(line.lstrip())] + row
    pipe = pipe_body.split("\n")
    kept = strip_listing_numbers(
        "\n".join(SUB_SUP.sub("", pipe[i]) for i in _code_line_numbers(pipe))
    )
    lost_only = _is_subsequence(
        "".join(_norm_line(strip_callouts(ln)) for ln in kept.split("\n")),
        "".join(_norm_line(ln) for ln in want),
    )
    return "\n".join(out) if lost_only else None


MIN_KEPT = 0.7  # share of a line's characters that the reading must have, or the line is lost
COMMON_LINE = re.compile(r"\W*(begin|else|end|pass|return)?\W*")  # in most blocks: tells nothing
MAX_ALIGN = 100_000_000  # characters of a body x characters of its reading


def _plain_lines(body: str, numbers: bool = False) -> list[str]:
    """The code lines of a MinerU body as match keys: no spaces, escapes, callouts or line numbers.
    `numbers=True` keeps the numbers: they can be data, such as the index of a printed table."""
    lines = body.split("\n")
    text = "\n".join(SUB_SUP.sub("", lines[i]) for i in _code_line_numbers(lines))
    text = text if numbers else strip_listing_numbers(text)
    return [k for ln in text.split("\n") if (k := _norm_line(ln))]


def _coverage(lines: list[str], shown: str) -> list[float]:
    """For each line (a match key), the share of its characters that `shown` has, in order. A pass makes
    errors, so a line of the page can have a share below 1."""
    text = "".join(lines)
    if len(text) * len(shown) > MAX_ALIGN:  # the time of the comparison grows with the product
        return [0.0] * len(lines)
    have = [False] * len(text)
    pairs = difflib.SequenceMatcher(None, text, shown, autojunk=False)
    for a, _, n in pairs.get_matching_blocks():
        have[a : a + n] = [True] * n
    out, at = [], 0
    for ln in lines:
        out.append(sum(have[at : at + len(ln)]) / len(ln))
        at += len(ln)
    return out


def _without_notes(lines: list[str], notes: list[str]) -> list[str]:
    """The lines of a pass (match keys) without the notes that the reader found in the box."""
    keys = [k for n in notes if (k := _norm_line(n))]
    out = []
    for ln in lines:
        if ln in keys:
            continue
        end = next((k for k in keys if len(k) > 3 and ln.endswith(k)), "")
        out.append(ln[: len(ln) - len(end)])
    return out


def _page_words(blocks: list[Block], code: Block) -> list[str]:
    """The words of each text that the Markdown shows on the page of this code block, except code."""
    out = []
    for o in blocks:
        if o.abs_page != code.abs_page or o.type in DROP:
            continue
        out += [_words(x) for texts in o.attached.values() for x in texts]
        if o.type == "code":
            continue
        parts = [o.text if o.type in ("text", "equation") else "", o.table_body or ""]
        parts += [str(x) for x in (*o.list_items, *o.image_caption, *o.table_caption)]
        parts += [str(x) for x in o.chart_caption]
        out.append(_words(" ".join(p or "" for p in parts)))
    return out


def _words(text: str) -> str:
    return " " + " ".join(re.findall(r"\w+", text)) + " "


def compare_reading(
    pipe_body: str, hybrid_body: str, reading: "Reading", others: Sequence[Block] = ()
) -> str | None:
    """The passes disagree. What does the page say? 'agrees': one pass has the characters of the
    reading. 'alone': no pass has them. None: the reading is not this block. It would lose a line of the
    pipeline pass (a listing over a page break, that MinerU joined), or it has a line that another block
    has too. `others` = the other blocks of the page."""
    lines = [k for ln in reading.lines if (k := _norm_line(ln))]
    want = "".join(lines)
    pipe = _without_notes(_plain_lines(pipe_body), reading.notes)
    if want == "".join(pipe):
        return "agrees"
    if not _is_subsequence("".join(pipe), want) and min(_coverage(pipe, want)) < MIN_KEPT:
        return None
    if _is_subsequence(want, "".join(pipe)):
        extra = []
    else:
        shares = _coverage(lines, "".join(pipe))
        extra = [ln for ln, share in zip(reading.lines_of_code, shares, strict=True) if share < 0.5]
    for o in others:
        if o.type == "code":
            have = _plain_lines(o.code_body)
            if any((k := _norm_line(ln)) in have and not COMMON_LINE.fullmatch(k) for ln in extra):
                return None
        elif o.type not in DROP:
            words = _words(" ".join([o.text or "", *map(str, o.list_items)]))
            if any(len(_words(ln)) > 8 and _words(ln) in words for ln in extra):
                return None
    vlm = _without_notes(_plain_lines(hybrid_body), reading.notes)
    return "agrees" if want == "".join(vlm) else "alone"


def _fenced_as(lines: list[str], body: str, tag: str = "") -> str:
    """The lines of a reading with the fence and the language of a MinerU body, else with `tag`. A
    reading that shows a fence of its own gets one too, or that fence looks like the one of MinerU."""
    from ..phase5.fences import fence_for  # lazy: keep phase 5 off this path

    text = "\n".join(lines)
    old = body.strip().split("\n")
    fenced = len(old) > 1 and all(FENCE_LINE.fullmatch(ln) for ln in (old[0], old[-1]))
    info = old[0].strip().lstrip("`") if fenced else ""
    if not info and (tag or not fenced) and not text.lstrip().startswith("```"):
        return text  # render() adds the fence with the tag
    fence = fence_for(text)
    return f"{fence}{info or tag}\n{text}\n{fence}"


CIRCLED_DATA = re.compile(
    CALLOUT.pattern + r"[^\s" + CALLOUT.pattern[1:]
)  # in a string: not a marker


def lay_out(today: str, passes: Sequence[str], reading: "Reading", tag: str = "") -> str | None:
    """The body `today` as the page shows it: the spaces, the blank lines and the indentation of the
    reading. None when the reading is not the same code, so that `today` stays:

    - A pass must have exactly the characters of the reading. When both passes agree and the reading
      differs, the reading has a caption or a callout letter in it, and the passes are right.
    - Each line must be the same line of `today`. Only a backslash can differ, because MinerU adds some
      and the VLM loses some. The VLM also joins a line that the page wraps, and the line that the page
      shows is not valid code when the wrap cuts a name or a string.
    - Python that parses must parse after."""
    want = "".join(_norm_line(ln) for ln in reading.lines)
    if all(want != "".join(_plain_lines(p, numbers=n)) for p in passes for n in (False, True)):
        return None
    out = today.split("\n")
    idx = _code_line_numbers(out)
    code = reading.lines_of_code

    def bare(line: str) -> str:
        return _norm_line(SUB_SUP.sub("", line)).replace("\\", "")

    if [bare(out[i]) for i in idx] != [bare(ln) for ln in code] or CIRCLED_DATA.search(today):
        return None
    if "\t" not in today:
        fenced = len(idx) < sum(1 for ln in out if ln.strip())
        page = _fenced_as(reading.lines, today, "" if fenced else tag)
        broken = indent_suspect(_parse_part("\n".join(reading.lines)))
        return None if broken and not indent_suspect(_parse_part(today)) else page
    # a tab can be the code (a Makefile), and the text layer does not have it: only characters change
    for i, ln in zip(idx, code, strict=True):
        indent = out[i][: len(out[i]) - len(out[i].lstrip())]
        if "\t" not in out[i].strip():
            out[i] = indent + ln.strip()
    return "\n".join(out)


def _note_blocks(code: Block, notes: list[str], blocks: list[Block]) -> list[dict[str, Any]]:
    """A text block for each caption or margin note that was inside a code box, unless the Markdown has
    it already in another block of the page."""
    shown = _page_words(blocks, code)
    return [
        {
            "type": "text",
            "text": note,
            "bbox": code.bbox,
            "abs_page": code.abs_page,
            "_imgdir": code.imgdir,
            "_src": "base",
        }
        for note in notes
        if not re.fullmatch(r"[A-Za-z]", note)  # the letter of a callout
        and not any(_words(note) in words for words in shown)
    ]


def _text_of(b: dict[str, Any], text: str) -> dict[str, Any]:
    """A text block for a text that was attached to `b`, when `b` itself goes."""
    keep: dict[str, Any] = {k: b[k] for k in ("bbox", "abs_page", "page_idx", "_imgdir") if k in b}
    return {"type": "text", "text": text, **keep}


def _drop_repeated_text(final: list[dict[str, Any]]) -> None:
    """Remove each attached caption or sentence that the Markdown shows in another place of the page. The
    two passes do not attach the same texts, so one can have as a paragraph what the other attaches."""

    def key(text: Any) -> str:
        return re.sub(r"\W+", "", str(text or ""))

    shown: dict[Any, set[str]] = defaultdict(set)
    for d in final:
        for text in (d.get("text"), *Block.from_dict(d).list_items):
            shown[d.get("abs_page")].add(key(text))
    for d in final:
        here = shown[d.get("abs_page")]
        for field_, texts in Block.from_dict(d).attached.items():
            kept = []
            for x in texts:
                k = key(x)
                # a caption can be a part of a longer text; any other text must be the same
                part = NUMBERED_CAPTION.match(x) and any(k in s for s in here)
                if k and k not in here and not part:
                    kept.append(x)
                    here.add(k)
            if len(kept) < len(texts):
                d[field_] = kept


def merge(
    base: list[dict[str, Any]],
    hybrid: list[dict[str, Any]],
    wm: set[str],
    tiny_px2: int = 2500,
    lines_at: LinesAt | None = None,
    read_code: "ReadCode | None" = None,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    base_blocks = [Block.from_dict(b) for b in base]
    hybrid_blocks = [Block.from_dict(h) for h in hybrid]
    hy: dict[str, dict[int, list[Block]]] = {
        "table": {},
        "image": {},
        "equation": {},
        "chart": {},
        "code": {},
    }  # type -> {page: [blocks]}
    for h in hybrid_blocks:
        t = h.type
        if t == "table":
            hy["table"].setdefault(h.abs_page, []).append(h)
        elif t == "image" and "mermaid" in h.content:
            hy["image"].setdefault(h.abs_page, []).append(h)
        elif t == "equation" and h.text:
            hy["equation"].setdefault(h.abs_page, []).append(h)
        elif t == "chart" and h.content.strip():
            hy["chart"].setdefault(h.abs_page, []).append(h)
        elif t == "code" and h.code_body:
            hy["code"].setdefault(h.abs_page, []).append(h)

    def best(cands: list[Block], b: Block, contain_ok: bool = False) -> Block | None:
        m = max(cands, key=lambda h: iou(b.bbox, h.bbox), default=None)
        if m and iou(b.bbox, m.bbox) > 0.3:
            return m
        if contain_ok and cands:  # fallback: near-full containment, not just IoU
            m2 = max(cands, key=lambda h: overlap_coef(b.bbox, h.bbox), default=None)
            if m2 and overlap_coef(b.bbox, m2.bbox) > 0.8:
                return m2
        return None

    final: list[dict[str, Any]] = []
    st: dict[str, int] = dict(
        table_swapped=0,
        table_kept=0,
        mermaid_attached=0,
        images=0,
        eq_swapped=0,
        eq_kept=0,
        chart_enriched=0,
        charts=0,
        noise_dropped=0,
        code_verified=0,
        code_flagged=0,
        code_hybrid_vouched=0,
        code_pipeline_only=0,
        code_indent_flagged=0,
        code_textlayer=0,
        code_hybrid_only=0,
        code_read=0,
        code_read_alone=0,
        code_laid_out=0,
    )
    for b in base_blocks:
        t = b.type
        if t in DROP:
            continue
        bt = b.text
        if isinstance(bt, str) and bt.strip() in wm:
            st["noise_dropped"] += 1
            continue  # per-page watermark (auto-detected)
        source, b = b, b.copy()
        b.src = "base"  # _imgdir already set per-pass in run_mineru
        if t == "table":
            m = best(hy["table"].get(b.abs_page, []), b)
            if m:
                b.table_body = m.raw.get("table_body", b.table_body)
                st["table_swapped"] += 1
            else:
                st["table_kept"] += 1
        elif t == "equation":
            m = best(hy["equation"].get(b.abs_page, []), b)  # hybrid LaTeX is cleaner
            if m:
                b.text = m.raw["text"]
                st["eq_swapped"] += 1
            else:
                st["eq_kept"] += 1
        elif t == "code":
            # base `b` = pipeline block (text-layer tokens, some can be lost); `m` = hybrid match
            # (correct indentation, some tokens can be invented).
            tl_code = bool(
                b.raw.get("_tl_code")
            )  # body from the PDF text layer (relabel_from_hybrid)
            if tl_code and _indent_trusted(b.code_body):
                b.code_path = "textlayer"  # tokens AND indentation from the text layer: keep as is
                st["code_textlayer"] += 1
                final.append(b.to_dict())
                continue
            if b.raw.get("_hy_code_only"):
                b.code_path = "hybrid_only"  # no text layer to check against; render() warns
                st["code_hybrid_only"] += 1
                final.append(b.to_dict())
                continue
            m = best(hy["code"].get(b.abs_page, []), b, contain_ok=True)
            reading = read_code(b.abs_page, b.bbox) if read_code and b.bbox else None
            passes = [b.code_body]
            if m:
                hy_body = m.code_body
                pi_body = b.code_body
                if tl_code:  # relabel already chose the language; never the HTML-wrapped body
                    hy_body = strip_algorithm_html(hy_body)
                else:
                    b.sub_type = m.raw.get("sub_type", b.raw.get("sub_type"))
                passes.append(hy_body)
                if norm_code(pi_body) == norm_code(hy_body):
                    b.code_body = hy_body
                    b.code_path = "verified"
                    st["code_verified"] += 1  # agree -> hybrid (keeps indentation)
                elif (
                    lines_at
                    and not tl_code
                    and b.bbox
                    and (
                        settled := settle_by_text_layer(
                            pi_body, hy_body, lines_at(b.abs_page, b.bbox)
                        )
                    )
                ):
                    b.code_body = settled  # the PDF says that the pipeline pass is the wrong one
                    b.code_path = "hybrid_vouched"
                    b.tokens_vouched = True
                    st["code_hybrid_vouched"] += 1
                else:
                    # the text layer does not settle it -> pipeline tokens win: the VLM invents
                    # characters (_->.), the pipeline pass only drops them
                    disp, reindented = transplant_indent(hy_body, pi_body)
                    says = None
                    if reading and not tl_code and "\t" not in disp:
                        others = [
                            o for o in base_blocks if o.abs_page == b.abs_page and o is not source
                        ]
                        says = compare_reading(pi_body, hy_body, reading, others)
                    if reading and says:
                        b.code_body = _fenced_as(reading.lines, hy_body, b.sub_type)
                        b.code_path = "textlayer"
                        b.code_flag = says == "alone"  # render() warns: no pass confirms the code
                        b.tokens_vouched = True
                        broken = indent_suspect(b.code_body)
                        b.text_layer_indent = "unparsed" if broken else True
                        st["code_read_alone" if b.code_flag else "code_read"] += 1
                        final.append(b.to_dict())
                        final += _note_blocks(b, reading.notes, base_blocks)
                        continue
                    b.code_body = disp
                    b.code_flag = True
                    b.reindented = reindented
                    b.code_path = "flagged"
                    st["code_flagged"] += 1
            elif tl_code:  # a flat text-layer body, already cleaned: a second strip could eat code
                b.code_path = "textlayer"
                st["code_textlayer"] += 1
            else:  # no hybrid on this page: pipeline only, strip noise
                b.code_body = strip_callouts(strip_listing_numbers(b.code_body))
                b.code_path = "pipeline_only"
                st["code_pipeline_only"] += 1
            page = None
            if reading and not b.code_flag:
                page = lay_out(b.code_body, passes, reading, b.sub_type)
            if reading and page:
                b.code_body = page
                b.tokens_vouched = True
                if "\t" not in page:  # else the indentation is still that of the pass
                    b.text_layer_indent = True
                    st["code_laid_out"] += 1
            by_vlm = b.code_path in ("verified", "hybrid_vouched") and not b.text_layer_indent
            if by_vlm and indent_suspect(b.code_body):
                b.indent_flag = True  # no reliable auto-repair -> flag only
                st["code_indent_flagged"] += 1
            if reading and page:  # a caption that the pipeline pass had in the code
                had = "".join(_plain_lines(passes[0]))
                notes = [n for n in reading.notes if _norm_line(n) in had]
                final.append(b.to_dict())
                final += _note_blocks(b, notes, base_blocks)
                continue
        elif t == "chart":
            m = best(hy["chart"].get(b.abs_page, []), b)  # hybrid transcribes chart data
            if m:
                b.content = m.content
                st["chart_enriched"] += 1
            st["charts"] += 1
        elif t == "image":
            bb = b.bbox
            area = (bb[2] - bb[0]) * (bb[3] - bb[1]) if bb else 0
            cap = b.image_caption
            if not any(cap) and area < tiny_px2:  # caption-less tiny image = decorative noise
                st["noise_dropped"] += 1
                final += [_text_of(b.raw, x) for v in b.attached.values() for x in v]
                continue
            m = best(hy["image"].get(b.abs_page, []), b)
            if m:
                b.content = m.content
                st["mermaid_attached"] += 1
            st["images"] += 1
        final.append(b.to_dict())
    _drop_repeated_text(final)
    return final, st


# ---------- chapter normalization from the PDF's own ToC ----------


def _norm_title(s: str | None) -> str:
    """Normal form for matching a ToC title against a rendered heading: case/punct-insensitive,
    ignoring a leading 'Chapter N:'/'Appendix A.'/'Part I' prefix (books often print the bare
    title on the chapter page while the ToC carries the prefixed form)."""
    s = re.sub(r"^(chapter|appendix|part)\s+[\divxlc]+\s*[:.\-]?\s*", "", (s or "").strip().lower())
    return re.sub(r"[^a-z0-9]+", "", s)


# A chapter-like bookmark: a chapter number that is not a section number, after a chapter word
# ('Chapter 3', 'Ch. 1', 'Lecture 4', 'Day 2', 'Module 1', 'Kapitel 5'; up to 3 digits) or bare (1 or
# 2 digits), and then a space, '.', ':', ',', ')', a dash or the end. A short book label with no
# digit can come before the chapter word ('NNFS Chapter 2 - ...', never 'A.1 Chapter 2'). Matches
# '2 Drawing ...', 'Chapter 3. Case ...'. Never '1.1 ...', 'A.1 ...', 'Part 1 ...', 'Figure 1 ...',
# 'Step 1 ...', 'Python 3 basics', '3D Graphics', '1st steps', '12a ...' or '100 Days'. Part, Unit,
# Book, Volume and Section are container words, never chapter words.
_DASHES = chr(0x2013) + chr(0x2014)  # en dash, em dash
_CHAPTER_WORDS = (
    "chapter|chap|ch|lecture|lesson|day|week|module|session|kapitel|chapitre|capitulo|cap"
    + chr(0xED)
    + "tulo"
)
CHAPTER_LIKE = re.compile(
    r"^\s*(?:(?:[^\s\d]{1,16}\s+)?(?:" + _CHAPTER_WORDS + r")\.?\s*(?P<w>\d{1,3})"
    r"|(?P<b>\d{1,2}))(?=[\s.:,)\-" + _DASHES + r"]|$)(?!\.\d)",
    re.I,
)


def _chapter_no(m: re.Match[str]) -> int:
    """The chapter number of a CHAPTER_LIKE match: after a chapter word, or bare."""
    return int(m.group("w") or m.group("b"))


# A bare chapter number before a bookmark title: '2 Drawing with 2D vectors'. Never '1.2 Foo' and
# never '2001: A Space Odyssey'.
BARE_NUMBER = re.compile(r"^\s*\d{1,3}\s+(?=\S)")


def toc_chapters(doc: Any) -> list[tuple[str, int]]:
    """Chapter bookmarks as (title, 0-based page): every level-1 entry, and the chapter-like
    level-2 entries under a level-1 CONTAINER. A container is a Part, whatever its name ('Part 1
    ...', 'Part One', 'I. Foundations', 'Unit 1 ...'): a level-1 entry that is not chapter-like
    itself, with at least two chapter-like level-2 children whose numbers are all higher than the
    last chapter number so far, or that all carry a chapter word when an earlier Part already held
    chapters ('Chapter 1 ...' under 'Part 2' when each Part starts again at 1; never 'Chapter 1, ...'
    answers in the appendix of a book whose chapters are level 1). The last chapter number goes up
    with each accepted child, and with each chapter-like level-1 entry whose number is the next one
    in the sequence (a book can start at chapter 0 or 1; a title such as '40 Algorithms ...' does
    not move it). Thus children numbered from 1 under 'Exercises' after chapter 10 are sections, and
    a chapter's children are never chapters. Without this, a whole Part became one chapter file.
    Sections ('1.1 ...') under a chapter and Part intros ('Part II overview') are never added.

    Drops destination-less bookmarks: get_toc() returns page=-1 for them, and the -1-1=-2 that
    results would slip past the page-match window and inject/promote a synthetic H1 at the document
    top, corrupting the chapter split."""
    toc = doc.get_toc()
    out: list[tuple[str, int]] = []
    last = -1  # the last chapter number of the sequence so far: -1 before the first chapter
    in_parts = False  # an earlier Part held chapters
    for i, (lvl, title, page) in enumerate(toc):
        if lvl != 1:
            continue
        if page >= 1:
            out.append((title, page - 1))
        own = CHAPTER_LIKE.match(title)
        if own:  # a chapter: never a container
            n = _chapter_no(own)
            if n == last + 1 or (last == -1 and n == 1):
                last = n
            continue
        kids: list[tuple[str, int]] = []
        nums: list[int] = []
        worded = True  # every chapter-like child carries a chapter word
        for lvl2, t2, p2 in toc[i + 1 :]:
            if lvl2 == 1:
                break
            km = CHAPTER_LIKE.match(t2)
            if lvl2 == 2 and km:
                nums.append(_chapter_no(km))
                worded = worded and bool(km.group("w"))
                if p2 >= 1:
                    kids.append((t2, p2 - 1))
        if len(nums) >= 2 and (all(n > last for n in nums) or (worded and in_parts)):
            out.extend(kids)
            last, in_parts = max(nums), True
    return out


def normalize_chapters_from_toc(
    final: list[dict[str, Any]], toc_ch: list[tuple[str, int]]
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Fix heading levels using the PDF's own table of contents (the chapter bookmarks from
    toc_chapters: level 1, and the chapters nested under Parts) — the ground truth for chapter
    boundaries. Layout models mistag chapter headings (real chapters come out
    H2 or plain text; section headings get promoted to H1), which breaks any downstream
    H1-boundary chapter split.

    For each chapter entry (title, 0-based page):
      - a text block near that page whose title matches -> promoted to level 1 and given the
        canonical ToC title (stable, prefixed filenames downstream). A bookmark with a bare chapter
        number ('2 Drawing ...') also matches the bare title ('Drawing ...'), but only on the
        entry's own page or the next: 'Introduction' must not match the end of the preface;
      - no matching block, but the page produced text -> a synthetic level-1 heading is inserted
        (the layout model dropped the heading entirely);
      - a bare cover/image page with no text -> skipped.
    Evidence gate: only when >=3 entries matched are the remaining unmatched level-1 text blocks
    demoted to level 2 (kills spurious H1s) — a garbage/missing ToC changes nothing.
    Returns (final, stats)."""
    matched_ids: set[int] = set()
    matched = 0
    inserts: list[tuple[int, dict[str, Any]]] = []
    for title, page in toc_ch:
        want = _norm_title(title)
        if not want:
            continue
        bare = _norm_title(BARE_NUMBER.sub("", title))  # bookmark '2 Drawing', page '## Drawing'
        hit: dict[str, Any] | None = None
        for b in final:
            if id(b) in matched_ids or b.get("type") != "text":
                continue
            ap = int(b.get("abs_page", -99))
            if page - 1 <= ap <= page + 2 and _norm_title(b.get("text")) == want:
                hit = b
                break
        if hit is None and bare and bare != want:  # fallback only, and only on its own pages
            for b in final:
                if id(b) in matched_ids or b.get("type") != "text":
                    continue
                ap = int(b.get("abs_page", -99))
                if page <= ap <= page + 1 and _norm_title(b.get("text")) == bare:
                    hit = b
                    break
        if hit is not None:
            hit["text_level"] = 1
            hit["text"] = title.strip()
            matched_ids.add(id(hit))
            matched += 1
        else:
            has_text = any(
                b.get("type") == "text" and int(b.get("abs_page", -99)) == page for b in final
            )
            idx = next(
                (i for i, b in enumerate(final) if int(b.get("abs_page", -99)) >= page), None
            )
            if has_text and idx is not None:
                inserts.append(
                    (
                        idx,
                        {
                            "type": "text",
                            "text": title.strip(),
                            "text_level": 1,
                            "abs_page": page,
                            "_src": "toc",
                            "_imgdir": "",
                        },
                    )
                )
    for idx, blk in sorted(inserts, key=lambda x: -x[0]):
        final.insert(idx, blk)
    if matched >= 3:
        for b in final:
            if (
                b.get("type") == "text"
                and b.get("text_level") == 1
                and id(b) not in matched_ids
                and b.get("_src") != "toc"
            ):
                b["text_level"] = 2
    return final, {"toc_matched": matched, "toc_inserted": len(inserts)}


# ---------- render ----------


def scrub_watermarks(md: str, wm: set[str]) -> str:
    """Remove each watermark from `md` without changing code (#151).

    In prose, the watermark can be part of a longer line (a caption, merged text), so each one is
    replaced with a space, as before. A code block is the byte-exact pipeline text, so inside it
    only a WHOLE line that is a watermark goes: MinerU can pull a page footer into a listing that
    crosses a page break, and that footer can hold the buyer's name. A watermark inside a longer
    code line is never changed. The fence lexer is the one phase 5 uses, so the scrub and the
    later steps agree on where code is.
    """
    if not wm:
        return md
    from ..phase5.fences import blocks as fence_blocks  # lazy: keep phase 5 off the convert path

    out: list[str] = []
    pos = 0
    for blk in fence_blocks(md):
        prose = md[pos : blk.offset]
        for w in wm:
            prose = prose.replace(w, " ")
        kept = [ln for ln in blk.body.split("\n") if ln.strip() not in wm]
        body = "\n".join(kept)
        out += [prose, blk.raw if body == blk.body else blk.rebuild(body=body)]
        pos = blk.offset + len(blk.raw)
    tail = md[pos:]
    for w in wm:
        tail = tail.replace(w, " ")
    out.append(tail)
    return "".join(out)


def render(b: Block) -> str:
    """The Markdown of one block, with the captions and the sentences that MinerU attached to it."""
    return "\n\n".join(x for x in (*b.text_above, _render_body(b), *b.text_below) if x)


def _render_body(b: Block) -> str:
    t = b.type
    if t == "text":
        lvl = b.text_level
        return ("#" * int(lvl) + " " if lvl else "") + (b.text or "")
    if t == "code":
        body = b.code_body
        flag = ""
        ti = b.text_layer_indent
        if b.raw.get("_hy_code_only") and not b.tokens_vouched:  # nothing in the PDF vouched
            flag = "<!-- code-verify: code from the hybrid VLM only (no monospace text layer to check the tokens); verify manually. -->\n"
        elif b.code_flag and b.code_path == "textlayer":
            flag = "<!-- code-verify: code read from the PDF text layer; neither MinerU pass agrees with it"
            flag += "; still fails a Python parse check. -->\n" if ti == "unparsed" else ". -->\n"
        elif b.code_flag:  # divergence: displayed body is now the pipeline (correct) tokens
            if ti == "unparsed":
                how = "indented from the PDF text layer (still fails a Python parse check; verify manually)"
            elif ti:
                how = "indented from the PDF text layer"
            else:
                how = (
                    "re-indented from hybrid"
                    if b.reindented
                    else "verbatim (indentation approximate)"
                )
            flag = f"<!-- code-verify: hybrid VLM diverged from text layer; showing pipeline tokens {how}. -->\n"
        elif ti == "unparsed":  # text-layer indent applied, the block still does not parse
            flag = "<!-- code-verify: indented from the PDF text layer; still fails a Python parse check; verify manually. -->\n"
        elif b.indent_flag and ti is not True:
            # tokens matched, but the hybrid indentation looks broken (ast-parse failed); the text
            # layer settles it when it can
            flag = "<!-- code-verify: hybrid indentation may be broken (failed a Python indent sanity check); verify manually. -->\n"
        elif b.code_path == "hybrid_vouched" and not ti and re.search(r"^[ \t]+\S", body, re.M):
            flag = "<!-- code-verify: code confirmed by the PDF text layer; indentation from the hybrid VLM only. -->\n"
        from ..phase5.fences import blocks as fence_blocks  # lazy: keep phase 5 off this path
        from ..phase5.fences import fence_for

        # MinerU already fenced it (with a language): keep it only if the body is exactly one
        # closed block. A body that only STARTS with a fence (Markdown about Markdown) is wrapped.
        if body.lstrip().startswith("```"):
            found = list(fence_blocks(body.strip()))
            if len(found) == 1 and found[0].raw == body.strip():
                return flag + body
        fence = fence_for(body)  # a body with its own ``` line must not end the block (#153)
        return flag + f"{fence}{b.sub_type}\n{body}\n{fence}"
    if t == "list":
        return "\n".join("- " + str(x) for x in b.list_items)
    if t == "equation":
        return b.text or ""  # already $$...$$ LaTeX
    if t == "chart":
        cap = " ".join(b.chart_caption)
        out = f"![]({b.img_path or ''})" + (f"\n\n*{cap}*" if cap else "")
        c = b.content
        if c and c.strip():
            out += f"\n\n<details><summary>chart data</summary>\n\n{c}\n\n</details>"
        return out
    if t == "table":
        cap = " ".join(b.table_caption)
        return (b.table_body or "") + (f"\n\n*{cap}*" if cap else "")
    if t == "image":
        cap = " ".join(b.image_caption)
        out = f"![]({b.img_path or ''})" + (f"\n\n*{cap}*" if cap else "")
        c = b.content
        if c and "mermaid" in c:
            out += f"\n\n<details><summary>diagram (mermaid)</summary>\n\n{c}\n\n</details>"
        return out
    return ""


def _in_folder(path: str, folder: str) -> bool:
    """Is `path` inside `folder` after every symlink and `..` is resolved?"""
    try:
        return os.path.realpath(path).startswith(os.path.join(os.path.realpath(folder), ""))
    except ValueError:  # a NUL character in the path
        return False


def collect_images(
    final: list[dict[str, Any]], outdir: str, say: Callable[[str], None] = print
) -> None:
    """Copy the image of each block into `<outdir>/images` and point the block at the copy.

    `img_path` comes from the converter's JSON, and in cloud mode a server writes that JSON. An
    absolute path or a `../` could name any file of the user, so only a file inside the folder of
    the pass is copied. Any other path is reported and removed from the block, because it must
    not become a link."""
    imgdir = os.path.join(outdir, "images")
    os.makedirs(imgdir, exist_ok=True)
    for b in final:
        ip = b.get("img_path")
        if not ip:
            continue
        src = os.path.join(b["_imgdir"], ip)
        if not _in_folder(src, b["_imgdir"]):
            why = "its path is outside the folder of the pass"
        elif not os.path.isfile(src):
            why = "its path is not a file"
        else:
            shutil.copy(src, os.path.join(imgdir, os.path.basename(ip)))
            b["img_path"] = "images/" + os.path.basename(ip)
            continue
        b["img_path"] = ""
        # ASCII only: the path is untrusted text. A terminal must not run its control characters,
        # and a stdout that cannot encode a character must not end the conversion.
        say(f"warning: image skipped, {why}: {ip[:200]!a}")


# ---------- entry point ----------


class CoverageError(RuntimeError):
    pass


def convert_book(
    pdf_path: str,
    slug: str,
    out_root: str,
    *,
    start: int | None = None,
    end: int | None = None,
    timeout: int | None = None,
    cfg: Any = None,
) -> tuple[bool, str]:
    """Convert one book. Returns (ok, log_text). Resumable: completed MinerU passes are cached
    under the output dir (`.done` sentinels) and skipped on re-run.

    Raises InvalidSlugError, before any work, for a slug that is not one safe folder name."""
    import pymupdf

    from ..config import load_config

    check_slug(slug, "slug")  # before any folder is made under out_root
    cfg = cfg or load_config()

    lines: list[str] = []

    def say(msg: str) -> None:
        print(msg)
        lines.append(str(msg))

    cache: PassCache | None = None
    mineru_bin = ""

    said_notes = False

    def say_notes() -> None:  # old passes, mixed MinerU versions: also when a pass failed, once
        nonlocal said_notes
        if cache and not said_notes:
            said_notes = True
            for note in cache.notes():
                say(note)

    try:
        try:
            mineru_bin = cfg.mineru.resolve_binary()
        except FileNotFoundError:
            mineru_bin = ""  # a cached pass needs no MinerU; a pass that must run says so
        env = _mineru_env()
        clean_cwd = _clean_cwd(cfg.convert.workdir)
        # the key of every pass of this book (#145): hashed once, before the PDF is opened, so an
        # unreadable PDF stops the book here with its reason and no cached pass is touched
        try:
            cache = PassCache(sha256_file(pdf_path))
        except OSError as e:
            raise PassFailed(f"cannot read PDF '{pdf_path}': {e}") from e
        start = start or 0
        if end is None:
            with pymupdf.open(pdf_path) as doc:
                end = doc.page_count - 1
        work = os.path.join(os.path.expanduser(out_root), slug)
        os.makedirs(work, exist_ok=True)
        bookmeta.clear_sidecars(work)  # never leave an earlier run's sidecars beside the new md

        say("pipeline pass (skeleton, chunked):")
        base, _ = run_pipeline_chunks(
            mineru_bin,
            pdf_path,
            start,
            end,
            work,
            clean_cwd,
            env,
            seg=cfg.convert.seg,
            timeout=timeout,
            cache=cache,
            say=say,
        )
        total = end - start + 1

        # coverage gate: no page with real text may be silently dropped (hard-stop, zero-fail scrape)
        gaps = coverage_gaps(pdf_path, start, end, base)
        covered = len({b.get("abs_page") for b in base})
        say(f"coverage: {covered}/{total} pages produced blocks; text-bearing gaps={len(gaps)}")
        if gaps:
            raise CoverageError(
                f"FAILED coverage: {len(gaps)} text-bearing page(s) produced no blocks: {gaps} — "
                f"these were dropped by the pipeline scrape; investigate before trusting output."
            )

        # rich pages = where pipeline detected content needing the VLM. Derived from pipeline
        # output (not pymupdf) so CODE pages are included — pipeline mangles code indentation.
        rich = sorted({b["abs_page"] for b in base if b.get("type") in RICH_TYPES})
        runs = cap_runs(group_runs(rich, cfg.convert.gap), cfg.convert.maxrun)
        say(
            f"[{slug}] pages {start}-{end} ({total}); rich={len(rich)} "
            f"({100 * len(rich) // total if total else 0}%); hybrid runs={len(runs)}"
        )

        hybrid: list[dict[str, Any]] = []
        # Hybrid backend: local GPU (hybrid-engine) by default, or offload the VLM pass to a remote
        # OpenAI-compatible MinerU server (hybrid-http-client -u URL) when a URL is configured. The
        # layout runs client-side; only the VLM inference is remote, so --effort (image-analysis /
        # Mermaid / chart transcription) is preserved. Pipeline always stays local.
        # See docs/how-to/offload-hybrid-to-a-server.md.
        hy_url = (cfg.mineru.hybrid_server_url or "").strip()
        hy_shown = _server_origin(hy_url) or "<url>"
        if hy_url:
            hy_backend = "hybrid-http-client"
            hy_extra = ["--effort", cfg.mineru.effort, "-u", hy_url]
            say(f"hybrid pass offloaded to remote MinerU server: {hy_shown}")
        else:
            hy_backend = "hybrid-engine"
            hy_extra = ["--effort", cfg.mineru.effort]
        for i, (ra, rb) in enumerate(runs):
            say(f"hybrid pass {i + 1}/{len(runs)} pages {ra}-{rb}:")
            try:
                hb, _ = run_mineru(
                    mineru_bin,
                    pdf_path,
                    ra,
                    rb,
                    hy_backend,
                    hy_extra,
                    f"{work}/hy_{ra}_{rb}",
                    clean_cwd,
                    env,
                    label=f"hybrid {ra}-{rb}",
                    timeout=timeout,
                    cache=cache,
                    say=say,
                )
            except MinerUFailed as e:  # a local cause, such as a full disk, is not a server problem
                if not hy_url:
                    raise
                # Fail fast, loud: never fall back to local hybrid (assumes the GPU we offloaded
                # away) or pipeline-only (loses tables/diagrams/Mermaid). Cached passes resume.
                raise MinerUFailed(
                    f"{e}\nhybrid pass was offloaded to server '{hy_shown}' (pages {ra}-{rb}); it must "
                    f"be reachable and serving an OpenAI-compatible MinerU endpoint. Not falling back "
                    f"to local hybrid or pipeline-only. Fix the server and re-run — completed passes "
                    f"are cached and resume."
                ) from e
            hybrid += hb  # only table/mermaid/latex/chart/code-indent used
        say_notes()  # old passes with no key, mixed MinerU versions (#145)

        wm = detect_watermarks(base, total)
        if wm:
            say(f"watermark(s) auto-detected: {[w[:50] for w in wm]}")
        with pymupdf.open(pdf_path) as doc:
            from .code_reader import code_reader  # it uses this module

            lines_at = text_layer_lines(doc, say)
            base, relabel_stats = relabel_from_hybrid(base, hybrid, lines_at)
            say(f"layout relabel: {relabel_stats}")
            final, stats = merge(
                base,
                hybrid,
                wm,
                tiny_px2=cfg.convert.tiny_px2,
                lines_at=lines_at,
                read_code=code_reader(doc, say),
            )
            say(f"text-layer indent: {textlayer_indent(final, doc, say)}")
            say(f"U+FFFD repair: {repair_fffd(final, lines_at)}")
            mark_unreadable(final, doc, say)
            toc_ch = toc_chapters(doc)
        if toc_ch:
            final, toc_stats = normalize_chapters_from_toc(final, toc_ch)
            say(f"chapter normalize from ToC: {toc_stats}")
        collect_images(final, work, say)
        md = "\n\n".join(render(Block.from_dict(b)) for b in final)
        md = scrub_watermarks(
            md, watermark_forms(wm)
        )  # embedded in captions/merged text; never in code (#151)
        with open(f"{work}/{slug}.md", "w", encoding="utf-8") as f:
            f.write(md)
        with open(f"{work}/blocks.json", "w", encoding="utf-8") as f:
            json.dump(final, f, indent=1, default=str)
        bookmeta.write_for_pdf(pdf_path, work, say)
        say(f"graft stats: {stats}")
        say(f"final types: {dict(Counter(b['type'] for b in final))}")
        say(f"wrote {work}/{slug}.md ({len(md)} chars)")
        return True, "\n".join(lines)
    except Stopped as e:  # SIGTERM or SIGHUP during a pass: say so; cli.main sets the exit code
        # after a SIGHUP the terminal can be gone: a write then fails with EIO, and that error
        # must not take the place of the stop
        with contextlib.suppress(OSError):
            say_notes()
            say(f"FAILED: stopped by {e} during a MinerU pass (MinerU was stopped too)")
        raise
    except UnsupportedMinerU as e:
        say_notes()
        fix = mineru_cli.fix(bool(cfg.mineru.hybrid_server_url))
        say(f"FAILED: {mineru_bin}: {e.why}. Install: {fix}")
        return False, "\n".join(lines)
    except (PassFailed, CoverageError, FileNotFoundError) as e:
        say_notes()
        say(f"FAILED: {e}")
        return False, "\n".join(lines)
