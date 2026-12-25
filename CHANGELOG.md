# Changelog

All notable changes to this project are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed
- **Code comes from the page when the two passes disagree.** When the PDF text layer did not confirm the
  hybrid code, `convert` kept the pipeline tokens with approximate indentation. Now it reads the block
  from the positions of the glyphs on the page: characters, spaces, indentation and blank lines. When no
  MinerU pass has the same characters, a comment says so. A block keeps the pipeline tokens when the
  reading would lose a line or repeat a line of another block, or when it has tabs. A caption or a margin note inside a code box becomes
  text. This applies to local and remote mode, not to cloud mode yet. The merge reports `code_read` and
  `code_read_alone`.
- **The layout of code comes from the page.** When a MinerU pass has the characters that the page shows, the
  block gets the spaces, the blank lines and the indentation of the page. A backslash that MinerU added,
  such as `\${HOME}`, goes. When both passes agree and the hybrid pass joined a long line, it stays joined, because the lines that the page
  wraps are often not valid code. Tabs stay. This applies to local and remote mode. The merge reports
  `code_laid_out`. Correct code gets fewer comments that its indentation may be broken, because the page
  confirms it.

### Fixed
- **Captions and sentences beside a block are no longer lost.** MinerU can attach the caption of a listing, or
  the sentence before or after a block, to the block itself (`code_caption`, `code_footnote`,
  `image_footnote`, `table_footnote`, `chart_footnote`). `convert` never wrote these to the Markdown, and
  gave no sign. Four books lost 38 texts, such as "Take the following steps:". Now a listing caption goes
  above its code, and all other text below its block. A cloud conversion with one pass is not affected,
  because it uses the Markdown of MinerU.

## [0.5.3] - 2026-12-22

### Fixed
- **Code fonts with filler in their width table.** `convert` did not see the code font of some PDFs as
  monospace, such as `mplus1mn` in *Pro Git*, which Asciidoctor PDF makes. The font has a neutral name,
  and its width table has a filler value for each unused code. Thus the converter did not take the code
  indentation from the PDF text layer in the whole book. Now it also measures the glyphs that the page
  draws. A font is monospace when 16 or more different ASCII glyphs on the page have one width, and no
  ASCII glyph has only another width. This check does not accept a font with much Chinese, Japanese or
  Korean text. In a code line with characters that are not ASCII, the width of a column now comes from
  the ASCII glyphs, so a double-width character does not change the indentation.
- **A visible character that the PDF does not give is no longer dropped with no sign.** Some PDFs draw a
  "missing glyph" box, because their font does not have the character. The Python tutorial has three in
  a dictionary key. The text layer gives U+0000 for each, and `phase5` drops a U+0000, so the key became
  `''`. Now `convert` looks at the page. When the page shows a glyph there, the Markdown gets a visible
  U+FFFD, and the log gives the number and the pages. The real character is not in the PDF, so `convert`
  cannot restore it. A glyph that prints as nothing is dropped, as before. This applies to local and
  cloud mode. A single cloud pass has one Markdown file with no pages, so it writes the marks only when
  all such glyphs of the PDF are visible. When `convert` cannot tell, it changes nothing and gives a
  warning.

## [0.5.2] - 2026-12-22

