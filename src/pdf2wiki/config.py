# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Configuration for pdf2wiki.

Resolution order (first hit wins, per key):
  1. CLI flags
  2. ./pdf2wiki.toml (project-local; only the keys in PROJECT_KEYS)
  3. ~/.config/pdf2wiki/config.toml (user)
  4. built-in defaults below

All values that were once hardcoded for a specific machine live here instead.
"""

from __future__ import annotations

import difflib
import os
import re
import shutil
import tomllib
from dataclasses import dataclass, field, fields
from typing import Any

USER_CONFIG = "~/.config/pdf2wiki/config.toml"
PROJECT_CONFIG = "pdf2wiki.toml"  # relative: the file of the current directory


@dataclass
class MineruConfig:
    binary: str = ""  # empty -> discover `mineru` on PATH
    model_source: str = "huggingface"  # MINERU_MODEL_SOURCE
    effort: str = "high"  # hybrid-engine effort for the VLM pass
    hybrid_server_url: str = ""  # empty -> local hybrid-engine (GPU). Set -> offload ONLY the
    #                                     hybrid VLM pass to this OpenAI-compatible MinerU server
    #                                     (`hybrid-http-client -u URL`); pipeline stays local (CPU ok).
    #                                     BYO server; no auth (front with a reverse proxy). See
    #                                     docs/how-to/offload-hybrid-to-a-server.md.

    def resolve_binary(self) -> str:
        if self.binary:
            return os.path.expanduser(self.binary)
        found = shutil.which("mineru")
        if not found:
            raise FileNotFoundError(
                "mineru CLI not found on PATH. Install MinerU (https://github.com/opendatalab/MinerU) "
                f"or set [mineru].binary in {USER_CONFIG}"
            )
        return found


@dataclass
class ConvertConfig:
    out_root: str = "~/pdf2wiki/out"
    workdir: str = (
        "~/.pdf2wiki/run"  # clean cwd for MinerU subprocesses (see README: stdlib-shadow gotcha)
    )
    timeout: int = 7200  # seconds per MinerU pass (local conversion)
    gap: int = 3  # merge nearby rich pages into one hybrid run if gap <= this
    seg: int = 40  # pipeline segment size (pages) for chunked passes
    maxrun: int = 25  # cap on a single hybrid run length (pages)
    tiny_px2: int = 2500  # ignore images smaller than this (px^2) when profiling pages


@dataclass
class QaConfig:
    root: str = "~/pdf2wiki/qa"
    dpi: int = 140
    seed: int = 42
    pages: int = 20


@dataclass
class RemoteConfig:
    host: str = ""  # ssh destination (alias or user@host); empty -> local execution
    books_dir: str = ""  # directory on the remote host holding the PDFs
    workdir: str = "~/pdf2wiki-remote"  # remote working directory (converter output lives under it)
    connect_timeout: int = 8
    convert_timeout: int = 7200
    fetch_timeout: int = 600  # bound each scp artifact pull (Timeouts-Pattern: every remote call)
    reap_grace: int = 120  # extra local wait over the remote `timeout Ns` reaper before SIGKILL
    max_consec_fail: int = 3  # consecutive book failures before the batch circuit breaker re-probes


@dataclass
class MineruCloudConfig:
    # Fully-managed mineru.net Cloud converter (`--mineru-cloud`). No GPU, no local MinerU — the PDF is
    # uploaded to the OpenDataLab cloud and parsed there. See decision/improvement notes on data egress.
    token: str = ""  # empty -> read env MINERU_API_TOKEN, then token_file. PREFER env
    #                                     or token_file: a config file with an inline token can be
    #                                     committed. A project pdf2wiki.toml cannot set it.
    token_file: str = ""  # optional path to a file holding the Bearer token (kept out of VCS)
    base_url: str = "https://mineru.net/api/v4"
    # pipeline (default) = text-layer, byte-clean code but FLAT indent. vlm = indent + tables/Mermaid but
    # CORRUPTS code (Qwen2-VL Chinese-token drift, e.g. orElseThrow -> "二等奖", findFirst -> "找到了";
    # A/B-proven 2026-07-22; see docs/how-to/convert-in-the-cloud.md). Default pipeline for code
    # safety.
    model_version: str = "pipeline"  # pipeline | vlm | MinerU-HTML
    language: str = "en"  # mineru.net default is "ch"; our books are English
    extra_formats: list[str] = field(default_factory=list)  # e.g. ["latex"] for formula-heavy books
    poll_timeout: int = 1800  # seconds to wait for the cloud task
    max_pages: int = 200  # mineru.net Precision hard limit per file
    retries: int = 3  # attempts for each one-shot HTTP call (submit/upload/download)
    retry_base_delay: float = 2.0  # exponential backoff base (s); jittered — Backoff-Retries
    poll_max_transient: int = 5  # consecutive transient poll errors tolerated before giving up


# The values `[output] links` takes: "off" plus the styles of `phase5.xref` (a test keeps the two
# in step). Spelled out here, because importing the phase5 package would load every step for
# every command.
LINK_STYLES = ("off", "obsidian", "markdown")


@dataclass
class OutputConfig:
    vault: str = ""  # optional: final placement root (e.g. an Obsidian vault)
    links: str = "off"  # batch: link cross-references (off | obsidian | markdown); --links wins


# Keys whose value must be one of a fixed set. The type check alone let `links = "obsidain"`
# through, and every book of a batch then failed in phase 5 with the same ValueError.
_CHOICES: dict[tuple[str, str], tuple[str, ...]] = {("output", "links"): LINK_STYLES}

# The lowest and the highest value of each number. The type check alone let `maxrun = 0` and
# `seg = 0` through, and `convert` then ran without end. A high limit matters too: a project file must
# not turn off a timeout or a memory guard. Every number is here (a test asks for it).
_WEEK = 7 * 24 * 3600  # subprocess raises OverflowError for a timeout above 2,147,483 s
_RANGES: dict[tuple[str, str], tuple[int, int]] = {
    ("convert", "timeout"): (1, _WEEK),
    ("convert", "gap"): (0, 1000),
    ("convert", "seg"): (1, 10_000),
    ("convert", "maxrun"): (1, 1000),  # one hybrid run of so many pages is already too large
    ("convert", "tiny_px2"): (0, 100_000_000),
    ("qa", "dpi"): (1, 1200),  # the memory for a page grows with the square of it
    ("qa", "seed"): (-(2**63), 2**64 - 1),
    ("qa", "pages"): (1, 10_000),
    ("remote", "connect_timeout"): (1, 3600),
    ("remote", "convert_timeout"): (1, _WEEK),
    ("remote", "fetch_timeout"): (1, _WEEK),
    ("remote", "reap_grace"): (0, _WEEK),
    ("remote", "max_consec_fail"): (0, 1000),
    ("mineru_cloud", "poll_timeout"): (1, _WEEK),
    ("mineru_cloud", "max_pages"): (1, 10_000),
    ("mineru_cloud", "retries"): (1, 100),
    ("mineru_cloud", "retry_base_delay"): (0, 3600),
    ("mineru_cloud", "poll_max_transient"): (0, 1000),
}

# The only keys that ./pdf2wiki.toml can set. That file comes with the current directory, so it can
# come from someone else: a cloned repository, an extracted archive. A key that starts a program,
# or that chooses a server, a token, an ssh host or a folder, must therefore not be here. The user
# sets such a key in the user file, or names the file with --config. A key that is not in this
# list is refused, so a new key is refused until someone adds it (a test asks for the decision).
PROJECT_KEYS: frozenset[tuple[str, str]] = frozenset(
    {
        ("mineru", "effort"),
        ("mineru_cloud", "model_version"),
        ("mineru_cloud", "language"),
        ("mineru_cloud", "extra_formats"),
        ("mineru_cloud", "poll_timeout"),
        ("mineru_cloud", "max_pages"),
        ("mineru_cloud", "retries"),
        ("mineru_cloud", "retry_base_delay"),
        ("mineru_cloud", "poll_max_transient"),
        ("convert", "timeout"),
        ("convert", "gap"),
        ("convert", "seg"),
        ("convert", "maxrun"),
        ("convert", "tiny_px2"),
        ("qa", "dpi"),
        ("qa", "seed"),
        ("qa", "pages"),
        ("output", "links"),
    }
)


@dataclass
class Config:
    mineru: MineruConfig = field(default_factory=MineruConfig)
    mineru_cloud: MineruCloudConfig = field(default_factory=MineruCloudConfig)
    convert: ConvertConfig = field(default_factory=ConvertConfig)
    qa: QaConfig = field(default_factory=QaConfig)
    remote: RemoteConfig = field(default_factory=RemoteConfig)
    output: OutputConfig = field(default_factory=OutputConfig)


SECTIONS = tuple(f.name for f in fields(Config))  # derived once: the sections a file may set


def config_candidates(explicit_path: str | None = None) -> list[str]:
    """The config files load_config reads, in merge order (later files win). One list, so a tool
    that reports on the search (`pdf2wiki doctor`) cannot drift from the search itself."""
    if explicit_path:
        return [explicit_path]
    return [os.path.expanduser(USER_CONFIG), PROJECT_CONFIG]


@dataclass
class ConfigProblem:
    path: str
    # "read" (OSError) | "parse" (bad TOML or encoding) | "type" (wrong section or value type)
    # | "value" (right type, a value the key does not take)
    # | "untrusted" (a key that the project file must not set, see PROJECT_KEYS)
    # | "missing" (an explicit --config path that does not exist)
    # | "unknown" (a section or key that pdf2wiki does not have: a warning, never an error)
    kind: str
    message: str
    section: str = ""  # kind "type", "value", "untrusted" and "unknown"
    key: str = ""  # the same kinds; empty for a whole section
    expected: str = ""  # kind "type" and "value" only


class ConfigError(ValueError):
    """A config file cannot be used. The message names the file and says what failed: a missing
    explicit file, a read or parse error, a value or section of the wrong type (then it names
    the key, the expected type and the actual type), a value the key does not take (then it
    names the key, the values it takes and the actual value), or a key that the project file must
    not set (then it names the key, never the value, and says where the key can go)."""

    def __init__(self, problem: ConfigProblem) -> None:
        what = {"read": "cannot read: ", "parse": "cannot parse: ", "missing": ""}.get(
            problem.kind, ""
        )
        super().__init__(f"{problem.path}: {what}{problem.message}")
        self.problem = problem


@dataclass
class ConfigFileInfo:
    path: str
    exists: bool
    data: dict[str, Any] | None = None  # the parsed file; None when it could not be read


@dataclass
class ConfigReport:
    config: Config
    files: list[ConfigFileInfo] = field(default_factory=list)
    problems: list[ConfigProblem] = field(default_factory=list)
    # unknown sections and keys (#152): reported in both modes, never raised. A typo such as
    # `timout` otherwise changed nothing and said nothing.
    warnings: list[ConfigProblem] = field(default_factory=list)
    explicit: bool = False  # the path came from --config


def _shown(name: str, size: int = 60) -> str:
    """A name from the file, for a message. A character that is not printable is escaped: it could
    clear the terminal, or start a line that looks like a message of pdf2wiki."""
    text = name if name.isprintable() else ascii(name)[1:-1]
    return text if len(text) <= size else text[: size - 3] + "..."


# Control characters, line separators and the characters that change the direction of the text. Not
# every character that is not printable: the name of a folder can hold a no-break space.
_CONTROL = re.compile("[\\x00-\\x1f\\x7f-\\x9f\\u2028\\u2029\\u202a-\\u202e\\u2066-\\u2069]")


def _text_problem(value: Any, untrusted: bool) -> str:
    """Why a text value, or a text in a list, cannot be used. Commands print these values."""
    for text in value if isinstance(value, list) else [value]:
        if isinstance(text, str) and _CONTROL.search(text):
            return "text without a control character"
        if isinstance(text, str) and untrusted and len(text) > 100:
            return "text of 100 characters at most"
    return ""


def _did_you_mean(name: str, known: Any) -> str:
    close = difflib.get_close_matches(name, list(known), n=1)
    return f" (did you mean {close[0]}?)" if close else ""


def _type_name(template: Any) -> str:
    return {bool: "a boolean", int: "an integer", float: "a number", list: "a list"}.get(
        type(template), "a string"
    )


def _value_ok(template: Any, value: Any) -> bool:
    """Does `value` have the type of the field's default? bool is not an int here, and an int is
    fine for a float field (TOML `2` is an int)."""
    if isinstance(template, bool):
        return isinstance(value, bool)
    if isinstance(template, int):
        return isinstance(value, int) and not isinstance(value, bool)
    if isinstance(template, float):
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if isinstance(template, list):
        return isinstance(value, list) and all(isinstance(v, str) for v in value)
    return isinstance(value, str)


def load_config_report(explicit_path: str | None = None, strict: bool = False) -> ConfigReport:
    """The one place config files are read, merged and checked.

    Both modes check every section and value against the type of its DEFAULT (never the merged
    value, which an earlier file may have set), so a wrong type stops early and clearly instead
    of crashing later (`subprocess.run(timeout="7200")`).
    strict=True is for every command except doctor: the first problem raises ConfigError. That is
    an explicit --config file that does not exist, a file that cannot be read or parsed, a
    section or value of the wrong type, and a key that the project file must not set
    (PROJECT_KEYS). The last one is an error and not a warning: a run that goes on without the
    key would, for example, write to another folder. strict=False never raises. It skips what it
    cannot use (the key keeps the value it had) and lists each as a problem. `pdf2wiki doctor`
    reports them."""
    report = ConfigReport(Config(), explicit=bool(explicit_path))
    cfg = report.config
    defaults = Config()

    def problem(p: ConfigProblem) -> None:
        if strict:
            raise ConfigError(p)
        report.problems.append(p)

    for path in config_candidates(explicit_path):
        # a file that the user names with --config is the user's choice, also when it is this one
        untrusted = not explicit_path and path == PROJECT_CONFIG
        if not os.path.exists(path):
            if strict and explicit_path:  # the default search paths stay optional
                raise ConfigError(ConfigProblem(path, "missing", "--config file does not exist"))
            report.files.append(ConfigFileInfo(path, False))
            continue
        try:
            with open(path, "rb") as f:
                data = tomllib.load(f)
        except (OSError, ValueError) as e:  # ValueError: TOMLDecodeError and UnicodeDecodeError
            report.files.append(ConfigFileInfo(path, True))
            kind = "read" if isinstance(e, OSError) else "parse"
            problem(ConfigProblem(path, kind, _shown(str(e), 200)))  # it can quote a key
            continue
        report.files.append(ConfigFileInfo(path, True, data))
        for raw_section, value in data.items():
            if raw_section in SECTIONS:
                continue
            section = _shown(raw_section)
            # `[[book]]` (a list of tables) is the shape of a batch books file, so it is no typo
            if (
                section == "book"
                and isinstance(value, list)
                and all(isinstance(v, dict) for v in value)
            ):
                continue
            if not isinstance(value, dict):  # a key above every [section] header
                owners = [
                    s for s in SECTIONS if section in {f.name for f in fields(getattr(defaults, s))}
                ]
                hint = f" (it belongs in [{owners[0]}])" if owners else ""
                msg = f"top-level key {section}{hint}: keys belong in a [section]; pdf2wiki ignores it"
                report.warnings.append(ConfigProblem(path, "unknown", msg, "", section))
                continue
            msg = f"unknown section [{section}]{_did_you_mean(section, SECTIONS)}; pdf2wiki ignores it"
            report.warnings.append(ConfigProblem(path, "unknown", msg, section))
        for section in SECTIONS:
            if section not in data:
                continue
            if not isinstance(data[section], dict):
                msg = f"[{section}] must be a table, not {type(data[section]).__name__}"
                problem(ConfigProblem(path, "type", msg, section, "", "a table"))
                continue
            obj = getattr(cfg, section)
            fresh = getattr(defaults, section)
            valid = {f.name for f in fields(obj)}
            for key, value in data[section].items():
                if key not in valid:
                    key = _shown(key)
                    hint = _did_you_mean(key, sorted(valid))
                    msg = f"unknown key {key} in [{section}]{hint}; pdf2wiki ignores it"
                    report.warnings.append(ConfigProblem(path, "unknown", msg, section, key))
                    continue
                if untrusted and (section, key) not in PROJECT_KEYS:
                    msg = (
                        f"[{section}] {key} is not allowed in the project file, because that file "
                        f"can come from someone else. Set it in {USER_CONFIG}, or name the file "
                        f"with --config {path} if you trust it"
                    )
                    problem(ConfigProblem(path, "untrusted", msg, section, key))
                    continue
                template = getattr(fresh, key)
                if not _value_ok(template, value):
                    exp = _type_name(template)
                    msg = f"[{section}] {key} must be {exp}, not {type(value).__name__}"
                    problem(ConfigProblem(path, "type", msg, section, key, exp))
                    continue
                limits = _RANGES.get((section, key))
                exp = _text_problem(value, untrusted)
                if limits is not None and not limits[0] <= value <= limits[1]:  # also stops `nan`
                    exp = f"from {limits[0]} to {limits[1]}"
                if exp:
                    msg = f"[{section}] {key} must be {exp}"
                    problem(ConfigProblem(path, "value", msg, section, key, exp))
                    continue
                choices = _CHOICES.get((section, key))
                if choices is not None and value not in choices:
                    exp = f"one of {', '.join(choices)}"
                    msg = f"[{section}] {key} must be {exp}, not '{_shown(value)}'"
                    problem(ConfigProblem(path, "value", msg, section, key, exp))
                    continue
                if isinstance(template, float) and isinstance(value, int):
                    value = float(value)
                setattr(obj, key, value)
    return report


def load_config(explicit_path: str | None = None, strict: bool = True) -> Config:
    """Load config, merging user config then project-local config over defaults.
    See load_config_report for the strict and lenient modes."""
    return load_config_report(explicit_path, strict).config
