#!/usr/bin/env python3
"""Embed ui/index.html into ui.blood, minified.

Source stays readable; only the embedded copy is minified. The minifier is
conservative (no identifier mangling): strip comments, collapse whitespace
with ASI-safe rules for JS, tighten CSS, drop HTML indentation/blank lines.
Verify after regenerating: node --check on the extracted script plus
tests/ui_js_test.mjs, which runs the formula assertions against both the
source HTML and this embedded copy.
"""
import pathlib, re

root = pathlib.Path(__file__).parent.parent

KEYWORDS_REGEX_OK = {
    "return", "typeof", "case", "delete", "void", "in", "of",
    "instanceof", "new", "throw", "else", "do", "yield", "await",
}
PUNCT = sorted(
    ["...", "===", "!==", "**=", "<<=", ">>=", "&&=", "||=", "??=",
     "=>", "==", "!=", "<=", ">=", "&&", "||", "??", "?.", "++", "--",
     "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "**", "<<", ">>"],
    key=len, reverse=True)


def scan_template(s, i):
    """s[i] is a backtick; return index just past the closing backtick."""
    i += 1
    while i < len(s):
        c = s[i]
        if c == "\\":
            i += 2
        elif c == "`":
            return i + 1
        elif c == "$" and i + 1 < len(s) and s[i + 1] == "{":
            depth, i = 1, i + 2
            while i < len(s) and depth:
                c = s[i]
                if c in "\"'":
                    i = scan_string(s, i)
                elif c == "`":
                    i = scan_template(s, i)
                elif c == "{":
                    depth += 1; i += 1
                elif c == "}":
                    depth -= 1; i += 1
                else:
                    i += 1
        else:
            i += 1
    return i


def scan_string(s, i):
    q, i = s[i], i + 1
    while i < len(s):
        if s[i] == "\\":
            i += 2
        elif s[i] == q:
            return i + 1
        else:
            i += 1
    return i


def scan_regex(s, i):
    i += 1
    in_class = False
    while i < len(s):
        c = s[i]
        if c == "\\":
            i += 2
        elif c == "[":
            in_class = True; i += 1
        elif c == "]":
            in_class = False; i += 1
        elif c == "/" and not in_class:
            i += 1
            while i < len(s) and s[i].isalpha():
                i += 1
            return i
        elif c == "\n":
            break
        else:
            i += 1
    return i


def js_tokens(s):
    """Yield (kind, text, had_newline_before). Comments dropped."""
    i, prev, newline = 0, None, False
    while i < len(s):
        c = s[i]
        if c in " \t\r\n":
            newline = newline or c == "\n"
            i += 1
            continue
        if s.startswith("//", i):
            j = s.find("\n", i)
            i = len(s) if j < 0 else j
            continue
        if s.startswith("/*", i):
            j = s.find("*/", i)
            seg = s[i:] if j < 0 else s[i:j + 2]
            newline = newline or "\n" in seg
            i = len(s) if j < 0 else j + 2
            continue
        if c in "\"'":
            j, kind = scan_string(s, i), "string"
        elif c == "`":
            j, kind = scan_template(s, i), "string"
        elif c == "/" and (prev is None or
                           (prev[0] == "punct" and prev[1] not in (")", "]", "}", "++", "--")) or
                           (prev[0] == "word" and prev[1] in KEYWORDS_REGEX_OK)):
            j, kind = scan_regex(s, i), "regex"
        elif c.isalpha() or c in "_$":
            j = i + 1
            while j < len(s) and (s[j].isalnum() or s[j] in "_$"):
                j += 1
            kind = "word"
        elif c.isdigit() or (c == "." and i + 1 < len(s) and s[i + 1].isdigit()):
            j = i
            while j < len(s) and (s[j].isalnum() or s[j] in "._"):
                j += 1
            kind = "number"
        else:
            kind = "punct"
            j = i + 1
            for p in PUNCT:
                if s.startswith(p, i):
                    j = i + len(p)
                    break
        tok = (kind, s[i:j], newline)
        yield tok
        prev, newline, i = tok, False, j


def minify_js(s):
    out, prev = [], None
    for kind, text, newline in js_tokens(s):
        if prev is not None:
            pk, pt = prev
            sep = ""
            if newline and (text[0] in "([`+-/" or text in ("++", "--")
                            or pt in ("return", "throw", "break", "continue",
                                      "yield", "await", "++", "--")):
                sep = "\n"  # ASI-sensitive boundary: keep the newline
            elif (pt[-1].isalnum() or pt[-1] in "_$") and \
                    (text[0].isalnum() or text[0] in "_$"):
                sep = " "
            elif pk == "number" and text[0] == ".":
                sep = " "
            elif pt[-1] == "+" and text[0] == "+":
                sep = " "
            elif pt[-1] == "-" and text[0] == "-":
                sep = " "
            elif pt[-1] == "/" and text[0] in "/*":
                sep = " "
            out.append(sep)
        out.append(text)
        prev = (kind, text)
    return "".join(out)


def minify_css(s):
    s = re.sub(r"/\*.*?\*/", "", s, flags=re.S)
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"\s*([{}:;,>~+])\s*", r"\1", s)
    s = s.replace(";}", "}")
    return s.strip()


def minify_html(s):
    parts = re.split(r"(<style>.*?</style>|<script>.*?</script>)", s, flags=re.S)
    out = []
    for part in parts:
        if part.startswith("<style>"):
            out.append("<style>" + minify_css(part[7:-8]) + "</style>")
        elif part.startswith("<script>"):
            out.append("<script>" + minify_js(part[8:-9]) + "</script>")
        else:
            part = re.sub(r"(?m)^[ \t]+", "", part)
            part = re.sub(r"\n\s*\n", "\n", part)
            out.append(part)
    return "".join(out)


html = (root / "ui/index.html").read_text()
mini = minify_html(html)
assert '"##' not in mini
(root / "ui.blood").write_text(
    'namespace bloodsheet\n\npub fn ui_html() -> str {\n    r##"' + mini + '"##\n}\n')
print(f"ui {len(html.encode())} -> {len(mini.encode())} bytes embedded")
