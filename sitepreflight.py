#!/usr/bin/env python3
"""Offline technical preflight for local static websites."""
from __future__ import annotations

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import sys
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit

__version__ = "0.1.0"
HTML_EXT = {".html", ".htm"}
SPACE = " \t\n\r\f"


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(3, f"{self.prog}: error: {message}\n")


def srcset_urls(value):
    """Parse URL and descriptor boundaries, preserving embedded data-URL commas.
    Implements useful URL-token subset of WHATWG srcset; does not validate descriptors.
    """
    out, i, n = [], 0, len(value)
    while i < n:
        while i < n and value[i] in SPACE + ",":
            i += 1
        if i >= n:
            break
        start = i
        while i < n and value[i] not in SPACE:
            i += 1
        url = value[start:i]
        # Commas trailing the URL delimit a candidate with no descriptor.
        if url.endswith(","):
            url = url.rstrip(",")
            if url:
                out.append(url)
            continue
        if url:
            out.append(url)
        depth = 0
        while i < n:
            c = value[i]
            i += 1
            if c == "(":
                depth += 1
            elif c == ")" and depth:
                depth -= 1
            elif c == "," and depth == 0:
                break
    return out


class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.refs = []
        self.ids = Counter()
        self.id_lines = {}
        self.anchors = set()
        self.lang = False
        self.viewport = False
        self.titles = []
        self._title = None
        self.base = None

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        line, col = self.getpos()
        ident = d.get("id")
        if ident:
            self.ids[ident] += 1
            self.id_lines.setdefault(ident, line)
            self.anchors.add(ident)
        if tag == "a" and d.get("name"):
            self.anchors.add(d["name"])
        if tag == "html":
            self.lang = self.lang or bool((d.get("lang") or "").strip())
        if tag == "title":
            self._title = []
        if tag == "meta" and (d.get("name") or "").strip().lower() == "viewport":
            self.viewport = self.viewport or bool((d.get("content") or "").strip())
        if tag == "base" and "href" in d and self.base is None:
            self.base = (d["href"] or "", line)
        attr = {"a": "href", "area": "href", "img": "src", "script": "src",
                "link": "href", "source": "src"}.get(tag)
        if attr and attr in d:
            self.refs.append((tag, attr, d[attr] or "", line))
        if tag in {"img", "source"} and d.get("srcset"):
            self.refs.extend((tag, "srcset", u, line) for u in srcset_urls(d["srcset"]))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag == "title" and self._title is not None:
            self.titles.append("".join(self._title).strip())
            self._title = None

    def handle_data(self, data):
        if self._title is not None:
            self._title.append(data)


