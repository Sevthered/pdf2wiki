# Configuration reference

pdf2wiki reads an optional TOML config file. Every field has a built-in default, so a config file is
optional — you only set what you want to change.

## Resolution order

pdf2wiki layers configuration from lowest to highest precedence:

1. Built-in dataclass defaults (documented below).
2. User config: `~/.config/pdf2wiki/config.toml`.
3. Project config: `./pdf2wiki.toml` (current directory) — overrides the user config, but it can set
   [only some of the keys](#keys-that-the-project-file-can-set).
4. `--config PATH` — when given, it is the *only* file read (skips 2 and 3). It can set every key.

pdf2wiki ignores an unknown section or key, but it prints a `warning:` line that names the file, the
section and the key. When a known name is close, the line gives it, for example `timout` (did you
mean `timeout`?). `doctor` shows the same warning.

A missing file in the search paths (2 and 3) is skipped. A `--config`
file that does not exist stops every command with exit code `2`. So does a file that cannot be
read or parsed, and a value of the wrong type. A value that the key does not take also stops it,
such as `links = "obsidain"` or `seg = 0`, and a key that the project file cannot set. `doctor` is the
exception: it reports the problem and goes on without the value.

## Keys that the project file can set

The project file comes with the current directory. In a cloned repository or an extracted archive,
another person wrote it. Thus it can set only the keys in this table:

| Section | Keys |
|---------|------|
| `[mineru]` | `effort` |
| `[convert]` | `timeout`, `gap`, `seg`, `maxrun`, `tiny_px2` |
| `[qa]` | `dpi`, `seed`, `pages` |
| `[mineru_cloud]` | `model_version`, `language`, `extra_formats`, `poll_timeout`, `max_pages`, `retries`, `retry_base_delay`, `poll_max_transient` |
| `[output]` | `links` |

The project file cannot set the other keys. They start a program, or choose a server, a token, an
SSH host or a folder:

- `[mineru]`: `binary`, `model_source`, `hybrid_server_url`
- `[convert]`: `out_root`, `workdir`
- `[qa]`: `root`
- `[mineru_cloud]`: `token`, `token_file`, `base_url`
- `[output]`: `vault`
- `[remote]`: all keys

When the project file sets one of them, each command stops with exit code `2` and names the key.

Set such a key in the user config. If you wrote the project file or you trust it, you can also name
it: `pdf2wiki --config pdf2wiki.toml convert ...`. pdf2wiki then does not read the user config.

## Limits of the numbers

A number out of its range stops the command. `nan` and `inf` are never in the range.

| Key | Lowest | Highest |
|-----|--------|---------|
| `[convert]` `timeout` | 1 | 604800 |
| `[convert]` `gap` | 0 | 1000 |
| `[convert]` `seg` | 1 | 10000 |
| `[convert]` `maxrun` | 1 | 1000 |
| `[convert]` `tiny_px2` | 0 | 100000000 |
| `[qa]` `dpi` | 1 | 1200 |
| `[qa]` `seed` | -9223372036854775808 | 18446744073709551615 |
| `[qa]` `pages` | 1 | 10000 |
| `[remote]` `connect_timeout` | 1 | 3600 |
| `[remote]` `convert_timeout` | 1 | 604800 |
| `[remote]` `fetch_timeout` | 1 | 604800 |
| `[remote]` `reap_grace` | 0 | 604800 |
| `[remote]` `max_consec_fail` | 0 | 1000 |
| `[mineru_cloud]` `poll_timeout` | 1 | 604800 |
| `[mineru_cloud]` `max_pages` | 1 | 10000 |
| `[mineru_cloud]` `retries` | 1 | 100 |
| `[mineru_cloud]` `retry_base_delay` | 0 | 3600 |
| `[mineru_cloud]` `poll_max_transient` | 0 | 1000 |

No text value can hold a control character. In the project file, a text value can have 100 characters at
most.

## Example

This is a user config, `~/.config/pdf2wiki/config.toml`:

```toml
[mineru]
model_source = "huggingface"
effort = "high"

[convert]
out_root = "~/pdf2wiki/out"
timeout = 7200
seg = 40
maxrun = 25

[qa]
pages = 20
dpi = 140

[remote]
host = "gpu-box"
books_dir = "/mnt/d/Books"

[output]
vault = "~/Obsidian/MyVault"
links = "obsidian"
```

## `[mineru]`

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `binary` | string | `""` | Path to the `mineru` executable. Empty means discover `mineru` on `PATH`. |
| `model_source` | string | `"huggingface"` | Sets `MINERU_MODEL_SOURCE` for the MinerU subprocess. |
| `effort` | string | `"high"` | Hybrid/VLM effort. `high` enables image/chart/diagram analysis. |
| `hybrid_server_url` | string | `""` | Offload the hybrid VLM pass to this OpenAI-compatible MinerU server (`hybrid-http-client -u URL`). The pipeline pass stays local. Empty = local hybrid. Set by `--hybrid-server-url`. See [offload the hybrid pass](../how-to/offload-hybrid-to-a-server.md). |

## `[convert]`

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `out_root` | string | `"~/pdf2wiki/out"` | Root for converted output. A book lands in `<out_root>/<slug>/`. |
| `workdir` | string | `"~/.pdf2wiki/run"` | Clean working directory for MinerU subprocesses (avoids stdlib-shadow crashes — see [design principles](../explanation/design-principles.md)). |
| `timeout` | int (s) | `7200` | Timeout per MinerU pass in local mode. |
| `gap` | int (pages) | `3` | Merge rich pages into one hybrid run if the gap between them is ≤ this. |
| `seg` | int (pages) | `40` | Pipeline segment size. The base pass runs in chunks of this many pages. |
| `maxrun` | int (pages) | `25` | Cap on the length of a single hybrid run (bounds VRAM). |
| `tiny_px2` | int (px²) | `2500` | Caption-less images smaller than this are dropped as decorative noise. |

## `[qa]`

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `root` | string | `"~/pdf2wiki/qa"` | QA output root. |
| `dpi` | int | `140` | Page-render resolution for sample PNGs. |
| `seed` | int | `42` | RNG seed for reproducible page sampling. |
| `pages` | int | `20` | Default number of pages to sample. |

## `[remote]`

Experimental — SSH-driven remote conversion. See [configure a remote GPU host](../how-to/set-up-remote-gpu.md).

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `host` | string | `""` | SSH host (e.g. `user@gpu-box` or a `~/.ssh/config` alias). Empty means local execution. |
| `books_dir` | string | `""` | Directory on the remote host that holds the source PDFs. |
| `workdir` | string | `"~/pdf2wiki-remote"` | Remote working directory (holds `logs/`). |
| `connect_timeout` | int (s) | `8` | SSH connect timeout for the one-time connectivity check. |
| `convert_timeout` | int (s) | `7200` | Timeout for a remote conversion. |
| `fetch_timeout` | int (s) | `600` | Timeout for each `scp` pull of the `.md` and `images/` of a converted book. The pull of `blocks.json` and `book.json` uses this value, but 120 s at most. |
| `reap_grace` | int (s) | `120` | Extra local wait after `convert_timeout`. The remote `timeout` stops the conversion first, so no job stays on the GPU. |
| `max_consec_fail` | int | `3` | The number of book failures in sequence before `batch --remote` checks the SSH host again. If the check fails, the batch stops. A local batch never stops this way, because the local check always passes. |

## `[mineru_cloud]`

Fully-managed [mineru.net](https://mineru.net) Cloud conversion (`--mineru-cloud`) — no GPU, no local
MinerU. **⚠ Uploads the PDF to a third-party cloud (OpenDataLab, CN-hosted). Do not use for material you
cannot send offsite.** See [convert in the cloud](../how-to/convert-in-the-cloud.md).

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `token` | string | `""` | Bearer token. Empty → falls back to env `MINERU_API_TOKEN`, then `token_file`. **Prefer env/file so the token never lands in a committed config.** |
| `token_file` | string | `""` | Path to a file that holds the token (e.g. `~/.mineru_net_token`), kept out of VCS. |
| `base_url` | string | `"https://mineru.net/api/v4"` | Precision API base URL. |
| `model_version` | string | `"pipeline"` | Default cloud model when `--cloud-model` is not given: `pipeline` (code-safe, flat indent) · `vlm` (indent/tables, corrupts code) · `MinerU-HTML`. (`merge` is a CLI-only pseudo-model, not a config value.) |
| `language` | string | `"en"` | OCR language hint (mineru.net defaults to `ch`). |
| `extra_formats` | list | `[]` | Extra output formats to request, e.g. `["latex"]` for formula-heavy books. |
| `poll_timeout` | int (s) | `1800` | How long pdf2wiki waits for a cloud task before it stops and reports a timeout. |
| `max_pages` | int | `200` | Per-file page cap (mineru.net Precision limit). Larger PDFs fail fast rather than truncate. |
| `retries` | int | `3` | Attempts for each submit, upload and download call. Only a temporary error starts a new attempt. |
| `retry_base_delay` | float (s) | `2.0` | Base of the exponential backoff between attempts. The delay is random up to the backoff value, and 30 s at most. |
| `poll_max_transient` | int | `5` | Temporary poll errors in sequence that pdf2wiki accepts. At the next error, pdf2wiki stops the wait and reports the error. It does not cancel the task on mineru.net. The wait after poll error *n* is `min(30, 6 × n)` s, not `retry_base_delay`. A successful poll sets the count to zero. |

## `[output]`

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `vault` | string | `""` | Optional final placement root (e.g. an Obsidian vault). When set, `batch` copies each book's chapters to `<vault>/<domain>/<slug>/`. |
| `links` | string | `"off"` | The cross-reference style of `batch`: `off`, `obsidian` or `markdown`. `--links` wins over it. Another value stops the command with exit code 2. |

## Environment

pdf2wiki sets `MINERU_MODEL_SOURCE` (from `[mineru] model_source`) for the MinerU subprocess and
otherwise inherits your environment. There is no environment-variable override layer for the config
fields above — use a config file or CLI flags.

One exception: **`MINERU_API_TOKEN`** is read for `--mineru-cloud` when `[mineru_cloud] token` is empty
(precedence: config `token` → env `MINERU_API_TOKEN` → `token_file`). The token is never logged or written
to disk by pdf2wiki.
