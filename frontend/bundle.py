"""Bundle storefront resources so the page fits the shared request limit."""
import base64
import hashlib
import json
from pathlib import Path
import re
import sys

source, output = map(Path, sys.argv[1:])
output.mkdir()

def data_uri(path, mime):
    return f'data:{mime};base64,' + base64.b64encode(path.read_bytes()).decode()

fonts = re.sub(r'url\(/shop/([^)]*)\)', lambda match: f'url({data_uri(source / match[1], "font/woff2")})',
               (source / 'fonts.css').read_text())
style = (source / 'style.css').read_text()
(output / 'style.css').write_text(fonts + style.split('\n', 1)[1])
art = {path.stem: data_uri(path, 'image/svg+xml') for path in sorted((source / 'assets').glob('*.svg'))}
script = (source / 'app.js').read_text()
assert script.count('/shop/assets/${type}.svg') == 1
(output / 'app.js').write_text('const productImages = ' + json.dumps(art) + ';\n' +
                                script.replace('/shop/assets/${type}.svg', '${productImages[type]}'))
index = (source / 'index.html').read_text()
index = index.replace('/shop/assets/hero-v2.jpg', data_uri(source / 'assets/hero-v2.jpg', 'image/jpeg'))
for asset in ('style.css', 'app.js'):
    digest = hashlib.sha256((output / asset).read_bytes()).hexdigest()[:12]
    index = re.sub(rf'{re.escape(asset)}\?v=\d+', f'{asset}?v={digest}', index)
(output / 'index.html').write_text(index)