class Audit:
    def __init__(self, root):
        self.root = root
        self.pages = {}
        self.issues = []
        self.references_checked = 0
        self.references_ignored = 0

    def issue(self, severity, code, page, message, line=None, url=None):
        d = {"severity":severity,"code":code,"page":page,"message":message}
        if line is not None:
            d["line"] = line
        if url is not None:
            d["url"] = url
        self.issues.append(d)

    def rel(self, path):
        return path.relative_to(self.root).as_posix()

    def inside(self, path):
        try:
            path.resolve().relative_to(self.root)
            return True
        except (ValueError, OSError, RuntimeError):
            return False

    def load_page(self, path):
        key = self.rel(path)
        if key in self.pages:
            return self.pages[key]
        if not self.inside(path):
            self.issue("error","OUTSIDE_ROOT",key,"HTML symlink points outside site root.")
            return None
        try:
            raw = path.read_bytes()
            # HTML written in UTF-8/UTF-8 BOM is expected. Recognize BOM-marked UTF-16.
            enc = "utf-16" if raw.startswith((b"\xff\xfe",b"\xfe\xff")) else "utf-8-sig"
            try:
                contents = raw.decode(enc)
            except UnicodeDecodeError:
                contents = raw.decode(enc, errors="replace")
                self.issue("warning","ENCODING_REPLACED",key,"File is not valid UTF-8/UTF-16 with BOM; some text may be inaccurate.")
            p = Page()
            p.feed(contents)
            p.close()
        except (OSError, UnicodeError, ValueError) as exc:
            self.issue("error","READ_FAILED",key,str(exc))
            return None
        self.pages[key] = p
        return p

    def scan(self):
        def walk_error(exc):
            self.issue("error","WALK_FAILED",".",f"Cannot list site directory: {exc}")
        for directory, dirs, filenames in os.walk(self.root, followlinks=False, onerror=walk_error):
            here = Path(directory)
            # Never enumerate contents of symlink directories.
            for d in list(dirs):
                candidate = here / d
                if candidate.is_symlink():
                    if not self.inside(candidate):
                        self.issue("warning","OUTSIDE_SYMLINK",self.rel(candidate),"External symlink directory skipped.")
                    dirs.remove(d)
            for filename in sorted(filenames):
                path = here / filename
                if path.suffix.lower() not in HTML_EXT:
                    continue
                self.load_page(path)
        if not self.pages:
            self.issue("error","NO_HTML",".","No readable .html or .htm files found.")
        for page, data in list(sorted(self.pages.items())):
            self.audit_page(page, data)

    def audit_page(self, key, page):
        if not any(t for t in page.titles):
            self.issue("warning","MISSING_TITLE",key,"No nonempty <title>.")
        if not page.lang:
            self.issue("warning","MISSING_LANG",key,"<html lang> is missing or empty.")
        if not page.viewport:
            self.issue("warning","MISSING_VIEWPORT",key,"No nonempty viewport meta content.")
        for ident, count in sorted(page.ids.items()):
            if count > 1:
                self.issue("error","DUPLICATE_ID",key,f"ID {ident!r} occurs {count} times.",page.id_lines[ident])
        base = None
        if page.base is not None:
            url, line = page.base
            base = self.resolve_base(key,url,line)
        for tag, attr, url, line in page.refs:
            self.audit_ref(key,tag,attr,url,line,base)

    def split(self, key, url, line):
        try:
            return urlsplit(url.strip())
        except ValueError:
            self.issue("warning","INVALID_URL",key,"URL could not be parsed.",line,url)
            return None

    def normalized(self, key, url, rawpath, base_parts, line):
        try:
            path = unquote(rawpath, errors="strict")
        except UnicodeDecodeError:
            self.issue("error","INVALID_PATH",key,"URL path contains invalid UTF-8 escape bytes.",line,url)
            return None
        if "\x00" in path or any(ord(c)<32 for c in path):
            self.issue("error","INVALID_PATH",key,"URL path contains control characters.",line,url)
            return None
        if "\\" in path:
            self.issue("warning","BACKSLASH_PATH",key,"Backslash in URL normalized to '/'.",line,url)
            path = path.replace("\\","/")
        parts = [] if path.startswith("/") else list(base_parts)
        trailing = path.endswith("/") or path.split("/")[-1] in (".","..")
        for p in path.split("/"):
            if not p or p == ".":
                continue
            if p == "..":
                if not parts:
                    self.issue("error","PATH_TRAVERSAL",key,"Path escapes the configured site root.",line,url)
                    return None
                parts.pop()
            else:
                # Reject drive or alternate-stream syntax on all OSes.
                if ":" in p:
                    self.issue("error","INVALID_PATH",key,"Colon in local path component is nonportable.",line,url)
                    return None
                parts.append(p)
        return parts, trailing

    def resolve_base(self,key,url,line):
        parsed = self.split(key,url,line)
        if parsed is None:
            return ("invalid",None)
        if parsed.scheme or parsed.netloc or url.strip().startswith("//"):
            self.issue("warning","EXTERNAL_BASE",key,"External <base href>; references without explicit origin are not checked.",line,url)
            return ("external",None)
        if not parsed.path:
            return ("local",(list(Path(key).parts[:-1]),list(Path(key).parts)))
        data = self.normalized(key,url,parsed.path,Path(key).parts[:-1],line)
        if data is None:
            return ("invalid",None)
        parts,trailing = data
        return ("local",(parts if trailing else parts[:-1],parts + (["index.html"] if trailing else [])))

    def locate(self, key, url, parts, line):
        current = self.root
        for part in parts:
            if not self.inside(current):
                self.issue("error","OUTSIDE_ROOT",key,"Reference resolves outside site root; target not opened.",line,url)
                return None
            try:
                # Directory listings are restricted to the root and preserve actual case
                # even on case-insensitive Windows/macOS filesystems.
                names = os.listdir(current)
            except (OSError, ValueError):
                self.issue("error","MISSING_FILE",key,"Target or parent directory does not exist.",line,url)
                return None
            if part not in names:
                matches = [name for name in names if name.casefold() == part.casefold()]
                if len(matches) == 1:
                    self.issue("warning","CASE_MISMATCH",key,f"URL uses {part!r}, on-disk name is {matches[0]!r}.",line,url)
                    part = matches[0]
                elif matches:
                    self.issue("error","AMBIGUOUS_CASE",key,f"Multiple case variants for {part!r}.",line,url)
                    return None
                else:
                    self.issue("error","MISSING_FILE",key,"Referenced path does not exist.",line,url)
                    return None
            current = current / part
        if not self.inside(current):
            self.issue("error","OUTSIDE_ROOT",key,"Reference resolves outside site root; target not opened.",line,url)
            return None
        return current

    def audit_ref(self,key,tag,attr,url,line,base):
        parsed = self.split(key,url,line)
        if parsed is None:
            return
        if parsed.scheme or parsed.netloc or url.strip().startswith("//"):
            self.references_ignored += 1
            return
        if not url.strip() and tag not in {"a","area"}:
            self.issue("warning","EMPTY_REFERENCE",key,f"Empty {tag}.{attr}.",line,url)
            return
        if base and base[0] != "local":
            self.references_ignored += 1
            return
        self.references_checked += 1
        base_dir,base_file = list(Path(key).parts[:-1]),list(Path(key).parts)
        if base and base[0] == "local":
            base_dir,base_file = base[1]
        if not parsed.path:
            parts, trailing = base_file, False
        else:
            result = self.normalized(key,url,parsed.path,base_dir,line)
            if result is None:
                return
            parts,trailing = result
        target = self.locate(key,url,parts,line)
        if target is None:
            return
        if trailing and target.is_file():
            self.issue("error","TRAILING_SLASH_FILE",key,"Directory-style URL points to a file.",line,url)
            return
        if target.is_dir():
            target = self.locate(key,url,list(target.relative_to(self.root).parts)+["index.html"],line)
            if target is None:
                return
        if not target.is_file():
            self.issue("error","MISSING_FILE",key,"Target is not a regular file.",line,url)
            return
        if parsed.fragment and tag in {"a","area"} and target.suffix.lower() in HTML_EXT:
            try:
                ident = unquote(parsed.fragment,errors="strict")
            except UnicodeDecodeError:
                self.issue("warning","INVALID_FRAGMENT",key,"Fragment has invalid UTF-8 encoding.",line,url)
                return
            if ident == "top" or ident.startswith(":~:text="):
                return
            target_page = self.load_page(target)
            if target_page is not None and ident not in target_page.anchors:
                self.issue("error","MISSING_ANCHOR",key,f"Target HTML lacks anchor {ident!r}.",line,url)


