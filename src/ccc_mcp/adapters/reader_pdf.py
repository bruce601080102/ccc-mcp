"""Render PDF bytes in an isolated browser context. No web server, disk URLs or external requests."""

import base64
import json
import shutil
import sys
import zipfile
from contextlib import contextmanager
from pathlib import Path

from ..infra.errors import BridgeError
from .agents.base import run_process
from .reader_export import RenderError

LIBRARY = Path(__file__).resolve().parents[1] / "vendor" / "pdfjs.zip"
ORIGIN = "http://127.0.0.1:49151/"
DRAW = Path(__file__).with_name("reader_page.js").read_text(encoding="utf-8")


# Only a rendered evidence PNG is passed to the local recognizer. Do not send
# the extracted text to the reader or persist a second copy of the document.
_VISION = """ObjC.import("Vision");
function run(argv) {
  const handler = $.VNImageRequestHandler.alloc.initWithURLOptions($.NSURL.fileURLWithPath(argv[0]), $.NSDictionary.dictionary);
  const request = $.VNRecognizeTextRequest.alloc.init;
  request.recognitionLevel = 0;
  request.recognitionLanguages = $(["zh-Hant","zh-Hans","en-US"]);
  request.usesLanguageCorrection = false;
  if (!handler.performRequestsError($.NSArray.arrayWithObject(request), null)) return "";
  const lines=[];
  for(let i=0; i<request.results.count; ++i) {
    let candidates=request.results.objectAtIndex(i).topCandidates(1);
    if (!candidates.count) continue;
    const rect=request.results.objectAtIndex(i).boundingBox;
    const x=rect.origin.x, y=1-rect.origin.y;
    lines.push({text:ObjC.unwrap(candidates.firstObject.string),x,y,top:y-rect.size.height,end:x+rect.size.width});
  }
  return JSON.stringify(lines);
}"""


def tesseract_lines(tsv):
    """Convert TSV word positions to the same top-left page coordinates as PDF.js."""
    lines = {}
    width = height = 0
    for row in tsv.splitlines()[1:]:
        fields = row.split("\t", 11)
        if len(fields) != 12:
            continue
        x, y, w, h = map(int, fields[6:10])
        if fields[0] == "1":
            width, height = w, h
        elif fields[0] == "5" and width and height and fields[-1].strip():
            line = lines.setdefault(tuple(fields[1:5]), dict(text="", x=1, top=1, end=0, y=0))
            line["text"] += fields[-1]
            line["x"] = min(line["x"], x / width)
            line["top"] = min(line["top"], y / height)
            line["end"] = max(line["end"], (x + w) / width)
            line["y"] = max(line["y"], (y + h) / height)
    return list(lines.values())


def image_text(path, cancelled):
    if sys.platform == "darwin":
        argv = ["/usr/bin/osascript", "-l", "JavaScript", "-e", _VISION, str(path)]
    elif exe := shutil.which("tesseract"):
        argv = [exe, str(path), "stdout", "-l", "chi_tra+chi_sim+eng", "tsv"]
    else:
        return []
    try:
        text, _ = run_process(argv, path.parent, "", 8, cancelled)
        lines = json.loads(text) if sys.platform == "darwin" else tesseract_lines(text)
        return lines[:2000]
    except (BridgeError, OSError, TimeoutError, ValueError):
        # Recognition is optional. No evidence is better than a guessed page.
        return []


@contextmanager
def pages(browser, pdf):
    from playwright.sync_api import Error

    context = browser.new_context(service_workers="block", accept_downloads=False)
    try:
        with zipfile.ZipFile(LIBRARY) as files:

            def serve(route):
                url = route.request.url
                path = url.removeprefix(ORIGIN)
                if not path:
                    return route.fulfill(
                        body="<!doctype html><title>PDF</title>", content_type="text/html"
                    )
                if path == "document.pdf":
                    return route.fulfill(body=pdf, content_type="application/pdf")
                if not url.startswith(ORIGIN) or path not in files.namelist():
                    return route.abort()
                content = {
                    ".js": "text/javascript",
                    ".mjs": "text/javascript",
                    ".wasm": "application/wasm",
                }
                route.fulfill(
                    body=files.read(path),
                    content_type=content.get(Path(path).suffix, "application/octet-stream"),
                )

            context.route("**/*", serve)
            page = context.new_page()
            page.goto(ORIGIN)
            count = page.evaluate("""async () => {
                const lib = window.pdfjs = await import('/build/pdf.min.mjs');
                lib.GlobalWorkerOptions.workerSrc='/build/pdf.worker.min.mjs';
                const base = location.origin;
                window.doc = await lib.getDocument({url:base+'/document.pdf', isEvalSupported:false,
                  cMapUrl:base+'/cmaps/', cMapPacked:true, standardFontDataUrl:base+'/standard_fonts/',
                  wasmUrl:base+'/wasm/', iccUrl:base+'/iccs/', disableRange:true, maxImageSize:50000000,
                  stopAtErrors:true, useWorkerFetch:false}).promise;
                return doc.numPages;
            }""")
            if not count:
                raise RenderError("document_render")

            def read(number):
                result = page.evaluate(DRAW, number)
                result["png"] = base64.b64decode(result["png"])
                return result

            yield count, read
    except Error as exc:
        raise RenderError("document_render") from exc
    finally:
        context.close()
