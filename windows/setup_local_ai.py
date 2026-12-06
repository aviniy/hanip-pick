"""Download the Windows llama.cpp runtime and Qwen GGUF from GitHub."""
import hashlib
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZipFile

from services.local_menu_model import MODEL_FILE, RUNTIME_DIR


ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / ".hanip-runtime" / "llm"
MODEL_URL = (
    "https://media.githubusercontent.com/media/locomotive-works/npu-local-model-running/"
    "ef7fa7f1a3cfd71470df1823c15a7aee87151167/dist/" + MODEL_FILE
)
MODEL_SHA256 = "6ff52e7bd516b8224a44e1692767730a229f3fd0a9dfd79df0748a48f9f3cd2c"
RUNTIME_URL = (
    "https://github.com/ggml-org/llama.cpp/releases/download/b12986/llama-b12986-bin-win-vulkan-x64.zip"
)
RUNTIME_SHA256 = "2ed5c3ed6c322f96a9e928b1967301f48673348005474dffde32c9e6e52f96e7"


def sha256(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def download(url, target, checksum):
    with urlopen(url, timeout=120) as response, target.open("wb") as destination:
        shutil.copyfileobj(response, destination, length=1024 * 1024)
    if sha256(target) != checksum:
        raise ValueError(f"다운로드한 파일의 SHA-256이 일치하지 않습니다. {target.name}")


def setup():
    CACHE.mkdir(parents=True, exist_ok=True)
    weights = CACHE / MODEL_FILE
    runtime = CACHE / RUNTIME_DIR
    with TemporaryDirectory(dir=CACHE) as directory:
        staging = Path(directory)
        if not (runtime / "llama-server.exe").is_file():
            print("GitHub에서 Windows용 llama.cpp를 내려받는 중입니다.", flush=True)
            archive = staging / "llama.zip"
            download(RUNTIME_URL, archive, RUNTIME_SHA256)
            extracted = staging / RUNTIME_DIR
            with ZipFile(archive) as package:
                package.extractall(extracted)
            try:
                extracted.rename(runtime)
            except FileExistsError:
                if not (runtime / "llama-server.exe").is_file():
                    raise
        if not weights.is_file() or sha256(weights) != MODEL_SHA256:
            print("GitHub에서 Qwen 모델 약 2.4GB를 내려받는 중입니다.", flush=True)
            temp_weights = staging / MODEL_FILE
            download(MODEL_URL, temp_weights, MODEL_SHA256)
            temp_weights.replace(weights)
    print("로컬 AI 준비 완료")


if __name__ == "__main__":
    setup()
