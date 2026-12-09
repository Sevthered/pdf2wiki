# SPDX-FileCopyrightText: 2026 Sevthered <Sevthered@users.noreply.github.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Tests for chapters nested under Part bookmarks: toc_chapters adds the chapter-like level-2
bookmarks under a level-1 Part, and normalize_chapters_from_toc matches a bookmark with a bare
chapter number ('2 Drawing ...') to the bare title on the page. Bookmark shapes are reduced from a
real published book that nests its chapters in Parts."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from pdf2wiki.convert import merge as m


class Doc:
    """A PyMuPDF document stand-in: get_toc() gives [level, title, 1-based page]."""

    def __init__(self, toc):
        self.toc = [list(e) for e in toc]

    def get_toc(self):
        return self.toc


def chapters(toc):
    return m.toc_chapters(Doc(toc))


def _txt(t, page, lvl=None):
    b = {"type": "text", "text": t, "abs_page": page}
    if lvl:
        b["text_level"] = lvl
    return b


PARTS_TOC = [
    (1, "Math for Programmers", 1),
    (1, "preface", 19),
    (2, "How this book was designed", 20),
    (1, "1 Learning math with code", 33),
    (2, "1.1 Solving lucrative problems", 34),
    (1, "Part 1 Vectors and graphics", 51),
    (2, "2 Drawing with 2D vectors", 53),
    (2, "3 Ascending to the 3D world", 107),
    (1, "Part II Calculus", 333),
    (2, "8 Understanding rates of change", 335),
    (2, "9 Simulating moving objects", 369),
    (1, "appendix A Getting set up with Python", 627),
    (2, "A.1 Checking for an existing Python installation", 627),
    (1, "index", 677),
]


def test_level2_chapters_under_parts_only():
    got = chapters(PARTS_TOC)
    assert [t for t, _ in got] == [
        "Math for Programmers",
        "preface",
        "1 Learning math with code",
        "Part 1 Vectors and graphics",
        "2 Drawing with 2D vectors",
        "3 Ascending to the 3D world",
        "Part II Calculus",
        "8 Understanding rates of change",
        "9 Simulating moving objects",
        "appendix A Getting set up with Python",
        "index",
    ]
    assert got[4] == ("2 Drawing with 2D vectors", 52)  # 0-based page


def test_without_parts_is_level1():
    toc = [(1, "Chapter 1: A", 1), (2, "1.1 x", 2), (1, "Chapter 2: B", 9)]
    assert chapters(toc) == [("Chapter 1: A", 0), ("Chapter 2: B", 8)]


def test_part_found_by_structure_not_by_name():
    # 'Part One: Basics' and 'I. Foundations' are Parts too: their chapters must not merge
    toc = [
        (1, "Part One: Basics", 1),
        (2, "1 Getting started", 2),
        (2, "2 Types", 20),
        (1, "I. Foundations", 40),
        (2, "Chapter 3. Lists", 41),
        (2, "Chapter 4. Maps", 60),
    ]
    assert [t for t, _ in chapters(toc)] == [
        "Part One: Basics",
        "1 Getting started",
        "2 Types",
        "I. Foundations",
        "Chapter 3. Lists",
        "Chapter 4. Maps",
    ]


def test_part_intro_and_sections_never_chapters():
    # 'Part II overview' under a Part, '10.1 ...' under a chapter, 'A.1 ...' under an appendix
    toc = [
        (1, "Part II Calculus", 333),
        (2, "Part II overview", 333),
        (2, "8 Rates", 335),
        (2, "9 Motion", 369),
        (1, "10 Symbols", 386),
        (2, "10.1 Modeling", 387),
        (2, "10.2 Trees", 390),
        (1, "appendix A Setup", 627),
        (2, "A.1 Install", 627),
        (2, "A.2 Run", 628),
    ]
    assert [t for t, _ in chapters(toc)] == [
        "Part II Calculus",
        "8 Rates",
        "9 Motion",
        "10 Symbols",
        "appendix A Setup",
    ]


def test_one_chapter_like_child_is_not_a_part():
    toc = [(1, "Preface", 1), (2, "1 Why this book", 2), (2, "Who should read it", 3)]
    assert chapters(toc) == [("Preface", 0)]


