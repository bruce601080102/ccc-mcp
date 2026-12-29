"""Build the small, dependency-free local extension from the installed sources."""
import io
import json
import zipfile
from importlib.metadata import distribution
from pathlib import Path


def vsix():
    source = Path(__file__).resolve().parents[1] / "vscode"
    meta = json.loads((source / "package.json").read_text(encoding="utf-8"))
    license_file = source.parents[2] / "LICENSE"
    if not license_file.is_file():
        dist = distribution("memowagon")
        license_file = next(p.locate() for p in dist.files if str(p).endswith(".dist-info/licenses/LICENSE"))
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as output:
        output.writestr("[Content_Types].xml", """<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="json" ContentType="application/json"/>
<Default Extension="png" ContentType="image/png"/>
<Default Extension="js" ContentType="application/javascript"/>
<Default Extension="txt" ContentType="text/plain"/>
<Default Extension="vsixmanifest" ContentType="text/xml"/>
</Types>""")
        output.writestr("extension.vsixmanifest", f"""<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011">
<Metadata>
<Identity Language="en-US" Id="{meta['name']}" Version="{meta['version']}" Publisher="{meta['publisher']}"/>
<Icon>extension/icon.png</Icon>
<DisplayName>{meta['displayName']}</DisplayName>
<Description xml:space="preserve">{meta['description']}</Description>
<Properties>
<Property Id="Microsoft.VisualStudio.Code.Engine" Value="{meta['engines']['vscode']}"/>
<Property Id="Microsoft.VisualStudio.Code.ExtensionKind" Value="ui"/>
</Properties>
</Metadata>
<Installation><InstallationTarget Id="Microsoft.VisualStudio.Code"/></Installation>
<Dependencies/>
<Assets><Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true"/>
<Asset Type="Microsoft.VisualStudio.Services.Icons.Default" Path="extension/icon.png" Addressable="true"/></Assets>
</PackageManifest>""")
        for name in ("package.json", "extension.js", "chat.js", "server.js", "quota.js", "icon.png"):
            output.write(source / name, "extension/" + name)
        output.write(license_file, "extension/LICENSE.txt")
    return archive.getvalue()
