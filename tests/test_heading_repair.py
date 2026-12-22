# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""H1 lines that are not chapters (#180): a number alone, a second copy of the title, a comment.

The shapes come from converted books: Cracking the Coding Interview (numbers), Podman in Action MEAP
(copies), Policy as Code and Building Microservices (comments). The negative cases are shapes that
correct books in the same corpus have.
"""

import os
import sys
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from pdf2wiki import bookmeta
from pdf2wiki.phase5 import chapter_split, heading_repair, run_chain, split_lines


def titles(md):
    """The chapter titles that the split makes after the repair."""
    fixed = heading_repair.repair(md)[0]
    return [t for _, t in chapter_split.find_boundaries(fixed.split("\n"))]


def unchanged(md):
    fixed, stats, _ = heading_repair.repair(md)
    return fixed == md and not any(v for k, v in stats.items() if k != "unsure")


ISSUE = """# Arrays and Strings
text
# 13
## Java
text
# Run OPA for command list{}
$ opa
text
""".format("   ")  # the hard break


def test_the_example_of_the_issue(tmp_path):
    md = tmp_path / "book.md"
    md.write_text(ISSUE, encoding="utf-8")
    report = run_chain(str(md), book="demo", out_dir=str(tmp_path / "ch"), apply=True)
    assert report["chapter_split"]["titles"] == ["Arrays and Strings", "Java"]
    java = (tmp_path / "ch" / "02-java.md").read_text(encoding="utf-8")
    assert "\n# Java\n" in java and "\\# Run OPA for command list" in java and "$ opa" in java
    assert "# 13" not in java
    assert md.read_text(encoding="utf-8") == ISSUE  # the source is never written


# --- a number alone ---
@pytest.mark.parametrize(
    ("md", "want"),
    [
        ("# 11\n\n# Testing\n\ntext\n", ["Testing"]),
        ("# 13\n\n## Java\n\ntext\n", ["Java"]),
        ("# IV\n\n# Before the Interview\n\ntext\n", ["Before the Interview"]),
        ("# \n\n# Stacks and Queues\n\ntext\n", ["Stacks and Queues"]),
        ("# 7.\n\n# Hard\n\ntext\n", ["Hard"]),
        ("# IV\n\n# 13\n\n## Java\n\ntext\n", ["Java"]),  # a part number, then a chapter number
    ],
)
def test_a_number_alone_gives_its_place_to_the_next_heading(md, want):
    assert titles(md) == want


@pytest.mark.parametrize(
    "md",
    [
        "# 13\n\nA novel can name a chapter with a number only.\n",
        "# 3\n\n## 3.1 First section\n\ntext\n",  # the title is lost: a section must not replace it
        "# 3\n\n# 3.1 First section\n\ntext\n",  # the same at level 1
        "# 3\n\n## This chapter covers\n\ntext\n",
        "# 3\n\n# This chapter covers\n\ntext\n",
        "# 5\n\n## 1. Setup\n\ntext\n\n## 2. Usage\n\ntext\n",  # a section with its own number
        "# 2\n\n# 5: Pods\n\ntext\n",
        "# 1: Basics\n\n# 1\n\ntext\n",  # a part, then a chapter that lost its title
        "# 5\n\n## Technical requirements\n\ntext\n",
        "# 5\n\n## Try it\n\ntext\n\n# 6\n\n## Try it\n\ntext\n",  # a section of each chapter
        "# X\n\n## Posting basics\n\ntext\n",  # a title, not the number 10
        "# Basics\n\n# 1\n\n# Basics\n\ntext\n",  # a part and its first chapter, one title
        "# 5\n\n## Summary\n\ntext\n",  # a name that sections have in each chapter
        "# 12\n\n## 12-1 Foo\n\ntext\n",
        "# Intro\n\ntext\n\n# \n\n## Setup\n\ntext\n",  # an empty H1 never was a chapter
        "# 3\n\n### Small heading\n\ntext\n",
        "# C\n\n## History\n\ntext\n",  # a language, not the number 100
        "# 2024\n\n## Spring\n\ntext\n",
        "#\nhas no effect.\n",  # The C Programming Language: the null directive
        "# 13\n\n```\n# Java\n```\n",
        "```\n# 13\n\n# Java\n```\n",
        "# 13\n",
        "# 13\n\n# \n",
        "# 13\n\n#\tJava\n\ntext\n",  # `chapter_split` needs a space after the `#`
        "# 13\n\n# IV\n\ntext\n",
        "# IV\n\n# 13\n\ntext\n",  # a part, then a chapter with a number only
    ],
)
def test_a_number_that_can_be_a_chapter_stays(md):
    assert unchanged(md)


def test_a_one_letter_numeral_is_a_number_when_the_book_has_a_second_one():
    md = "# I\n\n# Basics\n\ntext\n\n# II\n\n# Practice\n\ntext\n"
    assert titles(md) == ["Basics", "Practice"]


# --- a second copy of the title ---
def test_a_copy_of_a_numbered_title_is_removed():
    md = "# 9: Podman as a service\n\n# Podman as a service\n\nThis chapter covers\n"
    fixed, stats, _ = heading_repair.repair(md)
    assert fixed == "# 9: Podman as a service\n\nThis chapter covers\n"
    assert stats["duplicates"] == ["Podman as a service"]


def test_an_image_can_stand_between_the_title_and_its_copy():
    # Podman in Action, chapters 1 and 6
    md = "# 1: Podman\n\n![](images/a.jpg)\n\n# Podman\n\ntext\n"
    fixed = heading_repair.repair(md)[0]
    assert fixed == "# 1: Podman\n\n![](images/a.jpg)\n\ntext\n"


@pytest.mark.parametrize("title", ["A Tour of C", "C Through the Mists of Time", "I/O"])
def test_the_first_letter_of_a_title_is_not_a_label(title):
    # Why Learn C and Expert C Programming have these titles
    assert titles(f"# Chapter 1. {title}\n\n# {title}\n\ntext\n") == [f"Chapter 1. {title}"]


def test_a_title_does_not_become_a_comment_when_its_copy_goes():
    fixed = heading_repair.repair("# 1: Java  \n# Java\ntext\n")[0]
    assert fixed == "# 1: Java\ntext\n" and unchanged(fixed)
    # each H1 has the spaces, so no H1 is a comment: also not after the copy goes
    fixed = heading_repair.repair("# A  \ntext\n# B  \n# B  \ntext\n")[0]
    assert fixed == "# A\ntext\n# B\ntext\n" and unchanged(fixed)


def test_the_three_headings_of_an_appendix_become_one():
    md = "# C: Getting Podman\n\n# Appendix C\n\n# Getting Podman\n\ntext\n"
    assert titles(md) == ["C: Getting Podman"]


@pytest.mark.parametrize(
    "md",
    [
        "# 1: Podman\n\ntext\n\n# Podman\n\ntext\n",  # text between: not an opener
        "# Part 1 Introduction\n\n# 1 Introduction\n\ntext\n",  # a part and its first chapter
        "# Introduction\n\n# 1 Introduction\n\ntext\n",  # the number would be lost
        "# 5 C\n\n# C++\n\ntext\n",
        "# 1: Podman\n\n# 2: Podman\n\ntext\n",
        "# Part I\n\n# Chapter 1\n\ntext\n",
        "# C Programming\n\n# Programming\n\ntext\n",  # the C is a word, not appendix C
        "# C Basics\n\n# C\n\ntext\n",
        "# 1: Podman\n\n```\n# Podman\n```\n",
    ],
)
def test_a_heading_that_is_not_a_copy_stays(md):
    assert unchanged(md)


def test_a_copied_number_does_not_promote_the_next_section():
    # `# 5` can be a copy, or a chapter that lost its title: it stays, and `suspects` warns about it
    assert unchanged("# 5: Pods\n\n# 5\n\n## Setup\n\ntext\n")
    assert unchanged("# 5: Pods\n\n![](images/a.jpg)\n\n# 5\n\n## Setup\n\ntext\n")


def test_a_copied_number_goes_when_the_copied_title_follows():
    assert titles("# 5: Pods\n\n# 5\n\n# Pods\n\ntext\n") == ["5: Pods"]


# --- a comment outside a fence ---
@pytest.mark.parametrize(
    "after",
    [
        "\\$ opa   ",  # Policy as Code
        "$ opa",
        "mgmt: enabled: false",  # Policy as Code: a Helm value, not a command
        "Warning: PolicyException resources would not be processed",  # Policy as Code: output
        "/build/logs/ @doctocat",  # Building Microservices: CODEOWNERS
    ],
)
def test_an_h1_with_a_hard_break_is_a_comment(after):
    md = f"# Title\n\ntext\n\n# Run OPA for command list   \n{after}\nmore\n"
    fixed, stats, _ = heading_repair.repair(md)
    assert titles(md) == ["Title"]
    assert f"\n\\# Run OPA for command list   \n{after}\n" in fixed
    assert stats["comments"] == ["Run OPA for command list"]


@pytest.mark.parametrize(
    "md",
    [
        "# 1. Understanding Adversaries\nBy Heather Adkins and David Huska\n",  # a real byline
        "# Title  \n\ntext\n",  # spaces at the end, but the block ends here
        "# Title \ntext\n",  # one space is not a hard break
        "# Intro\n\ntext\n\n# Install \n$ opa\n",
        "# Title  ",
        "# Intro\n\ntext\n\n# Understanding Adversaries  \nBy Heather Adkins\n\ntext\n",
        "# Intro\n\ntext\n\n# Databases  \nA practical guide\n\ntext\n",
        "# Databases  \n# Queues\n\ntext\n",  # the next line is a heading or an image
        "# Databases  \n![](images/a.jpg)\n\n# Queues\n",
        "# Intro\n\ntext\n\n# Chapter 2: Databases  \nNote: read this first\n\ntext\n",  # it has a label
        "# Intro\n\ntext\n\n# 2. Databases  \nNote: read this first\n\ntext\n",
        "# Intro\n\ntext\n\n# Part Two  \nNote: read this first\n\ntext\n",
        "# Only Title  \nNote: read this first\n\ntext\n",  # the only H1: with no H1, the split fails
        "```\n# comment   \n$ opa\n```\n",
    ],
)
def test_a_real_heading_is_not_a_comment(md):
    assert unchanged(md)


def test_a_comment_of_two_lines():
    md = "# Title\n\n# First line   \n# second line   \n$ opa\n"
    fixed, stats, _ = heading_repair.repair(md)
    assert fixed == "# Title\n\n\\# First line   \n\\# second line   \n$ opa\n"
    assert stats["comments"] == ["First line", "second line"]


# --- properties ---
_LINE = st.sampled_from(
    """
