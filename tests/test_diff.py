from src.github.diff import commentable_lines


def test_commentable_lines_maps_additions_and_context_in_single_hunk():
    patch = "\n".join(
        [
            "@@ -1,3 +1,4 @@",
            " context unchanged",
            "-removed line",
            "+added line",
            " more context",
        ]
    )

    assert commentable_lines(patch) == {1, 2, 3}


def test_commentable_lines_handles_multiple_hunks():
    patch = "\n".join(
        [
            "@@ -1,2 +1,2 @@",
            " first",
            "@@ -10,2 +12,3 @@",
            "+new at twelve",
            " thirteen",
        ]
    )

    assert commentable_lines(patch) == {1, 12, 13}


def test_commentable_lines_returns_empty_for_empty_patch():
    assert commentable_lines("") == set()


def test_commentable_lines_skips_deletion_only_hunk():
    patch = "\n".join(
        [
            "@@ -5,2 +5,0 @@",
            "-only deleted",
            "-also deleted",
        ]
    )

    assert commentable_lines(patch) == set()


def test_commentable_lines_ignores_backslash_metadata_lines():
    patch = "\n".join(
        [
            "@@ -1,1 +1,2 @@",
            "\\ No newline at end of file",
            "+real line",
        ]
    )

    assert commentable_lines(patch) == {1}