"""
make_site.py - generates the test website in ./www

index.html embeds exactly 20 objects:
   1 stylesheet + 1 script + 18 PNG images (sizes ~4 KB .. ~60 KB)
Also creates form.html (POST demo) and about/index.html (301 directory demo).

The output is deterministic (fixed random seed) so both laptops serve the
same bytes. Run once:  python src/make_site.py
"""

import os
import random
import struct
import zlib

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "www")
N_IMAGES = 18


def png(width, height, pixel_fn):
    raw = bytearray()
    for y in range(height):
        raw.append(0)  # filter type None
        for x in range(width):
            raw.extend(pixel_fn(x, y))

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) +
            chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def make_image(i, rng):
    w, h = 160, 120
    noisy_rows = 4 + i * 3  # more noisy rows -> less compressible -> larger file
    base = [(37 * i) % 256, (91 * i + 60) % 256, (151 * i + 120) % 256]

    def px(x, y):
        stripe = 40 if ((x // 20 + y // 20 + i) % 2) else 0
        jitter = rng.randint(-12, 12) if y < noisy_rows else 0
        return bytes(max(0, min(255, base[c] + (x + y) // 3 - stripe + jitter))
                     for c in range(3))
    return png(w, h, px)


def write(path, data):
    full = os.path.join(ROOT, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode("utf-8"))
    return len(data)


def main():
    rng = random.Random(20)
    total = 0
    sizes = []
    for i in range(1, N_IMAGES + 1):
        n = write("img/img%02d.png" % i, make_image(i, rng))
        sizes.append(n)
        total += n

    css = "\n".join(
        ".tile-%d { border-radius: 6px; box-shadow: 0 1px 3px rgba(0,0,0,.2); }" % i
        for i in range(1, 400))
    css = ("body{font-family:Segoe UI,Arial,sans-serif;margin:24px;background:#f6f7f9;color:#222}"
           "h1{margin:0 0 4px}.grid{display:grid;grid-template-columns:repeat(6,160px);gap:10px}"
           "figure{margin:0;background:#fff;padding:6px;border-radius:6px}"
           "figcaption{font-size:12px;color:#555}\n" + css)
    total += write("css/style.css", css)

    js = ("// P20 test script: reports how long the page took in the browser\n"
          "window.addEventListener('load', function () {\n"
          "  var t = performance.timing; var el = document.getElementById('plt');\n"
          "  if (el) el.textContent = (t.loadEventStart - t.navigationStart) + ' ms';\n"
          "});\n" + "\n".join("var filler%d = '%s';" % (i, "x" * 60) for i in range(120)))
    total += write("js/app.js", js)

    figures = "\n".join(
        '    <figure class="tile-%d"><img src="/img/img%02d.png" width="160" height="120" '
        'alt="object %d"><figcaption>img%02d.png &middot; %.1f KB</figcaption></figure>'
        % (i, i, i, i, sizes[i - 1] / 1024) for i in range(1, N_IMAGES + 1))
    index = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>P20 test page - 20 embedded objects</title>
  <link rel="stylesheet" href="/css/style.css">
  <script src="/js/app.js"></script>
</head>
<body>
  <h1>CS3001 Project 20 &mdash; HTTP/1.1 server &amp; caching proxy</h1>
  <p>This page embeds <b>20 objects</b> (1 CSS + 1 JS + 18 PNG images) served by a
     web server written on raw Python sockets. Browser page load time: <b id="plt">...</b></p>
  <p>Demo links: <a href="/old">/old (301 redirect)</a> &middot;
     <a href="/missing.html">/missing.html (404)</a> &middot;
     <a href="/form.html">form.html (POST)</a> &middot;
     <a href="/about">/about (301 to /about/)</a></p>
  <div class="grid">
%s
  </div>
</body>
</html>
""" % figures
    total += write("index.html", index)

    write("form.html", """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>POST demo</title></head>
<body><h1>POST demo</h1>
<form method="POST" action="/submit">
  <label>Name <input name="name" value="Samana"></label>
  <label>Message <input name="message" value="hello from the client subnet"></label>
  <button type="submit">Send POST</button>
</form></body></html>
""")
    write("about/index.html", """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>About</title></head>
<body><h1>About</h1><p>Reached via a 301 redirect from /about to /about/.</p>
<p><a href="/">Back to the test page</a></p></body></html>
""")
    print("www generated in %s: index.html + 20 objects, %.1f KB total" % (
        os.path.abspath(ROOT), total / 1024))


if __name__ == "__main__":
    main()