def main(argv=None):
    p = Parser(description=__doc__)
    p.add_argument("site_root", type=Path, help="directory containing local HTML pages")
    p.add_argument("--json", action="store_true", help="machine-readable report to stdout")
    p.add_argument("--version", action="version", version=__version__)
    a = p.parse_args(argv)
    try:
        root = a.site_root.expanduser().resolve(strict=True)
        if not root.is_dir():
            raise ValueError("Site root must be a directory.")
    except (OSError, ValueError, RuntimeError) as exc:
        if a.json:
            print(json.dumps({"schema_version":1,"tool_error":str(exc)},ensure_ascii=True))
        else:
            print(f"Tool error: {exc}",file=sys.stderr)
        return 3
    audit = Audit(root)
    audit.scan()
    error = sum(i["severity"]=="error" for i in audit.issues)
    warning = sum(i["severity"]=="warning" for i in audit.issues)
    code = 2 if error else 1 if warning else 0
    report = {"schema_version":1,"tool_version":__version__,"root":str(root),
              "pages":len(audit.pages),"references_checked":audit.references_checked,
              "references_ignored":audit.references_ignored,"errors":error,"warnings":warning,
              "exit_code":code,"issues":audit.issues}
    if a.json:
        print(json.dumps(report,indent=2,ensure_ascii=True,allow_nan=False))
    else:
        for i in audit.issues:
            loc = i["page"] + (f":{i['line']}" if "line" in i else "")
            suffix = f" ({i['url']})" if "url" in i else ""
            print(f"{i['severity'].upper()} [{i['code']}] {loc}: {i['message']}{suffix}")
        print(f"\n{report['pages']} HTML pages; {report['references_checked']} local references checked, "
              f"{report['references_ignored']} ignored; {error} errors, {warning} warnings.")
        print("Static offline check only; not a browser, security scanner or deployment test.")
    return code


if __name__ == "__main__":
    # UTF-8 keeps Cyrillic paths and issue messages usable in redirected output.
    if hasattr(sys.stdout,"reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8",errors="backslashreplace")
    sys.exit(main())
