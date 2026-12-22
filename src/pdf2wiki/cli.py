# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""pdf2wiki command-line interface.

Convention: every mutating command is DRY-RUN by default and requires --apply to write
(exceptions: convert and qa, whose whole purpose is producing new artifacts in their own
output directories — they never modify existing files in place).
"""

import argparse
import contextlib
import json
import os
import shutil
import signal
import sys
import tempfile
from typing import Any, TextIO, cast

from . import __version__
from .config import LINK_STYLES, Config, ConfigError, load_config_report
from .executor import InvalidHostError
from .plaintext import plain_lines
from .slug import InvalidSlugError, check_slug
from .stop import Stopped, die_by


class _StdoutSurvivesItsReader:
    """A stdout that keeps the command alive after its reader has gone.

    `pdf2wiki batch | head` closes the pipe after a few lines, and every later `print` raises
    `BrokenPipeError`. Measured before this guard: `run_batch` stopped at the per-book header, no
    manifest was written, and every book that had converted was converted again on the next run.
    A closed pipe is not a book's failure, so it must not end the batch.

    One guard at the boundary, not a `try` at each print: there are several prints and a new one
    is one edit away. On the first broken write this object (1) marks stdout lost, (2) points the
    real file descriptor at the null device, so the interpreter's own flush at exit and any child
    process that inherits fd 1 cannot raise the same error again, and (3) says so once on stderr.
    Every later write is swallowed and the command runs to its end with its real exit code.

    ⚠ Not a subclass of ``io.TextIOBase``: that base defines ``encoding``, ``fileno``, ``isatty``,
    ``writable`` and ``closed`` itself, so ``__getattr__`` never reached the real stream and
    ``sys.stdout`` lied about itself (``encoding`` None, ``fileno()`` raising). A plain class
    delegates everything it does not override.
    """

    def __init__(self, inner: TextIO) -> None:
        self.inner = inner
        self.lost = False

    def write(self, s: str) -> int:
        if not self.lost:
            try:
                self.inner.write(plain_lines(s))  # as _PlainStderr
                return len(s)
            except BrokenPipeError:
                self._lose()
        return len(s)

    def flush(self) -> None:
        if self.lost:
            return
        try:
            self.inner.flush()
        except BrokenPipeError:
            self._lose()

    def _lose(self) -> None:
        self.lost = True
        with contextlib.suppress(OSError, ValueError, AttributeError):
            devnull = os.open(os.devnull, os.O_WRONLY)
            try:
                os.dup2(devnull, self.inner.fileno())
            finally:
                os.close(devnull)
        # stderr may be the same closed pipe (`2>&1 | head`): then there is nowhere left to say it
        with contextlib.suppress(OSError, ValueError):
            print(
                "pdf2wiki: stdout was closed by its reader -- the run continues, "
                "further output is discarded",
                file=sys.stderr,
                flush=True,
            )

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)


def _without_url(arg: str) -> str:
    """An argument for an error message, with `<url>` in place of a URL."""
    if "://" not in arg and "@" not in arg:
        return arg
    option, equals, _ = arg.partition("=")
    return f"{option}=<url>" if equals and option.startswith("--") else "<url>"


class _PlainStderr:
    """A stderr that escapes control characters. A command prints text of a book, of a server and of
    a remote host, and such text must not clear the terminal or hide a message. One place for all
    prints, as for stdout above."""

    def __init__(self, inner: TextIO) -> None:
        self.inner = inner

    def write(self, s: str) -> int:
        self.inner.write(plain_lines(s))
        return len(s)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)


def _cmd_convert(a: argparse.Namespace, cfg: Any) -> int:
    from .executor import LocalExecutor, SSHExecutor

    check_slug(a.name, "--name")  # every mode below joins it to a path, local or remote
    if a.mineru_cloud:
        # Fully-managed cloud path (no GPU, no local MinerU): uploads the PDF to mineru.net. Mutually
        # exclusive with the local/remote/offload modes. See docs/how-to/convert-in-the-cloud.md.
        if a.remote or a.hybrid_server_url:
            print(
                "error: --mineru-cloud cannot combine with --remote or --hybrid-server-url "
                "(it runs the whole conversion in the mineru.net cloud). Pick one.",
                file=sys.stderr,
            )
            return 2
        out_root = a.out or cfg.convert.out_root
        if a.cloud_model == "merge":
            # dual-pass merge pseudo-model: 2 cloud calls (pipeline + vlm) + our local base-driven merge.
            # See "How `merge` works" in docs/how-to/convert-in-the-cloud.md.
            from .convert import convert_book_cloud_merge

            ok, log = convert_book_cloud_merge(a.pdf, a.name, out_root, cfg=cfg)
            return 0 if ok else 1
        from .convert import convert_book_cloud

        if a.cloud_model:
            cfg.mineru_cloud.model_version = a.cloud_model
        ok, log = convert_book_cloud(a.pdf, a.name, out_root, cfg=cfg)
        return 0 if ok else 1
    if a.hybrid_server_url:
        cfg.mineru.hybrid_server_url = a.hybrid_server_url
    if a.remote or cfg.remote.host:
        # --remote (whole-convert over SSH) and --hybrid-server-url (local pipeline + remote hybrid
        # VLM) are distinct, mutually exclusive convert strategies — refuse rather than silently
        # ignore one. See docs/how-to/offload-hybrid-to-a-server.md.
        if cfg.mineru.hybrid_server_url:
            print(
                "error: --remote and --hybrid-server-url are mutually exclusive convert modes "
                "(--remote runs the whole conversion on the SSH host; --hybrid-server-url runs "
                "pipeline locally and offloads only the hybrid VLM pass). Pick one.",
                file=sys.stderr,
            )
            return 2
        host = a.remote or cfg.remote.host
        ex = SSHExecutor(
            host,
            cfg.remote.books_dir,
            cfg.remote.workdir,
            cfg.remote.connect_timeout,
            cfg.remote.convert_timeout,
            cfg.remote.fetch_timeout,
            cfg.remote.reap_grace,
        )
        ex.check()
        ok, log = ex.convert(a.pdf, a.name, a.out or cfg.convert.out_root)
        print(log)  # remote log was captured on the remote host — show it
    else:
        local = LocalExecutor()  # own name: its convert() takes cfg, SSHExecutor's doesn't
        ok, log = local.convert(
            a.pdf, a.name, a.out or cfg.convert.out_root, cfg.convert.timeout, cfg=cfg
        )
        # local progress already streamed live by convert_book — don't print the log twice
    return 0 if ok else 1


def _cmd_phase5(a: argparse.Namespace, cfg: Any) -> int:
    from .phase5 import BookMetaError, residue_lines, run_chain, split_lines

    try:
        report = run_chain(
            a.md,
            a.book,
            out_dir=a.out,
            source_name=a.source_name,
            apply=a.apply,
            pdf_path=a.pdf,
            links=a.links,
            # only the default <md dir>/chapters is pdf2wiki's own folder; an --out folder (a
            # vault, for example) can hold later edits, so its stale files are only listed
            prune_stale=a.out is None,
        )
    except BookMetaError as e:
        print(f"error: {e}. Check the path, or leave out --pdf.", file=sys.stderr)
        return 2
    ic = report["illegal_codepoints"]
    print(f"illegal_codepoints: {ic['removed']} removed {ic['counts'] or ''}".rstrip())
    if ic["word_joins"]:
        print(
            f"  ⚠ {ic['word_joins']} removal(s) sat between two alphanumerics — those words are now"
            " joined; check them against the rendered page"
        )
    sp = report["symbol_pua"]
    sp2 = report["symbol_pua_post_caption"]
    print(
        f"symbol_pua: {sp['total_changes'] + sp2['total_changes']} changes "
        f"(list {sp['list_markers'] + sp2['list_markers']}, "
        f"heading {sp['heading_markers'] + sp2['heading_markers']}, "
        f"stray {sp['stray_markers'] + sp2['stray_markers']})"
    )
    # A COUNT OF CHANGES is summed across the two passes, because each pass changed different
    # things. WHAT THE DOCUMENT STILL HOLDS is read from the SECOND pass alone: both passes read
    # the whole document, so summing reports twice what is there, and only the second pass read the
    # text this chain goes on to write. It matters in both directions — `caption_unbleed` runs
    # between the passes, and unwrapping a fence moves a glyph into prose where the second pass
    # repairs it, so a merge would report residue that is no longer in the file.
    for line in residue_lines(report):
        print(f"  {line}")
    print(f"caption_unbleed: {report['caption_unbleed']['unwrapped']} unwrapped")
    lr = report["lang_retag"]
    print(f"lang_retag: {lr['changes']} changes {lr['stats']}")
    print(f"dash_normalize: {report['dash_normalize']['fixes']} fixes")
    mr = report["mermaid_repair"]
    print(
        f"mermaid_repair: {mr['blocks_changed']} blocks, "
        f"parse-breaker score {mr['score_before']} -> {mr['score_after']}"
    )
    print(f"code_unescape: {report['code_unescape']['fixes']} fixes")
    cs = report["chapter_split"]
    print(f"chapter_split: {cs['boundaries']} boundaries")
    for i, t in enumerate(cs["titles"], 1):
        print(f"  {i:2d}. {t}")
    for line in split_lines(report):
        print(f"  {line}")
    if cs["stale"]:
        if cs["stale_removed"]:
            verb = "removed"
        elif a.out is None:
            verb = "would remove"
        else:
            verb = "found (not removed, because --out names the folder)"
        print(f"  {verb} {len(cs['stale'])} stale chapter file(s) of an earlier split:")
        for path in cs["stale"]:
            print(f"    {os.path.basename(path)}")
        for err in cs["stale_errors"]:
            print(f"  ⚠ could not remove {err}")
    bi = report["book_index"]
    meta, how = bi["meta"], bi["meta"]["sources"]
    found = [
        f"{k} ({how.get(k, '?')})"
        for k in ("title", "authors", "year", "isbn", "publisher")
        if meta.get(k)
    ]
    print(f"book_index: metadata from {bi['meta_from']}: {', '.join(found) or 'no fields found'}")
    why = {
        "absent": "no blocks.json beside the md",
        "unreadable": "blocks.json beside the md is cut off or not a block list",
        "empty": "blocks.json beside the md holds no blocks",
    }
    if bi["blocks"] == "ok":
        print(
            f"  pdf_pages: {bi['pages_matched']}/{bi['chapters']} chapters matched in blocks.json"
        )
    else:
        print(f"  pdf_pages: {why[bi['blocks']]} — chapters carry no page range")
    if bi["error"]:
        print(f"  ⚠ the index page was not written ({bi['error']}); the chapters are complete")
    if report["xref"] is not None:
        from .phase5 import xref

        for line in xref.summary_lines(report["xref"]):
            print(line)
    what = f"{len(cs['files'])} chapter files"
    if bi["file"]:
        what += f" and {os.path.basename(bi['file'])}"
    if a.apply:
        print(f"\nAPPLIED — wrote {what}")
    else:
        print(f"\n(dry-run — would write {what}; pass --apply)")
    return 0


def _cmd_qa_sample(a: argparse.Namespace, cfg: Any) -> int:
    from .qa.sample import sample_pages

    r = sample_pages(
        a.pdf,
        a.name,
        a.qa_root or cfg.qa.root,
        n=a.pages or cfg.qa.pages,
        seed=a.seed if a.seed is not None else cfg.qa.seed,
        dpi=a.dpi or cfg.qa.dpi,
    )
    print(
        f"{a.name}: sampled {len(r['pages'])} pages (seed {r['seed']}) "
        f"from range {r['range'][0]}-{r['range'][1]} of {r['page_count']}"
    )
    print("pages:", r["pages"])
    print(f"sample pdf: {r['sample_pdf']} ; PNGs in {r['qa_dir']}/pages/")
    return 0


def _cmd_qa_review(a: argparse.Namespace, cfg: Any) -> int:
    from .qa.review import build_review

    r = build_review(a.qa_dir, a.name, blocks_path=a.blocks)
    print(f"wrote {r['review']} ; pages with content: {r['pages_with_content']}/{r['sampled']}")
    return 0


def _cmd_qa_flagged(a: argparse.Namespace, cfg: Any) -> int:
    from .qa.flagged import flagged_report

    unsorted: list[dict[str, Any]] = []
    failed = 0
    for p in a.blocks:
        try:
            unsorted.append(flagged_report(p))
        except (OSError, ValueError) as err:
            # flagged_report raises ValueError for bad data (invalid JSON, a wrong shape, a field of
            # the wrong type), so a bug in pdf2wiki itself still shows its traceback
            print(f"error: {p}: {type(err).__name__}: {err}", file=sys.stderr)
            failed += 1
    if not unsorted:
        return 2
    reports = sorted(unsorted, key=lambda r: r["flagged"], reverse=True)
    print(f"{'flagged':>7} {'diverged':>8} {'indent':>6} {'vlm-only':>8} {'code':>5}  book")
    for r in reports:
        print(
            f"{r['flagged']:>7} {r['diverged']:>8} {r['indent_suspect']:>6} "
            f"{r['hybrid_only']:>8} {r['code_blocks']:>5}  {r['name']}"
        )
    if len(reports) == 1:  # single book -> also list the blocks to eyeball
        print()
        for e in reports[0]["blocks"]:
            print(f"  p{e['page']:<4} [{e['lang'] or '?'}] {e['flag']}: {e['snippet']}")
    return 2 if failed else 0


def _cmd_scan(a: argparse.Namespace, cfg: Any) -> int:
    from .scan import scan_dir

    print(json.dumps(scan_dir(a.directory), indent=1))
    return 0


def _cmd_batch(a: argparse.Namespace, cfg: Any) -> int:
    from .batch import run_batch

    manifest = run_batch(
        a.books,
        cfg,
        a.stage,
        remote=a.remote or (cfg.remote.host or None),
        max_books=a.max_books,
        only=a.only,
        vault=a.vault or (cfg.output.vault or None),
        links=a.links or cfg.output.links,
    )
    failed = [(s, e) for s, e in manifest.items() if e.get("status") != "done"]
    if failed:  # non-zero exit so CI/automation can detect a partial batch
        from collections import Counter

        by_class = Counter(e.get("error_class", "unknown") for _, e in failed)
        rollup = ", ".join(f"{k}×{v}" for k, v in by_class.most_common())
        print(f"batch: {len(failed)} book(s) not done — by class: {rollup}", file=sys.stderr)
        print(f"  not done: {[s for s, _ in failed]}", file=sys.stderr)
        return 1
    return 0


def _cmd_doctor(a: argparse.Namespace, cfg: Any) -> int:
    from .config import load_config_report
    from .doctor import counts, render_human, render_json, run_checks

    # lenient and read once: doctor reports a broken config file itself, so it must survive one
    report = load_config_report(a.config)
    checks = run_checks(report, remote=a.remote)
    if a.json:
        print(json.dumps(render_json(checks, __version__), indent=1))
    else:
        print(render_human(checks, __version__))
    return 1 if counts(checks)[0] else 0


def _cmd_link(a: argparse.Namespace, cfg: Any) -> int:
    from .phase5 import xref

    try:
        files = xref.read_book_dir(a.dir)
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    out, report = xref.link(files, a.style)
    changed = report["changed"]
    if a.apply:
        # Every file goes to a temporary file first, and only then replaces its chapter file. A
        # failed write to a temporary file then leaves the book as it was, not half linked: a link
        # in one file must not point at an anchor that never reached another. The write goes to
        # the real file behind a symlink, with the mode of the file it replaces. A file with only
        # CRLF line ends keeps them. A new temporary file never follows or replaces a file there.
        real = {name: os.path.realpath(os.path.join(a.dir, name)) for name in changed}
        tmp: dict[str, str] = {}
        done = 0
        try:
            for name in changed:
                with open(real[name], "rb") as fh:
                    data = fh.read()
                crlf = b"\n" in data and data.count(b"\r\n") == data.count(b"\n")
                fd, tmp[name] = tempfile.mkstemp(
                    prefix=f".{os.path.basename(real[name])}.",
                    suffix=".xref-tmp",
                    dir=os.path.dirname(real[name]),
                )
                with os.fdopen(fd, "w", encoding="utf-8", newline="\r\n" if crlf else "\n") as fh:
                    fh.write(out[name])
                shutil.copymode(real[name], tmp[name])
            for name in changed:
                os.replace(tmp[name], real[name])
                done += 1
        except (OSError, ValueError) as e:
            print(
                f"error: {e}. {done} of {len(changed)} chapter files were written", file=sys.stderr
            )
            return 2
        finally:
            for path in tmp.values():
                with contextlib.suppress(OSError):
                    os.remove(path)
    if a.json:
        print(json.dumps({**report, "applied": a.apply}, indent=2))
        return 0
    for line in xref.summary_lines(report):
        print(line)
    if a.apply:
        print(f"\nAPPLIED — wrote {len(changed)} of {len(files)} chapter files")
    else:
        print(
            f"\n(dry-run — would write {len(changed)} of {len(files)} chapter files; pass --apply)"
        )
    return 0


def _cmd_compare(a: argparse.Namespace, cfg: Any) -> int:
    from .compare import EXIT_ERROR, compare_dirs, render_human

    if a.diff < 0:
        print("error: --diff must be 0 or more", file=sys.stderr)
        return EXIT_ERROR
    try:
        report = compare_dirs(a.old, a.new, [] if a.no_ignore else a.ignore_key, a.diff)
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return EXIT_ERROR
    print(json.dumps(report, indent=2) if a.json else render_human(report))
    exit_code: int = report["exit_code"]
    return exit_code


def _cmd_listings(a: argparse.Namespace, cfg: Any) -> int:
    from . import listings
    from .phase5 import xref

    try:
        files = xref.read_book_dir(a.dir)
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    found = listings.scan(files)
    # A failed parse is normal for a book listing (a REPL session, a cut excerpt), so --check
    # reports and never fails the command.
    checks = [listings.check(x.lang, x.body) for x in found] if a.check else None
    rep = listings.report(found, checks)
    if a.out is not None:
        try:
            rep["written"] = listings.export(found, a.out, checks)
        except (OSError, listings.OutDirError) as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        rep["out"] = a.out
    if a.json:
        print(json.dumps(rep, indent=2, ensure_ascii=False))
    else:
        for line in listings.summary_lines(rep):
            print(line)
    return 0


def main(argv: list[str] | None = None) -> int:
    """The `pdf2wiki` command. A stop by SIGTERM, SIGHUP or Ctrl-C (#168) gives one line on stderr,
    no traceback, and then the process ends by that signal: the shell shows 128 + the signal number
    (143, 129, 130), and a shell loop stops on Ctrl-C as it does for any other command."""
    try:
        return _main(argv)
    except Stopped as e:
        signum, why = e.signum, f"stopped by {e}"
    except KeyboardInterrupt:
        signum, why = int(signal.SIGINT), "stopped by Ctrl-C (SIGINT)"
    # after a SIGHUP the terminal can be gone, and a write to it fails with EIO
    with contextlib.suppress(OSError):
        print(why, file=sys.stderr, flush=True)
    return _die_by(signum)


_die_by = die_by  # a seam: a test runs main() in its own process and must not end it


def _main(argv: list[str] | None) -> int:
    ap = argparse.ArgumentParser(
        prog="pdf2wiki",
        description="Convert technical books (native-text PDFs) into "
        "clean, chapter-split, LLM-ready Markdown.",
    )
    ap.add_argument("--version", action="version", version=f"pdf2wiki {__version__}")
    ap.add_argument("--config", default=None, help="explicit config TOML path")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("convert", help="convert one PDF (dual-pass MinerU merge)")
    p.add_argument("pdf")
    p.add_argument("--name", required=True, help="output slug")
    p.add_argument("--out", default=None, help="output root (default from config)")
    p.add_argument("--remote", default=None, help="ssh host to run the conversion on")
    p.add_argument(
        "--hybrid-server-url",
        default=None,
        help="offload only the hybrid VLM pass to this OpenAI-compatible MinerU server "
        "(pipeline stays local); BYO server, no auth. Mutually exclusive with --remote",
    )
    p.add_argument(
        "--mineru-cloud",
        action="store_true",
        help="convert via the fully-managed mineru.net cloud (no GPU / no local MinerU). "
        "Uploads the PDF to a third-party cloud — needs a token (env MINERU_API_TOKEN "
        "or [mineru_cloud]). Mutually exclusive with --remote/--hybrid-server-url",
    )
    p.add_argument(
        "--cloud-model",
        default=None,
        choices=["pipeline", "vlm", "MinerU-HTML", "merge"],
        help="mineru.net model_version for --mineru-cloud (default: pipeline = code-safe; "
        "vlm adds indent/tables but CORRUPTS code; merge = run BOTH pipeline+vlm in the "
        "cloud and splice locally = clean code AND indent/tables, GPU-less)",
    )
    p.set_defaults(fn=_cmd_convert)

    p = sub.add_parser("phase5", help="post-process a converted .md (dry-run by default)")
    p.add_argument("md")
    p.add_argument("--book", required=True, help="book slug for frontmatter")
    p.add_argument("--out", default=None, help="chapter output dir (default: <md dir>/chapters)")
    p.add_argument(
        "--source-name",
        default=None,
        help="original PDF filename for frontmatter `source:` (avoids leaking a staging path)",
    )
    p.add_argument(
        "--pdf",
        default=None,
        help="read the book metadata from this PDF (default: book.json beside the md, if any)",
    )
    p.add_argument(
        "--links",
        default="off",
        choices=LINK_STYLES,
        help="link figure/table/listing/section/chapter references across the chapter files "
        "(default: off)",
    )
    p.add_argument("--apply", action="store_true", help="write changes (default: dry-run)")
    p.set_defaults(fn=_cmd_phase5)

    p = sub.add_parser(
        "link", help="link cross-references in a folder of chapter files (dry-run by default)"
    )
    p.add_argument("dir", help="the folder that holds ONE book's chapter files")
    p.add_argument(
        "--style",
        default="obsidian",
        choices=["obsidian", "markdown"],
        help="obsidian: block ids + relative links (default); markdown: <a id> + relative links",
    )
    p.add_argument("--apply", action="store_true", help="write changes (default: dry-run)")
    p.add_argument("--json", action="store_true", help="print the report as JSON")
    p.set_defaults(fn=_cmd_link)

    p = sub.add_parser(
        "compare",
        help="compare the .md files of two output folders, such as two phase5 runs (read-only)",
    )
    p.add_argument("old", help="the folder of the old output")
    p.add_argument("new", help="the folder of the new output")
    ignore = p.add_mutually_exclusive_group()
    ignore.add_argument(
        "--ignore-key",
        action="append",
        default=None,
        metavar="KEY",
        help="remove this top-level frontmatter key before the compare (repeatable; "
        "default: source)",
    )
    ignore.add_argument(
        "--no-ignore", action="store_true", help="compare every frontmatter key, also source"
    )
    p.add_argument(
        "--diff",
        type=int,
        default=0,
        metavar="N",
        help="print the first N lines of the unified diff of each different file (default: 0)",
    )
    p.add_argument("--json", action="store_true", help="print the report as JSON")
    p.set_defaults(fn=_cmd_compare)

    p = sub.add_parser(
        "listings", help="count, export and check the code blocks of a folder of chapter files"
    )
    p.add_argument("dir", help="the folder that holds ONE book's chapter files")
    p.add_argument(
        "--out",
        default=None,
        metavar="NEW_DIR",
        help="write each code block to its own file, and index.json (NEW_DIR: new or empty)",
    )
    p.add_argument(
        "--check",
        action="store_true",
        help="parse each block (python, json, toml, xml, bracket balance); always exits 0",
    )
    p.add_argument("--json", action="store_true", help="print the report as JSON")
    p.set_defaults(fn=_cmd_listings)

    pqa = sub.add_parser("qa", help="conversion QA tools")
    qsub = pqa.add_subparsers(dest="qa_cmd", required=True)
    p = qsub.add_parser("sample", help="sample N random pages -> sample PDF + PNGs")
    p.add_argument("pdf")
    p.add_argument("name")
    p.add_argument("-n", "--pages", type=int, default=None)
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--dpi", type=int, default=None)
    p.add_argument("--qa-root", default=None)
    p.set_defaults(fn=_cmd_qa_sample)
    p = qsub.add_parser("review", help="build per-page review.txt from blocks.json")
    p.add_argument("qa_dir")
    p.add_argument("name")
    p.add_argument("--blocks", default=None, help="explicit blocks.json path")
    p.set_defaults(fn=_cmd_qa_review)
    p = qsub.add_parser(
        "flags",
        help="report the code blocks that the merge flagged (diverged, indent or vlm-only), "
        "from blocks.json, ranked across books",
    )
    p.add_argument("blocks", nargs="+", help="one or more converted-book blocks.json paths")
    p.set_defaults(fn=_cmd_qa_flagged)

    p = sub.add_parser("scan", help="scan a directory of PDFs -> title/year guesses (JSON)")
    p.add_argument("directory")
    p.set_defaults(fn=_cmd_scan)

    p = sub.add_parser("batch", help="manifest-driven multi-book run (resumable)")
    p.add_argument("books", help="books TOML file ([[book]] entries with pdf/slug/domain)")
    p.add_argument("--stage", default="~/pdf2wiki/stage", help="staging + status-manifest dir")
    p.add_argument("--remote", default=None, help="ssh host to convert on")
    p.add_argument(
        "--max-books", type=int, default=None, help="stop after this many books attempted this run"
    )
    p.add_argument("--only", default=None, help="run only this slug")
    p.add_argument("--vault", default=None, help="final placement root (e.g. an Obsidian vault)")
    p.add_argument(
        "--links",
        default=None,
        choices=LINK_STYLES,
        help="link cross-references in each book, as phase5 --links "
        "(default: [output] links, else off)",
    )
    p.set_defaults(fn=_cmd_batch)

    p = sub.add_parser("doctor", help="check this machine and the remote host (read-only)")
    p.add_argument("--remote", default=None, help="ssh host to check (default: [remote].host)")
    p.add_argument("--json", action="store_true", help="print the checks as JSON")
    p.set_defaults(fn=_cmd_doctor)

    a, unknown = ap.parse_known_args(argv)
    if unknown:  # as parse_args, but a URL can hold a password, and stderr can go to a log
        ap.error("unrecognized arguments: " + " ".join(map(_without_url, unknown)))
    if a.cmd in ("doctor", "compare"):
        # unused: _cmd_doctor loads leniently itself, and compare only reads two folders, so a
        # bad config file cannot stop either
        cfg = Config()
    else:
        try:
            report = load_config_report(a.config, strict=True)
        except ConfigError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        cfg = report.config
        for w in report.warnings:  # an unknown key or section: the run goes on (#152)
            print(f"warning: {w.path}: {w.message}", file=sys.stderr)
    original, original_err = sys.stdout, sys.stderr
    guard = _StdoutSurvivesItsReader(original)
    sys.stdout = cast(TextIO, guard)
    sys.stderr = cast(TextIO, _PlainStderr(original_err))
    try:
        try:
            exit_code: int = a.fn(a, cfg)  # each _cmd_* returns an int exit code
        except InvalidHostError as e:  # a bad [remote].host / --remote: stop before any ssh runs
            print(f"error: {e}", file=sys.stderr)
            exit_code = 2
        except InvalidSlugError as e:  # a slug or domain that would leave its output root
            print(f"error: {e}", file=sys.stderr)
            exit_code = 2
    finally:
        # A pipe is block-buffered, so a short run can end with every print still in the buffer
        # and no write ever reaching the dead pipe. The interpreter flushes that buffer at exit,
        # AFTER this function returned -- measured on the box: manifest written, exit 120,
        # "Exception ignored ... BrokenPipeError", and the guard never fired. Drain it here,
        # while the guard can still catch the error and redirect the descriptor.
        guard.flush()
        sys.stdout, sys.stderr = original, original_err
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