def test_destinationless_part_and_child():
    # get_toc() gives page -1 for a bookmark with no destination: such an entry is never a
    # chapter, but a Part with no destination still contributes its chapters
    toc = [
        (1, "Part 1 Basics", -1),
        (2, "1 Start", 3),
        (2, "2 Broken", -1),
        (2, "3 Types", 20),
    ]
    assert chapters(toc) == [("1 Start", 2), ("3 Types", 19)]


def test_bare_number_and_chapter_like_patterns():
    assert m.BARE_NUMBER.sub("", "2 Drawing with 2D vectors") == "Drawing with 2D vectors"
    assert m.BARE_NUMBER.sub("", "1.2 Foo") == "1.2 Foo"
    assert m.BARE_NUMBER.sub("", "2001: A Space Odyssey") == "2001: A Space Odyssey"
    for t in (
        "2 Drawing",
        "Chapter 3. Lists",
        "NNFS Chapter 2 - X",
        "Chapter 1: A",
        "12 Optimizing",
    ):
        assert m.CHAPTER_LIKE.match(t), t
    for t in (
        "1.1 Solving",
        "A.1 Install",
        "Part 1 Vectors",
        "Part II overview",
        "Who should read",
    ):
        assert not m.CHAPTER_LIKE.match(t), t


def test_bare_chapter_number_matches_page_heading():
    final = [
        _txt("Part 1 Vectors and graphics", 50, 1),
        _txt("Drawing with 2D vectors", 52, 2),
        _txt("2.1 Picturing 2D vectors", 53, 2),
        _txt("Ascending to the 3D world", 106, 2),
        _txt("Part II Calculus", 332, 1),
    ]
    toc = [
        ("Part 1 Vectors and graphics", 50),
        ("2 Drawing with 2D vectors", 52),
        ("3 Ascending to the 3D world", 106),
        ("Part II Calculus", 332),
    ]
    out, st = m.normalize_chapters_from_toc(final, toc)
    assert st == {"toc_matched": 4, "toc_inserted": 0}, st
    assert [b["text"] for b in out if b.get("text_level") == 1] == [t for t, _ in toc]
    assert out[2]["text_level"] == 2  # a section stays H2


def test_numbered_body_heading_matches_exactly():
    # a page that prints '2 Drawing with 2D vectors' matches by the exact form
    final = [
        _txt("Part 1 Vectors", 50, 1),
        _txt("2 Drawing with 2D vectors", 52, 2),
        _txt("3 Ascending", 106, 2),
    ]
    toc = [("Part 1 Vectors", 50), ("2 Drawing with 2D vectors", 52), ("3 Ascending", 106)]
    _, st = m.normalize_chapters_from_toc(final, toc)
    assert st == {"toc_matched": 3, "toc_inserted": 0}, st


def test_bare_title_never_matches_the_previous_page():
    # ToC '1 Introduction' on p12; the preface ends on p11 with an H2 'Introduction'
    final = [
        _txt("Preface", 10, 1),
        _txt("Introduction", 11, 2),
        _txt("Introduction", 12, 2),
        _txt("Part 1 A", 30, 1),
        _txt("2 B", 31, 2),
    ]
    toc = [("Preface", 10), ("1 Introduction", 12), ("Part 1 A", 30), ("2 B", 31)]
    out, _ = m.normalize_chapters_from_toc(final, toc)
    assert out[1].get("text_level") == 2 and out[2]["text_level"] == 1, out[:3]
    assert out[2]["text"] == "1 Introduction", out[2]


def test_figure_and_step_lists_are_never_chapters():
    # 'List of Figures' > 'Figure 1 ...' and 'Getting started' > 'Step 1 ...' are no Parts
    toc = [
        (1, "List of Figures", 5),
        (2, "Figure 1 Overview", 6),
        (2, "Figure 2 Flow", 7),
        (1, "Getting started", 10),
        (2, "Step 1 Install", 11),
        (2, "Step 2 Configure", 12),
        (2, "Python 3 basics", 13),
    ]
    assert chapters(toc) == [("List of Figures", 4), ("Getting started", 9)]
    for t in ("Figure 1 Overview", "Step 1 Install", "Python 3 basics", "Table 2 Sizes"):
        assert not m.CHAPTER_LIKE.match(t), t
    for t in ("Lecture 4 Graphs", "Lesson 2 Loops", "C++ Chapter 3 X"):
        assert m.CHAPTER_LIKE.match(t), t


