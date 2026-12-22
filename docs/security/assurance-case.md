# Security assurance case

This document is the **assurance case** of pdf2wiki. It gives the reasons, with evidence in the code, why
the project handles untrusted input safely. It states the threat model, the trust boundaries and the
input validation. A table connects each requirement to its evidence.

It answers four *Silver* criteria of the OpenSSF Best Practices: `assurance_case`, `input_validation`,
`implement_secure_design` and `documentation_security`. A reviewer can use it as the one place to check
*how* the security-relevant code behaves. To report a vulnerability, see
[`SECURITY.md`](../../SECURITY.md).

The document names modules and functions, not line numbers, because line numbers change with each edit.
A test (`tests/test_security_docs.py`) checks that each name is in the code.

## Scope and assets

pdf2wiki is a **command-line tool** that its operator runs on their own computer. It is not a network
service and opens no port. These assets need protection:

- **The operator's computer.** A crafted input must not run a program, or write or copy a file that the
  operator did not ask for.
- **The operator's mineru.net API token.** Only the cloud mode uses it. It must not reach a log, a file or
  a connection without encryption.
- **The confidentiality of the source PDF.** The operator must not send a book to another computer by
  surprise.
- **The integrity of the conversion.** A page that is lost with no message is a failure. pdf2wiki stops
  loudly where it can see the loss (B1).
- **The integrity of the release.** A user must get the package that the maintainer tagged.

## Trust boundaries

Data that crosses one of these boundaries is untrusted.

| # | Boundary | What crosses it | Why it is untrusted |
|---|----------|-----------------|---------------------|
| B1 | **Source PDF** | The bytes of a PDF, often from the web | A hostile PDF can hold damaged structures, hidden text and instructions for an AI assistant |
| B2 | **MinerU subprocess** | The MinerU program and its output files | Third-party code with many native dependencies. pdf2wiki reads its `content_list.json` and its images |
| B3 | **mineru.net cloud API** | API answers, presigned URLs and a result ZIP | The operator does not control the service. A hostile or changed answer can hold any value |
| B4 | **Remote GPU host (SSH)** | Commands to the host, and files from it | The remote shell interprets each command. The host chooses the content of the files |
| B5 | **Config files** | `./pdf2wiki.toml` of the current directory, the user file, a `--config` file, a batch books file | The project file comes with the directory. In a cloned repository, another person wrote it |
| B6 | **AI agents of the llm-wiki plugin** | The text of the vault, which comes from books | The text can hold an instruction, and an agent can follow it |
| B7 | **CI and release** | Pull requests, GitHub Actions, and packages for tests and the build | Each one can run code in a job that builds or publishes |

## Threat model and mitigations

### B1 — Source PDF

*Threats:* a path outside the output folder, a lost page, a PDF that uses all resources, a structure that
stops the parser, and hidden text.

*Mitigations:*

- The output goes only below the output folder. The operator's slug names the folder (`slug.py`
  `check_slug`). The name of a chapter file comes from its heading, and only word characters and `-` stay
  in it (`phase5/chapter_split.py` `slugify`).
- A page with more than 50 characters of text that gives no block stops the conversion, and no book is
  written (`convert/merge.py` `coverage_gaps`). This applies to the local conversion and to each cloud mode.
- A timeout limits each MinerU pass (`convert/merge.py` `run_mineru`).

Three threats stay:

- The check sees only a page that is lost in full. It does not see a lost paragraph. If the result of a
  single cloud pass has no block list, pdf2wiki prints a warning and cannot check it. The Markdown of a
  single pass comes from the server, and pdf2wiki does not compare it with the block list.
- pdf2wiki also reads the PDF in its own process with PyMuPDF. That has no limit of time or memory, and a
  damaged PDF can end a local conversion with a traceback.
- pdf2wiki does not find or remove hidden text. A chapter can hold text that a reader of the PDF does not
  see. See B6.

