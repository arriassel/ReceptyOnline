"""Tiny JavaScript bracket checker (no Node.js on this machine).

Skips strings, template literals (and checks the code inside ${...}), comments and regex
literals, then verifies (), [], {} nest correctly. Returns a list of problems with line numbers.
"""

REGEX_BEFORE = set("(,=:[!&|?{};+-*%<>~^") | {""}
REGEX_KEYWORDS = {"return", "typeof", "case", "do", "else", "in", "of", "new", "delete", "void", "throw"}
PAIRS = {")": "(", "]": "[", "}": "{"}


def check(src):
    problems, stack = [], []  # stack of (char, line); '`' entries mark ${ … } inside a template
    i, line, n = 0, 1, len(src)
    last = ""  # last significant token (char or word) – decides regex vs. division

    def skip_string(i, q):
        nonlocal line
        i += 1
        while i < n and src[i] != q:
            if src[i] == "\\":
                i += 1
            elif src[i] == "\n":
                problems.append(f"line {line}: newline in string")
                line += 1
            i += 1
        return i + 1

    def skip_template(i):
        """From just after a backtick (or after the closing } of ${…}): to the end or the next ${."""
        nonlocal line
        while i < n:
            c = src[i]
            if c == "\\":
                i += 2
                continue
            if c == "\n":
                line += 1
            if c == "`":
                return i + 1, False
            if c == "$" and i + 1 < n and src[i + 1] == "{":
                return i + 2, True
            i += 1
        problems.append("unterminated template literal")
        return n, False

    while i < n:
        c = src[i]
        if c == "\n":
            line += 1
            i += 1
            continue
        if c in " \t\r":
            i += 1
            continue
        if src.startswith("//", i):
            while i < n and src[i] != "\n":
                i += 1
            continue
        if src.startswith("/*", i):
            j = src.find("*/", i + 2)
            line += src.count("\n", i, j)
            i = j + 2
            continue
        if c in "'\"":
            i = skip_string(i, c)
            last = "str"
            continue
        if c == "`":
            i, inner = skip_template(i + 1)
            if inner:
                stack.append(("`", line))
                last = "{"
            else:
                last = "str"
            continue
        if c == "/" and (last in REGEX_BEFORE or last in REGEX_KEYWORDS):
            i += 1
            in_class = False
            while i < n and (src[i] != "/" or in_class):
                if src[i] == "\\":
                    i += 1
                elif src[i] == "[":
                    in_class = True
                elif src[i] == "]":
                    in_class = False
                elif src[i] == "\n":
                    problems.append(f"line {line}: newline in regex")
                    break
                i += 1
            i += 1
            while i < n and src[i].isalpha():
                i += 1
            last = "regex"
            continue
        if c in "([{":
            stack.append((c, line))
        elif c in ")]}":
            if not stack:
                problems.append(f"line {line}: unexpected {c}")
            else:
                top, top_line = stack.pop()
                if c == "}" and top == "`":  # end of ${…}: continue the template text
                    i, inner = skip_template(i + 1)
                    if inner:
                        stack.append(("`", line))
                        last = "{"
                    else:
                        last = "str"
                    continue
                if PAIRS[c] != top:
                    problems.append(f"line {line}: {c} closes {top} from line {top_line}")
        if c.isalnum() or c in "_$":
            j = i
            while j < n and (src[j].isalnum() or src[j] in "_$"):
                j += 1
            last = src[i:j]
            i = j
            continue
        last = c
        i += 1
    problems += [f"line {ln}: {ch} never closed" for ch, ln in stack]
    return problems


if __name__ == "__main__":
    import sys
    from pathlib import Path
    for p in check(Path(sys.argv[1]).read_text(encoding="utf-8")):
        print(p)
