import atexit
import ctypes
import difflib
import hashlib
from ctypes import wintypes
import json
import os
import random
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk
import unicodedata
import urllib.error
import urllib.request

def _app_data_dir():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    path = os.path.join(base, "AutoType")
    os.makedirs(path, exist_ok=True)
    return path

def _resource_path(rel_path):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel_path)

DATA_DIR = _app_data_dir()
MODELS_DIR = os.path.join(DATA_DIR, "models")
os.makedirs(MODELS_DIR, exist_ok=True)
PROFILE_PATH = os.path.join(DATA_DIR, "typing_profile.json")
SESSION_PATH = os.path.join(DATA_DIR, "typing_session.json")

LIGHT_MODEL_LABEL = "Light: Qwen 2.5 Coder 3B Instruct (Weak PCs)"
HEAVY_MODEL_LABEL = "Heavy: Qwen 2.5 Coder 32B Instruct (Strong PCs)"

MODEL_TIERS = {
    LIGHT_MODEL_LABEL: "qwen2.5-coder-3b-instruct-q4_k_m.gguf",
    HEAVY_MODEL_LABEL: "qwen2.5-coder-32b-instruct-q4_k_m.gguf",
}

MODEL_URLS = {
    LIGHT_MODEL_LABEL: [
        "https://huggingface.co/Qwen/Qwen2.5-Coder-3B-Instruct-GGUF/resolve/main/qwen2.5-coder-3b-instruct-q4_k_m.gguf",
        "https://huggingface.co/Qwen/Qwen2.5-Coder-3B-Instruct-GGUF/resolve/main/Qwen2.5-Coder-3B-Instruct-Q4_K_M.gguf",
    ],
    HEAVY_MODEL_LABEL: [
        "https://huggingface.co/Qwen/Qwen2.5-Coder-32B-Instruct-GGUF/resolve/main/qwen2.5-coder-32b-instruct-q4_k_m.gguf",
        "https://huggingface.co/Qwen/Qwen2.5-Coder-32B-Instruct-GGUF/resolve/main/Qwen2.5-Coder-32B-Instruct-Q4_K_M.gguf",
    ],
}

_INVISIBLE_MARKS_RE = re.compile(
    r"[\u00AD\u034F\u180E\u200B-\u200F\u202A-\u202E\u2060-\u2064\u2066-\u206F\uFE00-\uFE0F\uFEFF\U000E0000-\U000E007F]"
)
_EXOTIC_SPACES_RE = re.compile(r"[\u00A0\u2000-\u200A\u202F\u205F\u3000]")
_HOMOGLYPH_MAP = str.maketrans({
    "\u0430": "a", "\u0435": "e", "\u043E": "o", "\u0440": "p", "\u0441": "c",
    "\u0443": "y", "\u0445": "x", "\u0456": "i", "\u0458": "j",
    "\u0410": "A", "\u0412": "B", "\u0421": "C", "\u0415": "E", "\u041D": "H",
    "\u0406": "I", "\u041A": "K", "\u041C": "M", "\u041E": "O", "\u0420": "P",
    "\u0422": "T", "\u0425": "X",
})


def clean_hidden_ai_marks(text):
    """Strips invisible Unicode watermarks, exotic watermark spaces, and mixed-script homoglyphs."""
    cleaned, inv_count = _INVISIBLE_MARKS_RE.subn("", text)
    cleaned, spc_count = _EXOTIC_SPACES_RE.subn(" ", cleaned)
    homo_count = 0
    if re.search(r"[A-Za-z]", cleaned):
        translated = cleaned.translate(_HOMOGLYPH_MAP)
        homo_count = sum(1 for a, b in zip(cleaned, translated) if a != b)
        cleaned = translated
    return cleaned, {"invisible": inv_count, "spaces": spc_count, "homoglyphs": homo_count}

# multiplier on break frequency; 0 = no breaks
BREAK_LEVELS = {"Off": 0.0, "Light": 0.5, "Normal": 1.0, "Heavy": 1.8}
# never send local loopback AI traffic through a system/VPN proxy
_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

ADJACENT_KEYS = {
    "a": "qwsz", "b": "vghn", "c": "xdfv", "d": "serfcx", "e": "wsdr",
    "f": "drtgvc", "g": "ftyhbv", "h": "gyujnb", "i": "ujko", "j": "huikmn",
    "k": "jiolm", "l": "kop", "m": "njk", "n": "bhjm", "o": "iklp",
    "p": "ol", "q": "wa", "r": "edft", "s": "awedxz", "t": "rfgy",
    "u": "yhji", "v": "cfgb", "w": "qase", "x": "zsdc", "y": "tghu",
    "z": "asx",
}

# QWERTY finger assignments (0-3 left pinky..index, 4-7 right index..pinky)
KEY_FINGER = {
    "q": 0, "a": 0, "z": 0,
    "w": 1, "s": 1, "x": 1,
    "e": 2, "d": 2, "c": 2,
    "r": 3, "f": 3, "v": 3, "t": 3, "g": 3, "b": 3,
    "y": 4, "h": 4, "n": 4, "u": 4, "j": 4, "m": 4,
    "i": 5, "k": 5,
    "o": 6, "l": 6,
    "p": 7,
}

# Pre-trained empirical English digraph latencies (seconds, ~65 WPM touch-typist baseline)
PRETRAINED_DIGRAPHS = {
    "th": [0.070, 0.079, 0.088], "he": [0.074, 0.083, 0.092], "in": [0.076, 0.085, 0.095],
    "er": [0.080, 0.090, 0.100], "an": [0.072, 0.081, 0.090], "re": [0.083, 0.093, 0.104],
    "on": [0.079, 0.088, 0.098], "at": [0.077, 0.086, 0.096], "en": [0.075, 0.084, 0.094],
    "nd": [0.086, 0.096, 0.108], "ti": [0.075, 0.084, 0.093], "es": [0.084, 0.094, 0.105],
    "or": [0.076, 0.085, 0.095], "te": [0.082, 0.092, 0.102], "of": [0.074, 0.083, 0.092],
    "ed": [0.126, 0.140, 0.156], "is": [0.078, 0.087, 0.097], "it": [0.075, 0.084, 0.094],
    "al": [0.077, 0.086, 0.096], "ar": [0.081, 0.091, 0.101], "st": [0.085, 0.095, 0.106],
    "to": [0.074, 0.083, 0.092], "nt": [0.078, 0.087, 0.097], "ng": [0.082, 0.092, 0.103],
    "se": [0.085, 0.095, 0.106], "ha": [0.076, 0.085, 0.095], "as": [0.084, 0.094, 0.105],
    "ou": [0.088, 0.098, 0.110], "io": [0.089, 0.099, 0.111], "le": [0.080, 0.089, 0.099],
    "ve": [0.086, 0.096, 0.108], "co": [0.079, 0.088, 0.098], "me": [0.078, 0.087, 0.097],
    "de": [0.124, 0.138, 0.154], "hi": [0.083, 0.093, 0.104], "ri": [0.077, 0.086, 0.096],
    "ro": [0.076, 0.085, 0.095], "ic": [0.078, 0.087, 0.097], "ne": [0.077, 0.086, 0.096],
    "ea": [0.084, 0.094, 0.105], "ra": [0.082, 0.092, 0.102], "ce": [0.132, 0.146, 0.162],
    "li": [0.086, 0.096, 0.107], "ch": [0.079, 0.088, 0.098], "ll": [0.105, 0.116, 0.128],
    "be": [0.084, 0.094, 0.105], "ma": [0.077, 0.086, 0.096], "si": [0.078, 0.087, 0.097],
    "om": [0.089, 0.099, 0.110], "ur": [0.081, 0.091, 0.101], "ca": [0.083, 0.093, 0.104],
    "el": [0.078, 0.087, 0.097], "ta": [0.081, 0.091, 0.101], "la": [0.076, 0.085, 0.095],
    "ns": [0.079, 0.088, 0.098], "di": [0.077, 0.086, 0.096], "fo": [0.076, 0.085, 0.095],
    "ho": [0.082, 0.092, 0.102], "pe": [0.078, 0.087, 0.097], "ec": [0.130, 0.144, 0.160],
    "pr": [0.079, 0.088, 0.098], "no": [0.084, 0.094, 0.105], "ct": [0.080, 0.089, 0.099],
    "us": [0.078, 0.087, 0.097], "ac": [0.083, 0.093, 0.104], "ot": [0.077, 0.086, 0.096],
    "il": [0.087, 0.097, 0.108], "tr": [0.088, 0.098, 0.110], "ly": [0.081, 0.091, 0.101],
    "lo": [0.120, 0.134, 0.148], "ol": [0.122, 0.136, 0.150], "ju": [0.130, 0.144, 0.160],
    "ki": [0.124, 0.138, 0.154], "sw": [0.128, 0.142, 0.158], "fr": [0.125, 0.139, 0.155],
    "my": [0.134, 0.150, 0.166], "un": [0.118, 0.132, 0.146], "br": [0.122, 0.136, 0.150],
}

COMMON_BURST_WORDS = {
    "the", "be", "to", "of", "and", "a", "in", "that", "have", "it", "for", "not",
    "on", "with", "he", "as", "you", "do", "at", "this", "but", "his", "by", "from",
    "they", "we", "say", "her", "she", "or", "an", "will", "my", "one", "all", "would",
    "there", "their", "what", "so", "up", "out", "if", "about", "who", "get", "which",
    "go", "me", "when", "make", "can", "like", "time", "no", "just", "him", "know",
    "take", "into", "your", "good", "some", "could", "them", "see", "other", "than",
    "then", "now", "look", "only", "come", "its", "over", "think", "also", "back",
    "after", "use", "two", "how", "our", "work", "first", "well", "way", "even", "new",
    "want", "any", "these", "give", "day", "most", "us", "was", "were", "been", "has",
    "had", "are", "is", "am", "more", "very", "much", "made", "still", "here", "such",
}

CLAUSE_WORDS = {
    "because", "although", "however", "therefore", "meanwhile", "furthermore",
    "whereas", "while", "since", "unless", "until", "though", "whether", "which",
    "whose", "instead", "otherwise", "nevertheless", "consequently",
}

VK_MAP = {
    "F6": 0x75,
    "F7": 0x76,
    "F8": 0x77,
    "F9": 0x78,
    "F10": 0x79,
}

# --- Native Windows SendInput Structures (Zero External Dependencies) ---

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

VK_BACK = 0x08
VK_TAB = 0x09
VK_RETURN = 0x0D


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]


class WinKeyboardSender:
    """Sends native Windows hardware/Unicode key events directly to the active window."""

    def __init__(self):
        self.user32 = ctypes.windll.user32
        self.user32.SendInput.argtypes = [
            wintypes.UINT,
            ctypes.POINTER(INPUT),
            ctypes.c_int,
        ]
        self.user32.SendInput.restype = wintypes.UINT

    def _send(self, vk=0, scan=0, flags=0):
        inp = INPUT(
            type=INPUT_KEYBOARD,
            union=_INPUT_UNION(
                ki=KEYBDINPUT(
                    wVk=vk,
                    wScan=scan,
                    dwFlags=flags,
                    time=0,
                    dwExtraInfo=None,
                )
            ),
        )
        self.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    def tap_vk(self, vk_code, dwell):
        self._send(vk=vk_code, scan=0, flags=0)
        time.sleep(dwell)
        self._send(vk=vk_code, scan=0, flags=KEYEVENTF_KEYUP)

    def tap_char(self, ch, dwell):
        utf16 = ch.encode("utf-16-le")
        units = [int.from_bytes(utf16[i : i + 2], "little") for i in range(0, len(utf16), 2)]
        for unit in units:
            self._send(vk=0, scan=unit, flags=KEYEVENTF_UNICODE)
        time.sleep(dwell)
        for unit in reversed(units):
            self._send(vk=0, scan=unit, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)


class WinHotkeyListener:
    """Uses native Windows RegisterHotKey for global F6-F10 toggle support."""

    def __init__(self, key_name, callback, on_error=None):
        self.key_name = key_name.upper()
        self.vk = VK_MAP.get(self.key_name, 0x77)
        self.callback = callback
        self.on_error = on_error
        self._tid = None
        self._started = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._started.wait(timeout=0.3)
        if self._tid:
            user32 = ctypes.windll.user32
            user32.PostThreadMessageW.argtypes = [
                wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
            ]
            user32.PostThreadMessageW.restype = wintypes.BOOL
            user32.PostThreadMessageW(self._tid, 0x0012, 0, 0)  # WM_QUIT

    def _run(self):
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        kernel32.GetCurrentThreadId.argtypes = []
        kernel32.GetCurrentThreadId.restype = wintypes.DWORD

        user32.RegisterHotKey.argtypes = [
            wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT
        ]
        user32.RegisterHotKey.restype = wintypes.BOOL

        user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.UnregisterHotKey.restype = wintypes.BOOL

        user32.GetMessageW.argtypes = [
            ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT
        ]
        user32.GetMessageW.restype = ctypes.c_int

        self._tid = kernel32.GetCurrentThreadId()
        self._started.set()

        ok = user32.RegisterHotKey(None, 1, 0x4000, self.vk)  # MOD_NOREPEAT
        if not ok:
            ok = user32.RegisterHotKey(None, 1, 0, self.vk)

        if not ok:
            if self.on_error:
                self.on_error(self.key_name)
            return

        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == 0x0312:  # WM_HOTKEY
                    self.callback()
        finally:
            user32.UnregisterHotKey(None, 1)


