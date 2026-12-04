"""Rebuild the Windows x64 offline runtime with Python's standard library."""

from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


OUTPUT = Path(__file__).resolve().with_name("runtime.zip")
PYTHON_VERSION = "3.14.10"
# https://www.python.org/downloads/release/python-31410/
PYTHON_SHA256 = "90905e64a840557d8c1bc4f5b74db3d7ee85e3ffb217611cac1c7813acea4159"
# SHA-256 digests from the corresponding PyPI release's file details.
WHEELS = {
    "flask-3.1.3-py3-none-any.whl": "f4bcbefc124291925f1a26446da31a5178f9483862233b23c0c96a20701f670c",
    "numpy-2.4.4-cp314-cp314-win_amd64.whl": "715d1c092715954784bc79e1174fc2a90093dc4dc84ea15eb14dad8abdcdeb74",
    "werkzeug-3.1.6-py3-none-any.whl": "7ddf3357bb9564e407607f988f683d72038551200c704012bb9a4c523d42f131",
    "jinja2-3.1.6-py3-none-any.whl": "85ece4451f492d0c13c5dd7c13a64681a86afae63a5f347908daf103ce6d2f67",
    "itsdangerous-2.2.0-py3-none-any.whl": "c6242fc49e35958c8b15141343aa660db5fc54d4f13a1db01a3f5891b98700ef",
    "click-8.3.1-py3-none-any.whl": "981153a64e25f12d547d3426c367a4857371575ee7ad18df2a6183ab0545b2a6",
    "blinker-1.9.0-py3-none-any.whl": "ba0efaa9080b619ff2f3459d1d500c57bddea4a6b424b60a91141db6fd2f08bc",
    "markupsafe-3.0.3-cp314-cp314-win_amd64.whl": "bdc919ead48f234740ad807933cdf545180bfbe9342c2bb451556db2ed958581",
    "colorama-0.4.6-py2.py3-none-any.whl": "4f1d9991f5acc0ca119f9d443620b77f9d6b33703e51011c16baf57afb285fc6",
}


def copy_distribution(bundle, url, expected_hash, prefix=""):
    with urlopen(url, timeout=120) as response:
        data = response.read()
    if sha256(data).hexdigest() != expected_hash:
        raise ValueError(f"Unexpected SHA-256 for {url}")
    with ZipFile(BytesIO(data)) as source:
        for member in sorted(source.infolist(), key=lambda entry: entry.filename):
            if member.is_dir():
                continue
            content = source.read(member)
            if not prefix and member.filename == "python314._pth":
                # python.exe is extracted two directories below app.py.
                content = b"python314.zip\r\n.\r\nLib\\site-packages\r\n..\\..\\\r\n"
            entry = ZipInfo(prefix + member.filename, date_time=(1980, 1, 1, 0, 0, 0))
            entry.create_system = 0
            entry.external_attr = 0x20
            bundle.writestr(entry, content, compress_type=ZIP_DEFLATED, compresslevel=6)


def build():
    with TemporaryDirectory(dir=OUTPUT.parent) as temporary:
        candidate = Path(temporary) / OUTPUT.name
        with ZipFile(candidate, "w") as bundle:
            python_url = f"https://www.python.org/ftp/python/{PYTHON_VERSION}/python-{PYTHON_VERSION}-embed-amd64.zip"
            copy_distribution(bundle, python_url, PYTHON_SHA256)
            for filename, digest in sorted(WHEELS.items()):
                name, version, _ = filename.split("-", 2)
                with urlopen(f"https://pypi.org/pypi/{name}/{version}/json", timeout=30) as response:
                    files = json.load(response)["urls"]
                wheel = next(item for item in files if item["filename"] == filename)
                copy_distribution(bundle, wheel["url"], digest, "Lib/site-packages/")
        candidate.replace(OUTPUT)
    print(f"{sha256(OUTPUT.read_bytes()).hexdigest()}  {OUTPUT.name}")


if __name__ == "__main__":
    build()
