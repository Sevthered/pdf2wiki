# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Manifest-driven batch conversion: convert -> (fetch) -> phase5 -> optional vault placement.

The book list is a user-supplied TOML file — never code:

    # books.toml
    [[book]]
    pdf = "Some_Technical_Book.pdf"   # path (local mode) or filename under remote books_dir
    slug = "some-technical-book"      # output name, used everywhere downstream
    domain = "distributed-systems"    # optional: subfolder under the output/vault root

Resumable: a JSON status manifest records per-book status next to the book list; a book whose
status is exactly "done" is skipped on re-run. One book's failure is logged and does NOT abort
the batch. Sequential only — a single GPU cannot run concurrent VLM passes.

A STOP file next to the status manifest halts cleanly between books (it is consumed on halt).
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import sys
import time
import tomllib
from typing import Any

from .executor import LocalExecutor, SSHExecutor
from .phase5 import chapter_split, residue_lines, run_chain, split_lines, xref
from .plaintext import CONTROL
from .slug import InvalidSlugError, check_slug


def _breaker_trips(ex: LocalExecutor | SSHExecutor, consec: int, threshold: int) -> bool:
    """Circuit-Breaker-Pattern: after `threshold` consecutive book failures, re-probe executor health.
    A dead SSH host / GPU box makes every remaining book fast-fail (the start-only preflight can't catch
    a mid-batch death — the '17 books failed in minutes' failure mode), so abort instead of hammering.
    A healthy probe means the failures are content-related → continue. LocalExecutor.check() is a no-op,
    so local batches never trip."""
    if consec < threshold:
        return False
    print(f"  {consec} consecutive failures — re-checking executor health…", file=sys.stderr)
    try:
        ex.check()
    except Exception as e:
        print(
            f"ABORT: executor unreachable after {consec} consecutive failures (circuit breaker): {e}",
            file=sys.stderr,
        )
        return True
    print("  executor still healthy — failures look content-related, continuing.", file=sys.stderr)
    return False


def _work_dir(ex: LocalExecutor | SSHExecutor, stage: str, slug: str, cfg: Any) -> str:
    """The folder that holds a book's converted `.md` and its `chapters/`: the stage folder for a
    remote book, the converter's own output folder for a local one."""
    if isinstance(ex, LocalExecutor):
        return ex.artifacts_dir(slug, cfg.convert.out_root)
    return os.path.join(stage, slug)


def load_books(books_toml: str) -> list[dict[str, Any]]:
    with open(books_toml, "rb") as f:
        data = tomllib.load(f)
    books: list[dict[str, Any]] = data.get("book", [])
    seen: set[str] = set()
    for b in books:
        if "pdf" not in b or "slug" not in b:
            raise ValueError(f"each [[book]] needs `pdf` and `slug`: {b}")
        if not isinstance(b["pdf"], str) or CONTROL.search(b["pdf"]):  # messages show this path
            raise InvalidSlugError(f"a `pdf` in {books_toml} is not a usable path: {b['pdf']!a}")
        # both become path segments: <stage>/<slug>/, <vault>/<domain>/<slug>/, the remote out root
        check_slug(b["slug"], f"slug in {books_toml}")
        if b.get("domain", ""):
            check_slug(b["domain"], f"domain of {b['slug']!r} in {books_toml}")
        # the manifest is keyed by slug: a second book with the same slug would be skipped as done.
        # casefold: on a case-insensitive file system (macOS APFS) `Go` and `go` share one folder
        key = b["slug"].casefold()
        if key in seen:
            raise InvalidSlugError(
                f"slug {b['slug']!r} is used by more than one book in {books_toml}"
            )
        seen.add(key)
    return books