class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", wintypes.LARGE_INTEGER),
        ("PerJobUserTimeLimit", wintypes.LARGE_INTEGER),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _IO_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_uint64),
        ("WriteOperationCount", ctypes.c_uint64),
        ("OtherOperationCount", ctypes.c_uint64),
        ("ReadTransferCount", ctypes.c_uint64),
        ("WriteTransferCount", ctypes.c_uint64),
        ("OtherTransferCount", ctypes.c_uint64),
    ]


class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", _IO_COUNTERS),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class EmbeddedAIServer:
    """Runs a private loopback llama-server child bound to a Windows Job Object so it dies with this EXE."""

    def __init__(self):
        self._lock = threading.Lock()
        self._proc = None
        self._job = None
        self._port = None
        self._api_key = secrets.token_hex(32)
        self._active_label = None
        atexit.register(self.stop)

    @staticmethod
    def _find_server_exe():
        candidates = [
            _resource_path(os.path.join("ai_runtime", "llama-server.exe")),
            os.path.join(os.path.dirname(os.path.abspath(sys.executable)), "ai_runtime", "llama-server.exe"),
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "ai_runtime", "llama-server.exe"),
        ]
        for path in candidates:
            if os.path.isfile(path):
                return path
        return None

    def available_tiers(self):
        found = []
        for label, filename in MODEL_TIERS.items():
            path = os.path.join(MODELS_DIR, filename)
            if os.path.isfile(path) and os.path.getsize(path) > 50_000_000:
                found.append(label)
        return found

    @staticmethod
    def _free_loopback_port():
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]

    def _attach_kill_on_close_job(self, proc):
        kernel32 = ctypes.windll.kernel32
        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            return None
        info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = 0x00002000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = kernel32.SetInformationJobObject(
            job, 9, ctypes.byref(info), ctypes.sizeof(info)
        )
        if not ok or not kernel32.AssignProcessToJobObject(job, int(proc._handle)):
            kernel32.CloseHandle(job)
            return None
        return job

    def ensure_running(self, tier_label, timeout=60):
        with self._lock:
            if (
                self._proc is not None
                and self._proc.poll() is None
                and self._active_label == tier_label
            ):
                return True

            self._stop_unlocked()

            server_exe = self._find_server_exe()
            if not server_exe:
                raise RuntimeError("Embedded AI runtime (llama-server.exe) missing.")

            filename = MODEL_TIERS.get(tier_label)
            if not filename:
                raise RuntimeError("No AI model tier selected.")

            model_path = os.path.join(MODELS_DIR, filename)
            if not os.path.isfile(model_path):
                raise RuntimeError(f"Model file not installed: {filename}")

            port = self._free_loopback_port()
            self._api_key = secrets.token_hex(32)
            cmd = [
                server_exe,
                "--model", model_path,
                "--host", "127.0.0.1",
                "--port", str(port),
                "--api-key", self._api_key,
                "--ctx-size", "4096",
                "--n-gpu-layers", "99",
            ]
            proc = subprocess.Popen(
                cmd,
                cwd=os.path.dirname(server_exe),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=0x08000000,  # CREATE_NO_WINDOW
            )
            self._proc = proc
            self._port = port
            self._active_label = tier_label
            self._job = self._attach_kill_on_close_job(proc)

        deadline = time.monotonic() + timeout
        health_url = f"http://127.0.0.1:{port}/health"
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RuntimeError("Embedded AI engine exited while loading model.")
            try:
                req = urllib.request.Request(health_url, method="GET")
                with _NO_PROXY_OPENER.open(req, timeout=2) as resp:
                    if resp.status == 200:
                        return True
            except Exception:
                time.sleep(0.4)
        raise RuntimeError("Timed out loading local AI model into memory.")

    def _stop_unlocked(self):
        if self._proc is not None:
            try:
                if self._proc.poll() is None:
                    self._proc.terminate()
                    self._proc.wait(timeout=3)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None
        if self._job is not None:
            try:
                ctypes.windll.kernel32.CloseHandle(self._job)
            except Exception:
                pass
            self._job = None
        self._port = None
        self._active_label = None

    def stop(self):
        with self._lock:
            self._stop_unlocked()

    def list_models(self):
        return self.available_tiers()

    def chat_structured(self, model, prompt, schema=None, temperature=0.2, timeout=30):
        self.ensure_running(model)
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
            "temperature": temperature,
        }
        if schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "response", "strict": True, "schema": schema},
            }

        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{self._port}/v1/chat/completions",
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self._api_key}",
            },
            method="POST",
        )
        with _NO_PROXY_OPENER.open(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))

        choices = data.get("choices") or []
        content = choices[0].get("message", {}).get("content", "").strip() if choices else ""
        if schema is not None:
            content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content, flags=re.DOTALL).strip()
            return json.loads(content)
        return content


class TextHumanizer:
    """Multi-stage humanizer combining Wikipedia AI-tell removal, Best-of-N burstiness scoring,
    voice-sample matching, and factual invariant verification."""

    AI_BANNED_WORDS = {
        "delve", "tapestry", "testament", "pivotal", "crucial", "landscape", "underscore",
        "foster", "showcase", "vibrant", "intricate", "nuanced", "realm", "embark", "beacon",
        "holistic", "synergy", "furthermore", "moreover", "additionally", "consequently",
        "ever-evolving", "cutting-edge", "inhabit", "belonging", "utilize", "commence",
    }

    AI_BANNED_PHRASES = (
        "in conclusion", "it is important to note", "it is worth noting", "plays a vital role",
        "rich tapestry", "let that sink in", "here's the thing", "at its core",
        "these creatures", "this phenomenon", "not just", "serves as",
    )

    @staticmethod
    def _split_paragraphs(text, max_chars=1200):
        blocks = re.split(r"(\n\s*\n)", text)
        chunks = []
        buf = ""
        for part in blocks:
            if not part:
                continue
            if len(buf) + len(part) <= max_chars or not buf.strip():
                buf += part
            else:
                chunks.append(buf)
                buf = part
        if buf:
            chunks.append(buf)
        return chunks if chunks else [text]

    @staticmethod
    def _extract_invariants(text):
        """Shelter-Humanizer style check: extracts numbers, URLs, and mid-sentence proper nouns."""
        numbers = set(re.findall(r"\b\d+(?:[.,:/-]\d+)*%?\b", text))
        urls = set(re.findall(r"https?://\S+", text))
        proper = set()
        for sent in re.split(r"[.!?]+\s+", text.strip()):
            words = sent.split()
            for w in words[1:]:
                clean = re.sub(r"^[^A-Za-z]+|[^A-Za-z]+$", "", w)
                if len(clean) >= 2 and clean[0].isupper() and not clean.isupper():
                    proper.add(clean)
        return numbers, urls, proper

    @classmethod
    def _score_candidate(cls, source, candidate):
        """StealthHumanizer style scorer: rewards burstiness & fact fidelity, penalizes AI tells."""
        cand = candidate.strip()
        if not cand:
            return -999.0

        src_words = source.split()
        cand_words = cand.split()
        if not cand_words:
            return -999.0

        # Penalize drift in word count (>25% shorter or longer)
        len_ratio = len(cand_words) / max(1, len(src_words))
        score = 10.0 - abs(1.0 - len_ratio) * 14.0

        # Sentence-length burstiness (standard deviation of sentence word counts)
        sents = [s.strip() for s in re.split(r"[.!?]+", cand) if s.strip()]
        if len(sents) >= 2:
            lens = [len(s.split()) for s in sents]
            mean_l = sum(lens) / len(lens)
            std_l = (sum((x - mean_l) ** 2 for x in lens) / len(lens)) ** 0.5
            score += min(4.0, std_l * 0.45)

        # Penalize AI buzzwords & inflated phrases
        low = cand.lower()
        tokens = re.findall(r"[a-z'-]+", low)
        banned_hits = sum(1 for t in tokens if t in cls.AI_BANNED_WORDS)
        phrase_hits = sum(1 for p in cls.AI_BANNED_PHRASES if p in low)
        score -= (banned_hits * 2.5 + phrase_hits * 3.0)

        # Penalize factual invariant loss (numbers, URLs, proper nouns)
        nums, urls, proper = cls._extract_invariants(source)
        for n in nums:
            if n not in cand:
                score -= 4.0
        for u in urls:
            if u not in cand:
                score -= 5.0
        for p in proper:
            if p not in cand:
                score -= 2.0

        # Penalize near-identical copy (0% rewrite)
        sim = difflib.SequenceMatcher(None, source.lower(), low).ratio()
        if sim > 0.94:
            score -= 3.5

        return score

    @staticmethod
    def _postprocess(text, initial_stats, source_text):
        notes = []
        normalized = unicodedata.normalize("NFC", text)
        cleaned, post_stats = clean_hidden_ai_marks(normalized)
        tot_inv = initial_stats["invisible"] + post_stats["invisible"]
        tot_spc = initial_stats["spaces"] + post_stats["spaces"]
        tot_hom = initial_stats["homoglyphs"] + post_stats["homoglyphs"]

        if tot_inv or tot_spc or tot_hom:
            parts = []
            if tot_inv:
                parts.append(f"{tot_inv} zero-width/invisible character(s)")
            if tot_spc:
                parts.append(f"{tot_spc} non-standard watermark space(s)")
            if tot_hom:
                parts.append(f"{tot_hom} lookalike homoglyph(s)")
            notes.append({
                "change": "Scrubbed hidden AI markers: " + ", ".join(parts),
                "why": "Removed imperceptible Unicode watermarks and mixed-script homoglyphs.",
            })

        cleaned, em_count = re.subn(r"\s*[—–]\s*", ", ", cleaned)
        if em_count:
            notes.append({
                "change": f"Replaced {em_count} em-dash/en-dash pause(s) with commas",
                "why": "Frequent em-dashes are a strong LLM formatting tell (blader/humanizer pattern #8).",
            })

        # Normalize curly quotes to straight quotes (blader/humanizer pattern #21)
        cleaned = cleaned.replace("\u201c", '"').replace("\u201d", '"').replace("\u2018", "'").replace("\u2019", "'")
        cleaned = re.sub(r"[^\S\r\n]{2,}", " ", cleaned)

        # Verify factual invariants (Shelter-Humanizer check)
        nums, urls, proper = TextHumanizer._extract_invariants(source_text)
        missing = [x for x in sorted(nums | urls | proper) if x not in cleaned]
        if missing:
            notes.append({
                "change": f"Check preserved terms: {', '.join(missing[:6])}",
                "why": "Invariant guard flagged proper nouns or numbers that shifted during rewriting.",
            })

        return cleaned, notes

    @classmethod
    def humanize(cls, ai_client, model_label, text, voice_sample="", style="Natural"):
        scrubbed_input, initial_stats = clean_hidden_ai_marks(unicodedata.normalize("NFC", text))
        chunks = cls._split_paragraphs(scrubbed_input, max_chars=1200)

        schema = {
            "type": "object",
            "properties": {
                "candidates": {
                    "type": "array",
                    "items": {"type": "string"},
                },
                "changes": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "change": {"type": "string"},
                            "why": {"type": "string"},
                        },
                        "required": ["change", "why"],
                    },
                },
            },
            "required": ["candidates", "changes"],
        }

        voice_block = ""
        clean_sample = (voice_sample or "").strip()
        if len(clean_sample.split()) >= 12:
            voice_block = (
                "\nUser's own writing sample (match their sentence rhythm, vocabulary level, and punctuation):\n"
                f"\"\"\"{clean_sample[:600]}\"\"\"\n"
            )

        style_rule = (
            "Use clean academic prose: expand contractions (don't -> do not), avoid slang, keep formal clarity."
            if style == "Academic"
            else "Use natural everyday prose: keep simple words simple and use natural contractions where appropriate."
        )

        out_parts = []
        all_changes = []

        for chunk in chunks:
            if not chunk.strip():
                out_parts.append(chunk)
                continue

            leading_ws = chunk[: len(chunk) - len(chunk.lstrip())]
            trailing_ws = chunk[len(chunk.rstrip()) :]
            core = chunk.strip()

            prompt = (
                "Rewrite the passage below so it reads like a real person wrote it naturally—direct, "
                "clear, and unpretentious—while keeping every fact, number, name, and approximate word count.\n"
                f"{voice_block}\n"
                "Apply these rules from Wikipedia's 'Signs of AI Writing':\n"
                "1. NEVER swap plain everyday words for stiffer thesaurus synonyms (do NOT turn 'live' into 'inhabit', 'in' into 'belonging to', 'giant/big' into 'massive', or 'frogs' into 'these creatures').\n"
                "2. Eliminate AI structural tells: 'Not X, but Y', dramatic one-line closers, staged run-ups ('Here's the thing'), forced rule-of-three lists, shallow '-ing' participle clauses ('highlighting...', 'showcasing...'), and 'serves as/features/boasts' instead of 'is/has'.\n"
                "3. Vary sentence lengths and openings (burstiness): mix short direct sentences with longer natural ones.\n"
                f"4. {style_rule}\n\n"
                "Return JSON with:\n"
                "- 'candidates': 3 distinct, natural human rewrites of the passage.\n"
                "- 'changes': 2 to 4 concise bullet notes explaining what AI patterns you fixed and why.\n\n"
                f"Passage:\n{core}"
            )

            res = ai_client.chat_structured(
                model_label, prompt, schema=schema, temperature=0.65, timeout=110
            )
            candidates = [str(c).strip() for c in res.get("candidates", []) if str(c).strip()]
            if candidates:
                best = max(candidates, key=lambda c: cls._score_candidate(core, c))
            else:
                best = core

            out_parts.append(f"{leading_ws}{best}{trailing_ws}")

            for item in res.get("changes", []):
                ch_desc = str(item.get("change", "")).strip()
                why_desc = str(item.get("why", "")).strip()
                if ch_desc and why_desc:
                    all_changes.append({"change": ch_desc, "why": why_desc})

        combined = "".join(out_parts)
        combined, post_notes = cls._postprocess(combined, initial_stats, scrubbed_input)
        all_changes.extend(post_notes)

        deduped = []
        seen = set()
        for item in all_changes:
            key = item["change"].lower()[:48]
            if key not in seen:
                seen.add(key)
                deduped.append(item)
            if len(deduped) >= 8:
                break

        return combined, deduped


