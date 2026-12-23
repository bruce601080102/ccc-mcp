# Offline PDF renderer

pdfjs.zip contains unmodified files from Mozilla's pdfjs-dist 5.6.205 (Apache-2.0).
The archive includes LICENSE and every accompanying resource license. To reproduce,
take LICENSE, package.json, build/pdf.min.mjs, build/pdf.worker.min.mjs and the
complete cmaps, iccs, standard_fonts and wasm directories from that npm package.
Store files in sorted relative-path order with Python zipfile.ZipInfo defaults
and ZIP_DEFLATED. No viewer, scripting sandbox, remote downloads or native PDF
libraries are required. Recheck the licenses and the offline browser test on upgrade.
