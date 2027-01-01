import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import sitepreflight as sp

CLI = Path(__file__).resolve().parents[1] / "sitepreflight.py"
HEAD = '<!doctype html><html lang="en"><head><title>Test</title><meta name="viewport" content="width=device-width, initial-scale=1"></head><body>'
END = '</body></html>'


def run(root, json_output=True):
    return subprocess.run([sys.executable,str(CLI),*(["--json"] if json_output else []),str(root)],
                          capture_output=True,text=True,timeout=10)


def codes(r):
    return {i["code"] for i in json.loads(r.stdout)["issues"]}


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="site тест ")
        self.root = Path(self.tmp.name)/"web site"
        self.root.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def write(self,path,body=""):
        target=self.root/path
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_text(body,encoding="utf-8")
        return target

    def test_complete_site(self):
        self.write("index.html", HEAD+'<a href="#here">x</a><p id="here">ok</p>'
                   '<a href="/blog/?x=1#%D1%8F">blog</a><a href="blog/index.html#old">old</a>'
                   '<img src="assets/my%20photo.png" srcset="assets/my%20photo.png 1x, assets/high.png 2x">'
                   '<script src="/js/app.js?v=3"></script><link href="css/style.css" rel="stylesheet">'
                   '<a href="https://example.invalid/path">external</a>'
                   '<a href="mailto:test@example.invalid">mail</a><a href="javascript:void(0)">x</a>'
                   '<img src="data:image/png;base64,abc"><img src="//example.invalid/a.png">'+END)
        self.write("blog/index.html",HEAD+'<p id="я">yes</p><a name="old"></a><a href="../index.html#here">back</a>'+END)
        for path in ["assets/my photo.png","assets/high.png","js/app.js","css/style.css"]:
            self.write(path,"synthetic")
        r=run(self.root)
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        report=json.loads(r.stdout)
        self.assertEqual(report["pages"],2)
        self.assertEqual(report["references_ignored"],5)

    def test_missing_and_duplicate(self):
        self.write("index.html",HEAD+'<a href="missing.html">x</a><a href="#absent">x</a>'
                   '<p id="dup"></p><p id="dup"></p><img src="missing.png">'+END)
        r=run(self.root)
        self.assertEqual(r.returncode,2)
        self.assertTrue({"MISSING_FILE","MISSING_ANCHOR","DUPLICATE_ID"}.issubset(codes(r)))

    def test_metadata_warning(self):
        self.write("index.html","<html><title></title><p>empty metadata</p></html>")
        r=run(self.root)
        self.assertEqual(r.returncode,1)
        self.assertTrue({"MISSING_TITLE","MISSING_LANG","MISSING_VIEWPORT"}.issubset(codes(r)))

    def test_case_mismatch(self):
        self.write("index.html",HEAD+'<img src="pic.png">'+END)
        self.write("Pic.png","synthetic")
        r=run(self.root)
        self.assertEqual(r.returncode,1,r.stdout)
        self.assertIn("CASE_MISMATCH",codes(r))

    def test_traversal_and_safe_parent(self):
        self.write("index.html",HEAD+'<a href="../outside.html">bad</a><a href="/%2e%2e/outside.html">bad</a>'+END)
        self.write("sub/ok.html",HEAD+'<a href="../index.html">ok</a>'+END)
        (self.root.parent/"outside.html").write_text("<p id='private'>outside</p>",encoding="utf-8")
        r=run(self.root)
        self.assertEqual(r.returncode,2)
        issues=json.loads(r.stdout)["issues"]
        self.assertEqual(sum(i["code"]=="PATH_TRAVERSAL" for i in issues),2)
        self.assertEqual(json.loads(r.stdout)["pages"],2)

    def test_symlink_escape(self):
        outside=self.root.parent/"outside.html"
        outside.write_text(HEAD+END,encoding="utf-8")
        try:
            (self.root/"escape.html").symlink_to(outside)
        except (OSError,NotImplementedError):
            self.skipTest("symlinks not available on this runner")
        self.write("index.html",HEAD+'<a href="escape.html#secret">bad</a>'+END)
        r=run(self.root)
        self.assertEqual(r.returncode,2)
        self.assertIn("OUTSIDE_ROOT",codes(r))
        self.assertEqual(json.loads(r.stdout)["pages"],1)

    def test_base_href(self):
        self.write("index.html",HEAD.replace("</head>",'<base href="/sub/"></head>')+'<a href="#there">x</a><img src="picture.png">'+END)
        self.write("sub/index.html",HEAD+'<p id="there"></p>'+END)
        self.write("sub/picture.png","fake")
        self.assertEqual(run(self.root).returncode,0)

    def test_external_base(self):
        self.write("index.html",HEAD.replace("</head>",'<base href="https://example.invalid/"></head>')+'<img src="relative.png"><img src="/absolute.png">'+END)
        r=run(self.root)
        self.assertEqual(r.returncode,1)
        self.assertIn("EXTERNAL_BASE",codes(r))
        self.assertEqual(json.loads(r.stdout)["references_ignored"],2)

    def test_srcset_data(self):
        self.assertEqual(sp.srcset_urls("data:image/png;base64,abc 1x, image.png 2x"),
                         ["data:image/png;base64,abc","image.png"])
        self.assertEqual(sp.srcset_urls("a.png 200w, b.png 400w"),["a.png","b.png"])
        self.write("index.html",HEAD+'<img srcset="data:image/png;base64,abc 1x, missing.png 2x">'+END)
        self.assertIn("MISSING_FILE",codes(run(self.root)))

    def test_root_missing(self):
        r=run(self.root/"missing")
        self.assertEqual(r.returncode,3)
        self.assertIn("tool_error",json.loads(r.stdout))

    def test_empty_site(self):
        r=run(self.root)
        self.assertEqual(r.returncode,2)
        self.assertIn("NO_HTML",codes(r))

    def test_text_output(self):
        self.write("index.html",HEAD+END)
        r=run(self.root,False)
        self.assertEqual(r.returncode,0)
        self.assertIn("1 HTML pages",r.stdout)
        self.assertIn("0 errors",r.stdout)

    def test_directory_index_and_encoded_anchor(self):
        self.write("index.html",HEAD+'<a href="/sub#two%20words">ok</a>'+END)
        self.write("sub/index.html",HEAD+'<p id="two words"></p>'+END)
        self.assertEqual(run(self.root).returncode,0)

    def test_trailing_slash_file(self):
        self.write("index.html",HEAD+'<a href="other.html/">bad</a>'+END)
        self.write("other.html",HEAD+END)
        self.assertIn("TRAILING_SLASH_FILE",codes(run(self.root)))

    def test_source_and_empty(self):
        self.write("index.html",HEAD+'<picture><source srcset="not-present.jpg 2x"><img src=""></picture>'+END)
        self.assertTrue({"MISSING_FILE","EMPTY_REFERENCE"}.issubset(codes(run(self.root))))

    def test_invalid_encoded_control(self):
        self.write("index.html",HEAD+'<a href="a%00b">bad</a>'+END)
        self.assertIn("INVALID_PATH",codes(run(self.root)))


if __name__ == "__main__":
    unittest.main()