def test_numbered_part_names_are_containers():
    # 'Unit 1 ...', 'Book 2 ...', 'Volume 1', 'Section 2 ...' are Parts too
    for part in ("Unit 1 Foundations", "Book 2 Foundations", "Volume 1", "Section 2 Foundations"):
        toc = [(1, part, 1), (2, "1 Sets", 2), (2, "2 Maps", 20)]
        assert chapters(toc) == [(part, 0), ("1 Sets", 1), ("2 Maps", 19)], part


def test_a_chapter_is_never_a_container():
    # a level-1 entry numbered like a chapter is a chapter, even when its children continue the
    # numbers: '1 Foundations' > '2 Sets', '3 Maps' stays one chapter file
    toc = [(1, "1 Foundations", 1), (2, "2 Sets", 2), (2, "3 Maps", 20)]
    assert [t for t, _ in chapters(toc)] == ["1 Foundations"]
    toc = [(1, "1 Intro", 1), (1, "2 Graphs", 10), (2, "3 BFS", 11), (2, "4 DFS", 15)]
    assert [t for t, _ in chapters(toc)] == ["1 Intro", "2 Graphs"]


def test_chapter_with_bare_numbered_sections_stays_one_chapter():
    # sections numbered from 1 under 'Chapter 3' are that chapter's sections, not chapters
    toc = [
        (1, "Chapter 3 Graphs", 40),
        (2, "1 Background", 41),
        (2, "2 Traversal", 45),
        (2, "3 Shortest paths", 50),
    ]
    assert chapters(toc) == [("Chapter 3 Graphs", 39)]


def test_children_restarting_at_1_after_chapters_are_sections():
    # 'Exercises' after chapter 10: its '1 Warmup', '2 Loops' do not continue the chapter numbers
    toc = [(1, f"{n} Topic {n}", 10 * n) for n in range(1, 11)]
    toc += [
        (1, "Exercises", 140),
        (2, "1 Warmup", 141),
        (2, "2 Loops", 142),
    ]
    assert [t for t, _ in chapters(toc)][-2:] == ["10 Topic 10", "Exercises"]
    assert len(chapters(toc)) == 11


def test_lessons_under_chapters_are_never_chapters():
    # under 'Chapter 1' the lessons repeat its number; under 'Chapter 2' they run into 'Chapter 3'
    toc = [
        (1, "Chapter 1 Basics", 1),
        (2, "Lesson 1 Values", 2),
        (2, "Lesson 2 Names", 5),
        (1, "Chapter 2 Flow", 10),
        (2, "Lesson 3 Branches", 11),
        (2, "Lesson 4 Loops", 14),
        (1, "Chapter 3 Data", 20),
    ]
    assert [t for t, _ in chapters(toc)] == ["Chapter 1 Basics", "Chapter 2 Flow", "Chapter 3 Data"]


def test_number_needs_a_separator():
    for t in ("3D Graphics", "1st steps", "12a foo", "100 Days", "2001: A Space Odyssey"):
        assert not m.CHAPTER_LIKE.match(t), t
    dash = chr(0x2013)
    for t in ("7", "Chapter 4" + dash + "Loss", "Chapter 3: Lists", "12 Optimizing", "2 - Setup"):
        assert m.CHAPTER_LIKE.match(t), t
    toc = [(1, "Part 1 Basics", 1), (2, "3D Graphics", 2), (2, "1st steps", 3)]
    assert chapters(toc) == [("Part 1 Basics", 0)]


def test_accepted_part_children_advance_the_sequence():
    # the chapters of Part 1 are 1 and 2: a later Part that starts again at 1 holds no chapters
    toc = [
        (1, "Part 1 Basics", 1),
        (2, "1 Values", 2),
        (2, "2 Names", 10),
        (1, "Part 2 Practice", 20),
        (2, "1 Drill", 21),
        (2, "2 Review", 25),
    ]
    assert [t for t, _ in chapters(toc)] == [
        "Part 1 Basics",
        "1 Values",
        "2 Names",
        "Part 2 Practice",
    ]


def test_lessons_under_the_last_chapter_are_never_chapters():
    toc = [
        (1, "Chapter 1 Basics", 1),
        (2, "Lesson 1 Values", 2),
        (2, "Lesson 2 Names", 5),
        (1, "Chapter 2 Flow", 10),
        (2, "Lesson 3 Branches", 11),
        (2, "Lesson 4 Loops", 14),
        (1, "Chapter 3 Data", 20),
        (2, "Lesson 5 Lists", 21),
        (2, "Lesson 6 Maps", 24),
        (1, "Index", 30),
    ]
    assert [t for t, _ in chapters(toc)] == [
        "Chapter 1 Basics",
        "Chapter 2 Flow",
        "Chapter 3 Data",
        "Index",
    ]