def run_batch(
    books_toml: str,
    cfg: Any,
    stage_dir: str,
    remote: str | None = None,
    max_books: int | None = None,
    only: str | None = None,
    vault: str | None = None,
    links: str = "off",
) -> dict[str, Any]:
    """Run the batch. Returns the final status manifest.

    `links` is the `phase5 --links` style for every book. A book already `done` is skipped as
    always, so a new style does not link it again: `pdf2wiki link` does that for a book folder."""
    # first: a bad books file stops the run before the stage folder exists or ssh is contacted
    books = load_books(books_toml)
    stage = os.path.expanduser(stage_dir)
    os.makedirs(stage, exist_ok=True)
    manifest_path = os.path.join(stage, "manifest.json")
    stop_file = os.path.join(stage, "STOP")

    manifest: dict[str, Any] = {}
    if os.path.exists(manifest_path):
        try:
            with open(manifest_path, encoding="utf-8") as f:
                manifest = json.load(f)
        except json.JSONDecodeError as e:
            raise SystemExit(
                f"status manifest {manifest_path} is corrupt ({e}). "
                f"Repair or delete it (deleting restarts every book) and re-run."
            ) from e

    def save() -> None:
        # atomic: a kill mid-dump must never truncate the manifest (it's the resume backbone)
        tmp = manifest_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=1)
        os.replace(tmp, manifest_path)

    ex: LocalExecutor | SSHExecutor  # no shared base; both satisfy the calls used below
    if remote:
        ex = SSHExecutor(
            remote,
            cfg.remote.books_dir,
            cfg.remote.workdir,
            cfg.remote.connect_timeout,
            cfg.remote.convert_timeout,
            cfg.remote.fetch_timeout,
            cfg.remote.reap_grace,
        )
    else:
        ex = LocalExecutor()
    ex.check()  # fail fast before touching any book

    attempted = 0
    consec = 0  # consecutive failures, for the circuit breaker
    threshold = cfg.remote.max_consec_fail
    for b in books:
        slug, domain = b["slug"], b.get("domain", "")
        if only is not None and slug != only:
            continue
        if max_books is not None and attempted >= max_books:
            print(
                f"--max-books {max_books} reached — stopping cleanly (done books skip on re-run)."
            )
            break
        if os.path.exists(stop_file):
            print(f"STOP file present ({stop_file}) — halting cleanly between books.")
            os.remove(stop_file)
            break
        if manifest.get(slug, {}).get("status") == "done":
            print(f"[skip] {slug} already done")
            # A done book is never converted again, so a new style does not reach it. Measured in
            # review: a batch re-run with a new style printed only "[skip]" for every book, exit 0,
            # and linked nothing. Say so, and name the command that links the book.
            had = manifest[slug].get("links", "off")
            if had != links:
                where = manifest[slug].get("vault_path") or os.path.join(
                    _work_dir(ex, stage, slug, cfg), "chapters"
                )
                print(
                    f"  {slug}: links are {had!r}, not {links!r} -- a done book is not linked "
                    f"again. Run: pdf2wiki link {where} --style {links} --apply"
                    if links != "off"
                    else f"  {slug}: links are {had!r} -- a done book keeps its links"
                )
            continue
        attempted += 1
        print(f"=== {slug} ({domain or 'no domain'}) ===", flush=True)
        t0 = time.time()

        timeout = cfg.remote.convert_timeout if remote else cfg.convert.timeout
        # convert/fetch must NOT propagate: a TimeoutExpired (SSHExecutor subprocess) or any other
        # exception here would abort the whole batch, violating the documented "one book's
        # failure does not abort the batch." Mark failed + continue. (A missing MinerU is no
        # longer one of them: convert_book reports it only when a pass must run.)
        try:
            if isinstance(ex, LocalExecutor):
                # the batch config (an explicit --config, CLI overrides) must reach convert_book;
                # without it, convert_book loads the default config files again (#144)
                ok, log = ex.convert(b["pdf"], slug, cfg.convert.out_root, timeout, cfg=cfg)
            else:  # the remote host converts with its own config
                ok, log = ex.convert(b["pdf"], slug, cfg.convert.out_root, timeout)
        except Exception as e:
            print(f"  CONVERT ERROR: {slug}: {e}")
            manifest[slug] = {
                "status": "convert_failed",
                "domain": domain,
                "error": str(e),
                "error_class": type(e).__name__,
            }
            save()
            consec += 1
            if _breaker_trips(ex, consec, threshold):
                break
            continue
        if not ok:
            print(f"  CONVERT FAILED: {slug} — log tail:\n{log[-2000:]}")
            manifest[slug] = {
                "status": "convert_failed",
                "domain": domain,
                "error_class": "permanent",
            }
            save()
            consec += 1
            if _breaker_trips(ex, consec, threshold):
                break
            continue

        work = os.path.join(stage, slug)  # where fetch puts a remote book
        try:
            fetched = ex.fetch(slug, cfg.convert.out_root, work, cfg.remote.fetch_timeout)
        except Exception as e:
            print(f"  FETCH ERROR: {slug}: {e}")
            manifest[slug] = {
                "status": "fetch_failed",
                "domain": domain,
                "error": str(e),
                "error_class": type(e).__name__,
            }
            save()
            consec += 1
            if _breaker_trips(ex, consec, threshold):
                break
            continue
        if not fetched:
            manifest[slug] = {"status": "fetch_failed", "domain": domain, "error_class": "fetch"}
            save()
            consec += 1
            if _breaker_trips(ex, consec, threshold):
                break
            continue
        work = _work_dir(ex, stage, slug, cfg)

        md = os.path.join(work, f"{slug}.md")
        try:
            report = run_chain(
                md,
                slug,
                out_dir=os.path.join(work, "chapters"),
                source_name=os.path.basename(b["pdf"]),
                apply=True,
                links=links,
                prune_stale=True,  # <work>/chapters is the batch's own folder (#147)
            )
        except Exception as e:
            print(f"  PHASE5 FAILED: {slug}: {e}")
            manifest[slug] = {"status": "phase5_failed", "domain": domain, "error_class": "phase5"}
            save()
            consec += 1
            if _breaker_trips(ex, consec, threshold):
                break
            continue
        # A batch run is how a whole vault gets built, and it used to DISCARD this. Every
        # unverified codepoint and every refusal was computed and thrown away, so invisible
        # characters shipped into the vault with nothing said about them.
        #
        # Two things guard this print, and each one is a defect that was measured here.
        # It sits BELOW the `except` above, because `run_chain` has already written the chapters
        # by now: inside that `try`, an exception from printing would
        # classify a book that converted correctly as `phase5_failed` and re-convert it on resume.
        # It also carries its OWN `except`, because outside that `try` an unguarded exception left
        # `run_batch` altogether -- the remaining books never converted, no manifest was written,
        # and this book was re-converted anyway. Reporting must never decide the fate of a book
        # that converted. `batch` isolates failures per book, and a print is not a book.
        try:
            for line in residue_lines(report) + split_lines(report):
                print(f"  {slug}: {line}")
            if report["book_index"]["error"]:
                print(f"  {slug}: ⚠ index page not written ({report['book_index']['error']})")
            if report["xref"] is not None:
                for line in xref.summary_lines(report["xref"]):
                    print(f"  {slug}: {line}")
        except Exception as e:  # reporting must never fail a book that converted
            # ASCII only, and no exception text: the failure this catches is an encoding error on
            # the warning sign, so re-emitting the offending characters would raise again.
            fallback = (
                f"  {slug}: PHASE5 REPORT UNPRINTABLE ({type(e).__name__}) -- "
                "run `pdf2wiki phase5` on this book to read it"
            )
            # The fallback is a print too, so it can fail for the same reason. Measured: when the
            # write fails for the REPORT'S OWN characters, the unguarded fallback raised from the
            # recovery path, no manifest was written and the remaining books never converted.
            #
            # ⚠ This does NOT make the batch survive a stdout that is broken for everything. A
            # `BrokenPipeError` from `pdf2wiki batch | head` would still leave `run_batch` at the
            # per-book header print, long before this line. That case is handled once at the CLI
            # boundary (`cli._StdoutSurvivesItsReader`), never per print.
            with contextlib.suppress(Exception):
                print(fallback.encode("ascii", "backslashreplace").decode("ascii"))
        entry: dict[str, Any] = {
            "status": "done",
            "domain": domain,
            "minutes": round((time.time() - t0) / 60, 1),
        }
        if links != "off":  # no key for an unlinked book, so the default manifest is unchanged
            entry["links"] = links
        dest = None
        if vault:
            dest = (
                os.path.join(os.path.expanduser(vault), domain, slug)
                if domain
                else os.path.join(os.path.expanduser(vault), slug)
            )
        # The image copy and the vault copy are the last steps (#148). A file error here (a full
        # disk, a permission) must fail this book only, like a failed convert or phase 5.
        try:
            # chapters need the shared images/ dir next to them for relative refs to resolve
            img_src = os.path.join(work, "images")
            img_dst = os.path.join(work, "chapters", "images")
            if os.path.isdir(img_src):
                os.makedirs(img_dst, exist_ok=True)
                for img in os.listdir(img_src):
                    shutil.copy(os.path.join(img_src, img), os.path.join(img_dst, img))
            if dest is not None:
                shutil.copytree(os.path.join(work, "chapters"), dest, dirs_exist_ok=True)
        except (OSError, shutil.Error) as e:
            print(f"  PLACE FAILED: {slug}: {e}")
            manifest[slug] = {
                "status": "place_failed",
                "domain": domain,
                "error_class": "place",
                "error": str(e),
            }
            save()
            consec += 1
            if _breaker_trips(ex, consec, threshold):
                break
            continue

        consec = 0  # a success resets the circuit breaker
        if dest is not None:
            entry["vault_path"] = dest
            # The vault is never cleaned (#147): its files may hold later edits. It only says
            # which chapter files of this book the new split did not write.
            # A report again, so it must not decide the fate of a book that is now placed: the
            # same guard as the residue report above (an unprintable `⚠` was measured there).
            try:
                planned = report["chapter_split"]["files"]
                found = chapter_split.stale_files(dest, planned, slug)
                stale = [os.path.basename(s) for s in found]
                if stale:
                    entry["vault_stale"] = stale
                    print(
                        f"  {slug}: ⚠ {len(stale)} chapter file(s) in {dest} are from an "
                        "earlier split:"
                    )
                    for name in stale:
                        print(f"    {name}")
            except Exception as e:
                with contextlib.suppress(Exception):
                    msg = f"  {slug}: VAULT STALE REPORT UNPRINTABLE ({type(e).__name__})"
                    print(msg.encode("ascii", "backslashreplace").decode("ascii"))
            print(f"  DONE {slug} -> {dest} ({entry['minutes']} min)")
        else:
            print(f"  DONE {slug} -> {os.path.join(work, 'chapters')} ({entry['minutes']} min)")
        manifest[slug] = entry
        save()
    print("BATCH COMPLETE")
    return manifest