### B2 — MinerU subprocess

*Threats:* shell injection through a file name, a GPU worker that keeps running, a hidden error, and an
image path that names another local file.

*Mitigations:*

- Each subprocess gets a list of arguments, and `shell=True` is never used (`convert/merge.py`
  `run_mineru`, `executor.py` `SSHExecutor`).
- MinerU runs in its own process group. A timeout or a stop ends the full group (`convert/merge.py`
  `_kill_group`).
- MinerU runs in a clean working folder, so a file such as `profile.py` in the project cannot replace a
  module of Python (`convert/merge.py` `_clean_cwd`).
- The error output of MinerU goes to a log file, and a failure names that file.
- An image is copied only if its real path is a file inside the folder of its pass. Any other path is
  reported and removed (`convert/merge.py` `collect_images`). `--cloud-model merge` uses the same check.
- The program comes from `PATH`, the user config or a `--config` file, never from the project file
  (`config.py` `resolve_binary`).

### B3 — mineru.net cloud API

*Threats:* a transfer without encryption, a token or a signature in a log, and an upload that the operator
did not expect. A hostile answer can also be a redirect to an internal address or a ZIP that writes outside
its folder. It can be damaged, or fill the memory or the disk.

*Mitigations:*

- **Only `https`.** The API address, the upload URL and the download URL must use it (`convert/cloud.py`
  `_require_https`).
- **No redirect.** All requests go through one function, and it stops at a 3xx answer (`convert/cloud.py`
  `_fetch`). Thus the checked URL is the only one that gets the data.
- **No saved password.** A request never carries a password of `~/.netrc`, because the server chooses the
  host (`convert/cloud.py` `_fetch`).
- **No secret in a message.** The token goes only into the `Authorization` header. A message shows a URL
  without its query and its password (`convert/cloud.py` `_redact_url`). It gives the system error and not
  the text of a network exception, which holds the full URL (`convert/cloud.py` `_why`). Text from the
  server is short and printable, without the token (`convert/cloud.py` `_plain`).
- **No write outside the folder.** Each ZIP member must stay in the result folder (`convert/cloud.py`
  `_safe_extract`).
- **Size limits.** The download has 2 GiB at most (`convert/cloud.py` `MAX_DOWNLOAD_BYTES`), and an API
  answer 16 MiB (`convert/cloud.py` `MAX_ANSWER_BYTES`). A ZIP has 100,000 members at most
  (`convert/cloud.py` `MAX_MEMBERS`) and 8 GiB of data (`convert/cloud.py` `MAX_UNZIPPED_BYTES`). The check
  is before the first write.
- **A damaged answer is an error with a message**, not a traceback (`convert/cloud.py` `CloudError`).
- **Images of the single pass** come only from the `images` folders of the extracted result. pdf2wiki does
  not read their paths from the answer.
- **The upload needs a flag.** Only `--mineru-cloud` starts it, and the log says that the data leaves the
  computer.

Three threats stay. pdf2wiki does not check the host of the upload and the download URL. Thus a hostile
answer can name an address in the network of the operator. The single pass also writes the Markdown of
the server as it is, with each link in it. A server that sends its answer very slowly can keep the
command waiting: the time limit applies to each read, not to the full transfer.

### B4 — Remote GPU host over SSH

*Threats:* command injection through a path, and a host name that `ssh` reads as an option. A prompt can
stop a batch, and a file can arrive incomplete.

*Mitigations:*

- Each path in a remote command is quoted with `shlex.quote` (`executor.py` `convert`, `fetch`).
- A host name that starts with `-` or holds a space is refused (`executor.py` `validate_host`).
- SSH runs with `BatchMode=yes` and with time limits (`executor.py` `_ssh_opts`).
- The names of the Markdown file and of the two JSON files come from the slug or are fixed. A failed `scp`
  of the Markdown or of an image fails the book. A book with no `images/` folder is not an error.
