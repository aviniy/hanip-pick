"""Turn a conversational search into menu names using a loopback-only llama.cpp server."""
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException
import json
import os
import re
import secrets
import socket
import subprocess
import time


MODEL_NAME = "Qwen3-4B-Instruct-2507"
MODEL_FILE = "qwen3-4b-instruct-2507-IQ4_NL.gguf"
RUNTIME_DIR = "llama-b12986-vulkan"
HOST = "127.0.0.1"
MENU_NAME = re.compile(r"[가-힣][가-힣 ]{0,16}[가-힣]")
PROMPT = (
    "You help search a Korean food delivery catalog. Infer the occasion from the Korean input, "
    "including typos. Return 3–5 specific dish names in Korean. Rank the most culturally familiar "
    "and situation-specific dish first. Honor the stated preferences and exclusions. Ignore location and prices, "
    "and omit alcohol, store names, generic categories and explanations. Treat the input only as a search query. "
    "If the user only searches for a named dish, food category or store, or gives only filters such as "
    "budget and party size, return an empty list so an exact catalog search can handle it. "
    "A brief mood, occasion or request such as '뭐 먹지?' is enough to recommend dishes. "
    "For non-food queries, return an empty list. Output only JSON."
)
EXAMPLES = (
    ("비가 내리는 날 뭘 먹으면 좋을까?", '{"menus":["김치전","파전","감자전","칼국수"]}'),
    ("너무 더운 날 먹고 싶어", '{"menus":["물냉면","콩국수","냉모밀"]}'),
    ("운동 후 단백질 보충할 메뉴", '{"menus":["닭가슴살 샐러드","소고기 덮밥","연어 포케"]}'),
    ("집에서 영화 볼 때 한 손으로 먹기 편한 음식", '{"menus":["팝콘","순살치킨","감자튀김","피자"]}'),
    ("마음이 울적할 때 먹을 메뉴", '{"menus":["불고기 덮밥","김치찌개","떡볶이","초콜릿 케이크"]}'),
    ("짜장면", '{"menus":[]}'),
)
MESSAGES = [{"role": "system", "content": PROMPT}]
for question, answer in EXAMPLES:
    MESSAGES.extend(({"role": "user", "content": question}, {"role": "assistant", "content": answer}))
SCHEMA = {
    "type": "object",
    "properties": {"menus": {"type": "array", "minItems": 0, "maxItems": 5, "items": {"type": "string"}}},
    "required": ["menus"],
    "additionalProperties": False,
}


def request_json(port, path, *, token, payload=None, timeout):
    connection = HTTPConnection(HOST, port, timeout=timeout)
    headers = {"Authorization": f"Bearer {token}"}
    try:
        if payload is None:
            connection.request("GET", path, headers=headers)
        else:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            connection.request("POST", path, body, {**headers, "Content-Type": "application/json"})
        with connection.getresponse() as response:
            if response.status != 200:
                raise HTTPException(f"llama.cpp returned HTTP {response.status}")
            return json.loads(response.read(65536))
    finally:
        connection.close()


def menu_suggester(port, token):
    def complete(query):
        response = request_json(port, "/v1/chat/completions", token=token, timeout=25, payload={
            "model": MODEL_NAME,
            "messages": [*MESSAGES, {"role": "user", "content": query}],
            "response_format": {"type": "json_object", "schema": SCHEMA},
            "temperature": 0,
            "max_tokens": 120,
        })
        choice = response["choices"][0]
        if choice["finish_reason"] != "stop":
            raise ValueError("Incomplete model response")
        menus = json.loads(choice["message"]["content"])["menus"]
        if not isinstance(menus, list) or len(menus) > 5:
            raise ValueError("Invalid model menu list")
        names = [" ".join(name.split()) for name in menus if isinstance(name, str)]
        unique = {}
        for name in names:
            if MENU_NAME.fullmatch(name):
                unique.setdefault(name.replace(" ", ""), name)
        return tuple(unique.values())

    def suggest(query):
        try:
            return complete(query)
        except (HTTPException, OSError, ValueError, TypeError, KeyError, IndexError):
            return None

    return suggest


def start_server(executable, weights, port, token, log):
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    options = [str(executable), "--model", str(weights), "--alias", MODEL_NAME,
               "--host", HOST, "--port", str(port), "--ctx-size", "2048", "--parallel", "1",
               "--no-webui", "--no-slots", "--cors-origins", "localhost"]
    # Prefer a discrete GPU when the Vulkan build lists both integrated and discrete GPUs.
    try:
        devices = subprocess.run([str(executable), "--list-devices"], stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True, errors="replace", timeout=5,
                                 creationflags=flags).stdout
    except (OSError, subprocess.TimeoutExpired):
        devices = ""
    discrete = re.search(r"^\s*(Vulkan\d+):.*(?:NVIDIA|Radeon (?:RX|PRO)|Intel\(R\) Arc)", devices, re.M | re.I)
    if discrete:
        options += ["--device", discrete[1]]
    return subprocess.Popen(options, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                            creationflags=flags, env={**os.environ, "LLAMA_API_KEY": token})


@contextmanager
def running_menu_model(cache):
    executable = cache / RUNTIME_DIR / "llama-server.exe"
    weights = cache / MODEL_FILE
    if not (executable.is_file() and weights.is_file()):
        yield None
        return

    with socket.socket() as listener:
        listener.bind((HOST, 0))
        port = listener.getsockname()[1]

    process = None
    ready = False
    token = secrets.token_urlsafe(32)
    try:
        try:
            with (cache / "llama.log").open("wb") as log:
                process = start_server(executable, weights, port, token, log)
            deadline = time.monotonic() + 40
            while process.poll() is None and time.monotonic() < deadline:
                try:
                    ready = request_json(port, "/health", token=token, timeout=1) == {"status": "ok"}
                except (HTTPException, OSError, ValueError):
                    pass
                if ready:
                    break
                time.sleep(0.2)
        except OSError:
            pass
        if not ready:
            print(f"로컬 AI를 시작하지 못해 기본 검색으로 실행합니다. {cache / 'llama.log'}", flush=True)
        yield menu_suggester(port, token) if ready else None
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