|text|#\tJava|## 1. Java|# 1|# 13|# IV|# |#|# Java|## Java|# 1: Java|# Java  |# Appendix C|# C: Java|## 3.1 X
![](a.jpg)|```|$ opa|## 2|# Part I|""".replace("\n", "|").split("|")
)


@settings(max_examples=500)
@given(st.lists(_LINE, max_size=12))
def test_the_repair_is_idempotent_and_keeps_all_text(lines):
    md = "\n".join(lines)
    fixed = heading_repair.repair(md)[0]
    assert heading_repair.repair(fixed)[0] == fixed
    # only a heading can go, and a heading can only change its level or get the escape
    body = [ln for ln in lines if ln.strip() and not ln.startswith("#")]
    assert [
        ln for ln in fixed.split("\n") if ln.strip() and not ln.startswith(("#", "\\#"))
    ] == body
    # `bookmeta` sees the same chapters
    starts = [t for t, level, _, _ in heading_repair.chapter_starts(md) if level == 1]
    assert [t for _, t in chapter_split.find_boundaries(fixed.split("\n")) if t] == [
        t for t in starts if t
    ]
    before = chapter_split.find_boundaries(lines)
    if before:  # a book that could be split can still be split
        assert chapter_split.find_boundaries(fixed.split("\n"))


# --- pages, warnings, output ---
def _head(page, level, text):
    return {"type": "text", "abs_page": page, "text_level": level, "text": text}


_END = {"type": "text", "abs_page": 9, "text": "end"}


@pytest.mark.parametrize(
    ("blocks", "want"),
    [
        (  # the title is a level-2 block
            [
                _head(0, 1, "Arrays"),
                _head(4, 1, "13"),
                _head(4, 2, "Java"),
                _head(5, 2, "Overview"),
            ],
            {"Arrays": (1, 4), "Java": (5, 10)},
        ),
        (  # the number has a page of its own: the chapter starts there
            [_head(0, 1, "Arrays"), _head(4, 1, "13"), _head(5, 2, "Java")],
            {"Arrays": (1, 4), "Java": (5, 10)},
        ),
        (  # a copied number: the section after it is not the later chapter of that name
            [_head(0, 1, "5: Pods"), _head(0, 1, "5"), _head(1, 2, "Setup"), _head(6, 1, "Setup")],
            {"5: Pods": (1, 6), "Setup": (7, 10)},
        ),
        (  # an image between the number and the section: the number stays the chapter
            [
                _head(0, 1, "5"),
                {"type": "image", "abs_page": 0, "img_path": "a.jpg"},
                _head(1, 2, "Setup"),
                _head(6, 1, "Setup"),
            ],
            {"5": (1, 6), "Setup": (7, 10)},
        ),
        (  # a table that `convert` writes nothing for is not between the number and the title
            [
                _head(0, 1, "Arrays"),
                _head(4, 1, "13"),
                {"type": "table", "abs_page": 4, "table_body": ""},
                _head(4, 2, "Java"),
            ],
            {"Arrays": (1, 4), "Java": (5, 10)},
        ),
        (  # a comment in the text of the book is no heading, also when a chapter has its words
            [
                _head(0, 1, "Arrays"),
                {"type": "text", "abs_page": 2, "text": "# Run it   \n$ opa"},
                _head(5, 1, "Run it"),
            ],
            {"Arrays": (1, 5), "Run it": (6, 10)},
        ),
        (  # a damaged block names no chapter
            [_head(0, 1, "Arrays"), {"type": "list", "abs_page": 1, "list_items": 7}],
            {"Arrays": (1, 10)},
        ),
    ],
)
def test_the_page_ranges_follow_the_repair(blocks, want):
    got = bookmeta.chapter_page_ranges([*blocks, _END], list(want))[1]
    assert dict(zip(want, got, strict=True)) == want


def test_a_copy_does_not_take_the_page_of_a_later_chapter_with_the_same_title():
    blocks = [_head(0, 1, "Introduction"), _head(0, 1, "Introduction"), _head(3, 1, "Pods")]
    blocks += [_head(6, 1, "Introduction"), _END]
    ranges = bookmeta.chapter_page_ranges(blocks, ["Introduction", "Pods", "Introduction"])[1]
    assert ranges == [(1, 3), (4, 6), (7, 10)]


# --- metadata ---
def test_the_front_of_the_book_is_read_before_the_repair(tmp_path):
    md = "# T\n\ntext\n\n# Published by Packt Publishing Ltd.  \nLivery Place\n\ntext\n"
    assert _report(tmp_path, md)["book_index"]["meta"]["publisher"] == "Packt Publishing Ltd."


# --- links ---
@pytest.mark.parametrize(
    ("md", "want"),
    [
        # another number before a title that has its own: both stay
        ("# 2\n\n# 5: Pods\n\ntext\n\n# End\n\nSee chapter 5.\n", "See [chapter 5](02-5-pods.md)."),
        # a part and its first chapter both have the number 1: no link, not a wrong link
        ("# 1: Basics\n\n# 1\n\n# Pods\n\ntext\n\n# End\n\nSee chapter 1.\n", "See chapter 1."),
    ],
)
def test_a_reference_never_links_to_the_wrong_chapter(tmp_path, md, want):
    p = tmp_path / "book.md"
    p.write_text(md, encoding="utf-8")
    out = tmp_path / "ch"
    run_chain(str(p), book="demo", out_dir=str(out), apply=True, links="markdown")
    assert want in (out / "03-end.md").read_text(encoding="utf-8")


def test_a_reference_to_the_number_of_a_repaired_chapter_still_links(tmp_path):
    p = tmp_path / "book.md"
    p.write_text(
        "front\n\n# IV\n\n# 13\n\n## Java\n\ntext\n\n# Databases\n\nSee chapter 13.\n",
        encoding="utf-8",
    )
    out = tmp_path / "ch"
    report = run_chain(str(p), book="demo", out_dir=str(out), apply=True, links="markdown")
    assert report["chapter_split"]["titles"] == ["Java", "Databases"]
    assert "See [chapter 13](01-java.md)." in (out / "02-databases.md").read_text(encoding="utf-8")


def _report(tmp_path, md):
    p = tmp_path / "book.md"
    p.write_text(md, encoding="utf-8")
    return run_chain(str(p), book="demo", out_dir=str(tmp_path / "ch"))


def test_a_split_that_looks_wrong_gives_a_warning(tmp_path):
    md = "# 1\n\ntext\n\n# Empty\n\n# Tools\n\ntext\n\n# Tools\n\ntext\n"
    out = "\n".join(split_lines(_report(tmp_path, md)))
    assert "⚠ 01-1.md: the title is only a number" in out
    assert "⚠ 02-empty.md: no text" in out
    assert "⚠ 04-tools.md: the same title as 03-tools.md" in out
    assert out.count("⚠") == 3


def test_a_title_that_can_be_a_comment_gives_a_warning(tmp_path):
    md = "# Intro\n\ntext\n\n# Databases  \nBy Jane Doe\n\ntext\n"
    assert split_lines(_report(tmp_path, md)) == [
        "⚠ heading 'Databases': text right below it and spaces at its end; it can be a comment"
    ]


def test_a_part_page_with_no_text_gives_no_warning(tmp_path):
    md = "# Part I: Basics\n\n# 1 Start\n\ntext\n\n# Cover\n\n![](images/a.jpg)\n"
    assert split_lines(_report(tmp_path, md)) == []


def test_each_repair_is_reported(tmp_path):
    out = "\n".join(split_lines(_report(tmp_path, ISSUE)))
    assert "13" in out and "Run OPA for command list" in out


def test_the_command_prints_repairs_and_warnings(tmp_path, capsys):
    from pdf2wiki.cli import main

    p = tmp_path / "book.md"
    p.write_text(ISSUE + "\n# 14\n\ntext\n", encoding="utf-8")
    main(["phase5", str(p), "--book", "demo", "--out", str(Path(tmp_path) / "ch")])
    out = capsys.readouterr().out
    assert "Run OPA for command list" in out and "03-14.md: the title is only a number" in out