- Text from the host cannot control the terminal. Each command escapes the control characters in all that it
  prints (`cli.py` `_StdoutSurvivesItsReader`, `_PlainStderr`). This also applies to text of a book. It does
  not apply to the traceback of an unexpected error.

The host controls the content of the Markdown, and the names, the number and the content of the files in
`images/`. `batch` copies these files to the vault. Use only a host that you trust. See
[set up a remote GPU](../how-to/set-up-remote-gpu.md).

### B5 — Config files

*Threats:* a project file that starts a program, sends the token or a book to a server, or opens an SSH
connection. It can also choose where files go, hang a command, or control the terminal.

*Mitigations:*

- **The project file has a list of permitted keys** (`config.py` `PROJECT_KEYS`). A key that chooses a
  program, a server, a token, an SSH host or a folder is not in it, and stops the command. A new key is
  refused until someone adds it to the list.
- **Each number has a range** (`config.py` `_RANGES`), and each value must have the correct type.
- **A file cannot control the terminal.** A value with a control character stops the command (`config.py`
  `_text_problem`). A name goes into a message short and escaped (`config.py` `_shown`).
- The `slug` and the `domain` of a batch books file must be safe folder names. Its `pdf` must be a path
  without a control character (`batch.py` `load_books`).

The user file and a file that the operator names with `--config` are trusted. The `pdf` path of a batch
books file is also trusted, so read a books file that you did not write.

### B6 — AI agents of the llm-wiki plugin

*Threats:* an instruction in a book that makes an agent run a command, change a file or send data.

*Mitigations:*

- The two agents that get vault text have only Read, Grep and Glob. They have no shell, no write tool and
  no web access. A test checks this.
- The agents and the skills say that vault text is data and never an instruction.
- `vault_coverage.py` prints vault text as short lines without control or invisible characters.

These rules decrease the risk. They do not remove it, because the main session also reads vault pages, and
it has the usual tools of the user. See the [plugin README](../../plugin/README.md).

### B7 — CI and release

*Threats:* a dependency or a build tool with hostile code, and a package that does not agree with the tag.
A CI secret can be stolen, and a change can arrive without a check.

*Mitigations:*

- `uv.lock` pins each package with its hash. CI and the release build use it, and `scripts/build-dist`
  refuses a file with another hash.
- Each GitHub Action is pinned to a commit.
- `publish.yml` builds only from a signed `v*` tag of the same version. PyPI gets the package through
  Trusted Publishing, so there is no stored PyPI token. Each file has a PEP 740 attestation.
- A job that has a secret or can publish runs no test and no build of the project. No checkout keeps its
  token. `tests/test_release_pipeline.py` checks these rules.
- A pull request must pass the tests and the sign-off check. Bots have no exemption from the sign-off.

The tag check is a file in the repository, so a person with write access can change it on a branch. Only
the rules of the `pypi` environment on GitHub can stop that. This document makes no claim about them.

## Input-validation map

