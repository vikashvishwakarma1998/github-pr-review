import re

HUNK_HEADER = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")  # @@ -a,b +c,d @@


def commentable_lines(patch: str) -> set[int]:
    lines: set[int] = set()
    new_line: int | None = None
    for raw in patch.splitlines():
        if m := HUNK_HEADER.match(raw):
            new_line = int(m.group(1))
            continue
        if new_line is None or raw.startswith(("-", "\\")):
            continue
        lines.add(new_line)
        new_line += 1
    return lines