class DraftMistakeGenerator:
    """Injects realistic human rough-draft phrasing edits and keyboard/spelling errors."""

    COMMON_MISSPELLINGS = {
        "the": "teh", "and": "adn", "that": "taht", "with": "wiht", "from": "form",
        "have": "ahve", "they": "htey", "their": "thier", "there": "tehre",
        "because": "becuase", "which": "wich", "through": "thru", "though": "tho",
        "receive": "recieve", "believe": "beleive", "separate": "seperate",
        "definitely": "definately", "necessary": "neccessary", "until": "untill",
        "occurred": "occured", "different": "diffrent", "around": "aroudn",
        "people": "peopel", "should": "shoudl", "would": "woudl", "could": "coudl",
        "about": "abuot", "before": "befroe", "between": "betwen", "another": "anohter",
        "every": "evry", "really": "realy", "always": "alwyas", "probably": "probly",
        "example": "exmaple", "important": "importnat", "however": "howver",
        "actually": "actualy", "especially": "especialy", "generally": "generaly",
        "although": "altho", "continent": "continet", "species": "speices",
    }

    ROUGH_PHRASING_SWAPS = {
        "cold-blooded": "cold blooded",
        "except": "other than",
        "around": "roughly",
        "nearly": "almost",
        "approximately": "about",
        "however": "but",
        "therefore": "so",
        "because": "since",
        "typically": "usually",
        "frequently": "often",
        "significant": "big",
        "numerous": "a lot of",
        "individual": "single",
        "entire": "whole",
        "primary": "main",
        "obtain": "get",
        "demonstrate": "show",
        "indicate": "point to",
        "consequently": "as a result",
        "in addition": "also",
        "for example": "like",
        "such as": "like",
        "in order to": "to",
    }

    @classmethod
    def _corrupt_word(cls, word, rng):
        low = word.lower()
        if low in cls.COMMON_MISSPELLINGS:
            rep = cls.COMMON_MISSPELLINGS[low]
            return rep.capitalize() if word[0].isupper() else rep

        chars = list(word)
        if len(chars) < 4:
            return word

        mode = rng.choice(["transpose", "drop", "double", "adjacent"])
        idx = rng.randint(1, len(chars) - 2)

        if mode == "transpose" and chars[idx].lower() != chars[idx + 1].lower():
            chars[idx], chars[idx + 1] = chars[idx + 1], chars[idx]
        elif mode == "drop" and len(chars) >= 5:
            chars.pop(idx)
        elif mode == "double":
            chars.insert(idx, chars[idx])
        else:
            c = chars[idx].lower()
            if c in ADJACENT_KEYS:
                sub = rng.choice(ADJACENT_KEYS[c])
                chars[idx] = sub.upper() if chars[idx].isupper() else sub

        return "".join(chars)

    @classmethod
    def add_mistakes(cls, text, intensity=0.22):
        """Returns (draft_with_mistakes, count_of_edits)."""
        rng = random.Random()
        edits = 0

        # 1. Swap a few phrases into rougher first-draft wording
        out = text
        phrase_items = list(cls.ROUGH_PHRASING_SWAPS.items())
        rng.shuffle(phrase_items)
        for src_p, dst_p in phrase_items:
            if edits >= max(2, len(text.split()) // 18):
                break
            pat = re.compile(rf"\b{re.escape(src_p)}\b", re.IGNORECASE)
            m = pat.search(out)
            if m and rng.random() < 0.55:
                matched = m.group(0)
                repl = dst_p.capitalize() if matched[0].isupper() else dst_p
                out = out[: m.start()] + repl + out[m.end() :]
                edits += 1

        # 2. Inject realistic spelling / keyboard typos on ~18-25% of eligible words
        tokens = re.findall(r"[A-Za-z]+(?:-[A-Za-z]+)?|[^A-Za-z]+", out)
        result = []
        for tok in tokens:
            if tok[0].isalpha() and len(tok) >= 3 and rng.random() < intensity:
                corrupted = cls._corrupt_word(tok, rng)
                if corrupted != tok:
                    result.append(corrupted)
                    edits += 1
                    continue
            result.append(tok)

        # Guarantee at least 1 visible mistake on short snippets
        if edits == 0:
            for i, tok in enumerate(result):
                if tok[0].isalpha() and len(tok) >= 4:
                    corrupted = cls._corrupt_word(tok, rng)
                    if corrupted != tok:
                        result[i] = corrupted
                        edits += 1
                        break

        return "".join(result), edits


class TypingProfile:
    def __init__(self, path=PROFILE_PATH):
        self.path = path
        self._momentum = 0.0
        self.data = self._default_data()
        self.load()

    def _default_data(self):
        pretrained = globals().get("PRETRAINED_DIGRAPHS", {})
        return {
            "total_keystrokes": 0,
            "backspace_count": 0,
            "dwell_times": [0.064, 0.072, 0.078, 0.084, 0.091, 0.098, 0.112],
            "digraphs": {k: list(v) for k, v in pretrained.items()},
            "categories": {
                "letter_letter": [0.084, 0.095, 0.106, 0.118, 0.134, 0.152],
                "to_space": [0.096, 0.112, 0.128, 0.146, 0.168],
                "from_space": [0.118, 0.138, 0.160, 0.188, 0.220],
                "after_punct": [0.26, 0.34, 0.44, 0.56, 0.72],
                "shift_char": [0.145, 0.175, 0.210, 0.250],
                "enter": [0.34, 0.48, 0.64, 0.82],
            },
            "pause_events": 2,
            "pause_opportunities": 45,
            "pause_durations": [0.65, 0.95, 1.30, 1.75],
            "ai_persona": {
                "style_summary": "Pre-trained English corpus + QWERTY biomechanical baseline active.",
                "burst_multiplier": 0.83,
                "careful_multiplier": 1.26,
                "thinking_pause_scale": 1.0,
                "overshoot_typo_chance": 0.38,
            },
        }

    def load(self):
        if os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                default = self._default_data()
                default.update(loaded)
                if "ai_persona" in loaded:
                    default["ai_persona"].update(loaded["ai_persona"])
                self.data = default
            except Exception:
                self.data = self._default_data()

    def save(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=2)

    def reset(self):
        self.data = self._default_data()
        self.save()

    @staticmethod
    def _append_capped(target_list, value, cap=1500):
        target_list.append(round(value, 4))
        if len(target_list) > cap:
            del target_list[: len(target_list) - cap]

    def record_session(self, dwell_samples, flight_samples, total_keys, backspaces):
        self.data["total_keystrokes"] += total_keys
        self.data["backspace_count"] += backspaces

        for d in dwell_samples:
            if 0.015 <= d <= 0.40:
                self._append_capped(self.data["dwell_times"], d, cap=2000)

        for prev_ch, curr_ch, dt in flight_samples:
            if dt < 0.015:
                continue

            if curr_ch in (" ", "\n") or prev_ch in (".", "!", "?", ","):
                self.data["pause_opportunities"] += 1
                if 0.70 <= dt <= 3.0:
                    self.data["pause_events"] += 1
                    self._append_capped(self.data["pause_durations"], dt, cap=300)

            if dt > 0.75:
                continue

            pair = (prev_ch + curr_ch).lower()
            if len(pair) == 2 and all(c.isprintable() for c in pair):
                bucket = self.data["digraphs"].setdefault(pair, [])
                self._append_capped(bucket, dt, cap=80)

            cat = self._classify_transition(prev_ch, curr_ch)
            self._append_capped(self.data["categories"][cat], dt, cap=1000)

        self.save()

    @staticmethod
    def _classify_transition(prev_ch, curr_ch):
        if curr_ch == "\n":
            return "enter"
        if prev_ch in (".", "!", "?", ";", ":"):
            return "after_punct"
        if curr_ch == " ":
            return "to_space"
        if prev_ch == " ":
            return "from_space"
        if curr_ch.isupper() or prev_ch.isupper():
            return "shift_char"
        return "letter_letter"

    def estimated_wpm(self):
        all_flights = (
            self.data["categories"]["letter_letter"]
            + self.data["categories"]["to_space"]
            + self.data["categories"]["from_space"]
        )
        if not all_flights:
            return 0
        avg_flight = sum(all_flights) / len(all_flights)
        avg_dwell = sum(self.data["dwell_times"]) / max(1, len(self.data["dwell_times"]))
        char_time = max(0.03, avg_flight + (avg_dwell * 0.35))
        return int(round((60.0 / char_time) / 5.0))

    def typo_probability(self):
        total = self.data["total_keystrokes"]
        if total < 30:
            return 0.015
        raw_rate = self.data["backspace_count"] / total
        return min(0.065, max(0.0, raw_rate * 0.65))

    def telemetry_digest(self):
        digraph_avgs = {
            k: round(sum(v) / len(v), 4)
            for k, v in self.data["digraphs"].items()
            if len(v) >= 2
        }
        sorted_pairs = sorted(digraph_avgs.items(), key=lambda x: x[1])
        cat_avgs = {
            k: round(sum(v) / len(v), 4)
            for k, v in self.data["categories"].items()
            if v
        }
        return {
            "estimated_wpm": self.estimated_wpm(),
            "total_keystrokes": self.data["total_keystrokes"],
            "backspace_ratio": round(
                self.data["backspace_count"] / max(1, self.data["total_keystrokes"]), 4
            ),
            "avg_dwell_sec": round(
                sum(self.data["dwell_times"]) / max(1, len(self.data["dwell_times"])), 4
            ),
            "category_avg_flight_sec": cat_avgs,
            "fastest_digraphs_sec": sorted_pairs[:8],
            "slowest_digraphs_sec": sorted_pairs[-8:],
        }

    def undertrained_digraphs(self, limit=10):
        common = [
            "th", "he", "in", "er", "an", "re", "on", "at", "en", "nd",
            "ti", "es", "or", "te", "of", "ed", "is", "it", "al", "ar",
            "st", "to", "nt", "ng", "se", "ha", "as", "ou", "io", "le",
        ]
        missing = [d for d in common if len(self.data["digraphs"].get(d, [])) < 3]
        return missing[:limit]

    @staticmethod
    def _biomechanical_multiplier(prev_ch, curr_ch):
        finger_map = globals().get("KEY_FINGER", {})
        a, b = prev_ch.lower(), curr_ch.lower()
        fa, fb = finger_map.get(a), finger_map.get(b)
        if fa is None or fb is None:
            return 1.0
        if a == b:
            return 1.12
        if fa == fb:
            return 1.32
        if (fa <= 3) != (fb <= 3):
            return 0.86
        return 1.03

    def sample_dwell(self):
        base = random.choice(self.data["dwell_times"])
        skew = random.lognormvariate(0.0, 0.14)
        return max(0.018, min(0.30, base * skew))

    def sample_flight(self, prev_ch, curr_ch, speed_mode="normal"):
        pair = (prev_ch + curr_ch).lower()
        digraph_list = self.data["digraphs"].get(pair)
        if digraph_list and len(digraph_list) >= 3:
            base = random.choice(digraph_list)
        else:
            cat = self._classify_transition(prev_ch, curr_ch)
            base = random.choice(self.data["categories"][cat])
            if cat == "letter_letter":
                base *= self._biomechanical_multiplier(prev_ch, curr_ch)

        persona = self.data.get("ai_persona", {})
        if speed_mode == "burst":
            base *= float(persona.get("burst_multiplier", 0.83))
        elif speed_mode == "careful":
            base *= float(persona.get("careful_multiplier", 1.26))

        if prev_ch.isalnum() and curr_ch.isalnum():
            self._momentum = 0.65 * self._momentum + 0.35 * random.gauss(0.0, 0.13)
        else:
            self._momentum = random.gauss(0.0, 0.08)

        skew = random.lognormvariate(self._momentum, 0.14)
        delay = max(0.018, base * skew)

        if prev_ch in (" ", ".", "!", "?", ",") and self.data["pause_opportunities"] > 0:
            pause_prob = min(0.16, self.data["pause_events"] / self.data["pause_opportunities"])
            if random.random() < pause_prob:
                scale = float(persona.get("thinking_pause_scale", 1.0))
                delay += random.choice(self.data["pause_durations"]) * scale * random.uniform(0.85, 1.2)

        return delay


class NaturalTyperApp:
        def __init__(self, root):
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(1)
            except Exception:
                pass
            self.root = root
            ico = _resource_path("app.ico")
            if os.path.exists(ico):
                self.root.iconbitmap(ico)
            self.profile = TypingProfile()
            self.ollama = EmbeddedAIServer()
            self.has_ai = bool(self.ollama.list_models())
            self.kb_sender = WinKeyboardSender()

            self.root.title(
            "AutoType (Embedded Qwen 2.5 Coder AI)"
            if self.has_ai
            else "AutoType"
        )
            self.root.geometry("980x800" if self.has_ai else "980x710")
            self.root.minsize(660, 540)

            self.is_typing = threading.Event()
            self.is_recording = False
            self.current_index = 0
            self.hotkey_name = tk.StringVar(value="F8")
            self.selected_model = tk.StringVar(value="")
            self.use_ai_pacing = tk.BooleanVar(value=True)
            self.humanize_style = tk.StringVar(value="Natural")
            self.hotkey_listener = None

            self._plan_lock = threading.Lock()
            self._planned_text = ""
            self._rhythm_plan = {}

            self.revise_pct = tk.IntVar(value=100)
            self._script = []
            self._script_key = None
            self.break_level = tk.StringVar(value="Normal")
            self.speed_mult = tk.DoubleVar(value=1.6)
            self.join_wrapped = tk.BooleanVar(value=True)
            self._work_seconds = 0.0
            self._next_long_break = random.uniform(240, 540)
            self._last_saved_index = -1
            self._save_lock = threading.Lock()
            self._work_mark = time.perf_counter()

            self._press_times = {}
            self._last_release_time = None
            self._last_char = ""
            self._rec_dwells = []
            self._rec_flights = []
            self._rec_keys = 0
            self._rec_backspaces = 0

            self._build_ui()
            self._refresh_profile_stats()
            self._restore_session()
            self._bind_global_hotkey()
            self.refresh_ollama_models()

            # Bring window to front on launch
            self.root.lift()
            self.root.attributes("-topmost", True)
            self.root.after(250, lambda: self.root.attributes("-topmost", False))
            self.root.focus_force()

            self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        def _build_ui(self):
            pad = {"padx": 12, "pady": 5}

            top_frame = ttk.Frame(self.root)
            top_frame.pack(fill="x", **pad)

            self.status_label = tk.Label(
                top_frame,
                text="STATUS: IDLE",
                font=("Segoe UI", 10, "bold"),
                fg="#ffffff",
                bg="#4a5568",
                padx=10,
                pady=4,
            )
            self.status_label.pack(side="left")

            self.stats_label = ttk.Label(top_frame, text="")
            self.stats_label.pack(side="left", padx=12)

            hk_frame = ttk.Frame(top_frame)
            hk_frame.pack(side="right")
            ttk.Button(hk_frame, text="AI Models...", command=self.open_model_manager).pack(
                side="left", padx=(0, 10)
            )
            ttk.Label(hk_frame, text="On/Off Hotkey:").pack(side="left", padx=(0, 4))
            hk_combo = ttk.Combobox(
                hk_frame,
                textvariable=self.hotkey_name,
                values=["F6", "F7", "F8", "F9", "F10"],
                state="readonly",
                width=5,
            )
            hk_combo.pack(side="left")
            hk_combo.bind("<<ComboboxSelected>>", lambda _e: self._bind_global_hotkey())

            self.ai_frame = ttk.LabelFrame(self.root, text="Local Qwen 2.5 Coder AI Engine")
            if self.has_ai:
                self.ai_frame.pack(fill="x", **pad)

            ai_top = ttk.Frame(self.ai_frame)
            ai_top.pack(fill="x", padx=8, pady=(5, 2))

            self.ollama_status_label = ttk.Label(ai_top, text="AI: Checking...")
            self.ollama_status_label.pack(side="left")

            ttk.Button(ai_top, text="Refresh", width=8, command=self.refresh_ollama_models).pack(
                side="right"
            )
            self.model_combo = ttk.Combobox(
                ai_top, textvariable=self.selected_model, state="readonly", width=38
            )
            self.model_combo.pack(side="right", padx=6)
            self.model_combo.bind("<<ComboboxSelected>>", lambda _e: self.refresh_ollama_models())
            ttk.Label(ai_top, text="Model:").pack(side="right")

            ttk.Checkbutton(
                ai_top,
                text="AI Context Pacing",
                variable=self.use_ai_pacing,
            ).pack(side="right", padx=10)

            self.persona_label = ttk.Label(
                self.ai_frame,
                text="",
                foreground="#2d3748",
                wraplength=730,
            )
            self.persona_label.pack(fill="x", padx=8, pady=(2, 6))

            train_title = (
                "1. Train Your Typing Cadence (Record naturally, then AI analyzes your habits)"
                if self.has_ai
                else "1. Train Your Typing Cadence (Record naturally to personalize your typing)"
            )
            self.train_frame = ttk.LabelFrame(self.root, text=train_title)
            self.train_frame.pack(fill="both", expand=False, **pad)

            train_btn_row = ttk.Frame(self.train_frame)
            train_btn_row.pack(fill="x", padx=8, pady=(6, 2))

            self.record_btn = ttk.Button(
                train_btn_row, text="Start Recording", command=self.toggle_recording
            )
            self.record_btn.pack(side="left")

            self.prompt_btn = ttk.Button(
                train_btn_row, text="AI Practice Prompt", command=self.generate_practice_prompt
            )
            if self.has_ai:
                self.prompt_btn.pack(side="left", padx=6)

            ttk.Button(
                train_btn_row, text="Clear Box", command=lambda: self.train_box.delete("1.0", tk.END)
            ).pack(side="left")

            ttk.Button(
                train_btn_row, text="Reset Profile", command=self.reset_profile
            ).pack(side="right")

            self.train_info_label = ttk.Label(
                train_btn_row, text="Type 2-3 sentences naturally."
            )
            self.train_info_label.pack(side="left", padx=8)

            self.train_box = scrolledtext.ScrolledText(
                self.train_frame, height=5, wrap="word", font=("Segoe UI", 10)
            )
            self.train_box.pack(fill="both", expand=True, padx=8, pady=(2, 8))
            self.train_box.bind("<KeyPress>", self._on_train_key_press)
            self.train_box.bind("<KeyRelease>", self._on_train_key_release)

            input_frame = ttk.LabelFrame(
                self.root,
                text="2. Draft + Final (Click into your Doc, then press the Hotkey)",
            )
            input_frame.pack(fill="both", expand=True, **pad)

            panes = ttk.PanedWindow(input_frame, orient="horizontal")
            panes.pack(fill="both", expand=True, padx=8, pady=(6, 4))

            draft_frame = ttk.Frame(panes)
            draft_top = ttk.Frame(draft_frame)
            draft_top.pack(fill="x")
            ttk.Label(
                draft_top,
                text="Draft (optional) - typed first, then revised",
            ).pack(side="left")
            ttk.Button(
                draft_top, text="Add Mistakes", command=self._add_draft_mistakes
            ).pack(side="right")
            self.draft_box = scrolledtext.ScrolledText(
                draft_frame, height=10, wrap="word", font=("Segoe UI", 10)
            )
            self.draft_box.pack(fill="both", expand=True)
            self.draft_box.bind("<<Modified>>", self._on_input_modified)
            panes.add(draft_frame, weight=1)

            final_frame = ttk.Frame(panes)
            final_top = ttk.Frame(final_frame)
            final_top.pack(fill="x")
            ttk.Label(final_top, text="Final text").pack(side="left")
            ttk.Button(
                final_top, text="Copy -> Draft", command=self._copy_final_to_draft
            ).pack(side="right")
            ttk.Button(
                final_top, text="From cursor", command=self._start_from_cursor
            ).pack(side="right", padx=4)
            self.humanize_style_combo = ttk.Combobox(
                final_top,
                textvariable=self.humanize_style,
                values=["Natural", "Academic"],
                state="readonly",
                width=9,
            )
            self.humanize_btn = ttk.Button(
                final_top, text="Humanize", command=self.trigger_humanize_final
            )
            if HEAVY_MODEL_LABEL in self.ollama.list_models():
                self.humanize_btn.pack(side="right", padx=(0, 4))
                self.humanize_style_combo.pack(side="right", padx=(0, 4))
            self._update_humanize_button_state()
            self.input_box = scrolledtext.ScrolledText(
                final_frame, height=10, wrap="word", font=("Segoe UI", 10)
            )
            self.input_box.pack(fill="both", expand=True)
            self.input_box.bind("<<Modified>>", self._on_input_modified)
            panes.add(final_frame, weight=1)

            rev_frame = ttk.Frame(input_frame)
            rev_frame.pack(fill="x", padx=8)
            ttk.Label(rev_frame, text="Use draft revisions (%):").pack(side="left")
            ttk.Spinbox(
                rev_frame, from_=0, to=100, increment=10, width=5,
                textvariable=self.revise_pct, command=self._on_revise_changed,
            ).pack(side="left", padx=4)
            ttk.Label(rev_frame, text="Speed (x):").pack(side="left", padx=(12, 0))
            ttk.Spinbox(
                rev_frame, from_=0.5, to=4.0, increment=0.1, width=5,
                textvariable=self.speed_mult, format="%.1f",
            ).pack(side="left", padx=4)
            ttk.Checkbutton(
                rev_frame, text="Fix wrapped lines", variable=self.join_wrapped,
                command=self._on_texts_changed,
            ).pack(side="left", padx=(12, 0))
            ttk.Label(rev_frame, text="Breaks:").pack(side="left", padx=(12, 0))
            ttk.Combobox(
                rev_frame, textvariable=self.break_level, values=list(BREAK_LEVELS),
                state="readonly", width=8,
            ).pack(side="left", padx=4)
            ttk.Label(
                rev_frame,
                text="Tip: turn off Docs autocorrect (Tools > Preferences) so backspacing stays accurate.",
                foreground="#718096",
            ).pack(side="left", padx=10)

            ctrl_frame = ttk.Frame(input_frame)
            ctrl_frame.pack(fill="x", padx=8, pady=(2, 8))

            self.progress_var = tk.DoubleVar(value=0.0)
            self.progress_bar = ttk.Progressbar(
                ctrl_frame, variable=self.progress_var, maximum=100.0
            )
            self.progress_bar.pack(fill="x", pady=(0, 6))

            self.progress_label = ttk.Label(ctrl_frame, text="0 / 0 keystrokes")
            self.progress_label.pack(side="left")

            ttk.Button(ctrl_frame, text="Reset Progress", command=self.reset_progress).pack(
                side="right"
            )
            self.toggle_type_btn = ttk.Button(
                ctrl_frame, text="Start / Pause Typing (F8)", command=self.toggle_typing
            )
            self.toggle_type_btn.pack(side="right", padx=6)

            self.preplan_btn = ttk.Button(
                ctrl_frame, text="Pre-Plan Pacing with AI", command=self.trigger_preplan
            )
            if self.has_ai:
                self.preplan_btn.pack(side="right")

        def refresh_ollama_models(self):
            models = self.ollama.list_models()
            self.model_combo["values"] = models
            if not models:
                self.selected_model.set("")
                self._update_humanize_button_state()
                self.ollama_status_label.config(
                    text=f"AI: No model file found in {MODELS_DIR}",
                    foreground="#c53030",
                )
                return

            if self.selected_model.get() not in models:
                self.selected_model.set(
                    HEAVY_MODEL_LABEL if HEAVY_MODEL_LABEL in models else models[0]
                )
            self._update_humanize_button_state()
            chosen = self.selected_model.get()
            self.ollama_status_label.config(
                text="AI: Starting private local engine...", foreground="#b7791f"
            )

            def _boot():
                try:
                    self.ollama.ensure_running(chosen)
                    self.root.after(0, self._apply_models, models, None)
                except Exception as exc:
                    self.root.after(0, self._apply_models, models, str(exc))

            threading.Thread(target=_boot, daemon=True).start()

        def _apply_models(self, models, err):
            self.model_combo["values"] = models
            self._update_humanize_button_state()
            if err is None and models:
                self.ollama_status_label.config(
                    text="AI: Locked to App (Active)", foreground="#2f855a"
                )
            else:
                short = (err or "Unavailable")[:75]
                self.ollama_status_label.config(text=f"AI: {short}", foreground="#c53030")

        def _is_best_ai_selected(self):
            return (
                HEAVY_MODEL_LABEL in self.ollama.list_models()
                and self.selected_model.get() == HEAVY_MODEL_LABEL
            )

        def _update_humanize_button_state(self):
            if not hasattr(self, "humanize_btn"):
                return
            models = self.ollama.list_models()
            if HEAVY_MODEL_LABEL in models:
                if not self.humanize_btn.winfo_ismapped():
                    self.humanize_btn.pack(side="right", padx=(0, 4))
                if hasattr(self, "humanize_style_combo") and not self.humanize_style_combo.winfo_ismapped():
                    self.humanize_style_combo.pack(side="right", padx=(0, 4))
                self.humanize_btn.config(state="normal")
                if hasattr(self, "humanize_style_combo"):
                    self.humanize_style_combo.config(state="readonly")
            else:
                if self.humanize_btn.winfo_ismapped():
                    self.humanize_btn.pack_forget()
                if hasattr(self, "humanize_style_combo") and self.humanize_style_combo.winfo_ismapped():
                    self.humanize_style_combo.pack_forget()

        def _sync_ai_visibility(self):
            models = self.ollama.list_models()
            self.has_ai = bool(models)
            base_name = "AutoType" if os.path.basename(DATA_DIR) == "AutoType" else "Natural Docs Typer"
            self.root.title(
                f"{base_name} (Embedded Qwen 2.5 Coder AI)" if self.has_ai else base_name
            )
            if self.has_ai:
                if not self.ai_frame.winfo_ismapped():
                    self.ai_frame.pack(fill="x", padx=12, pady=5, before=self.train_frame)
                self.train_frame.config(
                    text="1. Train Your Typing Cadence (Record naturally, then AI analyzes your habits)"
                )
                if not self.prompt_btn.winfo_ismapped():
                    self.prompt_btn.pack(side="left", padx=6, after=self.record_btn)
                if not self.preplan_btn.winfo_ismapped():
                    self.preplan_btn.pack(side="right", after=self.toggle_type_btn)
            else:
                if self.ai_frame.winfo_ismapped():
                    self.ai_frame.pack_forget()
                self.train_frame.config(
                    text="1. Train Your Typing Cadence (Record naturally to personalize your typing)"
                )
                if self.prompt_btn.winfo_ismapped():
                    self.prompt_btn.pack_forget()
                if self.preplan_btn.winfo_ismapped():
                    self.preplan_btn.pack_forget()
            self._update_humanize_button_state()
            self.refresh_ollama_models()

        def open_model_manager(self):
            win = tk.Toplevel(self.root)
            win.title("AI Model Manager (Private Local Qwen 2.5 Coder)")
            win.geometry("620x320")
            win.resizable(False, False)
            win.transient(self.root)

            ttk.Label(
                win,
                text="Manage Local AI Models (Runs privately only while this app is open)",
                font=("Segoe UI", 10, "bold"),
            ).pack(anchor="w", padx=14, pady=(12, 2))
            ttk.Label(
                win,
                text=f"Storage folder: {MODELS_DIR}",
                foreground="#4a5568",
            ).pack(anchor="w", padx=14, pady=(0, 10))

            status_vars = {}
            dl_btns = {}
            del_btns = {}
            active_proc = {"proc": None, "cancelled": False}

            def _refresh_rows():
                installed = set(self.ollama.list_models())
                for label, fname in MODEL_TIERS.items():
                    fpath = os.path.join(MODELS_DIR, fname)
                    if label in installed:
                        gb = os.path.getsize(fpath) / (1024 ** 3)
                        status_vars[label].set(f"Installed ({gb:.2f} GB)")
                        dl_btns[label].config(text="Re-download", state="normal")
                        del_btns[label].config(state="normal")
                    else:
                        status_vars[label].set("Not installed")
                        dl_btns[label].config(text="Download & Enable", state="normal")
                        del_btns[label].config(state="disabled")

            for label, fname in MODEL_TIERS.items():
                card = ttk.LabelFrame(win, text=label)
                card.pack(fill="x", padx=14, pady=5)
                row = ttk.Frame(card)
                row.pack(fill="x", padx=10, pady=8)

                sv = tk.StringVar(value="Checking...")
                status_vars[label] = sv
                ttk.Label(row, textvariable=sv, width=24).pack(side="left")

                del_b = ttk.Button(
                    row,
                    text="Remove",
                    command=lambda lbl=label, fn=fname: _delete_model(lbl, fn),
                )
                del_b.pack(side="right")
                del_btns[label] = del_b

                dl_b = ttk.Button(
                    row,
                    text="Download & Enable",
                    command=lambda lbl=label, fn=fname: _start_download(lbl, fn),
                )
                dl_b.pack(side="right", padx=6)
                dl_btns[label] = dl_b

            prog_var = tk.StringVar(value="Ready.")
            ttk.Label(win, textvariable=prog_var, foreground="#2d3748").pack(
                anchor="w", padx=14, pady=(10, 4)
            )

            bottom = ttk.Frame(win)
            bottom.pack(fill="x", padx=14, pady=(4, 12))
            cancel_btn = ttk.Button(bottom, text="Cancel Download", state="disabled")
            cancel_btn.pack(side="left")
            ttk.Button(bottom, text="Close", command=win.destroy).pack(side="right")

            def _cancel():
                active_proc["cancelled"] = True
                p = active_proc.get("proc")
                if p and p.poll() is None:
                    try:
                        p.terminate()
                    except Exception:
                        pass

            cancel_btn.config(command=_cancel)

            def _delete_model(label, fname):
                if self.selected_model.get() == label:
                    self.ollama.stop()
                try:
                    os.remove(os.path.join(MODELS_DIR, fname))
                except OSError:
                    pass
                _refresh_rows()
                self._sync_ai_visibility()

            def _start_download(label, fname):
                for b in list(dl_btns.values()) + list(del_btns.values()):
                    b.config(state="disabled")
                cancel_btn.config(state="normal")
                active_proc["cancelled"] = False
                dest = os.path.join(MODELS_DIR, fname)

                def _worker():
                    ok = False
                    last_err = "Download failed."
                    for url in MODEL_URLS.get(label, []):
                        if active_proc["cancelled"]:
                            break
                        cmd = [
                            "curl.exe", "-L", "-f", "-s", "-S",
                            "-C", "-", "--retry", "5", "--retry-delay", "2",
                            "-o", dest, url,
                        ]
                        proc = subprocess.Popen(
                            cmd,
                            stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.PIPE,
                            creationflags=0x08000000,
                        )
                        active_proc["proc"] = proc
                        while proc.poll() is None:
                            if active_proc["cancelled"]:
                                proc.terminate()
                                break
                            sz_mb = (os.path.getsize(dest) / (1024 ** 2)) if os.path.exists(dest) else 0.0
                            if win.winfo_exists():
                                self.root.after(
                                    0,
                                    prog_var.set,
                                    f"Downloading {fname}... {sz_mb:,.0f} MB saved (keep window open)",
                                )
                            time.sleep(0.6)

                        _, stderr_bytes = proc.communicate()
                        if (
                            not active_proc["cancelled"]
                            and proc.returncode == 0
                            and os.path.isfile(dest)
                            and os.path.getsize(dest) > 50_000_000
                        ):
                            ok = True
                            break
                        last_err = (stderr_bytes.decode("utf-8", errors="ignore").strip() or f"exit code {proc.returncode}")

                    def _finish():
                        if not win.winfo_exists():
                            self._sync_ai_visibility()
                            return
                        cancel_btn.config(state="disabled")
                        if active_proc["cancelled"]:
                            prog_var.set("Download cancelled (partial file kept for resume).")
                        elif ok:
                            prog_var.set(f"Installed {fname}! Unlocking AI features...")
                            self.selected_model.set(label)
                            self._sync_ai_visibility()
                        else:
                            prog_var.set(f"Error: {last_err[:85]}")
                        _refresh_rows()

                    self.root.after(0, _finish)

                threading.Thread(target=_worker, daemon=True).start()

            _refresh_rows()

        def trigger_humanize_final(self):
            models = self.ollama.list_models()
            if HEAVY_MODEL_LABEL not in models:
                messagebox.showinfo(
                    "Heavy AI Required",
                    f"Install '{HEAVY_MODEL_LABEL}' via AI Models... to use Humanize.",
                )
                return
            if self.selected_model.get() != HEAVY_MODEL_LABEL:
                self.selected_model.set(HEAVY_MODEL_LABEL)
                self.refresh_ollama_models()

            if self.is_typing.is_set() or self.is_recording:
                messagebox.showinfo("Busy", "Stop typing or recording before humanizing text.")
                return

            original_text = self.input_box.get("1.0", "end-1c")
            if not original_text.strip():
                messagebox.showinfo("Empty Final Box", "Paste or type text into the Final box first.")
                return

            self.humanize_btn.config(state="disabled")
            self._set_status("HUMANIZING (LOADING/RUNNING QWEN 32B)...", "#805ad5")
            self.ollama_status_label.config(
                text="AI: Humanizing text with Qwen 32B...", foreground="#805ad5"
            )

            raw_sample = self.train_box.get("1.0", "end-1c")
            voice_sample = re.sub(r"^\[Prompt to retype below\]:.*\n*", "", raw_sample).strip()

            chosen_style = self.humanize_style.get()

            def _worker():
                try:
                    humanized, changes = TextHumanizer.humanize(
                        self.ollama,
                        HEAVY_MODEL_LABEL,
                        original_text,
                        voice_sample=voice_sample,
                        style=chosen_style,
                    )
                    self.root.after(0, self._on_humanize_done, original_text, humanized, changes, None)
                except Exception as exc:
                    self.root.after(0, self._on_humanize_done, original_text, None, None, str(exc))

            threading.Thread(target=_worker, daemon=True).start()

        def _on_humanize_done(self, original_text, humanized_text, changes, err):
            self._update_humanize_button_state()
            if err or not humanized_text:
                self._set_status("IDLE", "#4a5568")
                messagebox.showerror("Humanize Failed", err or "Could not humanize text.")
                return

            if not self.draft_box.get("1.0", "end-1c").strip():
                self.draft_box.delete("1.0", tk.END)
                self.draft_box.insert("1.0", original_text)

            self.input_box.delete("1.0", tk.END)
            self.input_box.insert("1.0", humanized_text)
            self._on_texts_changed()
            self._set_status("FINAL HUMANIZED", "#2f855a")
            self._show_humanize_summary(original_text, humanized_text, changes or [])

        def _show_humanize_summary(self, original_text, humanized_text, changes):
            win = tk.Toplevel(self.root)
            win.title("Humanize Final — Summary of Changes")
            win.geometry("620x460")
            win.minsize(480, 340)
            win.transient(self.root)

            orig_words = len(original_text.split())
            new_words = len(humanized_text.split())

            header = ttk.Frame(win)
            header.pack(fill="x", padx=14, pady=(12, 6))
            ttk.Label(
                header,
                text="Text Humanized with Qwen 2.5 Coder 32B Instruct",
                font=("Segoe UI", 10, "bold"),
            ).pack(anchor="w")
            ttk.Label(
                header,
                text=f"Word count: {orig_words} -> {new_words} words  |  {len(changes)} key adjustments",
                foreground="#4a5568",
            ).pack(anchor="w", pady=(2, 0))

            box = scrolledtext.ScrolledText(win, wrap="word", font=("Segoe UI", 10))
            box.pack(fill="both", expand=True, padx=14, pady=6)
            box.tag_configure("bold", font=("Segoe UI", 10, "bold"))
            box.tag_configure("why", foreground="#2d3748")

            if changes:
                for idx, item in enumerate(changes, 1):
                    box.insert(tk.END, f"{idx}. {item['change']}\n", "bold")
                    box.insert(tk.END, f"   Why: {item['why']}\n\n", "why")
            else:
                box.insert(tk.END, "Minor phrasing polish applied while preserving your original structure.\n")

            box.config(state="disabled")

            btn_row = ttk.Frame(win)
            btn_row.pack(fill="x", padx=14, pady=(4, 12))

            def _revert():
                self.input_box.delete("1.0", tk.END)
                self.input_box.insert("1.0", original_text)
                self._on_texts_changed()
                self._set_status("REVERTED HUMANIZE", "#4a5568")
                win.destroy()

            ttk.Button(btn_row, text="Revert to Original", command=_revert).pack(side="left")
            ttk.Button(btn_row, text="Done", command=win.destroy).pack(side="right")

        def generate_practice_prompt(self):
            model = self.selected_model.get()
            if not model:
                messagebox.showinfo(
                    "Ollama Offline",
                    "Start Ollama first, or simply type any 2-3 sentences into the box.",
                )
                return

            self.prompt_btn.config(state="disabled")
            self.train_info_label.config(text="Asking Ollama for a tailored practice paragraph...")

            def _worker():
                missing = self.profile.undertrained_digraphs()
                focus = ", ".join(missing) if missing else "mixed punctuation, capitals, and common words"
                prompt = (
                    "Write a natural, engaging 2-sentence paragraph (around 35-45 words) for a typing test. "
                    f"Naturally include words containing these letter pairs: {focus}. "
                    "Include at least one comma and one capitalized proper noun. "
                    "Output ONLY the paragraph text with no quotes or intro."
                )
                try:
                    text = self.ollama.chat_structured(model, prompt, schema=None, temperature=0.7, timeout=20)
                    self.root.after(0, self._set_practice_prompt, text.strip(), None)
                except Exception as exc:
                    self.root.after(0, self._set_practice_prompt, None, str(exc))

            threading.Thread(target=_worker, daemon=True).start()

        def _set_practice_prompt(self, text, err):
            self.prompt_btn.config(state="normal")
            if text:
                self.train_box.delete("1.0", tk.END)
                self.train_box.insert("1.0", f"[Prompt to retype below]: {text}\n\n")
                self.train_box.mark_set(tk.INSERT, tk.END)
                self.train_info_label.config(text="Click Start Recording and retype the prompt below it!")
            else:
                self.train_info_label.config(text=f"Prompt failed: {err}")

        def _analyze_profile_with_ollama(self):
            model = self.selected_model.get()
            if not model or self.profile.data["total_keystrokes"] < 25:
                return

            self.train_info_label.config(text="Saved! Ollama is analyzing your typing habits...")

            def _worker():
                digest = self.profile.telemetry_digest()
                schema = {
                    "type": "object",
                    "properties": {
                        "style_summary": {"type": "string"},
                        "burst_multiplier": {"type": "number"},
                        "careful_multiplier": {"type": "number"},
                        "thinking_pause_scale": {"type": "number"},
                        "overshoot_typo_chance": {"type": "number"},
                    },
                    "required": [
                        "style_summary",
                        "burst_multiplier",
                        "careful_multiplier",
                        "thinking_pause_scale",
                        "overshoot_typo_chance",
                    ],
                }
                prompt = (
                    "Analyze this user's keystroke telemetry and calibrate a human typing simulation profile. "
                    "Return JSON matching the schema:\n"
                    "- style_summary: 1 concise sentence describing their speed, rhythm, and pause habits.\n"
                    "- burst_multiplier: float between 0.70 and 0.95 (how much faster they type familiar words).\n"
                    "- careful_multiplier: float between 1.10 and 1.45 (how much slower they type complex words).\n"
                    "- thinking_pause_scale: float between 0.75 and 1.40 (multiplier for clause/sentence pauses).\n"
                    "- overshoot_typo_chance: float between 0.15 and 0.65 (chance they type 1-2 extra letters before noticing a typo).\n\n"
                    f"Telemetry:\n{json.dumps(digest)}"
                )
                try:
                    result = self.ollama.chat_structured(
                        model, prompt, schema=schema, temperature=0.1, timeout=25
                    )
                    persona = {
                        "style_summary": str(result.get("style_summary", ""))[:220],
                        "burst_multiplier": max(0.70, min(0.95, float(result.get("burst_multiplier", 0.85)))),
                        "careful_multiplier": max(1.10, min(1.45, float(result.get("careful_multiplier", 1.25)))),
                        "thinking_pause_scale": max(0.75, min(1.40, float(result.get("thinking_pause_scale", 1.0)))),
                        "overshoot_typo_chance": max(0.15, min(0.65, float(result.get("overshoot_typo_chance", 0.35)))),
                    }
                    self.profile.data["ai_persona"] = persona
                    self.profile.save()
                    self.root.after(0, self._on_ai_profile_ready, True)
                except Exception:
                    self.root.after(0, self._on_ai_profile_ready, False)

            threading.Thread(target=_worker, daemon=True).start()

        def _on_ai_profile_ready(self, success):
            self._refresh_profile_stats()
            if success:
                self.train_info_label.config(text="AI behavioral profile updated!")
            else:
                self.train_info_label.config(text="Keystrokes saved (AI analysis skipped).")

        def trigger_preplan(self):
            text = self.input_box.get("1.0", "end-1c")
            if not text.strip():
                return
            if not self.selected_model.get():
                messagebox.showinfo("Ollama Offline", "Ollama is offline; statistical pacing will be used.")
                return
            self._start_rhythm_planning(text)

        @staticmethod
        def _build_local_rhythm_plan(text):
            """Zero-AI linguistic & lexical pacing plan for any English text."""
            char_map = {}
            prev_ended_clause = False
            for m in re.finditer(r"\S+", text):
                start, end = m.start(), m.end()
                raw_word = m.group(0)
                clean = re.sub(r"^[^A-Za-z0-9]+|[^A-Za-z0-9]+$", "", raw_word)
                low = clean.lower()

                if low in COMMON_BURST_WORDS and len(raw_word) <= 6:
                    speed = "burst"
                elif (
                    len(clean) >= 8
                    or any(ch.isdigit() for ch in clean)
                    or "-" in clean
                    or (start > 0 and any(ch.isupper() for ch in clean[1:]))
                ):
                    speed = "careful"
                else:
                    speed = "normal"

                pause = 0.0
                if prev_ended_clause or low in CLAUSE_WORDS:
                    pause = random.uniform(0.16, 0.44)
                elif speed == "careful" and len(clean) >= 9:
                    pause = random.uniform(0.08, 0.22)

                typo_flag = len(clean) >= 6 and clean.isalpha() and random.random() < 0.06
                typo_offset = start + max(1, len(raw_word) // 2)

                for c_idx in range(start, end):
                    char_map[c_idx] = {
                        "speed": speed,
                        "pause": pause if c_idx == start else 0.0,
                        "typo": typo_flag and (c_idx == typo_offset),
                    }

                prev_ended_clause = raw_word.endswith((",", ";", ":", "—", "-"))
            return char_map

        def _start_rhythm_planning(self, text):
            local_plan = self._build_local_rhythm_plan(text)
            with self._plan_lock:
                if self._planned_text != text or not self._rhythm_plan:
                    self._planned_text = text
                    self._rhythm_plan = local_plan

            model = self.selected_model.get()
            if not model or not self.use_ai_pacing.get():
                return

            with self._plan_lock:
                self._planned_text = text

            self.preplan_btn.config(state="disabled")
            self.ollama_status_label.config(text=f"Ollama ({model}): Planning rhythm...", foreground="#b7791f")

            def _worker():
                windows = self._split_text_windows(text, max_len=450)
                style = self.profile.data.get("ai_persona", {}).get("style_summary", "")

                schema = {
                    "type": "object",
                    "properties": {
                        "segments": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "phrase": {"type": "string"},
                                    "speed": {"type": "string", "enum": ["burst", "normal", "careful"]},
                                    "pre_pause_sec": {"type": "number"},
                                    "typo_likely": {"type": "boolean"},
                                },
                                "required": ["phrase", "speed", "pre_pause_sec", "typo_likely"],
                            },
                        }
                    },
                    "required": ["segments"],
                }

                try:
                    for win_start, win_text in windows:
                        with self._plan_lock:
                            if self._planned_text != text:
                                return

                        prompt = (
                            "Break this text into natural consecutive typing phrases (2 to 6 words each) "
                            "to simulate how a human types it into Google Docs.\n"
                            f"Typist profile: {style}\n"
                            "Rules:\n"
                            "- Every word in the text must appear in order in 'phrase'.\n"
                            "- speed: 'burst' for common easy phrases, 'normal' for standard text, 'careful' for complex words/numbers.\n"
                            "- pre_pause_sec: 0.0 for mid-sentence flow, 0.25 to 1.2 for clause boundaries, commas, or new sentences.\n"
                            "- typo_likely: true only on 0 to 1 tricky/long word per passage.\n\n"
                            f"Text:\n{win_text}"
                        )
                        res = self.ollama.chat_structured(
                            model, prompt, schema=schema, temperature=0.15, timeout=25
                        )
                        mapped = self._align_segments_to_indices(
                            text, win_start, win_start + len(win_text), res.get("segments", [])
                        )
                        with self._plan_lock:
                            if self._planned_text != text:
                                return
                            self._rhythm_plan.update(mapped)

                    self.root.after(0, self._finish_rhythm_planning, model, True)
                except Exception:
                    self.root.after(0, self._finish_rhythm_planning, model, False)

            threading.Thread(target=_worker, daemon=True).start()

        def _finish_rhythm_planning(self, model, ok):
            self.preplan_btn.config(state="normal")
            if ok:
                self.ollama_status_label.config(
                    text=f"Ollama ({model}): AI rhythm ready", foreground="#2f855a"
                )
            else:
                self.ollama_status_label.config(
                    text=f"Ollama ({model}): Ready (fallback pacing active)", foreground="#2f855a"
                )

        @staticmethod
        def _split_text_windows(text, max_len=450):
            windows = []
            n = len(text)
            start = 0
            while start < n:
                end = min(n, start + max_len)
                if end < n:
                    split_at = max(text.rfind("\n", start, end), text.rfind(". ", start, end), text.rfind(" ", start, end))
                    if split_at > start + 80:
                        end = split_at + 1
                windows.append((start, text[start:end]))
                start = end
            return windows

        @staticmethod
        def _align_segments_to_indices(full_text, win_start, win_end, segments):
            cursor = win_start
            char_map = {}
            for seg in segments:
                phrase = seg.get("phrase", "").strip()
                if not phrase:
                    continue
                words = phrase.split()
                if not words:
                    continue
                first_word = words[0]
                idx = full_text.find(first_word, cursor, win_end)
                if idx == -1:
                    continue

                speed = seg.get("speed", "normal")
                if speed not in ("burst", "normal", "careful"):
                    speed = "normal"
                pause = max(0.0, min(2.0, float(seg.get("pre_pause_sec", 0.0))))
                typo_flag = bool(seg.get("typo_likely", False))

                scan = idx
                for w in words:
                    found = full_text.find(w, scan, win_end)
                    if found != -1:
                        scan = found + len(w)

                for c_idx in range(idx, scan):
                    char_map[c_idx] = {
                        "speed": speed,
                        "pause": pause if c_idx == idx else 0.0,
                        "typo": typo_flag and (c_idx == idx + max(1, len(first_word) // 2)),
                    }
                cursor = scan
            return char_map

        def _refresh_profile_stats(self):
            total = self.profile.data["total_keystrokes"]
            wpm = self.profile.estimated_wpm()
            digraphs = len(self.profile.data["digraphs"])
            self.stats_label.config(
                text=f"Profile: {total} keys trained | ~{wpm} WPM | {digraphs} digraphs"
            )
            summary = self.profile.data.get("ai_persona", {}).get("style_summary", "")
            self.persona_label.config(text=f"AI Style Profile: {summary}")

        def toggle_recording(self):
            if self.is_typing.is_set():
                messagebox.showinfo("Busy", "Stop typing before recording a training sample.")
                return

            if not self.is_recording:
                self.is_recording = True
                self._press_times.clear()
                self._last_release_time = None
                self._last_char = ""
                self._rec_dwells = []
                self._rec_flights = []
                self._rec_keys = 0
                self._rec_backspaces = 0

                self.record_btn.config(text="Stop & Save Profile")
                self._set_status("RECORDING CADENCE", "#c53030")
                self.train_box.focus_set()
            else:
                self.is_recording = False
                self.record_btn.config(text="Start Recording")
                self._set_status("IDLE", "#4a5568")

                if self._rec_keys > 0:
                    self.profile.record_session(
                        self._rec_dwells,
                        self._rec_flights,
                        self._rec_keys,
                        self._rec_backspaces,
                    )
                    self._refresh_profile_stats()
                    self.train_info_label.config(
                        text=f"Saved {self._rec_keys} keystrokes!"
                    )
                    self._analyze_profile_with_ollama()

        def _on_train_key_press(self, event):
            if not self.is_recording:
                return
            now = time.perf_counter()
            if event.keycode not in self._press_times:
                self._press_times[event.keycode] = now

            ch = self._event_to_char(event)
            if ch and self._last_release_time is not None and self._last_char:
                flight = now - self._last_release_time
                self._rec_flights.append((self._last_char, ch, flight))

        def _on_train_key_release(self, event):
            if not self.is_recording:
                return
            now = time.perf_counter()
            pressed_at = self._press_times.pop(event.keycode, None)
            if pressed_at is not None:
                self._rec_dwells.append(now - pressed_at)

            if event.keysym == "BackSpace":
                self._rec_backspaces += 1
                self._rec_keys += 1
                self._last_release_time = now
                return

            ch = self._event_to_char(event)
            if ch:
                self._rec_keys += 1
                self._last_char = ch
                self._last_release_time = now
                self.train_info_label.config(text=f"Recording... {self._rec_keys} keystrokes captured")

        @staticmethod
        def _event_to_char(event):
            if event.keysym == "Return":
                return "\n"
            if event.keysym == "Tab":
                return "\t"
            if event.char and len(event.char) == 1 and ord(event.char) >= 32:
                return event.char
            return ""

        def reset_profile(self):
            if messagebox.askyesno("Reset Profile", "Clear all learned typing data and AI persona?"):
                self.profile.reset()
                self._refresh_profile_stats()
                self.train_info_label.config(text="Profile reset to defaults.")

        def _bind_global_hotkey(self):
            if self.hotkey_listener is not None:
                try:
                    self.hotkey_listener.stop()
                except Exception:
                    pass

            hk = self.hotkey_name.get().upper()
            self.toggle_type_btn.config(text=f"Start / Pause Typing ({hk})")

            self.hotkey_listener = WinHotkeyListener(
                hk,
                callback=lambda: self.root.after(0, self.toggle_typing),
                on_error=lambda k: self.root.after(
                    0, self._set_status, f"{k} BUSY - PICK F7/F9", "#b7791f"
                ),
            )
            self.hotkey_listener.start()

        # ---------- Draft -> Final revision script ----------
        def _get_texts(self):
            draft, _ = clean_hidden_ai_marks(self.draft_box.get("1.0", "end-1c"))
            final, _ = clean_hidden_ai_marks(self.input_box.get("1.0", "end-1c"))
            if self.join_wrapped.get():
                draft, final = self._join_wrapped_lines(draft), self._join_wrapped_lines(final)
            return draft, final

        @staticmethod
        def _join_wrapped_lines(text):
            """Pasted text often has a hard line break at the end of every visual line.
            Typing those presses Enter mid-sentence (and Docs then auto-capitalizes the
            next word). Turn a single line break into a space when the line doesn't end
            a sentence. Blank-line paragraph breaks and lines ending in . ! ? : ; or a
            closing quote/bracket are kept. 1:1 replacement keeps character positions."""
            return re.sub(r'(?<=[^\s.!?:;"\u201d\u2019)\]])\n(?=[^\s])', " ", text)

        def _copy_final_to_draft(self):
            _, final = self._get_texts()
            self.draft_box.delete("1.0", "end")
            self.draft_box.insert("1.0", final)

        def _add_draft_mistakes(self):
            draft, final = self._get_texts()
            source = draft if draft.strip() else final
            if not source.strip():
                messagebox.showinfo("No Text", "Paste text into Final (or Draft) first.")
                return
            mutated, count = DraftMistakeGenerator.add_mistakes(source, intensity=0.22)
            self.draft_box.delete("1.0", "end")
            self.draft_box.insert("1.0", mutated)
            self._on_texts_changed()
            self._set_status(f"ADDED {count} DRAFT MISTAKE(S)", "#2b6cb0")

        def _start_from_cursor(self):
            """Resume from wherever the user clicked in the Final box: everything before
            the cursor is treated as already typed in the Doc."""
            self.is_typing.clear()
            _, final = self._get_texts()
            k = len(self.input_box.get("1.0", "insert"))
            script, _ = self._get_script()
            # find the first point in the script where the doc holds exactly final[:k]
            out, pos = [], None
            if k == 0:
                pos = 0
            else:
                for i, o in enumerate(script):
                    if o[0] == "c":
                        out.append(o[1])
                    elif o[0] == "b" and out:
                        out.pop()
                    if len(out) == k and "".join(out) == final[:k]:
                        pos = i + 1
                        break
            if pos is None:
                messagebox.showerror("Start from cursor", "Couldn't find that spot - try clicking at the end of a word.")
                return
            self.current_index = pos
            self._update_progress_ui(len(script))
            self._save_session()
            preview = final[max(0, k - 40):k].replace("\n", " ")
            self._set_status(f"READY at ...{preview!s}| - click the end of your Doc text, press hotkey", "#d69e2e")

        def _on_revise_changed(self):
            self._on_texts_changed()

        @staticmethod
        def _tokenize(text):
            # each token = a word plus its trailing whitespace (or a bare whitespace run)
            return re.findall(r"\S+\s*|\s+", text)

        def _build_script(self, draft, final, revise_pct):
            """Return a list of ops that, when executed, leave exactly `final` on screen.
            ops: ("c", ch, final_index)  type a char (final_index = -1 for draft-only chars)
                ("b",)                  one backspace
                ("p", seconds)          thinking pause
            """
            rng = random.Random(int(hashlib.sha256(f"{revise_pct}\x00{draft}\x00{final}".encode("utf-8")).hexdigest()[:16], 16))
            ops = []
            final_pos = 0  # index into final text of next final char

            def type_final(chunk):
                nonlocal final_pos
                for ch in chunk:
                    ops.append(("c", ch, final_pos))
                    final_pos += 1

            def type_wrong(chunk):
                # Never type (and later erase) a line break: in Google Docs, backspacing
                # into an indented paragraph removes the indent first, which throws the
                # character count off. Draft-only text is kept on one line.
                chunk = re.sub(r"\s*\n\s*", " ", chunk)
                if ops and ops[-1][0] == "c" and ops[-1][1] == "\n":
                    chunk = chunk.lstrip()
                if not chunk.strip():
                    return 0
                for ch in chunk:
                    ops.append(("c", ch, -1))
                return len(chunk)

            def backspace(n):
                for _ in range(n):
                    ops.append(("b",))

            if not draft.strip():
                type_final(final)
                return ops

            def revise_words(wrong_text, right_text, whole_rewrite):
                """Word-level revision inside one aligned scene/sentence pair."""
                d_tok, f_tok = self._tokenize(wrong_text), self._tokenize(right_text)
                if whole_rewrite:
                    codes = [("replace", 0, len(d_tok), 0, len(f_tok))]
                else:
                    sm = difflib.SequenceMatcher(None, d_tok, f_tok, autojunk=False)
                    codes = self._merge_small_matches(sm.get_opcodes(), f_tok)
                carry = 0
                for idx, (tag, i1, i2, j1, j2) in enumerate(codes):
                    if tag == "equal":
                        type_final("".join(f_tok[j1 + carry:j2]))
                        carry = 0
                        continue
                    wrong = "".join(d_tok[i1:i2])
                    right = "".join(f_tok[j1:j2])
                    if not (wrong.strip() and rng.random() * 100 < revise_pct):
                        type_final(right)
                        continue
                    typed_wrong = type_wrong(wrong)
                    if idx + 1 < len(codes) and codes[idx + 1][0] == "equal" and rng.random() < 0.35:
                        _, _, _, nj1, nj2 = codes[idx + 1]
                        n = min(rng.randint(1, 3), nj2 - nj1)
                        ahead = "".join(f_tok[nj1:nj1 + n])
                        if "\n" not in ahead:
                            typed_wrong += type_wrong(ahead)
                            carry = n
                    ops.append(("p", rng.uniform(0.5, 1.6)))
                    backspace(typed_wrong)
                    ops.append(("p", rng.uniform(0.3, 1.0)))
                    type_final(right)
                    if carry:
                        _, _, _, nj1, _ = codes[idx + 1]
                        type_final("".join(f_tok[nj1:nj1 + carry]))

            # 1) line the two versions up sentence-by-sentence, keeping them in step,
            #    so draft wording only ever shows up in the matching part of the story
            d_units, f_units = self._split_sentences(draft), self._split_sentences(final)
            for d_text, f_text, sim in self._align_units(d_units, f_units):
                if not f_text:
                    # sentence that exists only in the draft: write it, then cut it
                    if d_text.strip() and rng.random() * 100 < revise_pct * 0.7:
                        n_typed = type_wrong(d_text)
                        ops.append(("p", rng.uniform(0.8, 2.0)))
                        backspace(n_typed)
                        ops.append(("p", rng.uniform(0.3, 0.9)))
                    continue
                if not d_text.strip():
                    type_final(f_text)
                    continue
                # 2) same scene: low overlap = rewrite whole sentence, else fix words
                revise_words(d_text, f_text, whole_rewrite=sim < 0.2)

            return ops

        @staticmethod
        def _split_sentences(text):
            """Split into sentences, each keeping its trailing spaces/newlines."""
            parts = re.findall(r'.*?(?:[.!?]+["\'”’)\]]*(?:\s+|$)|\n+|$)', text, re.S)
            parts = [x for x in parts if x]
            if "".join(parts) != text:  # should never happen; fall back to paragraphs
                parts = re.findall(r"[^\n]*\n*", text)
                parts = [x for x in parts if x]
            return parts

        @staticmethod
        def _sentence_sim(a, b):
            wa = set(re.findall(r"[a-z0-9']+", a.lower()))
            wb = set(re.findall(r"[a-z0-9']+", b.lower()))
            if not wa or not wb:
                return 0.0
            return len(wa & wb) / len(wa | wb)

        def _align_units(self, d_units, f_units):
            """Monotonic alignment (like aligning two translations): pairs each final
            sentence with the draft sentence(s) covering the same moment in the story.
            Allows 1-1, 2-1, 1-2, draft-only and final-only steps; penalizes pairs
            that are far apart in relative position so both versions keep pace."""
            nd, nf = len(d_units), len(f_units)
            GAP = -0.15
            NEG = float("-inf")
            band = max(12, int(0.3 * max(nd, nf)))

            def pace(i, j):  # i,j are unit indices (start of the pair)
                return abs((i / max(nd, 1)) - (j / max(nf, 1)))

            def pair_score(i0, i1, j0, j1):
                # never group sentences across a paragraph break
                if any("\n" in u for u in d_units[i0:i1 - 1]) or any("\n" in u for u in f_units[j0:j1 - 1]):
                    return -5.0, 0.0
                sim = self._sentence_sim("".join(d_units[i0:i1]), "".join(f_units[j0:j1]))
                extra = 0.05 * ((i1 - i0) + (j1 - j0) - 2)
                # bonus when both sides end a paragraph together (or both don't)
                para = 0.1 if (("\n" in d_units[i1 - 1]) == ("\n" in f_units[j1 - 1])) else -0.1
                return 2.0 * sim + 0.1 + para - 0.8 * pace(i0, j0) - extra, sim

            score = [[NEG] * (nf + 1) for _ in range(nd + 1)]
            back = [[None] * (nf + 1) for _ in range(nd + 1)]
            score[0][0] = 0.0
            for i in range(nd + 1):
                center = i * nf / max(nd, 1)
                lo, hi = max(0, int(center) - band), min(nf, int(center) + band)
                for j in range(lo, hi + 1):
                    if i == 0 and j == 0:
                        continue
                    best, arg = NEG, None
                    cand = []
                    if i > 0 and score[i - 1][j] > NEG:
                        cand.append((score[i - 1][j] + GAP, (i - 1, j, 0.0)))
                    if j > 0 and score[i][j - 1] > NEG:
                        cand.append((score[i][j - 1] + GAP, (i, j - 1, 0.0)))
                    for di, dj in ((1, 1), (2, 1), (1, 2)):
                        if i >= di and j >= dj and score[i - di][j - dj] > NEG:
                            sc, sim = pair_score(i - di, i, j - dj, j)
                            cand.append((score[i - di][j - dj] + sc, (i - di, j - dj, sim)))
                    for v, a in cand:
                        if v > best:
                            best, arg = v, a
                    score[i][j], back[i][j] = best, arg

            if score[nd][nf] == NEG:  # band too narrow (shouldn't happen) -> simple fallback
                return [("".join(d_units), "".join(f_units), 0.0)]

            pairs = []
            i, j = nd, nf
            while i or j:
                pi, pj, sim = back[i][j]
                pairs.append(("".join(d_units[pi:i]), "".join(f_units[pj:j]), sim))
                i, j = pi, pj
            pairs.reverse()
            return pairs

        @staticmethod
        def _merge_small_matches(codes, f_tok):
            """Fold tiny coincidental matches (e.g. a lone 'the') that sit between two
            changes into one bigger change, so revisions look like real rewrites
            instead of choppy word-by-word swaps."""
            merged = []
            for c in codes:
                c = list(c)
                if (
                    len(merged) >= 2
                    and merged[-1][0] == "equal"
                    and merged[-2][0] != "equal"
                    and c[0] != "equal"
                ):
                    eq = merged[-1]
                    eq_text = "".join(f_tok[eq[3]:eq[4]])
                    if eq[4] - eq[3] <= 2 and len(eq_text) <= 14 and "\n" not in eq_text:
                        merged.pop()
                        prev = merged.pop()
                        c = ["replace", prev[1], c[2], prev[3], c[4]]
                elif merged and merged[-1][0] != "equal" and c[0] != "equal":
                    prev = merged.pop()
                    c = ["replace", prev[1], c[2], prev[3], c[4]]
                merged.append(c)
            return [tuple(c) for c in merged]

        @staticmethod
        def _simulate(ops):
            out = []
            for o in ops:
                if o[0] == "c":
                    out.append(o[1])
                elif o[0] == "b":
                    if not out:
                        return None
                    out.pop()
            return "".join(out)

        def _get_script(self):
            draft, final = self._get_texts()
            key = (draft, final, self.revise_pct.get())
            if key != self._script_key:
                try:
                    script = self._build_script(draft, final, key[2])
                except Exception:
                    script = None
                # safety net: if the plan wouldn't leave exactly the Final text, type Final only
                if script is None or self._simulate(script) != final:
                    script = [("c", ch, i) for i, ch in enumerate(final)]
                self._script = script
                self._script_key = key
            return self._script, final

        def _on_texts_changed(self):
            script, final = self._get_script()
            if self.current_index > len(script):
                self.current_index = 0
            with self._plan_lock:
                if self._planned_text != final:
                    self._rhythm_plan = {}
            self._update_progress_ui(len(script))

        def _on_input_modified(self, event):
            widget = event.widget
            if widget.edit_modified():
                widget.edit_modified(False)
                self._on_texts_changed()

        def reset_progress(self):
            self.is_typing.clear()
            self.current_index = 0
            self._work_seconds = 0.0
            self._clear_session()
            script, _ = self._get_script()
            self._update_progress_ui(len(script))
            self._set_status("IDLE", "#4a5568")

        def toggle_typing(self):
            if self.is_recording:
                return

            if self.is_typing.is_set():
                self.is_typing.clear()
                self._set_status("PAUSED (progress saved)", "#d69e2e")
                self._save_session()
            else:
                script, final = self._get_script()
                if not script:
                    self._set_status("NO INPUT TEXT", "#4a5568")
                    return
                if self.current_index >= len(script):
                    self.current_index = 0

                self._start_rhythm_planning(final)

                self.is_typing.set()
                self._set_status("TYPING...", "#2f855a")
                worker = threading.Thread(
                    target=self._typing_worker, args=(script, final), daemon=True
                )
                worker.start()

        def _typing_worker(self, script, final_text):
            time.sleep(0.25)

            prev_char = " "
            for j in range(self.current_index - 1, -1, -1):
                if script[j][0] == "c":
                    prev_char = script[j][1]
                    break
            base_typo_prob = self.profile.typo_probability()
            overshoot_chance = float(
                self.profile.data.get("ai_persona", {}).get("overshoot_typo_chance", 0.35)
            )
            total_len = len(script)
            self._work_mark = time.perf_counter()

            # backspace run info: for each index, (position in run, run length)
            bs_info = [None] * total_len
            k = 0
            while k < total_len:
                if script[k][0] == "b":
                    e = k
                    while e < total_len and script[e][0] == "b":
                        e += 1
                    for q in range(k, e):
                        bs_info[q] = (q - k, e - k)
                    k = e
                else:
                    k += 1

            def spd():
                try:
                    return max(0.3, min(5.0, float(self.speed_mult.get())))
                except (tk.TclError, ValueError):
                    return 1.0

            while self.is_typing.is_set() and self.current_index < total_len:
                op = script[self.current_index]

                if op[0] == "p":
                    if not self._interruptible_sleep(op[1] / spd()):
                        break
                    self.current_index += 1
                    continue

                if op[0] == "b":
                    pos, run_len = bs_info[self.current_index]
                    held = run_len > 8 and 0 < pos < run_len - 2
                    dwell = 0.008 if held else self.profile.sample_dwell()
                    self.kb_sender.tap_vk(VK_BACK, dwell)
                    self.current_index += 1
                    self.root.after(0, self._update_progress_ui, total_len)
                    if not self._interruptible_sleep(self._backspace_delay(pos, run_len, spd())):
                        break
                    prev_char = "\b"
                    continue

                _, ch, fidx = op
                cue = None
                if fidx >= 0:
                    with self._plan_lock:
                        cue = self._rhythm_plan.get(fidx) if self._planned_text == final_text else None

                speed_mode = cue["speed"] if cue else "normal"
                extra_pause = cue["pause"] if cue else 0.0
                ai_typo_hint = cue["typo"] if cue else False

                if extra_pause > 0.01:
                    if not self._interruptible_sleep(extra_pause / spd()):
                        break

                flight = self.profile.sample_flight(prev_char if prev_char != "\b" else " ", ch, speed_mode=speed_mode) / spd()
                if not self._interruptible_sleep(flight):
                    break

                nxt = script[self.current_index + 1] if self.current_index + 1 < total_len else None
                next_ch = nxt[1] if nxt and nxt[0] == "c" else None

                effective_typo_prob = base_typo_prob * (2.5 if ai_typo_hint else 0.85)
                if ch.islower() and ch in ADJACENT_KEYS and random.random() < effective_typo_prob:
                    # 35% chance of a realistic letter transposition (e.g., typing "ht" before fixing to "th")
                    if (
                        next_ch
                        and next_ch.islower()
                        and next_ch != ch
                        and random.random() < 0.35
                    ):
                        self.kb_sender.tap_char(next_ch, self.profile.sample_dwell())
                        time.sleep(max(0.018, self.profile.sample_flight(next_ch, ch) * 0.82) / spd())
                        self.kb_sender.tap_char(ch, self.profile.sample_dwell())
                        time.sleep(random.uniform(0.18, 0.36) / spd())
                        for _ in range(2):
                            self.kb_sender.tap_vk(VK_BACK, self.profile.sample_dwell())
                            time.sleep(random.uniform(0.06, 0.12))
                    else:
                        wrong_ch = random.choice(ADJACENT_KEYS[ch])
                        self.kb_sender.tap_char(wrong_ch, self.profile.sample_dwell())

                        extra_chars = 0
                        if next_ch and next_ch.isalpha() and random.random() < overshoot_chance:
                            extra_chars = 1
                            time.sleep(self.profile.sample_flight(wrong_ch, next_ch) / spd())
                            self.kb_sender.tap_char(next_ch, self.profile.sample_dwell())

                        # finish the correction even if paused, so the doc stays consistent
                        time.sleep(random.uniform(0.18, 0.38) / spd())
                        for _ in range(1 + extra_chars):
                            self.kb_sender.tap_vk(VK_BACK, self.profile.sample_dwell())
                            time.sleep(random.uniform(0.06, 0.13))

                self._send_char(ch, self.profile.sample_dwell())

                prev_char = ch
                self.current_index += 1
                self.root.after(0, self._update_progress_ui, total_len)

                if self.current_index - self._last_saved_index >= 25:
                    self._save_session()
                if not self._maybe_take_break(script, final_text, fidx):
                    break

            self._save_session()
            if self.current_index >= total_len:
                self.is_typing.clear()
                self._clear_session()
                self.root.after(0, self._set_status, "FINISHED", "#2b6cb0")

        @staticmethod
        def _backspace_delay(pos, run_len, speed):
            """Delay after a backspace. Short fixes = individual taps; longer erases
            speed up; long erases behave like holding the key (OS key-repeat)."""
            if run_len <= 3:
                return random.uniform(0.09, 0.17) / speed
            if run_len <= 8:
                # tapping that accelerates: ~140ms down to ~55ms
                return max(0.05, 0.14 * (0.82 ** pos)) * random.uniform(0.85, 1.15) / speed
            if pos == 0:
                return random.uniform(0.32, 0.48)          # key-repeat delay after pressing
            if pos >= run_len - 3:
                return random.uniform(0.10, 0.17) / speed  # let go, tap the last few
            # held: repeat rate ramps from ~45ms to ~28ms per char
            return max(0.026, 0.045 * (0.93 ** pos)) * random.uniform(0.9, 1.1)

        # ---------- Natural break schedule ----------
        def _maybe_take_break(self, script, final_text, fidx):
            """Called right after a final-text char is typed. Returns False if paused."""
            now = time.perf_counter()
            self._work_seconds += now - self._work_mark
            self._work_mark = now

            level = BREAK_LEVELS.get(self.break_level.get(), 1.0)
            if level <= 0 or fidx < 0:
                return True
            i = self.current_index
            if i >= len(script):
                return True
            nxt = script[i]
            if nxt[0] != "c" or nxt[2] < 0:
                return True  # in the middle of a revision; never break here

            ch = final_text[fidx]
            boundary = None
            if ch == "\n" and nxt[1] != "\n":
                boundary = "paragraph"
            elif ch in " \t" and fidx > 0 and final_text[fidx - 1] in ".!?":
                boundary = "sentence"
            if boundary is None:
                return True

            if self._work_seconds >= self._next_long_break:
                dur, label = random.uniform(25, 90), "Break"
                self._work_seconds = 0.0
                self._next_long_break = random.uniform(240, 540) / level
            elif boundary == "paragraph" and random.random() < min(0.9, 0.55 * level):
                dur, label = random.uniform(4, 15), "Paragraph pause"
            elif boundary == "sentence" and random.random() < min(0.6, 0.12 * level):
                dur, label = random.uniform(1.5, 5), None
            else:
                return True

            ok = self._break_sleep(dur, label)
            self._work_mark = time.perf_counter()
            if ok:
                self.root.after(0, self._set_status, "TYPING...", "#2f855a")
            return ok

        def _break_sleep(self, duration, label):
            end = time.perf_counter() + duration
            while True:
                left = end - time.perf_counter()
                if left <= 0:
                    return True
                if label:
                    self.root.after(0, self._set_status, f"{label.upper()} - resumes in {int(left) + 1}s", "#805ad5")
                if not self._interruptible_sleep(min(1.0, left)):
                    return False

        # ---------- Saved session (resume after closing the app) ----------
        def _save_session(self):
            key = self._script_key
            if not key or not (0 < self.current_index < len(self._script)):
                return
            data = {
                "draft": key[0], "final": key[1], "revise_pct": key[2],
                "index": self.current_index, "total": len(self._script),
                "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            with self._save_lock:
                try:
                    tmp = SESSION_PATH + ".tmp"
                    with open(tmp, "w", encoding="utf-8") as f:
                        json.dump(data, f)
                    os.replace(tmp, SESSION_PATH)
                    self._last_saved_index = self.current_index
                except OSError:
                    pass

        def _clear_session(self):
            self._last_saved_index = -1
            try:
                os.remove(SESSION_PATH)
            except OSError:
                pass

        def _restore_session(self):
            try:
                with open(SESSION_PATH, encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, ValueError):
                return
            self.draft_box.insert("1.0", data.get("draft", ""))
            self.input_box.insert("1.0", data.get("final", ""))
            self.revise_pct.set(int(data.get("revise_pct", 100)))
            script, _ = self._get_script()
            idx = int(data.get("index", 0))
            if 0 < idx < len(script):
                self.current_index = idx
                self._last_saved_index = idx
                self._update_progress_ui(len(script))
                self._set_status(
                    "RESUMABLE - put the cursor at the END of your text in the Doc, then press the hotkey",
                    "#d69e2e",
                )

        def _interruptible_sleep(self, duration):
            end_time = time.perf_counter() + duration
            while time.perf_counter() < end_time:
                if not self.is_typing.is_set():
                    return False
                time.sleep(min(0.02, max(0.0, end_time - time.perf_counter())))
            return self.is_typing.is_set()

        def _send_char(self, ch, dwell):
            if ch == "\n":
                self.kb_sender.tap_vk(VK_RETURN, dwell)
            elif ch == "\t":
                self.kb_sender.tap_vk(VK_TAB, dwell)
            else:
                self.kb_sender.tap_char(ch, dwell)

        def _update_progress_ui(self, total_len):
            pct = (self.current_index / total_len * 100.0) if total_len > 0 else 0.0
            self.progress_var.set(pct)
            self.progress_label.config(
                text=f"{self.current_index} / {total_len} keystrokes ({pct:.0f}%)"
            )

        def _set_status(self, text, bg_color):
            self.status_label.config(text=f"STATUS: {text}", bg=bg_color)

        def _on_close(self):
            self.is_typing.clear()
            self._save_session()
            self.ollama.stop()
            if self.hotkey_listener is not None:
                try:
                    self.hotkey_listener.stop()
                except Exception:
                    pass
            self.root.destroy()


if __name__ == "__main__":
    print("Starting UI...", flush=True)
    app_root = tk.Tk()
    NaturalTyperApp(app_root)
    print("Window active.", flush=True)
    app_root.mainloop()