### Fixed
- **The wrong pass can no longer win when the PDF settles it (#192).** When the pipeline and hybrid
  passes disagreed on a code block, `convert` always kept the pipeline tokens. But the pipeline pass
  can lose characters that the PDF has: `17 / 3` became `17 3`, and closing quotes and `...` prompts
  were lost. Now `convert` compares the hybrid code with the PDF text layer. When each line agrees,
  the block gets the characters of the PDF with the indentation of the hybrid code, also after a `...`
  prompt, and no divergence comment. A comment tells when only the VLM gives the indentation. In all
  other cases nothing changes. The rule applies to local and cloud mode. The merge reports it as
  `code_hybrid_vouched`.
- **Code indentation from the PDF text layer (#183).** The pipeline pass removes the leading
  whitespace of code lines. The hybrid VLM guesses the indentation, and its guess can be valid Python
  with the wrong nesting. Now `convert` takes the indentation from the PDF text layer after the merge.
  The PDF draws the indentation as space glyphs, or it puts each line at its indented x position. A
  code font is monospace by its name, or when 16 or more of its used glyphs have one width. Thus a
  Type3 code font with no name is monospace too. The leading width is the drawn spaces plus the x
  position of the line from the left margin of the page, in glyph widths. A code block changes only
  when each line matches one contiguous run of text-layer lines on its page or the next page. All such
  runs must have the same relative nesting, the nesting must not be flat, and there must be no tabs. A
  block that looks like Python and parsed before must parse after. Body-font lines at the start of a
  block that have no text-layer twin, such as a wrapped caption tail, do not stop the match.
  Annotation-legend lines such as `#A Working memory tier` at the end of a block do not stop it
  either. In code that only the VLM read, each line must match, because a line with no twin can be a
  VLM error. The code-verify comment tells when the indentation comes from the text layer. The log
  line `text-layer indent:` gives the count of each result.
- **H1 lines that are not chapters (#180).** `phase5` made a chapter file from each H1 line. In some
  converted books, an H1 is only a chapter number (`# 13`, then `## Java`), a copy of the title
  (`# 9: Podman as a service`, then `# Podman as a service`) or a comment outside a fence. A new step,
  `heading_repair`, repairs these three shapes before the split. It changes a heading only when the
  shape is certain, and `phase5` and `batch` print each repair. They also print a warning for a chapter
  file with a number as its title, with no text, or with the title of an earlier file, and for a title
  that can be a comment. `--links` still links "chapter 13" to a chapter that lost its number line. A
  book with its chapters at H2 and its sidebars at H1 is not repaired yet.
- **A local failure of an offloaded hybrid pass does not blame the server (#167).** With
  `[mineru] hybrid_server_url` set, `convert` added "it must be reachable" and "Fix the server" to each
  failure of a hybrid pass. A full disk or a PDF that cannot be read is not a problem of the server. Now
  `convert` adds this text only when MinerU ran and failed: a timeout, an exit code that is not 0, or no
  result.

## [0.5.1] - 2026-12-22

### Security
- **The project file `./pdf2wiki.toml` can set only some of the keys.** pdf2wiki reads this file from
  the current directory, so another person can be its author. Before, it could set every key. Now it
  cannot set a key that starts a program, or that chooses a server, a token, an SSH host or a folder:
  `[mineru]` `binary`, `model_source` and `hybrid_server_url`, `[convert]` `out_root` and `workdir`, `[qa] root`,
  `[mineru_cloud]` `token`, `token_file` and `base_url`, `[output] vault`, and all of `[remote]`.
  **If your project file sets one of these keys, each command now stops with exit code 2.** Move the
  key to `~/.config/pdf2wiki/config.toml`, or name the file with `--config pdf2wiki.toml`. `doctor`
  reports the key and does not use it. See
  [configuration](docs/reference/configuration.md#keys-that-the-project-file-can-set).
- **An image path from the converter can name only a file of its own pass.** The result of a cloud
  conversion holds a path for each image. With `--cloud-model merge`, an absolute path or a `../`
  path made `convert` copy another local file into the `images/` folder of the book. A hostile
  conversion server could thus put a private file into a book that you share. Now `convert` skips
  such an image, removes the path and prints a warning. The local conversion has the same check. An
  image path that is not a file is removed too. Before, it stayed in the Markdown as a broken link.
  **A new conversion does not delete old files.** If you used `--cloud-model merge` before, look for
  files that are not images in `images/`, in `chapters/images/` and in the copy in your vault.
- **llm-wiki plugin 0.2.2: the agents that get vault text have no shell.** The `knowledge-researcher`
  agent had `Bash`, and it reads book text that other people wrote. An instruction in a page could thus
  try to run a command as the user. Now the agent has only Read, Grep and Glob. The `knowledge-query`
  skill runs the coverage script and gives the agent its output and the vault path. The reviewers of
  `knowledge-review` get a checklist from the vault, and they could be `general-purpose` agents with
  all tools. Now they are the new agent `knowledge-reviewer`, with the same three tools. All four
  assets say that vault text is data and never an instruction. `vault_coverage.py` prints each vault
  text with 120 characters at most and with no control or invisible characters. If you start
  `knowledge-researcher` directly, give it the vault path: it cannot read `KNOWLEDGE_VAULT`.
- **The cloud conversion does not follow a redirect.** pdf2wiki checked that each URL is `https`, but
  only before the first request. A hostile server could answer with a redirect to `http://` or to an
  internal address, and pdf2wiki sent the PDF there again. Now the API call, the upload and the
  download stop at a redirect, and the message names the host. The API token was not sent to the
  new address. An API answer can have 16 MiB at most.
- **A presigned URL does not reach the log.** When an upload or a download failed, the message held the
  full URL with its signature. Now it holds the host, the path and the system error, such as
  `Connection refused`. A password in `base_url`, and a token or a signature that the server
  quotes in its answer, do not reach the log either. For a refused upload, the message has the error
  code of the storage, such as `SignatureDoesNotMatch`, and not its full text.
- **A password in the URL of the hybrid server does not reach the log.** `convert` printed the full
  `--hybrid-server-url` in three messages, and `doctor` printed it when the URL was not valid. Now a
  message shows only the scheme, the host and the port. The error for an unknown command-line option
  does not repeat a URL. MinerU still gets the full URL as an argument,
  so other users of the same computer can see it while the pass runs. See
  [offload the hybrid pass](docs/how-to/offload-hybrid-to-a-server.md#security-no-auth).
- **The build of a release is pinned.** The release workflow downloaded the newest version of the build
  backend each time, and nothing recorded it. Now `uv.lock` is in the repository, and `scripts/build-dist`
  builds with the versions and the hashes in it. CI builds in the same way and tests with the same lock
  file. The release build restores no cache, and it uses one version of uv with a checksum.
- **Only a signed release tag is published.** The release workflow could start on any branch. Now it stops
  when the ref is not a `v*` tag with a valid signature, or when the tag does not agree with the version
  in `pyproject.toml`.
- **`requests` 2.33 or later.** Four published vulnerabilities apply to older versions
  (CVE-2023-32681, CVE-2024-35195, CVE-2024-47081, CVE-2026-25645).
- The Codecov token is in its own CI job, which runs no test and no dependency. No checkout in a workflow
  keeps its GitHub token.
- **The sign-off check has no exemption for bots.** It did not check a commit whose author email holds
  `[bot]`, but anyone can set such an email. Dependabot signs off its commits, so the exemption is gone. The
  check now also fails when it cannot read the list of commits.
- **A number in a config file has a range.** With `seg = 0` or `maxrun = 0`, `convert` ran without end, and a
  very large `dpi` could fill the memory. A timeout can have 7 days at most. Now each command stops with exit code 2 and names the key and
  its range. See [configuration](docs/reference/configuration.md#limits-of-the-numbers).
- **A config file cannot control the terminal.** pdf2wiki printed the name of an unknown key as it was. A
  project file could thus clear the screen or write a line that looks like a message of pdf2wiki. Now
  such a character is escaped, and no text value in a config file can hold a control character.
- **The cloud conversion sends no password of `~/.netrc`.** The server chooses the host of the upload and the
  download. When `~/.netrc` had an entry for that host, pdf2wiki sent the user name and the password to it.
  An entry for the API host replaced the token.
- **Text from outside cannot control the terminal.** A command printed the text of a book, of a server or of a
  remote host as it was, for example a chapter title or a remote log. Now each command escapes the control
  characters in all that it prints. A `pdf` in a books file that is not a usable path is refused.
- **A lost image fails a remote book.** When one image was missing on the remote host, `batch --remote`
  accepted the book with no message. Now the book fails, and the message names the image. A failed copy leaves
  no part of the images, so a new run starts clean.

### Fixed
- **The single cloud pass checks for lost pages.** `--mineru-cloud` with `pipeline`, `vlm` or `MinerU-HTML`
  wrote the result of the cloud with no check. A page that the cloud dropped was lost with no message. Now the
  conversion stops, writes no book and names the pages, as `--cloud-model merge` and the local conversion do.
  **A conversion that ended with a lost page before can now fail.** The result stays in the cache folder.
- **Chapters inside Parts.** Some books put their chapters under Part bookmarks: the Parts are at
  level 1 and the chapters are at level 2. `convert` used only the level-1 bookmarks, so each Part
  became one chapter file. Now a level-1 bookmark that is not chapter-like, with two or more
  chapter-like level-2 bookmarks, is a Part. Its chapters are also chapter boundaries. A
  chapter-like level-1 bookmark is a chapter, and its children are never chapters. A chapter-like
  bookmark starts with a chapter number. The number is alone, with one or two digits, or comes
  after a chapter word, with up to three digits. The chapter words are `Chapter`, `Chap.`, `Ch.`,
  `Lecture`, `Lesson`, `Day`, `Week`, `Module`, `Session`, `Kapitel`, `Chapitre` and `Capítulo`.
  A space, a period, a colon, a comma, a closing parenthesis or a dash comes after the number.
  Examples are `2 Drawing with 2D vectors`, `Chapter 3. Lists` and `Ch. 1 Intro`.
  `Figure 1 Overview`, `Step 1 Install`, `3D Graphics`, `100 Days`, `1.1 Solving` and
  `A.1 Chapter 2` are not chapter-like. The children find the Parts, not the word "Part". Thus
  `Part One`, `I. Foundations` and `Unit 1 Foundations` are Parts too. The numbers of the children
  must be higher than the last chapter number so far. That number goes up with each chapter of a
  Part, and with each level-1 chapter that has the next number. A book can start at chapter 0 or
  chapter 1. Thus children that start again at 1 under `Exercises` after chapter 10 are sections,
  not chapters. A book title such as `40 Algorithms Every Programmer Should Know` does not change
  the chapter number. Each Part can start again at 1 when each child has a chapter word, such as
  `Chapter 1`, and an earlier Part already has chapters. A bookmark with a bare chapter number
  also matches the heading without the number: `2 Drawing with 2D vectors` matches
  `Drawing with 2D vectors`. This match is only on the page of the bookmark or on the next page.
- **Math letters lost as U+FFFD.** MinerU writes U+FFFD for a character above U+FFFF, such as a
  math italic letter. The PDF text layer has the correct character. Now `convert` aligns each
  U+FFFD in a text block, a list item or a code block with the text-layer lines in the same box.
  It writes the character from the text layer at that position. In prose, the character is
  NFKC-folded: a math italic T becomes `T`. In code, the original character stays, so the code
  stays byte-exact. Only a character above U+FFFF replaces a U+FFFD. `convert` compares each
  part that differs from the text layer. The U+FFFD characters in the part stay when their number
  is not the number of characters above U+FFFF in the text layer. `convert` does not repair
  captions, tables and equations. The `convert` log gives the counts. The cloud path
  (`--mineru-cloud`) does not repair U+FFFD yet.
- **Theorem boxes in code fences.** The pipeline layout model can mark a boxed theorem, a
  definition or an example as a code block. The layout relabel now replaces such a block with the
  hybrid text when all of these conditions are true:
  - No text-layer line in the box is monospace.
  - The box holds math. Math is a LaTeX formula, a hybrid equation or table, or a U+FFFD where the
    text layer has a math letter. A LaTeX formula is a `$` span with one letter, a command, `^`, a
    subscript or a math operator, such as `$U$`, `$x_1$` and `$a + b = b + a$`. No space comes
    after the opening `$` or before the closing `$`. A shell or PHP variable, such as
    `$HOME` or `${PATH}`, is not math. Two prices, such as `$5 and x^2 for $10`, are not math.
    A formula that starts with `${ \textbf`, as MinerU writes it, is math.
  - No line after the first line is indented. Indented lines are pseudocode.
  - The lines are prose, with a median length of 40 characters or more. The fence lines do not
    count. A numbered title such as `1.20 definition:` or `Theorem 3.1` cancels this length rule.
  - At least 95 % of the hybrid words are in the text layer, and at least 95 % of the text-layer
    words are in the hybrid text. Thus a VLM that adds or skips a line does not change the text.
    For the second check, the hybrid words include the words in its formulas, such as `\dim`.
    Spaced letters in braces, such as `\mathrm { s y m }`, are one word. A word that a hyphen
    splits at the end of a text-layer line is one word, if the two parts are in the same column.
  - The text-layer side of the two word checks and of the number check uses only the text-layer
    lines inside a hybrid block. A margin note that no hybrid block holds becomes a `Box text:`
    paragraph.
  - No number is changed. `convert` compares the numbers digit by digit, because LaTeX writes
    `2 . 3 9` and the text layer writes a subscript and a superscript as `x12`. A number is changed
    when each side has a digit that the other side does not have. A number on one side only, such
    as an equation number that the hybrid pass did not read, is not a change.

  A running header inside the box does not count against these checks.

  The title of the box becomes bold text, not a heading. Short pseudocode with math stays code.
- **Code and figures that the pipeline called equations.** The pipeline layout model can mark a code
  listing or a figure as an equation. Its formula OCR then writes LaTeX that has no meaning, and the
  code or the figure is lost. The model can also mark a boxed exercise as one code block. The prose,
  the code and the margin notes then go into one fence, and the code loses its indentation. Now
  `convert` compares each pipeline equation and code block with the hybrid layout of the same area.
  When the hybrid pass shows code, a figure or a split box there, the hybrid blocks replace the
  pipeline block. The code tokens and the indentation come from the PDF text layer, not from the
  VLM. Margin notes go into one `Code annotations:` paragraph after the code. The step keeps the
  pipeline block when a code line of the PDF text layer would be lost. It also keeps a pipeline code
  block when the hybrid code has no monospace text to check it. A pipeline equation over code that
  has no monospace text becomes VLM code with a `code-verify` comment. Only hybrid blocks that are
  almost fully inside the pipeline block are used, so no text can occur two times.
  `pdf2wiki qa flags` shows these VLM-only blocks in a new `vlm-only` column. The cloud path
  (`--mineru-cloud`) does not use this step yet.
- **A stop by a signal (#168).** A SIGTERM or SIGHUP during a MinerU pass ended the command with a
  Python traceback and exit code 1. Now the command gives one line on stderr, such as
  `stopped by signal 15 (SIGTERM)`, and then ends by that signal: the shell gives 143 for SIGTERM
  and 129 for SIGHUP. It does not just exit with that code, because bash stops a loop on Ctrl-C only
  when the child died by SIGINT. A batch stops the same way. Ctrl-C gives one line in every command.
  A terminal that is gone after a SIGHUP no longer turns the stop into an I/O error.
- **A signal while MinerU starts (#166).** A SIGTERM, SIGHUP or Ctrl-C that came inside
  `subprocess.Popen` could leave MinerU running in its own session, with the GPU memory. Now the
  signal is held back until MinerU has started, and then MinerU's process group is stopped. The
  signals are not blocked with `pthread_sigmask`, because a child inherits a blocked mask through
  exec: MinerU and its workers would then ignore SIGTERM. A second signal while MinerU is killed no
  longer cuts the kill short.
- **A malformed cloud answer gives a message, not a traceback.** This applies to an answer that is not
  JSON or has another shape, to a damaged result ZIP, and to results that pdf2wiki cannot merge.
  When the damaged file is in the cache, the message names the folder to delete. An answer with status
  200 that is not JSON is now a temporary error, so one HTML page from a gateway does not end a
  conversion. Control characters in a message of the server do not reach the terminal.

## [0.5.0] - 2026-11-30

### Changed
- **llm-wiki plugin 0.2.0.** This is a change to the plugin assets only. The plugin comes from `main`
  through `/plugin marketplace update pdf2wiki`, not through a PyPI release.
  - `knowledge-query` and `knowledge-researcher` run a **coverage check** before they read a page.
    The new script `plugin/scripts/vault_coverage.py` (standard library only) does the count. For each
    term, a Python regular expression, it counts the files in `wiki/concepts/` and `wiki/entities/`
    (subfolders too) whose name, heading or text has the term, without regard to case. A heading is
    `#` to `######` outside the frontmatter and the code fences, so a `#` comment in code does not
    count. The script lists the hit files (15 at most per list), so the researcher gets its candidate
    list with the counts. A term with no hit is widened one time before the verdict "not covered".
    If no term has a name or heading hit, and no read of a page with a text hit answers, the topic is
    "not covered", and the researcher returns at once. The researcher report now starts with a
    **Coverage** line, and the researcher always returns a report. The skill gives the script output
    to the researcher, so the check runs once.
    `knowledge-review` gives no reviewer to a domain that gets no checklist item.
  - `wiki/index.md` and `wiki/domains/` are now read only for a question about the scope of the vault.
  - The plugin uses the book folders that pdf2wiki writes. It reads the era of a book from the `year`
    field in the frontmatter (0.3.0 and later). It finds a cited chapter through the table of
    `<book-slug>-index.md` (0.3.0 and later), because the `NN` file prefix counts files, not chapters.
    It follows the cross-reference links of `phase5 --links` and `pdf2wiki link` (0.4.0 and later).
  - The llm-wiki documents no longer give the old reading order that starts at `hot.md`. The
    reference no longer gives "allowed tools" that the skills do not set.
- **Documentation.** The documents now agree with the code.
  - The CLI reference gives `pdf2wiki qa flags`. The QA how-to uses it as step 5.
  - The configuration reference gives six keys that the loader always read: `fetch_timeout`,
    `reap_grace` and `max_consec_fail` in `[remote]`, and `retries`, `retry_base_delay` and
    `poll_max_transient` in `[mineru_cloud]`.
  - The documentation index links the architecture decision records and the security assurance
    case.
  - The `--help` text of `pdf2wiki qa flags` gives the two flags: `diverged` and `indent`.
  - The how-to guides, the tutorial, the reference and the index of the llm-wiki documents now follow
    ASD-STE100. They have 0 violations, as the other documents in that scope.

### Security
- **A book name cannot leave its output folder (#140).** Before, `qa sample book.pdf ../x` wrote its
  files next to the QA root, not in it. The same was true for `convert --name` and for the `slug` and
  `domain` of a `batch` books file. Now each name must be one folder name: ASCII letters, digits, `.`,
  `_` and `-`, with a letter or a digit first, no `..`, and at most 100 characters. Another name stops
  the command with exit code 2 before it writes a file. `batch` checks the books file before it makes
  the stage folder or connects to the remote host. `phase5 --book` and the `qa review` name do not
  change, because they never become a written path. The new module `pdf2wiki.slug` holds the rule.
- **The mineru.net result has size limits (#141).** The download is streamed and stops past 2 GiB. The
  ZIP is refused with more than 100,000 members or more than 8 GiB of uncompressed data. pdf2wiki
  checks both before it writes a file.

### Fixed
- **`pdf2wiki qa flags` reports a bad file as an error (#142).** A missing path, a folder, invalid
  JSON or JSON of the wrong shape gave a Python traceback and exit code 1. Now each gives one
  `error:` line. The command still reports the other files, and the exit code is 2.
- **PyMuPDF documents are closed (#143).** Nine places opened a PDF and did not close it. They now
  use `with`.
- **`batch` refuses a duplicate slug (#149).** Before, the second book with the same slug was
  skipped as "already done", with no message. The check ignores case, because `Go` and `go` are one
  folder on macOS.
- **A local `batch` converts with its own config (#144).** Before, `batch` did not give the config
  to the converter, so `convert_book` loaded the default config files again. The settings of an
  explicit `--config` file were lost for each book: the MinerU binary, the effort, the hybrid server
  and the segment size. A remote batch is not affected, because the host uses its own config.
- **A cached cloud pass is used only for the same PDF and the same settings (#146).** The single
  cloud pass always used the folder `_cloud`. Thus `--cloud-model vlm` after `--cloud-model pipeline`
  returned the `pipeline` result, and a new PDF under the same slug returned the old result. Now each
  model has its own folder, `_cloud_<model>`. The `.done` file holds the SHA-256 of the PDF and of
  the request settings (`language`, `extra_formats` and the model). A change deletes the pass before
  the upload and runs it again. An empty or damaged `.done` is never trusted. A PDF that pdf2wiki
  cannot read never deletes a cached pass. A merge pass from 0.4.3 or earlier has no hash, so
  pdf2wiki uses it and says that it cannot check it. A single pass from 0.4.3 or earlier, in
  `_cloud`, is not used, because its model is unknown. pdf2wiki says so.
- **A new split removes the chapter files of an earlier split (#147).** `phase5 --apply` wrote the
  new chapter files and removed nothing. Old `NN-<title>.md` files stayed beside the new files, and
  `batch` copied them into the vault. Now `phase5 --apply` removes them from its own `chapters/`
  folder, and a dry run lists them. With `--out`, it only lists them. A file is removed only if its
  frontmatter has the same `book:` and `tags: [book]`, and a file that cannot be removed does not
  fail the book. In the vault, `batch` removes nothing, because a vault file can hold later edits.
  It lists the stale files and records them in the manifest as `vault_stale`.
- **A failed copy at the end of a batch fails only that book (#148).** The image copy into
  `chapters/` and the copy into the vault were outside the error handling. A full disk or a
  permission error there stopped the whole batch. Now the book gets the new manifest status
  `place_failed`, and the batch continues.
- **The watermark scrub never changes code (#151).** After the render, the merge replaced each
  watermark text with a space in the whole document, code blocks too. A short line that repeats on
  most pages could then change the byte-exact code. Now the scrub replaces the watermark only in the
  prose between fenced code blocks. In a code block, it removes only a line that is the whole
  watermark: MinerU can put a page footer into a listing that crosses a page break. It uses the
  fence rules of phase 5.
- **An unknown config key or section gives a warning (#152).** A misspelled key, such as `timout`,
  changed nothing and said nothing. Now each command prints a `warning:` line that names the file,
  the section and the key, with the closest known name. A key above every section header gets the
  name of its section. `doctor` shows it as a warning. A `[[book]]` list of tables is not reported,
  because a batch books file has that shape.
- **A code block that holds its own ``` line stays one block (#153).** The render always used a
  three-backtick fence, so a code body with a ``` line closed the block early. Now the fence is one
  backtick longer than the longest backtick run at the start of a body line. Phase 5 also makes the
  fence longer when `code_unescape` restores a ``` line in the body.
- **Comments refer only to public pages (#158).** 26 comments in the code and the tests named
  pages of the maintainer's private notes, a private research file or a work session. A contributor
  could not read them. Each one now points to a public ADR or doc page, or it gives the reason
  itself. The new test `test_no_private_refs.py` fails if such a name comes back.
- **A cached MinerU pass is used only for the same PDF and the same pass (#145).** `.done` held
  only `ok`, so a new edition under the same `--name`, or a new `effort`, used the old passes with no
  message. Now `.done` is a JSON key: the SHA-256 of the PDF, the pass kind (`pipeline` or `hybrid`),
  the pass arguments and the pages. A changed key runs that pass again, and only that pass. The key
  does not hold pdf2wiki's version, so a merge-only run after a code change still uses every pass,
  without MinerU. The MinerU version, the backend and the server are recorded, not compared. The log
  warns when one book mixes MinerU versions. The local hybrid engine and an offload server are one
  pass kind. A `.done` of 0.4.3 or earlier (`ok`) is used, with one note for the book that names
  those passes. An empty or damaged `.done` is never trusted. An unreadable PDF stops the book
  before a pass and deletes nothing. A new pass is built in `<pass>.new`, and the old pass stays in
  place until the new pass is complete. So a failure, a kill or Ctrl-C never costs a cached pass,
  and a failed pass leaves its output in `<pass>.new`. Ctrl-C, SIGTERM and SIGHUP (the remote
  `timeout`, a lost ssh session) stop the MinerU process group, so no orphan keeps the GPU. A signal
  that is ignored stays ignored, so a conversion started with `nohup` still survives a lost ssh
  session. Each pass runs in `<pass>.new` and logs to `<pass>.new.log`, also the first time, so
  follow that log while a pass runs. A cached pass keeps its own log until a new pass is complete. A
  missing MinerU fails the book only when a pass must run. The recorded server keeps only its scheme, host and
  port.
- **llm-wiki plugin 0.2.1: the docs say what the plugin needs (#154).** The README said that the
  plugin works with any vault in the shape that pdf2wiki produces. But pdf2wiki writes only the book
  chapters, and the plugin reads the `wiki/` pages that an ingest step writes from them. On a vault
  that only pdf2wiki made, the coverage check stopped with exit code 2. The README and the llm-wiki
  docs now say this. `vault_coverage.py` tells a wrong path from a vault with no `wiki/` folder, and
  warns when `wiki/` holds no pages. The skills and the agent show its error to the user and stop.
- **The cloud merge runs the coverage gate (#150).** `--cloud-model merge` did not check that each
  page with real text produced a block. A page that the cloud pipeline pass dropped was lost with no
  message. Now the merge stops with `FAILED coverage`, as the local merge does. The gate runs before
  the vlm pass, so a failed book does not pay for it. The single cloud pass has no block list, so it
  has no gate.
- **The security assurance case cites code by function name (#159).** Its line numbers were out of
  date.

## [0.4.3] - 2026-11-13

### Fixed
- **`convert` and `doctor` refuse a MinerU version that pdf2wiki cannot drive.** MinerU 4.0
  replaced the 3.x CLI with subcommands (`mineru parse`) and replaced the backends with quality
  tiers. A 4.x `mineru` rejects the `-p` and `-b` options that pdf2wiki uses, so every pass failed.
  A MinerU older than 3.4 has no `hybrid-engine` backend. Now `convert` stops before a pass that
  must run, and `doctor` reports a failure, or a warning when another convert path is set. Both show the
  install command: `mineru[all]>=3.4,<4`, or `mineru[core]>=3.4,<4` on a client that offloads the
  hybrid pass. The install documents now ask for MinerU 3.4 or a later 3.x.
- **pdf2wiki turns off MinerU telemetry.** MinerU 4 has usage telemetry, and it is on by default.
  pdf2wiki now sets `MINERU_TELEMETRY_DISABLED=1`, the variable that MinerU 4 reads, for each MinerU
  subprocess that it starts.

## [0.4.2] - 2026-11-13

### Fixed
- **phase 5 replaces a wrong language tag that MinerU gave, when another language verifies.**
  Before, `lang_retag` always kept a specific MinerU tag. MinerU tags Go, Java, C++, JavaScript and
  pseudocode as `python`: 323 blocks in a vault of 24 books. Now a block that fails the check of its
  tag, and passes the check of the language that the keyword heuristic names, gets that language.
  The checks are those of `listings --check`, which now live in `phase5/codecheck.py`. They run on
  the code as `code_unescape` leaves it. A `python` block with a line that only Python writes, such
  as `def f():` or `from os import path`, keeps its tag. `listings --check` uses the same rule. A
  guess with no parser check (pseudocode, html, http) can replace only a `python` tag. The report
  counts the change as `verified`. On the vault, 317 blocks change, and no block of real Python
  changes.
- **A deeply nested TOML or XML block no longer stops `listings --check`.** The check now reports
  `RecursionError` as an error.
- **The heuristic no longer reads a Java typed variable across a line break.** `# Example Query`
  above `K = np.array(` was `Query K = np.array(`. The type and the name must now be on one line.
- **The Mermaid repair keeps labels with `&quot;` delimiters and labels on more than one line
  (#126).**
  - The repair now reads a label with `&quot;` delimiters, such as `C[&quot;k&quot;]`, as a quoted
    label. Before, it closed the label a second time: `C["k')"]`. An arrow inside such a label is
    label text. Before, the repair cut the label at the arrow.
  - `&quot;` closes a label only when `&quot;` opened it. In `F["a {&quot;b&quot;}"]`, the
    `&quot;}` is label text.
  - A label that `&quot;` opens can close at a `"`, such as `C[&quot;k"]`. This close is valid
    only when the end of the line or an arrow comes after the closer. An arrow is `-->`, `---`,
    `==>`, `===`, `-.->`, `-.-`, `--x` or `~~~`. Otherwise, the `"` is label text, such as
    `children["s[0"]]` in a pseudocode label, and the output is the same as in 0.4.1. This is also
    true for a `;`, an edge text such as `-- yes -->`, or a second closer such as `]]`.
  - A label that `'` opens, such as `A['x']` or `A['x"]`, becomes `A["x"]`. Before, it became
    `A["x')"]`.
  - Mermaid accepts a newline in a quoted label. The repair now keeps a label that continues on
    the next line, such as `A["foo` and `bar"] --> B`. Before, it closed the label on the first
    line. The repair joins the lines only when each line between them looks like label text: no
    arrow, no bracket, no quote and no keyword. The same is true for the text before the closing
    `"`. Such a label must have `"` delimiters. The parse-breaker score also counts the quotes of
    such a label as one label.

## [0.4.1] - 2026-11-12

### Fixed
- **The Mermaid repair no longer breaks correct nodes and labels (#123).** Three defects are fixed:
  - Before, the repair removed each bracket after the last closing bracket of a line. Now it removes
    only a bracket that has no opening bracket in the last node of the line, outside the quoted
    labels. Before, a
    circle node `Q(( ))` lost its last `)`, and the subgraph title
    `[Application server A (AS A)]` lost its `]`.
  - An arrow inside a complete quoted label, such as `G["If valid --> vote"]`, is label text.
    Before, the repair cut the label at the arrow. An arrow to a node with a quoted shape, such as
    `F --> G["`, is still an edge, also inside a label.
  - If a repair makes the parse-breaker score of a line or of a block higher, that line or block
    stays as it was.

  On the converted Markdown of 25 books, the repair now changes 33 of 1,306 Mermaid blocks
  differently from 0.4.0. In each block, the change keeps text that 0.4.0 removed or cut. The
  parse-breaker score after the repair goes down from 120 to 109. Books that were converted with
  0.4.0 or earlier can have these defects.

## [0.4.0] - 2026-11-12

### Added
- **Cross-reference links between the chapters of a book.** "figure 6.2", "listing 4.1", "table
  1.3", "section 2.3" and "chapter 5" in the prose become links to their target in its chapter file.
  Each caption gets an anchor. `phase5 --links obsidian|markdown` does this for a new book. The
  default is `off`, so the output does not change unless you ask. The new `pdf2wiki link <dir>`
  command does it for a folder of chapter files that exists, such as a book in a vault. It is a
  dry-run unless you pass `--apply`. The `obsidian` style puts a block id on the caption, such as
  `^fig-6-2`. The `markdown` style puts an `<a id>` on it, which Obsidian does not follow. Both
  styles write relative links. Obsidian
  finds a wikilink target by its file name in the whole vault, and a vault with many books repeats
  file names. A reference is linked only when its target is unique in the book. Code,
  headings, captions and existing links do not change. A second run changes nothing. When a chapter
  title has no number, the number comes from the captions and numbered sections in the file. On 24
  converted books, 4,406 references became links, and each link opens a target that exists.
  `batch --links` and the config key `[output] links` do this for each book of a batch. The
  manifest entry records the style. A config value that is not a style stops the command with
  exit code 2, and `pdf2wiki doctor` reports it.
- **`pdf2wiki compare OLD NEW` compares the Markdown files of two folders.** Use it to check that a
  new version gives the same chapter files as an older version. Before, this check used
  `diff -r -I '^source: '`. That pattern also hides a body line that starts with `source:`. The
  command pairs all files by their path and compares the text of the Markdown files. A file in one
  folder only is a difference, also an image. It removes the frontmatter `source:` line before the
  compare. `--ignore-key` names other keys, and `--no-ignore` compares all keys. `--diff N` shows
  the first lines of each diff, and `--json` prints the report. The exit code is the same as
  for `diff`: `0` same, `1` different, `2` error. On the output of 8 books from 0.3.0 and from
  `main`, the command found 232 of 232 files the same. The command only reads the two folders.
- **`pdf2wiki listings` counts, exports and checks the code blocks of a book.** The command reads a
  folder of chapter files and never changes them. It counts the code blocks for each language and
  chapter file. `--out NEW_DIR` writes each block to its own file, with an `index.json`. A block with
  a "Listing 4.1" caption gets a name such as `02-listing-4-1.java`. `--check` parses each block
  with the Python standard library: Python, JSON, TOML, XML, and a bracket check for brace
  languages. Each failure goes in one class: `fragment`, `wrong-language?` or `error`. Books show
  code in parts, so `--check` always exits with code `0`. On 24 converted books, the check found 354
  blocks with a wrong language tag and 409 blocks that do not parse. In samples, 20 of 20
  `wrong-language?` blocks and 10 of 10 `error` blocks were real defects.

### Fixed
- **A contact address in the PDF author field no longer becomes part of an author name.** Before,
  the author field `Changkun Ou <hi[at]changkun.de>` gave the author
  `Changkun Ou <hi[at]changkun.de>`. That value went into the `authors` frontmatter field of each
  chapter and into the book index page. Now the address is removed before the field is split, so
  the author is `Changkun Ou`. An address is a word that holds `@` or `[at]`. A group in angle
  brackets or parentheses that holds an address is removed as a whole, such as
  `(email: jane@example.com)`. A group without an address stays, such as `(Editor)`. A `book.json`
  that pdf2wiki 0.3.0 wrote can hold the address. `phase5` removes it when it reads the file, and
  checks each author in the file as it checks the PDF field. If the address held `&`, `;` or
  `and`, 0.3.0 split it into parts that are not an address. For such a book, run `phase5 --pdf PDF`
  to read the metadata from the PDF again.

## [0.3.0] - 2026-10-31

### Added
- **Book metadata in every chapter, and a book index page.** `convert` writes `book.json` beside
  `blocks.json`. It holds the title and the authors from the PDF metadata, and the year, the ISBN and
  the publisher from the first pages. `phase5` adds the known fields to each chapter's frontmatter:
  `book_title`, `authors`, `year`, `isbn` and `publisher`. It also adds `pdf_pages: [first, last]`,
  the 1-based PDF pages of the chapter, from `blocks.json`. A field with no value is left out, so a
  book with no metadata keeps the five base fields. `phase5` also writes `<slug>-index.md`, the entry page
  of the book, with one linked table row per chapter file. A new `phase5 --pdf PDF` reads the
  metadata of a book that an older pdf2wiki converted. Without `book.json` or `--pdf`, the ISBN, the
  year and the publisher still come from the copyright page in the text. Remote `batch` and `fetch`
  pull `blocks.json` and `book.json` too, and a missing one does not fail a book.
  **Rules.** Each value comes from one strong source or stays empty. The year comes from a copyright
  line only. An ISBN must pass its checksum. Code fences are never read. Measured on eight
  converted books (four Packt, three Manning, one O'Reilly): every year, ISBN and publisher was
  found, and each one matches the copyright page. On the four books with a `blocks.json`, 97 of 97
  chapter files got a page range. 58 chapters have a printed page in the converted table of
  contents. For all 58, the PDF page minus the printed page is one number per book: 37, 29, 25
  and 27.
- **`pdf2wiki doctor [--remote HOST] [--json]` checks the environment (read-only).** It checks
  Python, PyMuPDF, the config files, MinerU, CUDA, the GPU, and the C compiler. It also checks the
  workdir for files that have stdlib names, free disk space, the hybrid server, the SSH host, and the
  mineru.net token. When SSH fails, it tells you if this machine is on another network. It prints a
  fix for each failed check. It exits with 1 when a check fails. It never prints a token.
  **`pdf2wiki --version`** prints the version.

### Changed
- **Frontmatter writes printable characters as they are.** `title`, `book` and `source` were written
  with `json.dumps`, so `O’Reilly` became `O\u2019Reilly`. A character outside the Basic Multilingual
  Plane, such as an emoji, became two surrogate escapes, and PyYAML loads those as two broken
  halves. A printable character is now written raw. A control character, an invisible space and a
  Private Use Area glyph stay escaped. The value that a YAML parser reads does not change, except
  that the emoji case is now correct.

### Fixed
- **A config value of the wrong type now stops every command with a clear error.** Before, a
  value such as `timeout = "7200"` or `mineru = "x"` loaded as written. The command then crashed
  late with a traceback. Now the command prints `error: <file>: [convert] timeout must be an
  integer, not str` and exits with 2. `pdf2wiki doctor` reports the same problem as a failed
  check, and it goes on with the default for that key. The other commands stop on that value. This
  also applies to the Python API when you call `convert_book` or `convert_book_cloud` without `cfg`.
- **An unreadable config file, a syntax error, and a missing `--config` path now stop every
  command with a clear error (exit 2).** Before, a syntax error ended in a
  traceback. A missing `--config` file was ignored without a word, and the command ran with the
  defaults. The default search paths stay optional. A TOML integer is still fine for a float key,
  also when a second config file sets the same key as a float.
- **A missing or unreadable `token_file` now gives a `CloudError` that names the file.** Before,
  `--mineru-cloud` ended with a `FileNotFoundError` traceback. A `token_file` that is not UTF-8
  gives the same error. The file is still read only when no inline or env token resolves.
- **Text behind real spaces and a `U+00A0` at a line start no longer becomes an indented code
  block (#99).** `symbol_pua` deletes a `U+F020` at the start of a line, and the real spaces behind it
  become indent. The rule for #77 and #98 cuts that indent back. It did not apply when the head
  held a `U+00A0` or a `U+2003` behind the real spaces. Put a Symbol space, four real spaces, a
  `U+00A0` and `text` on a line. That line is a paragraph before the step. The step made it an
  indented code block. With two real spaces, the paragraph moved into the list item above. The rule
  now applies to these heads too. It deletes only the real spaces and tabs that the deletion moved
  into the indent. The `U+00A0` stays, because it is text to CommonMark, and all that follows it
  stays too. This applies to the 16 Unicode space characters that are not ASCII (category Zs). Any
  other character in the head stops the rule, for example a form feed or a `U+0085`. The counters
  do not change. `head_collapsed_f020` counts a line where the deletion would reach four columns.
  Below four columns, the edit counts as `dropped_f020`. Measured with `cmarkgfm` against `main`.
  22,464 lines get a new text. Each one was rendered with 16 different blocks above it and 6 below
  it, 2,156,544 documents. 921,024 documents render as the source now, and they did not before. No
  document renders worse, no visible word changes, and each line is stable on a second pass. A line
  with no such character in its head gets the same text as before. In the rendering grid, 24 shapes
  no longer change their block structure. The fix for #98 below already fixed the other two shapes
  of #99, a marker or a Symbol space in the text.
  **Limits.** The two limits of #98 stay. Under a link label with no destination, the line is
  still a destination. In an HTML `<pre>` block, the real spaces are deleted. When a marker starts
  the text behind the `U+00A0`, the head is not cut back. A Symbol space, four real spaces, a
  `U+00A0`, a `U+F0A1` and ` item` becomes four real spaces, a `U+00A0` and `item`. The marker pass
  deletes the marker, and the line is an indented code block. The output is the same as before.
  The head rule and the marker pass must decide such a line together, and that is #97.
- **Real spaces behind a Symbol space at a line start no longer move a paragraph into a list item
  (#98).** `symbol_pua` deletes a `U+F020` at the start of a line. Every real space behind it is
  content to CommonMark, and the deletion makes that content indent. The rule for #77 cut the head
  back only at four columns, where an indented code block starts. Two or three columns also decide
  the structure. Put a list item, an empty line, and then a Symbol space, two real spaces and
  `text`. That last line is a paragraph after the list. The deletion moved it into the list item.
  The head is cut back now each time the indent grows. The rule keeps the whitespace in front of the
  first Symbol space, as for #77. It applies when that whitespace is less than four columns and the
  head holds only spaces, tabs and Symbol spaces. **The rule now moves any text that starts with an
  ASCII letter.** Before, it also refused text with a bullet marker, a dot or a Symbol space in it.
  Those lines were still moved into a list item, or became an indented code block. The cut-back
  changes only the indent, and a line that starts with a letter is paragraph text at any indent
  below four columns.
  **Counters.** `head_collapsed_f020` still counts only a line where the deletion would reach four
  columns. Below four columns, the cut-back is part of the deletion and counts as `dropped_f020`.
  The step reads one line, so it cannot see the list above it. A line such as a Symbol space, one
  real space and `text` is frequent. A count for each one would make the counter useless to an
  operator. Measured with `cmarkgfm` against `main` and 0.2.11, on 1,394,586 generated lines. The
  lines have 28 different blocks above them and 5 different lines below them. 24,763 lines render as
  the source now, and they did not before. In 140 of them, the deletion had put the line into the
  code block above it. No line renders worse, no visible word changes, and each line is stable on a
  second pass. In the rendering grid, 35 of 7,290 shapes no longer change their block structure. No
  shape of the positional table changes.
  **Limits.** Under a link label with no destination, the line is still a destination. `[note]:` and
  then a Symbol space, a real space and `x` is a paragraph before the step, and nothing after it.
  Before the step, the Symbol space was the destination. The step cannot see the label. Text that
  starts with another letter or a glyph is not moved, so its Symbol space stays when the indent
  grows. A wider rule made the link-label loss worse, and it was not stable on a second pass. One
  limit of #77 also stays. When four columns or more stand in front of the first Symbol space, the
  head is not cut back. In a nested list, the paragraph can then move into a deeper item. In
  an HTML `<pre>` block, the real spaces behind the Symbol space are deleted, and `<pre>` shows
  them. The converter emits no `<pre>` in 1,680 measured files.
- **A Symbol space at a line end or inside the text no longer uncovers a block opener (#96).**
  This is the remainder of #94, which covered the start of a line. `symbol_pua` deletes a `U+F020`
  at the end of a line. `---` and then a Symbol space is paragraph text, and `---` alone is a setext
  underline, so the line above it became a heading. The step also writes a Symbol space inside the
  text as a real space. `#`, a Symbol space and `Title` is paragraph text, and `# Title` is a
  heading. The step reported the two edits as `dropped_f020` and `remap_f020`, the counters for
  harmless edits, and printed no warning.
  The step now keeps the Symbol space in these two places. The counters are `tail_kept_f020` and
  `inner_kept_f020`. Each one counts the Symbol spaces that stay, and neither is part of
  `total_changes`. `phase5` and `batch` print one warning for each.
  **The two rules are whitelists, and the two read the lead of the line.** The lead is the text in
  front of the first character that is clearly text: a letter, or a character that is not ASCII. All
  markers of lists and quotes are in the lead, and all block openers are there. At the end of a
  line, the deletion continues when the line has text in it. A setext underline, a thematic break
  and the delimiter row of a table have none. Five constructs have text, and the rule names each
  one. They are a link reference definition, an HTML tag in the lead, and a heading that ends in
  `#`. They are also a task marker such as `[x]`, and a line with a pipe in it. A pipe can make the
  header row of a table, and the line below decides that. A code fence is the one exception in the
  other direction. The Symbol space behind it is still deleted, because a fence with a Symbol space
  behind it does not close a code block.
  Inside the text, the substitution continues when text is in front of the Symbol space. Only a
  Symbol space in the lead can complete an opener. That includes the start of a list item or a
  quote: `- `, a Symbol space and `# x` is a list item with text, not a heading in a list item. The
  rule has three exceptions. A Symbol space inside a tag stays, and one behind a closed tag does
  not, which lets the cells of a `<table>` line through. A task marker is not completed. A Symbol
  space in front of the closing hashes of a heading stays. A link reference definition is not edited
  inside at all, because the parser reads it to the end of the line. A line that keeps a Symbol
  space inside also keeps the one at its end.
  Measured with `cmarkgfm`, through the step, on 9.6 million generated lines, each with a line above
  it and a line below it. When no link reference definition is open above the line, the step changed
  the block structure of none. The rendering grid has 3,645 line-end shapes. Before this change, 438
  of them changed block structure, and they do not change it now. The number for the substitution is
  27. No shape of the positional table changes, so no marker result moves. Each shape is stable on a
  second pass.
  **Limits.** The two rules do not apply to a line that has a bullet marker in it. The marker rules
  edit that line, and a refusal that they can remove is the defect that the rule for #94 had two
  times. The two rules also do not see a link reference definition that is still open above this
  line. It reads this line as its destination or its title, and a Symbol space still decides if the
  lines are a definition. The label can be one line or two lines above. A line that has only Symbol
  spaces in it is still deleted, and an empty line can divide a paragraph. The two parenthesis
  glyphs are not part of this change: `1`, the glyph for `)` and a real space still become an
  ordered list. The rules are narrow on purpose. `2024` and a Symbol space keeps the Symbol space,
  although digits open nothing, and a footnote definition keeps all of its Symbol spaces. A line
  that is only a backslash and a Symbol space is not edited now, where the release before this one
  wrote a real space. The two render the same.
- **A dropped Symbol space at a line start no longer uncovers a block opener (#94).** `symbol_pua`
  deletes a `U+F020` at a line edge. `U+F020` is not whitespace to CommonMark, so a line that starts
  with one is paragraph text, whatever comes next. The deletion put the text behind it at the start
  of the line. `# Title` became a heading there, and `- item` became a list. A code fence opened
  and had no end. A `---` turned the line above it into a heading. The step reported all of these
  as `dropped_f020`, the counter for a harmless deletion, and printed no warning.
  The step now keeps the Symbol space when the text behind it can open a block. No rendered page
  shows which reading is correct, so the step does not guess. This is the same answer that it gives
  for a line-leading dot. The new counter is `head_kept_f020`. It counts each Symbol space that
  stays, it is not part of `total_changes`, and `phase5` and `batch` print a warning for it.
  **The rule is a whitelist of the lines where the deletion is still safe.** The deletion continues
  when a list marker leads or opens the line. The marker rules read that line, and a Symbol space in
  front of the marker would change their answer. It continues when the text starts with an ASCII
  letter, which is the ground that the rule for #77 already covers. It also continues in front of
  any other letter, and in front of any character that is not ASCII. That includes a glyph from the
  table and a curly quote. In those cases the deletion must not change the indent. That was measured
  on the full rendered HTML, in 210 contexts each, for 48,965 letters, seventeen glyphs and 8,028
  other characters. The deletion changed the rendering of no line, with one exception. The parser
  ignores a byte order mark, `U+FEFF`, at the start of a document, so the step does not count it as
  text. The two glyphs that the step writes as parentheses are not in the list. A `(` can start the
  title of a link reference definition on the line above, and the line then renders as nothing. All
  other text keeps its Symbol space. That includes text such as `**bold**` and `2024 was`, where the
  deletion would do no damage. The whitelist is narrow on purpose, and the counter shows each kept
  space to the operator.
  Measured with `cmarkgfm` against the release before this one. In the rendering grid of 7,290
  shapes, 2,599 change block structure before this change and do not change it now. In the
  positional table of 70,644 shapes, the number is 11,984. No marker result moves. Each shape is
  stable on a second pass, and so is each of 1.2 million lines from a token fuzz. The step keeps the
  head on 5,058 shapes of the rendering grid. The deletion changed the structure of 2,618 of them
  and did no damage on 2,440.
  **Two shapes are worse than before.** An emphasis opener in front of a glyph that the step writes
  as punctuation loses its emphasis when the head stays: `*(x)*` is literal text behind a Symbol
  space. This occurs on 48 shapes of the rendering grid, all from one body. The block structure does
  not change, and the same loss already occurs in the middle of a line. The second shape has a link
  label with no destination on the line above. A kept Symbol space, a real space and a parenthesis
  glyph are then a destination and a title, and the two lines render as nothing. This occurs on 8
  shapes, all from one body. The release before this one deleted the head and kept the paragraph. A
  step that reads one line cannot see the label.
  **Related shapes are not fixed here.** Each one is the output of the release before this one. The
  Symbol space on a line that a marker opens is still deleted. Thus a Symbol space and four real
  spaces ahead of a marker become an indented code block. A Symbol space ahead of hashes, a space
  and a marker becomes a heading. A Symbol space ahead of a bare marker becomes `-`, which is a
  setext underline below a paragraph. A body that the rule for #77 does not list still gets no
  cut-back. Behind an ASCII letter, real spaces still become indent when they stay below four
  columns. Two of them are sufficient to move a paragraph into the list item above it. Below a link
  label with no destination, the same real spaces make the text a destination, and the two lines
  render as nothing. The line head is also only one of three edges. A deleted Symbol space at the
  end of a line can uncover an opener, and `---` below a paragraph then becomes a setext underline.
  A Symbol space that becomes a real space inside the text can do the same, and `#`, a Symbol space
  and `Title` become a heading.

### Security
- **A remote host that starts with `-` is refused.** The host from `[remote].host` or `--remote`
  went to `ssh` and `scp` as an argument. A value such as `-oProxyCommand=...` in a cloned
  repository's `pdf2wiki.toml` was read as an `ssh` option. In a test with OpenSSH 10.5, `ssh` then
  read the next argument as the host name and refused it, so no command ran. That result depends
  on the `ssh` version and on the arguments. So `convert`, `batch` and `doctor` now check the host
  before any `ssh` runs. They refuse an empty host, a host that starts with `-`, and a host with
  white space or control characters. `convert` and `batch` exit with 2. `doctor` reports a failed
  check. `doctor` also puts `--` before the host in its own `ssh` calls.

## [0.2.11] - 2026-08-26

### Fixed
- **A dropped Symbol space at a line head no longer turns content into indent.** `symbol_pua`
  deletes a `U+F020` at a line edge. `U+F020` is not whitespace to CommonMark, so every real space
  behind one is content, not indent. The drop kept all of that whitespace and promoted it to
  indent. A Symbol space and then four real spaces is a paragraph line before the step and an
  indented code block after it. The head is cut back now, by the mirror of the tail rule. The tail
  keeps the whitespace that followed the last Symbol space, and the head keeps the whitespace that
  preceded the first one. That is the indent the parser read before the step. The rule counts
  columns and not characters, because a tab advances to the next multiple of four (spec 2.2). The
  cut-back does not apply when four or more columns of real whitespace already sit in front of the
  first Symbol space. At the top level that line is an indented code block on its own. The
  whitespace behind the Symbol space is literal code there, and a cut-back would edit the code. The
  guard measures absolute columns, and four columns means code only at the top level. Inside a list
  item, code starts four columns after the content indent of the item. The same promotion happens
  there, and this rule declines to repair it. That is the output of the previous release, so it is a
  limit and not a regression. Counted as
  `head_collapsed_f020`, apart from `dropped_f020`, which holds every benign drop and points an
  operator at nothing.
  **The rule edits only a body that is provably inert.** The body must start with a letter, and it
  must hold no PUA marker and no Symbol space. This is a whitelist, and the direction is the
  design. A first version listed the dangerous shapes instead, and three review rounds each found a
  shape the list did not name. Those shapes are a PUA marker behind the Symbol space, an emphasis
  opener in front of one, and promoted hashes. They also include a Symbol space used as the
  delimiter of an ASCII opener, an HTML block, and the two-hyphen setext underline. Each of those
  guards read a narrower string than `classify` and
  CommonMark read. Two of them turned a documented refusal into a repair, which the `_ACTIONS`
  table promises never happens, and one deleted a list marker. A body the whitelist does not accept
  keeps the handling of the previous release.
  The whitelist constrains the body, and it does not constrain the block that contains the line.
  The step reads one line. It cannot see that the line sits inside an HTML block that is
  already open. CommonMark passes leading whitespace through there without a change. A `<pre>` block loses
  the spaces it would have rendered. This limit is accepted on a measurement instead of a guard.
  Over 1,680 converted files the converter emits `<details>` 8,604 times, `<table>` 3,024 times, and
  `<div>` and `<script>` besides. All of those ignore whitespace. It emits `<pre>` zero times, and
  `U+F020` is absent from the same corpus.
  Measured with cmark-gfm. Over 2,688 two-line shapes, which carry every shape the three review
  rounds found: 1,191 shapes changed their block structure before this fix, 1,143 do after it, and
  this change introduces none of them. Over the 47,532 shapes of the previous truth table the
  output is byte-identical to the previous release, in text and in counters. The step stays
  idempotent across the two passes the chain runs. The issue asked for a rendered page first. No
  page was needed. The question is not what the glyph prints. It is which indent the parser already
  saw, and that is measurable.
  ([#77](https://github.com/Sevthered/pdf2wiki/issues/77))
- **Two markers that touch each other are refused as a run, and the operator warning is true
  again.** `symbol_pua` read a pair of adjacent markers one marker at a time. It refused the first
  marker, because a marker on one side and a letter on the other side give no safe reading. It then
  deleted the second marker, because a real space survived to the right of it. That deletion moved
  the survivor to a position that the next pass reads as a list item or as a heading. The chain
  runs this step two times. **Ten line shapes turned a first-pass refusal into a second-pass
  repair.** `line_leading_marker_deferred` became `list_markers`, and `stray_unhandled` became
  `heading_markers`. The `_ACTIONS` table promises that a refusal never reads as a repair, so this
  broke the central rule of the step. The report made the result worse. `residue_lines` takes the
  high-water mark of the two passes, so it kept the refusal from the first pass. A run of the real
  chain gave two warnings that two markers stay in place. It told the operator to render the page
  and to write the list item by hand. The chapter file on disk held **zero** markers, and it held a
  list item that the step invented. `classify` reads adjacency first now. Every other reading in
  that function comes from a page that prints ONE marker, so a run of markers has no reading at
  all. The step keeps both markers, counts them as `adjacent_markers`, and counts neither one as a
  change. `_remap_line` asks `classify` one narrower question, and it passes `runs=False` for it.
  That caller asks only if a `U+F0B7` opens its line, so that it can defer the per-book
  bullet-or-dot judgment. The first version of this fix let the adjacency test answer that question
  too. `<DOT><BULLET> item` became `· item`, which flattens a list to a paragraph, counts as a
  repair, and drops the operator warning. 428 shapes lost the deferral.
  ([#74](https://github.com/Sevthered/pdf2wiki/issues/74))
- **A dropped Symbol space at a line end no longer uncovers a backslash hard break.** `symbol_pua`
  deletes a `U+F020` at a line edge, because two real spaces there are a hard break in CommonMark.
  CommonMark has a second hard break, spec 6.7: a line-final unescaped backslash. A line that ends
  in a backslash and then a Symbol space has no break, because the Symbol space is the last
  character. The drop made the backslash line-final and added a break the printed page does not
  have. One real space stays now, which keeps the rendering and is no break. The run of backslashes
  decides it. An even run is an escape, it prints one literal backslash, and it never broke a line.
  Counted as `tail_backslash_spaced_f020`, apart from the space cut-back, because it adds a
  character where the cut-back removes them. Measured with cmark, the reference implementation, over
  108 line shapes: 10 of them changed whether the line breaks before this fix, and 0 do after it. No
  converted file holds `U+F020` (221 files, 2,392 vault pages), so the defect is latent.
  ([#78](https://github.com/Sevthered/pdf2wiki/issues/78))

### Changed
- **The position truth table holds 46,668 shapes (from 36,948), and it reaches the new counter.**
  No body in the table ended in a backslash, so no shape reached `tail_backslash_spaced_f020` while
  its sibling `tail_collapsed_f020` was reached 8,856 times. A refactor that deleted the new rule
  reproduced the snapshot AND its sha256 digest without a change. A backslash-terminated body closes
  that hole: 2,160 shapes reach the counter now, and the rule was removed once to prove the table
  fails without it.
- **The truth table holds 47,532 shapes (from 46,668), and a marker pair can hold two DIFFERENT
  markers.** The pair axis put the same marker on both sides, so no shape of the 46,668 ever put a
  `U+F0B7` next to a `U+F0A1`. The adjacency rule above fires on the difference, so the table could
  not see the `DOT` regression that rule introduced. The group counts and the sha256 digest both
  reproduced while 428 shapes lost the deferral. A review pass found it, and the oracle did not.
  The axis draws the pair from the markers two times over now. That adds 864 shapes and **11
  distinct outcomes that no shape reached before** (67 to 78). The regression was put back one time
  to prove that the table fails with it. **A pair axis that cannot hold two different markers
  cannot see a rule that fires on the difference.**
- **No shape in the truth table changes again on a second pass. The count was 15, and it is 0.**
  It was 17 before the position refactor. The test asserted the number 15 for two releases, and it
  pinned the defect rather than to accept it. Every one of the 15 was the adjacent-marker pair, and
  the fix above removes all of them. The test asserts 0 now, so an unstable shape of any family
  fails there. 74 shapes reach `adjacent_markers`. **21 of them stop being rewritten**, and the
  other 53 keep the text they always kept but report the true reason. The rule was removed one time
  to prove that the table fails without it, and all three tests failed, the sha256 digest included.
  The step is idempotent now, which is what the module docstring always claimed.

## [0.2.10] - 2026-08-23

### Added
- **Deterministic tests for the unclosed-label branch of `mermaid_repair`.** Only a property test
  reached that branch, and only when hypothesis generated an unclosed label. Six identical coverage
  runs gave two different totals, and the true value sat on the 93/94 rounding boundary. Five new
  tests close an unclosed `[`, `{` and `(` label, a `'` opener, and prove the repair is idempotent.
  A clean Mermaid block now has a test too. `mermaid_repair` is at 100% without hypothesis, and the
  project total is the same number on every run.
- **`symbol_pua` reads a second list marker, `U+F077`.** *Advanced Algorithms and Data Structures*
  p494 prints a filled diamond from the `Wingdings` font at the start of each list item. The step
  knew only the `Wingdings2` square, `U+F0A1`. A line that opens with the diamond is a list item
  now. The release note of 0.2.9 reported the codepoint under `unknown`. A rendered page verified
  the reading, as the table requires. The evidence is per reading. No page shows the diamond
  promoted to a heading, so after a heading's hashes the step keeps it and counts it as
  `line_leading_marker_deferred`. The square keeps its verified heading reading.
- **A marker that opens a line before an operator is not a list item.** Each marker slot is a Greek
  letter in the Adobe Symbol encoding (`0x77` is omega, `0xA1` is Upsilon1). The step keeps a marker
  that an operator follows, and counts it as `line_leading_marker_deferred`. The operators are `=`,
  `≈`, `≠`, `≡`, `±`, `×`, `÷`, the arrows, `∇`, `≤`, `≥`, `∈`, `∉` and `∞`. The set holds operators
  only, and not `·`, which is what the step makes of a verified inline dot. A bullet before a formula
  is a real list item in this corpus: *Advanced Algorithms* p445 prints a square before
  `d*(n+k)*log(k) < n*k*d ⇔ ...`, and `<` and `>` cost six real items in *Microservices
  Patterns*.
  The marker counts of all 219 converted files are unchanged.
- **A new residue, `marker_no_reading`.** Only `U+F0A1` has a verified reading in the middle of a
  line, where the step deletes it as a separator. `U+F077` has none, so the step keeps it there and
  reports it. The `phase5` and `batch` commands print the count, with the instruction to render the
  page.

### Changed
- The position truth table holds 20,748 shapes (from 10,232). It covers both markers, and a body
  that starts with a letter before an operator (`x = 2`), which is text. 360 rows of the old table
  moved, every one with `= 2x` after the marker, and none other. Across all diamond shapes the
  positional reading equals the square's, the diamond is never deleted, and it survives exactly where
  the square was deleted.
- The idempotence test still counts 15 unstable shapes, all `U+F0A1` pairs. A first version of
  the second marker promoted it to a heading, and 12 new shapes changed on the second pass: pass
  one kept the second diamond, and pass two read `# <D> ` as a heading again. The heading reading
  was withheld, and those 12 shapes went away with it.
- The residue line for `line_leading_marker_deferred` names every cause the counter has now.

### Fixed
- **Dropping a line-edge Symbol space no longer uncovers a hard break.** `U+F020` is not whitespace
  to CommonMark, so a line that ends in it has no hard break. `symbol_pua` deleted it and left the
  real spaces behind it in place: `"x  <SPACE>"` became `"x  "`, a `<br>` the page does not have.
  The tail is now cut back to the whitespace that followed the last Symbol space. That is all
  CommonMark saw before the step. When nothing followed it, one space stays. A break that was
  already there stays. A bare marker keeps the gap it needs. Counted as `tail_collapsed_f020`
  when a break was averted. The truth table gained four mixed tails. Against `main`, no shape
  changes how a marker is read. The only text changes are trailing whitespace on the lines where
  a break was averted. A new test pins that a Symbol space at the line end never decides how a
  marker is read. No corpus file holds `U+F020` (221 files on the box, the 2,392-file vault).
- **`pdf2wiki batch | head` no longer ends the batch.** When the reader of stdout closed the pipe,
  the next `print` raised `BrokenPipeError` at the per-book header. `run_batch` stopped and wrote no
  manifest, so the next run converted every finished book again. A closed pipe
  is not a book's failure. `main` now installs one guard on stdout for every command: on the first
  broken write it points the real file descriptor at the null device, says so once on stderr, and
  discards later output. The run continues to its end with its real exit code, and the interpreter's
  flush at exit cannot raise the same error. Proven on a real shell pipe in a subprocess. A second
  round on the GPU box found the short-run hole. With one book, every print after the header sat
  in the block buffer. Nothing reached the dead pipe before `main` returned, and the interpreter's
  own flush raised (exit 120). `main` now flushes through the guard before it steps aside.
- **`pdf2wiki phase5 --apply` no longer writes the source `.md`.** It wrote the repaired text back
  over the input so that `chapter_split` could read it from disk, and it did that before the split
  ran. A split that found no chapter boundary still left the input changed. The `batch` command
  went through the same code. The CLI reference said that no command changes an existing file in
  place, and the how-to said the opposite. The chain now hands the repaired text to the split
  step directly. The source file keeps its bytes and its modification time in both modes. The dry
  run also plans the split on the repaired text now. Before, it read the unrepaired file from
  disk, so its planned files could differ from what `--apply` then wrote. Found when a
  verification run on the GPU box rewrote two production converter outputs.

## [0.2.9] - 2026-08-21

This release improves `symbol_pua`. Version 0.2.8 added the step. This version makes the step worth a
run.

The verified glyph table grew from 3 codepoints to 20. A converted math page now keeps θ, φ, α, λ, Σ,
×, ·, ≠, ≡, ≈ and ∇. Before this release the page lost them, and no reader could see the loss. A
person read every entry from a rendered page. No entry comes from an encoding chart. That difference
changed the correct answer two times.

The second half of the release is position. The meaning of a marker depends on its place in the line.
Five separate rules read that place. One result was a deleted nested list, which the step counted as
a repair. One function reads the position now. The indent limit counts columns, which is the unit
CommonMark uses.

The release also adds the first tests for the orchestration layer. Statement coverage moved from 82%
to 93%. The user-facing documentation now follows ASD-STE100 Simplified Technical English. The
repository has a read-only mirror at Codeberg.

### Added
- **A read-only mirror of the repository at
  [codeberg.org/Sevthered/pdf2wiki](https://codeberg.org/Sevthered/pdf2wiki).** GitHub stays
  canonical, and it keeps the issues, the pull requests and the releases. A new workflow,
  `.github/workflows/mirror.yml`, pushes `refs/heads/*` and `refs/tags/*` when `main` moves and when
  a `v*` tag arrives. Codeberg disabled new automatic pull mirrors in 2020, so the copy has to be
  pushed in from this side. The workflow authenticates with a Codeberg deploy key. That key can
  write to one repository and to no other. The workflow also pins the Codeberg host key by its
  published fingerprint. It never uses `git push --mirror`, because that command would prune
  Forgejo's own `refs/pull/*` and break the pull-request views on the copy. `CONTRIBUTING.md` and
  `security-insights.yml` both name the mirror. The attested controls apply to the GitHub
  repository alone.
- **`symbol_pua` now covers the Symbol-font glyphs a math book actually uses**: the table grew from
  3 verified codepoints to 20. `Math for Programmers` alone emits **17 distinct** Private Use Area
  codepoints, of which the table held `π` and the structurally-handled bullet, so a converted math
  page dropped `θ`, `φ`, `α`, `λ`, `Σ`, `×`, `·`, `≠`, `≡`, `≈`, `∇`, a Symbol-font space and the
  parentheses of a radical — each one silently, since a PUA codepoint has no glyph in any normal
  font. `Mastering Blockchain` adds `∞` and `✓`, also new here. Measured on a converted
  10-page slice of that book's chapter 12: `unknown: {f071: 4, f061: 3, f066: 1}`, `total_changes: 0`
  before, 8 remaps and an empty `unknown` after, with `where α (the Greek letter alpha)` and
  `–αv/m` restored to what the page prints.
- Every entry was verified by rendering the page it came from and reading the printed character, as
  the module requires. One finding that only rendering can produce: `U+F0B7` (set at 4 pt) and
  `U+F0D7` (10 pt) print the **same** centered multiplication dot, so both map to `MIDDLE DOT`,
  while `U+F053` and `U+F0E5` both print a capital Sigma in two different books — a per-codepoint
  table derived from an encoding chart would have split all four differently.
- **Tests for the orchestration layer, which had none.** `convert_book`, `run_batch`, the executors
  and the CLI command bodies were covered only where a unit test happened to reach them, so the
  layer an operator actually runs was the least proven part of the package. The new tests fake the
  MinerU subprocess but use a **real PDF** and run **phase 5 for real**, so the coverage gate, the
  chapter files and their frontmatter are the actual artifacts rather than stubs that agree with
  the code. They pin the contracts that matter on a bad day: the coverage gate hard-stops and writes
  nothing rather than leaving a short book on disk, a blank page is not mistaken for a dropped one, a
  failed pass is reported instead of raised into the batch loop, an offloaded hybrid failure never
  falls back to the local GPU, one book's failure does not abort the run, and a corrupt manifest is
  refused instead of restarting every book. Statement coverage **82% → 93%**, and the suite
  went from **236 to 276** tests. (The release as a whole ships **308**.)
- **A "Build from source" section in the install guide** (`docs/how-to/install.md`), linked from
  CONTRIBUTING: clone, `uv build` (or `python -m build`), install the resulting wheel, and the
  dev-environment commands CI runs. Every command was executed before it was documented. This closes
  **OSPS-DO-07.01**, a control the OSPS Baseline added in its `2026-02-19` release.

### Changed
- **The five position-dependent readings in `symbol_pua` are one function.** A marker was read in
  five ways — after a heading's hashes, opening a line inside the indent limit, opening a line
  outside it, separating two words, and flush between two of them — and those readings lived in
  three anchored regular expressions and two branches of a character walk. Every change to the rule
  therefore meant five separate decisions, and nine fresh-context review rounds found the same shape
  of defect again and again: a caution added where the author was looking, and not where the same
  constant is read next door. Position is decided once now, by `classify`, and what each position
  means is a table. No behavior changed except the tab defect above, and that is proven rather than
  asserted: all **10,232** shapes in the positional truth table were run through the old code and
  the new, **452** differ, and **every one of the 452** carries a tab to the left of the marker.
  Across the 219 converted files the two agree on every output and every count. ⚠ The truth table
  grew while this was written, because the first version of it carried **one marker per line** and
  therefore could not see what a marker's action leaves behind for the next one. It could not: the
  heading action emits `# `, which is itself a valid heading prefix, so `#<M>   <M> ` counted two
  promoted headings on one heading. A line opens **once** now, whichever way the marker that opened
  it was read, which is what the anchored patterns gave for free by running a single time. The table
  carries two-marker shapes from now on.
- **The user-facing documentation is now written to ASD-STE100 Simplified Technical English.** The
  corpus is `README.md`, `CONTRIBUTING.md`, `docs/README.md`, `docs/how-to/`, `docs/tutorials/` and
  `docs/reference/`. Measured against the mechanically-decidable rules, it went from **97 violations
  to 0**: 58 semicolons (rule 8.1, which STE bans outright), 28 descriptive sentences over 25 words
  (6.3), 5 procedural sentences over 20 words (5.1), one over-long parenthetical (8.5) and 5 British
  spellings (1.14). The counts are what the checker reports today over that corpus at `v0.2.8`; a
  house line-width rule it also carries is not an STE rule and is excluded from the total.
  Sentence length was measured under the standard's own counting rules 8.4–8.6 rather than by splitting
  on whitespace, so a parenthetical counts as one word in its host sentence and as a sentence of its
  own, while a number-plus-unit, an abbreviation or an alphanumeric identifier each count as one word.
  No behavior changed, and no factual claim, number or data-egress warning was altered — that was the
  explicit subject of an independent review of the diff. Judgment-dependent rules (approved meanings,
  active voice, one topic per sentence) are not claimed. STE is a controlled language built to reduce
  ambiguity for non-native readers, for translators, and — per the standard itself — for language
  models, which is the audience this project's output is written for.
- **Rule 9.3, the phrasal-verb ban, applied to the documentation.** STE forbids combining two approved
  words into a phrasal verb, because the combination carries a meaning neither word's own entry covers
  and the dictionary does not flag it — so the writer, not a lookup, is the check. Six instances, all
  replaced by a single word that states the meaning directly: *set up a remote GPU host* → **configure**
  a remote GPU host (the page title and its four inbound link texts), and *a file you keep out of
  version control* → a file you **exclude** from version control. The file name
  `docs/how-to/set-up-remote-gpu.md` is deliberately unchanged: STE governs prose, not file naming, and
  renaming a published page would break external links for no gain in clarity.
- **`docs/README.md` is now inside the documentation corpus.** It is the index to the pages already
  covered, and leaving it out was an oversight in how the corpus was named rather than a decision. It
  carried a 27-word sentence, an over-wide line, a progressive verb (*what you are trying to do*) and
  two phrasal verbs (*set up*, *look up the facts*) — including the one that made the index disagree
  with the page it points at.
- **Rule 3.5, the `-ing` restriction, applied to the same corpus.** STE permits an `-ing` form only as
  a technical noun (its own examples are *Cleaning, Testing, Handling, Packaging, Shipping,
  Troubleshooting*) or as a modifier inside one. Every other use — a gerund after a preposition, a
  reduced relative participle, a progressive verb — is rewritten: *before uploading* → *before you
  upload*, *a directory containing a file* → *a directory that holds a file*, *the box kept working* →
  *the box continued*. **Three headings changed, so three anchors changed with them** — the
  data-usage-and-privacy heading in the cloud guide, and two in the troubleshooting guide. The one
  in-repo link that pointed at an old slug was updated, and every cross-file anchor was re-verified,
  but an **external** deep link to any of the three now lands at the top of the page instead of the
  section. **54 instances were rewritten**, counted as instances the checker no longer reports rather
  than as `-ing` tokens removed from the diff, which is a larger number because some rewrites
  eliminated a word the checker never flagged. A further **31** were never violations at all: the checker's allow-list
  was missing words the standard itself permits, so fixing the checker rather than the prose accounts
  for them — measured by re-running the corrected checker against the pre-change text, which reports
  79 rather than 110. The remaining **25** are the permitted kind — `a listing`, `working directory`,
  `mutating commands`, `grep-based tooling` — which is why the count does not reach zero, and why it
  should not be read as outstanding work.
- **`security-insights.yml` now self-attests OSPS Baseline Level 2** (cumulative on Level 1), and —
  the part that matters for anyone reading the claim — **names the baseline version it was assessed
  against**, `2026-02-19`. The previous Level 1 attestation was measured against `2025-02-25`; two
  releases since then added five controls (`BR-03.02`, `BR-07.01`, `QA-05.02`, `BR-01.03` at Level 1,
  `DO-07.01` at Level 2) and removed one, so a conformance claim naming no version decays silently as
  the standard moves. Four of the five were already met — secret-scanning push protection, no binary
  artifacts in version control, no workflow granting credentials to untrusted code, and a
  Trusted-Publishing distribution path — and the fifth is the build documentation above. Level 3 is
  explicitly **not** claimed: `QA-07.01` requires a non-author approver, which a single-maintainer
  project cannot honestly meet. Also filled the previously empty
  `project.documentation.design` field with the architecture document.
- **The two rewrites the table cannot express are now positional, not blanket.** `U+F0B7` is
  verified *inline* as a multiplication dot, but the same glyph opens a bulleted line in publisher
  templates and no rendered page in the corpus settles that case — so a line-leading one is **left
  alone** and reported as `line_leading_dot_deferred` rather than flattening a list into middle-dot
  paragraphs. The Symbol-font space `U+F020` is substituted **before** the bullet/heading passes
  (which test for real whitespace, and `"\uf020".isspace()` is `False`, so a bullet separated from
  its text by one used to survive into the output as an invisible codepoint with its list item
  lost), and one landing at a line edge is dropped rather than spaced, because two of them at end
  of line are a CommonMark hard break. That hard break is the only reason. A line that holds one
  Symbol space and nothing else splits a paragraph either way: `U+F020` is not whitespace to
  CommonMark, so such a line is a paragraph continuation before this step and blank after it,
  whichever way the space is handled.
- Every PUA codepoint in `symbol_pua.py` and in the tests is now written as a `\uXXXX` escape
  instead of the literal character. A literal is invisible in an editor, a diff and a review — the
  same property that makes this whole defect class hard to see. No behavior change.
- **A new refusal counter, `line_leading_marker_deferred`.** It counts a PUA bullet marker that
  opens a line and that the list pass declined, which `symbol_pua` now leaves in place instead of
  deleting (see Fixed). Like `stray_unhandled` and `line_leading_dot_deferred` it is a refusal, not
  an edit, so it stays out of `total_changes`. `remap()` always carries the key, on the normal
  report and on the CRLF refusal alike, and `phase5.residue_lines()` prints it — so both the
  `phase5` command and `batch` say what was left and what to do about it.
- **A Symbol-font space that is deleted is reported as `dropped_f020`, not `remap_f020`.** One at a
  line edge is dropped rather than substituted, and counting a deletion as a remap said the step had
  written a space where the page prints one. Both still count toward `total_changes`, because both
  are edits. The key is new in this release, and `remap()` always carries it — on the normal report
  and on the CRLF refusal alike — so a caller written against the documented return contract reads
  it without a `KeyError` guard. A test pins the full key set.

### Fixed
- **`symbol_pua` deleted the Symbol-font space that follows a line-opening `U+F0B7`.** That codepoint
  is a multiplication dot inline and a list bullet in other books, so the step deliberately leaves
  such a line alone and counts it. It did not: the line was split at the dot *before* the Symbol
  space was substituted, which made the space look line-leading, and a leading Symbol space is
  dropped rather than spaced. `<dot><symbol space>Text` came out as `<dot>Text`, with the marker
  glued to the first word and the change reported as one edit — to the one line the step promises
  not to touch. The space is now substituted first. That order also lets a Symbol space *before* the
  dot reach the deferral at all, which it could not, because `[ \t]` does not match one.
- **`pdf2wiki batch` threw the phase-5 report away.** Every unverified codepoint, every refusal and
  every glyph left inside a fence was computed and discarded on exactly the runs that build a vault
  — the `phase5` command printed them, and the command that converts ten books did not. The lines
  now come from `phase5.residue_lines()`, which both commands call, and the batch prefixes each with
  the book slug. Printing the report never decides the fate of a book that converted, which took two
  guards. The report is printed **below** the `except` that classifies a phase-5 failure, because
  the chapters are already written by then and an exception from printing — a `UnicodeEncodeError`
  on the warning sign to a non-UTF-8 stdout, say — would otherwise mark a book that converted
  correctly as `phase5_failed`, trip the circuit breaker and re-convert it on the next resume. It
  also carries its own `except`, because outside that `try` and unguarded the same exception left
  `run_batch` altogether: the remaining books never converted, no manifest was written, and the book
  was re-converted anyway. The fallback line is plain ASCII and carries no exception text, since the
  failure it reports is an encoding error on the characters the report is made of, and the fallback
  is guarded in turn for the same reason. ⚠ This covers a write that fails for the report's own
  characters. It does not make `batch` survive a stdout that is broken for everything: a
  `BrokenPipeError` from `pdf2wiki batch | head` still stops the run at the per-book header print.
- **`symbol_pua` DELETED a PUA bullet indented four spaces or more, and counted it as a repair.**
  Present in 0.2.8 and in every book converted with it. The list and heading readings both
  carry CommonMark's three-column indent limit, so a nested marker matched neither and fell through
  to the stray-marker branch, where the indent on its left is whitespace — the condition that
  allows a deletion. A nested list flattened into continuation text of its parent item, and the
  count landed in `stray_markers`, the counter for a *successful* cleanup, so no residue counter
  moved and nothing reached the operator. A marker that opens a line is now left in place and
  counted as `line_leading_marker_deferred`, never removed: **a deletion is not a
  list-recognition rule either**, which is the mirror of the argument that removed the same bound
  from the `U+F0B7` refusal one line above. "Opens the line" allows one `*` ahead of the marker,
  because both marker patterns do — MinerU misplaces an emphasis opener there, and without it
  `    *<PUA> nested` still flattened. A marker in **column 0** that the list pass declined is
  reported as line-opening as well: it was counted as `stray_unhandled` before, whose message reads
  "mid-word marker", which sent the reader looking for a word join that is not there. The mid-line readings are unchanged — whitespace on
  both sides is still a safe cleanup, and a marker flush between two words is still
  `stray_unhandled`. ⚠ The 219-file converted corpus could not have found this: `stray_markers` is
  2 across all of it, so the defect hides inside the number used to prove a change is free.
- **`symbol_pua` read a tab-indented marker as a list item, because it counted the indent in
  characters and CommonMark counts it in columns.** Present in 0.2.8. A tab is one character and
  **four columns**, so the three-character indent limit accepted a marker standing at column 4 or
  beyond, and `\t<PUA> nested` became `\t- nested` — which outside a list context is an **indented
  code block**, the very structure the line-opening refusal exists to avoid. `     nested`, at the
  same column, was refused. One column, two answers. The indent is measured in columns now, against
  CommonMark's four-column tab stop, so any tab in the indent defers the marker and reports it as
  `line_leading_marker_deferred`. The heading path carries the same limit, so a marker after hashes
  that a tab pushed past column 3 is no longer reported as `heading_markers`: that line is not a
  heading, and the marker is read by position alone. ⚠ The `U+F0B7` refusal is deliberately
  **unbounded** and is unaffected — a tab-indented dot already deferred. Measured across the 219
  converted files: **zero** change to any output or any count, which is the corpus limit this
  module's tests were rebuilt around rather than a claim that the defect was not real.
- **The line-leading `U+F0B7` refusal stopped applying to a nested list.** Its pattern copied
  the list reading's CommonMark indent limit, but a refusal is not a list-recognition
  rule: a dot opening a line indented four spaces or more was rewritten to a middle dot and counted
  as a repair, which is exactly the flattening of a bulleted list the step says it never performs.
  The indent is unbounded there now.
- **The `phase5` report never printed `line_leading_dot_deferred`.** The step counts every
  line-opening `U+F0B7` it refuses to interpret, its own documentation says that count needs a human
  for the same reason an unknown codepoint does, and no command printed it. A document made only of
  such lines reported zero changes, zero unknown and zero warnings while keeping every one of those
  invisible codepoints. It is now a ⚠ line that says what the codepoint is and what to do about it.
- **The `phase5` report described a document other than the one it writes.** Three separate
  defects in the same lines. `stray_unhandled` was **summed** across the two `symbol_pua` passes, so
  a document holding two mid-word markers reported four: a refusal is not an edit, and both passes
  read the whole document and report the same untouched marker. `in_code` came from the **first**
  pass, which is wrong in the other direction — `caption_unbleed` runs between the passes, and a
  glyph it lifts out of a fence is repaired by the second pass, so the report said a glyph was still
  stuck in a code fence after it was fixed. And the unknown-codepoint residue was read as
  `first or second`, which no longer says which document is being described. Everything that counts
  **what the document still holds** now comes from the second pass, the one that read the text this
  chain goes on to write, while counts of actual changes stay summed across both. ⚠ A **refusal**
  keeps the high-water mark of the two passes instead: a codepoint the first pass declines to touch
  can be removed by the second, and reporting the second alone would drop the signal precisely
  because something acted on it.

- Removed a dead `cli.py` branch that printed a "SKIPPED — CRLF" warning that could never fire
  through the `phase5` CLI (`run_chain` reads every file in universal-newline mode, so `symbol_pua`'s
  own CRLF guard never sees a `\r\n` to trip on). `run_chain`'s docstring now says explicitly that
  the chain normalizes line endings to LF as a side effect. No behavior change — this documents and
  cleans up what already shipped, and corrects the 0.2.8 entry below's overclaim about where that
  guard is reachable.

## [0.2.8] - 2026-08-02

A codepoint-fidelity release: two new phase-5 steps for characters that arrive in the markdown as
something no reader can see. Both defects are **silent** — the output stays grammatical and plausible,
so no coverage gate, linter or token-verify can catch either, and both are present in every earlier
published release.

### Added
- **New phase-5 step `symbol_pua`: Symbol-font glyphs that render as nothing are remapped to the
  characters the page prints.** Publisher PDFs (the four affected books in the reference corpus are all
  Manning) embed a `SymbolMT` subset and emit its glyphs as **Private Use Area** codepoints with **no
  `ToUnicode` map**. `pymupdf` returns them verbatim and MinerU carries them into the markdown, where
  they have no glyph in any normal font: `2<U+F070> radians` reads as **"2 radians"**, and `sin(4πt)`
  as `sin(4t)`. Both converter backends produce it — they share the embedded text layer for prose — so
  no backend choice avoids it. The step runs first in the chain and **again right after
  `caption_unbleed`**, which unwraps caption-only fences and so can promote a glyph that the first pass
  correctly skipped as in-code into prose that no later step would fix.
  **The mapping table is ground truth, not the font spec:** every entry was verified by rendering the
  source page. `U+F0E5` occupies Adobe Symbol's *summation* slot, but the book that uses it prints a
  capital Sigma — deriving the table from the encoding would have written the wrong character.
  Unverified PUA codepoints are left untouched and reported rather than guessed. `U+F0A1` is a list
  *marker*, not a character, so a line opening with it becomes a real markdown list item; a marker
  promoted into a heading only loses the glyph, since demoting the heading would restructure documents
  whose chapters are already split and whose headings may be link targets. Scoped outside fenced code
  throughout. `remap()` itself refuses on CRLF input rather than risk a mis-lexed fence (`fences` is
  LF-only) — but `phase5`'s chain reads every file in universal-newline mode, so that guard is for a
  direct library caller, not what a CLI user sees: a CRLF book runs through normally and is rewritten
  with LF endings as a side effect of the chain running at all.
  <!-- corrected 2026-08-10 — original wording here overclaimed a guard reachable from the CLI; see
       the 0.2.9 entry. Historical release entry, correcting for accuracy only. -->
  A marker left
  flush between two non-space characters is **not** removed — it is counted as `stray_unhandled`,
  because removing it there would silently weld two words together.
- **New phase-5 step `illegal_codepoints`, first in the chain: raw NUL and Unicode noncharacters are
  removed from converted markdown.** A source PDF's text layer can hold `U+FFFF` where a font subset
  failed to encode a character (*Modern C++ Tutorial* p55: a CJK word inside a C++ string literal,
  printing blank), and MinerU writes each one out as a raw `U+0000` — confirmed in MinerU's own raw
  chunk output, upstream of any merge code. A NUL makes the page **binary** to most tooling: `grep`
  silently stops matching, so the page becomes invisible to the dead-link, orphan and content lints
  that are supposed to guard it. The new step removes `U+0000`, the `U+FDD0`–`U+FDEF` block and the
  plane-end `U+FFFE`/`U+FFFF` pairs across the **whole document, code fences included** — the
  occurrence that motivated it is inside a ```` ```cpp ```` block, which `symbol_pua` is deliberately
  scoped never to enter. Private Use Area codepoints are **not** touched; those carry real characters
  and remain `symbol_pua`'s job. The codepoints are dropped rather than replaced with `U+FFFD`,
  matching what the page prints (they are blank) and avoiding a character the source never had inside
  a string literal. A removal that sat between two alphanumerics joins two words, so each is counted
  as `word_joins` and flagged by the CLI instead of passing silently.

## [0.2.7] - 2026-07-31

A phase-5 correctness release. Every fix here is present in every earlier published release
(0.1.0 through 0.2.6), so books converted with those versions carry the defects in their output and
need re-running from a pre-phase-5 markdown to recover. Three of them were found by reviewing the
diffs of the other two.

### Fixed
- **Phase 5 no longer rewrites prose as code.** Each phase-5 step carried its own
  ``^(```)([a-zA-Z]*)\n(.*?)^``` `` regex. That pattern cannot match a fence whose info string is not
  letters-only (```` ```c++ ````, ```` ```c# ````, ```` ```objective-c ````,
  ```` ```java {highlight=2} ````) or a fence indented inside a list item — and instead of skipping
  such a block it began matching at the block's **closing** fence and paired it with the **next**
  block's opener, handing the text in between (prose included) to the step as a code body. Observed:
  `code_unescape` stripped markdown escapes out of prose, which its documentation forbids, and
  `lang_retag` wrote a language tag onto a closing fence, breaking the document. All five steps and
  `chapter_split` now share one lexer, `pdf2wiki.phase5.fences`, which follows CommonMark's fenced-code
  rules as far as converter output needs: indent up to three spaces, backtick fences of any length ≥ 3
  (see the tilde entry below for why not tildes too), a closing fence at least the opener's length,
  and free-form info strings. Re-emitting an untouched block is byte-identical. An opener with **no
  matching closer is not treated as a block**:
  CommonMark would render it as code to end of document, but these steps *rewrite* what they match, and
  letting one stray fence claim the document tail would strip escapes out of prose and make
  `chapter_split` swallow every later chapter boundary. A fence whose info string is Pandoc attribute
  syntax (```` ```{.python .numberLines} ````) is left alone rather than rewritten, and a caption lifted
  out of an indented fence keeps that indent so it stays inside its list item.
- **Language tags that the heuristic cannot detect are kept instead of downgraded to `text`.** With
  non-letter and indented fences finally visible, a specific-but-unrecognised tag fell through to the
  keyword heuristic. Added `pseudocode`, `cmake`, `makefile` (`make`, `mk`), `hcl`, `qml`, `vhdl`,
  `gherkin`, `graphql`, `c++`→`cpp`, `c#`/`cs`→`csharp`, `objective-c`/`objc`→`objectivec`,
  `js`→`javascript`, `ts`→`typescript`, `proto`→`protobuf`. MinerU's known-wrong guesses (`swift`,
  `erlang`) are still re-detected on purpose. Measured on a 1674-page reference vault, this preserves
  250+ correct author tags that the previous version rewrote. Tag resolution now consults the
  file-extension map as a fallback, so the alias table lives in one place instead of two.
- **The mermaid guard is case-insensitive** and tolerates an info-string suffix, so a
  ```` ```MERMAID ```` or ```` ```mermaid {theme} ```` block is no longer treated as ordinary code.
- **Mermaid node labels are no longer truncated.** `mermaid_repair` finished label sanitising with
  `s.strip("<br> ")`. `str.strip` takes a *character set*, so every label ending in `b`, `r`, `<`,
  `>`, or a space lost that run: `Load Balancer` → `Load Balance`, `Web` → `We`, `Broker` → `Broke`.
  Only whole leading/trailing `<br>` tokens are stripped now. Books converted with earlier versions
  carry the truncation in their output and need re-running from a pre-phase-5 markdown to recover it.
- **The code token-verify compare no longer flags every C++ block as diverged.** `convert/merge.py`
  stripped fences with `` ```\w* ``, which left `++` (or `#`) from a non-word info string in the
  compare stream. It now removes the whole fence line, anchored to line start — but stays
  backtick-only and indent-agnostic, matching the predicate the hybrid side of the comparison already
  used: a `~~~` run is real content in console output, and erasing it would have hidden genuine
  pipeline-vs-hybrid divergence, while refusing to strip a deeply indented fence would have flagged
  correct blocks.
- **`fences.py` no longer treats `~~~` as a fence character.** MinerU emits only backtick fences, and
  every book converted so far uses `~~~` runs as real content (console output, ASCII art) — but a
  **pair** of tilde divider rows in prose still lexed as one closed block, so `code_unescape`/
  `dash_normalize` rewrote the prose between them and `chapter_split` dropped any chapter boundary
  inside. A single stray tilde row was already inert (no matching closer); the pair was not. The
  lexer is backtick-only now, matching `convert/merge.py`'s `FENCE_LINE`, which already made this
  choice for the same reason. Measured on the 1674-page reference vault: zero blocks change (no
  tilde fences present), so the narrowing costs nothing there.
- **`lang_retag`'s new brace-family branches (previous entry) had five overclaim defects**, found by a
  blind review of their own diff and confirmed by executing the heuristic against the reference vault.
  Each guard was priced (old-vs-new FIXED/BROKEN over all 1674 pages) before landing and costs **0
  BROKEN**; a sixth, unrelated dead-code cleanup from the same review is listed last:
  - A bare `enum X {` (no `export`) is Java/C/C++/Rust far more often than TypeScript in this corpus;
    `TS_STRONG`'s enum alternative exempted it from the export-required rule the rest of the branch
    states as its own design rationale. `enum` now requires `export` like `interface`/`type`.
  - `C_FAMILY`'s `#\s*(include|define|...)` matched an ordinary comment whose first word happened to
    be "define"/"include" (`# define a helper` above a Python `def`, `# include the sidecar` above a
    YAML `services:`). The directive must now be glued to `#`; `#include` additionally requires the
    real `<...>`/`"..."` header syntax a comment never has.
  - `MAKEFILE`'s target-plus-recipe pattern (`target:` followed by a TAB-indented line) matched
    Python's `else:` and Go's `default:`/`case N:` with tab-indented bodies, since it needed only a
    bare colon-terminated token. The target name can no longer be a language keyword.
  - `MAKEFILE`'s built-in-function list included `basename`, which is as much a POSIX coreutils
    idiom (`$(basename "$0")`) as a Make call; `dirname` was already excluded by its own `\b` boundary
    but `basename` was not. Dropped.
  - The `html` gate only required a block to open with `<` and an HTML element name from its list;
    those names overlap non-HTML XML vocabularies (Atom `<link>`/`<title>`, DocBook `<table>`). A
    leading `<?xml` now short-circuits straight to the xml branch.
  - `mermaid_repair._san_inner` ended with a dead second `.strip()` (`str.strip` is idempotent) — a
    leftover from replacing the earlier `s.strip("<br> ")` character-set bug (previous entry). No
    behavior change; removed because it read as if the two calls did something different.

### Added
- **`lang_retag` detects C, C++, CMake, Rust, Go, JavaScript and TypeScript.** The keyword heuristic
  had no branch for any of them, so an untagged fence holding that code was mis-detected rather than
  merely missed: C++ `class Widget {` matched the python branch's bare `\bclass\b`, `Widget w =
  make_widget();` matched java's typed-var form, Go's `import (` matched python's bare `\bimport\b`,
  and TypeScript's `export function` matched the shell branch's `export` verb. Measured against the
  4175 blocks in a 1674-page reference vault that carry an author `c`/`cpp`/`cmake`/`rust`/`go`/
  `javascript`/`typescript` tag, the old heuristic scored **0% on every one of those seven
  languages** — they survived only because a specific tag is trusted before the heuristic runs, so
  the damage fell on the fences MinerU leaves generic. Each new branch is gated on a marker the other
  families cannot produce, and the whole group is resolved before the loose `java`/`python`/`bash`/
  `ruby` branches. Also added: `makefile`, `html` and `pseudocode` gates (Make shares Go's `:=`;
  a page with an inline `<script>` is HTML; Manning's algorithm listings borrow C-ish syntax), a
  terminal-session rule for a block that opens with a `$ ` prompt, and shell verbs for the new
  toolchains (`cargo`/`go` subcommands, `cmake`, `ctest`, `ninja`, `meson`, `bazel`, `gcc`, `clang`,
  `rustc`, `tsc`, `node`, `deno`, `bun`, `conan`, `vcpkg`, `gdb`, `valgrind`). Over the same
  reference set the change corrects **3804** blocks; every block it decides differently from the old
  version was traced to a fence whose recorded tag was itself wrong. `rust` and `typescript` have no
  ground truth in that vault (no such book is converted yet) and are covered by tests only. Detection
  order and its known limits: `docs/reference/phase5-steps.md`.

### Changed
- **llm-wiki plugin 0.1.1** — the bundled Claude Code plugin is versioned independently of the
  converter (`plugin/.claude-plugin/plugin.json`) and is delivered from `main` via
  `/plugin marketplace update pdf2wiki`, not through a PyPI release. This is a plugin-asset change
  only; the converter and its published package are untouched.
  - `knowledge-researcher` now **triages before reading**: it greps a ranked candidate list first and
    falls back to `wiki/index.md` / `wiki/domains/` only when that comes back empty, and it stops
    reading once two consecutive pages add nothing needed. Pages left unopened are declared under
    **Not covered** instead of being silently truncated. Measured on the reference vault, page reads
    were ~80% of the agent's token cost against ~12% for navigation, and constraining reads cut billed
    input by ~70% while still returning the large majority of must-have pages. Expressed as a stopping
    rule rather than a page count, because the right number depends on a vault's page granularity.
  - `knowledge-query` no longer tells readers that `wiki/hot.md` is "recent context, ~1 screen" and to
    read it first. That file is append-at-top and grows every session — on the reference vault it
    measures ~11k tokens, the largest navigation artifact — and the researcher agent already skipped
    it. Reading it is now conditional on the question being about recent vault work.

## [0.2.6] - 2026-07-24

A hardening, quality, and provenance release — the first published via signed, attested Trusted
Publishing. No converter behavior change: conversion output is byte-for-byte identical to 0.2.5.

### Added
- **Typed public API** — the package now ships `py.typed` (PEP 561), so downstream projects' type
  checkers see pdf2wiki's types. The core is `mypy --strict`-clean.
- **[REUSE 3.3](https://reuse.software/) licensing metadata** — per-file SPDX headers plus a
  `REUSE.toml`, so every file's copyright and license are machine-readable.
- **Project governance & security documentation** — `GOVERNANCE.md`, `CODE_OF_CONDUCT.md`
  (Contributor Covenant 2.1), `ROADMAP.md`, and a security **assurance case** at
  `docs/security/assurance-case.md` (threat model, trust boundaries, input-validation map).
- **OpenSSF tooling** — OpenSSF Best Practices badge, an OpenSSF Scorecard workflow, and Codecov
  coverage reporting, all surfaced in the README.

### Security
- **Signed releases.** Distributions are published via PyPI Trusted Publishing (OIDC, no stored
  token) with **PEP 740 provenance attestations**; release tags are cryptographically signed. Verify
  a tag with `git tag -v vX.Y.Z` and the PyPI attestations on each file's page.
- **Static analysis.** CI now runs ruff's `flake8-bandit` (`S`) security ruleset over `src/`.
- **DCO sign-off.** Contributions are signed off under the Developer Certificate of Origin
  (`git commit -s`); vulnerability reporters are credited in advisories unless they opt out.

### Changed
- **Internal typed-`Block` refactor** with a `mypy --strict` CI gate and Hypothesis property tests
  for the `phase5` transformers. Locked byte-identical by golden snapshots — no user-facing change.

## [0.2.5] - 2026-07-23

### Fixed
- **Long remote conversions no longer drop the SSH control channel.** During a long MinerU pass all
  output goes to a remote log file, so the SSH channel is silent for minutes; a NAT/idle timeout
  (common with WSL2 mirrored networking) could drop it, and the batch would then mislabel a
  still-running convert as `convert_failed` while the remote job kept going. All remote ssh/scp calls
  now send keepalives (`ServerAliveInterval=30`, `ServerAliveCountMax=240` ≈ 2 h of tolerated silence).
  If a drop still happens, a re-run resumes from cached (`.done`) passes. Found by the first full-book
  (354-page) remote run.

## [0.2.4] - 2026-07-23

### Fixed
- **Remote convert produced no output** (`no content_list.json`). `run_mineru` handed MinerU a
  *relative* `-o`/`-p`, but MinerU runs with a different working directory (the stdlib-shadow-safe
  `clean_cwd`), so its output landed where pdf2wiki couldn't find it. Only surfaced in `--remote` mode,
  where `--out` is passed home-relative. Now the paths handed to MinerU are absolutized
  (`os.path.abspath`) — idempotent for the already-absolute local case. Found by the first real
  end-to-end remote run; +1 regression test reproducing the cwd divergence.

## [0.2.3] - 2026-07-23

QA + diagnostics from an external review of the repo. No breaking changes; +4 tests (103 → 107).

### Added
- **`pdf2wiki qa flags PATHS...`** — per-book report of the code blocks where the VLM diverged from the
  byte-clean text layer (`_code_flag`), or where hybrid indentation failed a Python ast check
  (`_indent_flag`), read from `blocks.json`. Ranks multiple books by flagged count (which books to
  trust least) and lists each flagged block (page / language / snippet) for a single book — the
  highest-signal spots to spot-check.

### Changed
- **Batch summary rolls up `error_class`** — a partial batch now prints, e.g.,
  `5 book(s) not done — by class: permanent×3, timeout×1, fetch×1` (plus the slug list), so a cluster
  of same-kind failures reads as one diagnosis instead of N separate slugs. Exit code unchanged.

## [0.2.2] - 2026-07-23

Resilience + security hardening from a book-grounded review (Tech-Books vault: Backoff-Retries,
Circuit-Breaker-Pattern, Timeouts-Pattern, Unsafe-Consumption-of-APIs, SSRF-in-APIs). No API changes;
all existing behavior preserved. +10 tests (93 → 103).

### Security
- **Zip-slip guard**: the mineru.net result ZIP (downloaded from a server-supplied URL) is now
  validated member-by-member before extraction — a `../`/absolute member is rejected instead of
  overwriting arbitrary files.
- **HTTPS enforced** on the API base URL, the presigned upload URL, and the result-download URL before
  the Bearer token or the PDF is sent — a config/response downgrade to `http://` is refused.
- **Untrusted-response handling**: submit-response fields are validated (clear error instead of a raw
  `KeyError`); upstream error bodies are truncated + single-lined; presigned URLs are redacted (query
  stripped) in error messages.
- **Token hygiene**: `pdf2wiki.toml` is now gitignored and the config documents preferring
  `MINERU_API_TOKEN` / `token_file` over an inline token.

### Added
- **Retry with backoff + jitter** on the cloud HTTP calls (submit / upload / result download) and
  bounded tolerance for transient errors mid-poll — a momentary network blip or HTTP 429/5xx no longer
  fails an otherwise-healthy conversion. Transient (429/5xx/network) vs permanent (4xx/API-error) is
  classified; permanent errors still fail fast. Tunable: `[mineru_cloud].retries`, `retry_base_delay`,
  `poll_max_transient`.
- **Batch circuit breaker**: after `[remote].max_consec_fail` (default 3) consecutive book failures the
  batch re-probes executor health and aborts if the dependency is dead, instead of fast-failing every
  remaining book. A healthy probe continues (content failures don't trip it).
- **Per-pass cloud resume**: each cloud pass writes a `.done` sentinel; a re-run reuses a completed
  pass instead of re-uploading and re-paying (matches the local converter's `.done` caching).
- Manifest now records an `error_class` per failed book (transient / permanent / timeout / fetch / phase5).

### Changed
- **Remote convert timeout now kills the remote job**: the SSH convert wraps the converter in a
  server-side `timeout Ns` reaper, so a client-side timeout no longer leaves a zombie MinerU/vllm job
  pinning GPU VRAM. SSH/scp calls gain `ConnectTimeout` + `BatchMode=yes`; `fetch()` scp transfers are
  now timeout-bounded and remote paths are shlex-quoted.
- **Local MinerU timeout kills the whole process group** (`start_new_session=True` + `killpg`), so
  orphaned vllm/torch workers no longer survive a timed-out pass.

## [0.2.1] - 2026-07-23

### Changed
- `requests` is now a **core dependency**; the `cloud` optional extra introduced in 0.2.0 is removed.
  `pip install pdf2wiki` includes the `--mineru-cloud` converter out of the box — install `pdf2wiki`,
  not `pdf2wiki[cloud]`.

## [0.2.0] - 2026-07-23

### Added
Three GPU-less / offload conversion paths, so a machine with no local GPU (or no MinerU at all) can still
convert:
- `convert --hybrid-server-url URL` — offload only the hybrid VLM pass to a BYO OpenAI-compatible MinerU
  server; the pipeline pass stays local (runs on CPU). Effort / image-analysis (Mermaid, chart
  transcription) is preserved. Mutually exclusive with `--remote`; fails fast (never silently falls back).
- `convert --mineru-cloud` — fully-managed conversion via the mineru.net Precision API: no GPU, no MinerU
  install, token only. `--cloud-model pipeline` (default, code-safe) | `vlm` | `MinerU-HTML`. Uploads the
  PDF to a third-party cloud (loud data-egress warning), ≤200 pages/file, token never logged. Needs the
  new `cloud` extra: `pip install 'pdf2wiki[cloud]'`.
- `convert --mineru-cloud --cloud-model merge` — runs BOTH cloud passes (pipeline + vlm) and splices them
  with pdf2wiki's own base-driven merge locally: byte-clean code (pipeline tokens) AND correct
  indentation / tables / Mermaid (vlm), fully GPU-less. Costs 2× the daily page quota and 2× egress.
- New `[mineru_cloud]` config section and `[mineru].hybrid_server_url` setting.
- Docs: how-to guides for offloading the hybrid pass and converting in the cloud.

### Fixed
- The code-diverge merge path now recovers Python indentation from the hybrid pass (fuzzy `difflib`
  re-indent) instead of emitting flat pipeline tokens — Python code with genuine token divergence keeps
  its indentation.

## [0.1.2] - 2026-07-18

### Fixed
Five HIGH-severity correctness/robustness findings from a pre-publish deep scan (all also present in
0.1.0/0.1.1), each landed with a regression test:
- Watermark detection now buckets repeated lines by absolute page, not the chunk-relative `page_idx`
  that reset every pipeline segment — per-page DRM footers on multi-chunk (multi-hundred-page) books
  were never removed before.
- All text files are now opened with `encoding="utf-8"`, so conversion no longer crashes with a
  `UnicodeDecodeError` under a non-UTF-8 locale (e.g. an SSH session with `LANG` unset) on the
  non-ASCII characters real books contain.
- `qa sample` no longer raises `ValueError: Sample larger than population` on short books: the sample
  count is clamped to the available page window (with the whole book used when the 5–95% window is
  empty).
- Chapter-split YAML frontmatter is now emitted with JSON-quoted scalars, producing valid YAML for
  titles containing mixed quotes/backslashes and for `source` filenames containing `:`/`#`/flow
  characters (previously such values produced unparseable frontmatter).
- A single book's convert or fetch failure (e.g. an SSH `TimeoutExpired` or a missing MinerU binary)
  is now caught and recorded per-book instead of aborting the entire batch.

Six MEDIUM findings from the same scan:
- A NUL byte in a code block no longer crashes conversion — the Python indentation sanity check
  (`ast.parse`) now catches the `ValueError` it raises alongside `SyntaxError`.
- A MinerU pass that times out now surfaces as the documented clean hard-stop (`PassFailed`, completed
  passes stay cached) instead of an uncaught `subprocess.TimeoutExpired`.
- `scan` now captures page-level read errors per file (`{file, error}`) instead of letting one corrupt
  page abort the scan of every remaining PDF in the directory.
- `batch` now exits non-zero when any book did not reach `done`, so CI/automation can detect a partial
  run (it previously always exited 0).
- Destination-less level-1 PDF bookmarks (which `get_toc()` reports at page −1) are now dropped instead
  of injecting a spurious H1 at the top of the document and corrupting the chapter split.
- The shared block renderer now tolerates explicit JSON-null field values (not just missing keys),
  fixing crashes when the converter emits a null `content`/`text`/`code_body`.

## [0.1.1] - 2026-07-17

### Added
- `pyproject.toml` project URLs: Repository, Documentation, Issues, and Changelog — so the PyPI page
  links to the GitHub repo and docs.
- README badges (PyPI version, supported Python versions, license).
- `CHANGELOG.md` and `CONTRIBUTING.md`.

### Fixed
- The `phase5` command summary now reports the `code_unescape` step (it ran before but was omitted from
  the printed report).

## [0.1.0] - 2026-07-17

### Added
- Initial release.
- `convert` — dual-pass MinerU pipeline: a `pipeline -m txt` base pass (byte-perfect code from the
  embedded text layer) merged with a hybrid/VLM pass (table grids, Mermaid diagrams), with code
  token-verification and a coverage gate that hard-stops on dropped pages.
- `phase5` — six-step post-processing chain (caption unbleed, language re-tag, dash normalize, Mermaid
  repair, code unescape, chapter split with YAML frontmatter).
- `qa` — reproducible page sampling and per-page review artifacts.
- `scan` — PDF directory triage (title/year guesses).
- `batch` — manifest-driven, resumable multi-book runs with optional SSH-remote GPU execution.
- Full documentation set under `docs/` (Diátaxis: tutorials, how-to, reference, explanation) plus an
  arc42/C4 architecture overview.

[Unreleased]: https://github.com/Sevthered/pdf2wiki/compare/v0.5.3...HEAD
[0.5.3]: https://github.com/Sevthered/pdf2wiki/compare/v0.5.2...v0.5.3
[0.5.2]: https://github.com/Sevthered/pdf2wiki/compare/v0.5.1...v0.5.2
[0.5.1]: https://github.com/Sevthered/pdf2wiki/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/Sevthered/pdf2wiki/compare/v0.4.3...v0.5.0
[0.4.3]: https://github.com/Sevthered/pdf2wiki/compare/v0.4.2...v0.4.3
[0.4.2]: https://github.com/Sevthered/pdf2wiki/compare/v0.4.1...v0.4.2
[0.4.1]: https://github.com/Sevthered/pdf2wiki/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/Sevthered/pdf2wiki/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/Sevthered/pdf2wiki/compare/v0.2.11...v0.3.0
[0.2.11]: https://github.com/Sevthered/pdf2wiki/compare/v0.2.10...v0.2.11
[0.2.10]: https://github.com/Sevthered/pdf2wiki/compare/v0.2.9...v0.2.10
[0.2.9]: https://github.com/Sevthered/pdf2wiki/compare/v0.2.8...v0.2.9
[0.2.8]: https://github.com/Sevthered/pdf2wiki/compare/v0.2.7...v0.2.8
[0.2.7]: https://github.com/Sevthered/pdf2wiki/compare/v0.2.6...v0.2.7
[0.2.6]: https://github.com/Sevthered/pdf2wiki/compare/v0.2.5...v0.2.6
[0.2.5]: https://github.com/Sevthered/pdf2wiki/compare/v0.2.4...v0.2.5
[0.2.4]: https://github.com/Sevthered/pdf2wiki/compare/v0.2.3...v0.2.4
[0.2.3]: https://github.com/Sevthered/pdf2wiki/compare/v0.2.2...v0.2.3
[0.2.2]: https://github.com/Sevthered/pdf2wiki/compare/v0.2.1...v0.2.2
[0.2.1]: https://github.com/Sevthered/pdf2wiki/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/Sevthered/pdf2wiki/compare/v0.1.2...v0.2.0
[0.1.2]: https://github.com/Sevthered/pdf2wiki/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/Sevthered/pdf2wiki/releases/tag/v0.1.1
[0.1.0]: https://pypi.org/project/pdf2wiki/0.1.0/
