"""Supply missing fit-to-one-page flags on a newly generated workbook.

A maker can pipe its XLSX export through this filter if its exporter lacks page
setup. No file access, no edits to data, print areas, charts, orientation or styles.
"""
import io
import re
import sys
import zipfile
from xml.dom import minidom


def _fit(sheet):
    if re.search(rb"<!DOCTYPE|<!ENTITY|\x00", sheet, re.I):
        raise ValueError("Unsupported worksheet encoding or DTD")
    xml = minidom.parseString(sheet)
    root = xml.documentElement
    if root.localName != "worksheet":
        raise ValueError("Expected a worksheet")

    def ensure(node, name, after):
        for child in node.childNodes:
            if child.localName == name and child.namespaceURI == root.namespaceURI:
                return child
        tag = f"{root.prefix}:{name}" if root.prefix else name
        element = xml.createElementNS(root.namespaceURI, tag)
        before = next((item for item in node.childNodes
                       if item.nodeType == item.ELEMENT_NODE and item.localName not in after), None)
        node.insertBefore(element, before)
        return element

    prop = ensure(root, "sheetPr", ())
    ensure(prop, "pageSetUpPr", ("tabColor", "outlinePr")).setAttribute("fitToPage", "1")
    setup = ensure(root, "pageSetup", (
        "sheetPr", "dimension", "sheetViews", "sheetFormatPr", "cols", "sheetData", "sheetCalcPr",
        "sheetProtection", "protectedRanges", "scenarios", "autoFilter", "sortState", "dataConsolidate",
        "customSheetViews", "mergeCells", "phoneticPr", "conditionalFormatting", "dataValidations",
        "hyperlinks", "printOptions", "pageMargins"))
    if setup.hasAttribute("scale"):
        setup.removeAttribute("scale")
    for key in ("fitToWidth", "fitToHeight"):
        setup.setAttribute(key, "1")
    return xml.toxml(encoding="UTF-8")


def fit(workbook):
    """For small new exports only. Buffer until the whole document is valid."""
    output = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(workbook)) as source, zipfile.ZipFile(output, "w") as result:
        names = source.namelist()
        if (len(set(names)) != len(names) or any(n.startswith("_xmlsignatures/") for n in names)
                or sum(x.file_size for x in source.infolist()) > 32 * 1024 * 1024):
            raise ValueError("Unsupported workbook")
        sheets = {n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)}
        if not sheets:
            raise ValueError("No worksheets")
        for entry in source.infolist():
            data = source.read(entry)
            result.writestr(entry, _fit(data) if entry.filename in sheets else data)
    return output.getvalue()


if __name__ == "__main__":
    sys.stdout.buffer.write(fit(sys.stdin.buffer.read()))
