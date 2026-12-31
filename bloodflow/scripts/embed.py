import pathlib, json, re
root = pathlib.Path(__file__).parent.parent
html = (root/'ui/index.html').read_text()
assert '"##' not in html
# Safe minify: strip line-leading indentation and blank lines, collapse tag-to-tag newlines.
# Avoids regex /*...*/ stripping which can corrupt JS string literals or regexes.
minified = "\n".join(line.strip() for line in html.splitlines() if line.strip())
minified = minified.replace(">\n<", "><")
templates = []
for f in sorted((root/'templates').glob('*.json')):
    d = json.loads(f.read_text())
    templates.append({"name": d["name"], "workflow": d})
tpl = json.dumps({"templates": templates}, separators=(",", ":"))
assert '"##' not in tpl
out = 'namespace bloodflow\n\npub fn ui_html() -> str {\n    r##"' + minified + '"##\n}\n\npub fn templates_json() -> str {\n    r##"' + tpl + '"##\n}\n'
(root/'ui.blood').write_text(out)
print('embedded', len(minified), 'bytes UI (source', len(html), '),', len(tpl), 'bytes templates')