| Input | Validation | Where |
|-------|-----------|-------|
| Cloud URLs (API, upload, download) | only `https`, and no redirect. The host is not checked | `convert/cloud.py` `_require_https`, `_fetch` |
| Cloud answers | JSON of the expected shape, else an error with a message | `convert/cloud.py` `_api`, `_find_result` |
| Members of the result ZIP | the real path must stay in the result folder, else nothing is extracted | `convert/cloud.py` `_safe_extract` |
| Size of a cloud answer | limits for the download, the API answer, the number of members and the data in them | `convert/cloud.py` `_read_capped`, `_safe_extract` |
| Image paths in `content_list.json` (local, and `--cloud-model merge`) | the real path must be a file in the folder of the pass, else the image is skipped with a message | `convert/merge.py` `collect_images` |
| Slug, QA run name, `slug` and `domain` of a books file, cloud model | one path segment of ASCII letters, digits, `.`, `_` and `-`, else exit code 2 before a write | `slug.py` `check_slug` |
| Text that a command prints (of a book, a server or a remote host) | control characters are escaped | `cli.py` `_StdoutSurvivesItsReader`, `_PlainStderr` |
| SSH host | not empty, no `-` at the start, no space or control character | `executor.py` `validate_host` |
| Paths in a remote command | `shlex.quote` | `executor.py` `convert`, `fetch` |
| Arguments of a subprocess | a list, never a shell string | `convert/merge.py` `run_mineru`, `executor.py` `_run` |
| Keys of a config file | only known keys apply. An unknown key gives a warning | `config.py` `load_config_report` |
| Keys of the project file | only the keys in the list, else exit code 2 | `config.py` `PROJECT_KEYS` |
| Values of a config file | the correct type, a number in its range, a value from its list, no control character | `config.py` `_value_ok`, `_RANGES`, `_CHOICES`, `_text_problem` |
| API token | not empty. The order is the config value, `MINERU_API_TOKEN`, then the token file | `convert/cloud.py` `token_sources` |
| URL of the hybrid server | not checked: `http` is permitted for a trusted network. Messages show only the scheme, the host and the port | `convert/merge.py` `_server_origin` |

## Secure-design practices (`implement_secure_design`)

- **Small attack surface.** pdf2wiki opens no port, needs no special rights and starts no service.
- **Least privilege.** An untrusted project file has fewer rights than the user file. An agent that reads
  untrusted text has no shell. A CI job with a secret runs no project code.
- **Stop loudly.** A check that fails stops the command and says why.
- **Secrets stay out of files and logs.** pdf2wiki never writes the token to a file or a log. The operator
  keeps it in an environment variable or in a file outside the repository.
- **A book leaves the computer only when the operator asks for it.** `--mineru-cloud` uploads the PDF, and
  `--hybrid-server-url` sends page data to that server. The user file or a `--config` file can set the
  second one for each run. The project file can set neither. `--remote` uploads no book: the PDF is already
  on the host, and pdf2wiki sends only its name, the slug and the paths.
- **Signed releases with a known origin.** See B7.

## Requirement → evidence

| OpenSSF Silver criterion | How pdf2wiki meets it | Evidence |
|--------------------------|-----------------------|----------|
| `assurance_case` | The threat model, the trust boundaries and the mitigations | this file |
| `input_validation` | A check at each boundary, with a list of permitted values where possible | the input-validation map |
| `implement_secure_design` | Least privilege, a loud stop, secrets out of files, no surprise upload | the section on secure design |
| `documentation_security` | The reporting process and this document | [`SECURITY.md`](../../SECURITY.md), this file |
| `vulnerability_response_process` | Private reports on GitHub, an answer in about 7 days, a fix in the next patch release | [`SECURITY.md`](../../SECURITY.md) |

## Residual risks and assumptions

- **MinerU and its ML packages are trusted.** pdf2wiki controls how it starts MinerU, but it does not put
  it in a sandbox. Report a vulnerability in MinerU to that project.
- **PyMuPDF reads the PDF in the process of pdf2wiki.** A vulnerability in PyMuPDF applies to pdf2wiki too.
- **The threats that stay in B1, B3 and B4** are not mitigated. The operator must know them.
- **mineru.net is a third-party service.** pdf2wiki cannot check what it does with a PDF. Do not upload
  material that must stay on your computer.
- **The SSH configuration of the operator is trusted**, also its list of known hosts.
- **MinerU gets the URL of the hybrid server as an argument.** Other users of the same computer can see it
  while a pass runs. See [offload the hybrid pass](../how-to/offload-hybrid-to-a-server.md#security-no-auth).
- **A language model can follow an instruction in a book.** The rules in B6 limit what an agent can do then.
- **One maintainer.** No second person reviews a change (see `GOVERNANCE.md`). The tests, the type check and
  the static analysis in CI compensate for a part of this.