def test_a_numbered_book_title_does_not_stop_the_parts():
    # '40 Algorithms ...' is the book title, not chapter 40: the Parts after it still split
    toc = [
        (1, "40 Algorithms Every Programmer Should Know", 1),
        (1, "Section 1: Fundamentals", 5),
        (2, "1 Overview", 6),
        (2, "2 Data", 20),
        (1, "Section 2: ML", 40),
        (2, "3 Trees", 41),
        (2, "4 Nets", 50),
    ]
    assert [t for t, _ in chapters(toc)] == [
        "40 Algorithms Every Programmer Should Know",
        "Section 1: Fundamentals",
        "1 Overview",
        "2 Data",
        "Section 2: ML",
        "3 Trees",
        "4 Nets",
    ]


# ---------- chapter words, chapter 0, a restart in each Part, separators ----------


def test_chapter_words_keep_their_sections():
    words = [
        "Ch. 1 Intro",
        "Chap. 1 Intro",
        "Day 1 Basics",
        "Module 1 Setup",
        "Week 1 Start",
        "Session 1 Go",
        "Kapitel 1 Einleitung",
        "Chapitre 1 Intro",
        "Cap" + chr(0xED) + "tulo 1 Intro",
        "Lecture 1 Intro",
    ]
    for ch in words:
        toc = [(1, ch, 1), (2, "1 Install", 2), (2, "2 Run", 5)]
        assert [t for t, _ in chapters(toc)] == [ch], ch
    for part in ("Part 1 Basics", "Unit 1 Basics", "Book 1 Basics", "Volume 1", "Section 1 Basics"):
        assert not m.CHAPTER_LIKE.match(part), part


def test_separators_and_three_digits():
    for t in ("1) Intro", "Chapter 1, Intro", "Chapter 120 Last", "Ch.1 Intro"):
        assert m.CHAPTER_LIKE.match(t), t
    found = m.CHAPTER_LIKE.match("Chapter 120 Last")
    assert found and m._chapter_no(found) == 120
    assert not m.CHAPTER_LIKE.match("120 Days")  # a bare number has 1 or 2 digits


def test_chapter_0_starts_the_sequence():
    toc = [(1, "Part I", 1), (2, "0 Preliminaries", 2), (2, "1 Sets", 10), (2, "2 Maps", 20)]
    assert [t for t, _ in chapters(toc)] == ["Part I", "0 Preliminaries", "1 Sets", "2 Maps"]
    toc = [
        (1, "0 Preliminaries", 1),
        (1, "1 Sets", 10),
        (1, "Exercises", 20),
        (2, "1 Warmup", 21),
        (2, "2 Loops", 22),
    ]
    assert [t for t, _ in chapters(toc)] == ["0 Preliminaries", "1 Sets", "Exercises"]


def test_each_part_may_start_again_with_chapter_words():
    toc = [
        (1, "Part 1", 1),
        (2, "Chapter 1 A", 2),
        (2, "Chapter 2 B", 10),
        (1, "Part 2", 20),
        (2, "Chapter 1 C", 21),
        (2, "Chapter 2 D", 30),
    ]
    assert [t for t, _ in chapters(toc)] == [
        "Part 1",
        "Chapter 1 A",
        "Chapter 2 B",
        "Part 2",
        "Chapter 1 C",
        "Chapter 2 D",
    ]


def test_appendix_answers_and_section_labels_are_never_chapters():
    # a book with level-1 chapters and an answers appendix that lists 'Chapter 1, ...' at level 2
    toc = [
        (1, "Preface", 1),
        (1, "Chapter 1: Start", 5),
        (1, "Chapter 2: More", 20),
        (1, "Appendix: Answers", 40),
        (2, "Chapter 1, Start", 41),
        (2, "Chapter 2, More", 42),
    ]
    assert [t for t, _ in chapters(toc)] == [
        "Preface",
        "Chapter 1: Start",
        "Chapter 2: More",
        "Appendix: Answers",
    ]
    toc = [(1, "Appendix A. Answers", 50), (2, "A.1 Chapter 2", 51), (2, "A.2 Chapter 3", 52)]
    assert [t for t, _ in chapters(toc)] == ["Appendix A. Answers"]
    assert not m.CHAPTER_LIKE.match("A.1 Chapter 2")
