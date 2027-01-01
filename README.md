# SitePreflight

Offline technical QA for static websites before deployment. A small Python 3.10+ standard-library CLI with no dependencies, account, API, telemetry, upload or network access. The project reads local HTML and checks references within the supplied site root. It does not modify inputs.

## Quick start

```sh
python sitepreflight.py "./public"
python sitepreflight.py --json "./public" > report.json
python sitepreflight.py --help
```

On Windows use `py -3` if needed; on Linux/macOS, `python3` may be the correct interpreter.

Checks include:
- Local `a/area href`, `img/source src` and `srcset`, `script src` and `link href`.
- Missing files, directory index.html, root-relative paths, relative paths, URL-escaped names, query strings and HTML fragment IDs/legacy named anchors.
- Directory traversal outside the site root (including URL-decoded traversal and resolved symlinks); external symlink targets are not opened.
- Filename case mismatch even on case-insensitive filesystems where directory enumeration succeeds.
- Duplicate IDs, missing/empty title, html lang and viewport meta content.
- Simple internal base href. External base href is flagged; affected local-looking references are skipped.
- External URLs, protocol-relative URLs, mailto, data and javascript links are never fetched; they are counted as ignored.

| Exit code | Meaning |
|---|---|
| 0 | All configured checks passed |
| 1 | At least one warning, no errors |
| 2 | At least one site/content/check error |
| 3 | Invalid command or inaccessible root |

`--json` emits a schema-versioned report with issue codes, file, line, original URL and summary when available. Diagnostics may contain pathnames from the local site; do not share reports containing private names.

## Limitations

This is static analysis, not a browser, validator, security audit, accessibility audit, SEO report, deployment assurance or network test. It does not execute JavaScript, process CSS URLs/imports, crawl HTTP, validate server redirects/routing, parse templates, check image contents, or check anchors inside SVG/non-HTML files. It does not assess accessibility beyond the listed metadata checks. Missing extensionless paths are not guessed as framework routes; only directory index.html is supported. Srcset URLs support ordinary candidates and embedded data URL commas; descriptors themselves are not validated. Non-UTF-8 HTML (unless BOM-marked UTF-16) can be decoded with replacement and flagged. External links are skipped, not certified. Directory index URLs without trailing slash are accepted as typical server redirects but actual server behavior is not verified. Symlink directories are not walked recursively; references through internal symlinks may resolve. Avoid running on an untrusted, concurrently modified filesystem: this is not a security sandbox.

## Быстрый старт на русском

1. Установите Python 3.10+.
2. Распакуйте архив, откройте PowerShell/терминал в папке SitePreflight.
3. Укажите корневую папку собранного статического сайта, где лежит index.html:

```powershell
py -3 sitepreflight.py "D:\Sites\my-site\dist"
py -3 sitepreflight.py --json "D:\Sites\my-site\dist" > report.json
```

В Linux/macOS используйте `python3`. Программа проверяет локальные переходы, картинки, JS/CSS-ссылки, якоря, повторяющиеся ID и базовые метаданные. Код 0 — замечаний нет, 1 — предупреждения, 2 — ошибки сайта, 3 — ошибка команды/папки. Программа не загружает файлы в сеть и не меняет сайт. Не заменяет ручную проверку в браузере.

## Development

```sh
python -m unittest discover -s tests -v
```

Tests use synthetic local temporary websites. No customer data is bundled.

MIT license.
