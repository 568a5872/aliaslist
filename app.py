#!/usr/bin/env python3
"""aliaslist: サービスごとに使い分けているメールアドレスを管理する小さなWebアプリ。

データはYAMLファイル1つに保存する。外部依存はPyYAMLのみ。
"""

from __future__ import annotations

import json
import os
import re
import threading
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import yaml

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
DATA_FILE = Path(os.environ.get("DATA_FILE", "/data/data.yaml"))
PORT = int(os.environ.get("PORT", "8080"))
DEFAULT_DOMAIN = os.environ.get("EMAIL_DOMAIN", "example.com").strip().lower()

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DOMAIN_RE = re.compile(
    r"^(?=.{1,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$"
)

def normalize_base_path(value: str) -> str:
    """BASE_PATH を正規化する。空文字はルート配下を意味する。"""
    path = value.strip()
    if path in ("", "/"):
        return ""
    if not path.startswith("/"):
        path = "/" + path
    path = path.rstrip("/")
    segments = path.split("/")[1:]
    if not re.fullmatch(r"/[A-Za-z0-9._~-]+(/[A-Za-z0-9._~-]+)*", path) or any(
        seg in (".", "..") for seg in segments
    ):
        raise ValueError(f"BASE_PATH の形式が不正です: {value}")
    return path


# リバースプロキシのサブパス配下に置く場合の接頭辞（例: /aliaslist）
BASE_PATH = normalize_base_path(os.environ.get("BASE_PATH", ""))

STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}


class ValidationError(ValueError):
    pass


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def validate_domain(value: object) -> str:
    if not isinstance(value, str):
        raise ValidationError("ドメインが不正です")
    domain = value.strip().lower().lstrip("@")
    if not DOMAIN_RE.match(domain):
        raise ValidationError(f"ドメインの形式が不正です: {value}")
    return domain


def validate_entry(payload: dict) -> dict:
    service = str(payload.get("service", "")).strip()
    email = str(payload.get("email", "")).strip()
    memo = str(payload.get("memo", "")).strip()
    if not service:
        raise ValidationError("サービス名は必須です")
    if len(service) > 100:
        raise ValidationError("サービス名は100文字以内にしてください")
    if not email or len(email) > 254 or not EMAIL_RE.match(email):
        raise ValidationError(f"メールアドレスの形式が不正です: {email}")
    if len(email.split("@", 1)[0]) > 64:
        raise ValidationError("メールアドレスのローカル部が長すぎます")
    if len(memo) > 2000:
        raise ValidationError("メモは2000文字以内にしてください")
    return {"service": service, "email": email, "memo": memo}


class Store:
    """YAMLファイルへの読み書き。書き込みは一時ファイル経由で原子的に行う。"""

    def __init__(self, path: Path, domain: str = DEFAULT_DOMAIN):
        self.path = path
        self.domain = validate_domain(domain)
        self.lock = threading.Lock()
        self.data = self._load()

    def _load(self) -> dict:
        if not self.path.exists():
            data = {"entries": []}
            self._save(data)
            return data
        with self.path.open(encoding="utf-8") as f:
            data = yaml.safe_load(f)
        if data is None:
            data = {}
        if not isinstance(data, dict):
            raise RuntimeError(f"{self.path} の形式が不正です（マッピングではありません）")
        data.pop("settings", None)
        entries = data.setdefault("entries", [])
        if not isinstance(entries, list):
            raise RuntimeError(f"{self.path} の entries が不正です")
        for entry in entries:
            if not isinstance(entry, dict):
                raise RuntimeError(f"{self.path} の entries に不正な要素があります")
            entry.setdefault("id", str(uuid.uuid4()))
            entry.setdefault("service", "")
            entry.setdefault("email", "")
            entry.setdefault("memo", "")
            entry.setdefault("created_at", now_iso())
            entry.setdefault("updated_at", entry["created_at"])
            entry.pop("deleted_at", None)
        return data


    def _save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            yaml.safe_dump(
                data,
                f,
                allow_unicode=True,
                sort_keys=False,
                default_flow_style=False,
            )
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)

    def save(self) -> None:
        self._save(self.data)


    def suggest_email(self) -> str:
        with self.lock:
            existing = {e["email"].lower() for e in self.data["entries"]}
            while True:
                candidate = f"{uuid.uuid4()}@{self.domain}"
                if candidate.lower() not in existing:
                    return candidate

    def list_entries(self, query: str = "") -> list[dict]:
        with self.lock:
            entries = [dict(e) for e in self.data["entries"]]
        entries.sort(key=lambda e: e.get("updated_at", ""), reverse=True)
        if query:
            q = query.lower()
            entries = [
                e
                for e in entries
                if q in e["service"].lower()
                or q in e["email"].lower()
                or q in e["memo"].lower()
            ]
        return entries

    def _check_duplicate(self, email: str, exclude_id: str | None = None) -> None:
        for entry in self.data["entries"]:
            if entry["id"] != exclude_id and entry["email"].lower() == email.lower():
                raise ValidationError(
                    f"このメールアドレスは既に登録されています: {entry['service']}"
                )

    def create_entry(self, payload: dict) -> dict:
        fields = validate_entry(payload)
        with self.lock:
            self._check_duplicate(fields["email"])
            entry = {
                "id": str(uuid.uuid4()),
                **fields,
                "created_at": now_iso(),
                "updated_at": now_iso(),
            }
            self.data["entries"].append(entry)
            self.save()
            return dict(entry)

    def update_entry(self, entry_id: str, payload: dict) -> dict | None:
        fields = validate_entry(payload)
        with self.lock:
            for entry in self.data["entries"]:
                if entry["id"] == entry_id:
                    self._check_duplicate(fields["email"], exclude_id=entry_id)
                    entry.update(fields)
                    entry["updated_at"] = now_iso()
                    self.save()
                    return dict(entry)
        return None

    def delete_entry(self, entry_id: str) -> dict | None:
        with self.lock:
            for entry in self.data["entries"]:
                if entry["id"] == entry_id:
                    self.data["entries"].remove(entry)
                    self.save()
                    return dict(entry)
        return None


store = Store(DATA_FILE)


class Handler(BaseHTTPRequestHandler):
    server_version = "aliaslist/1.0"

    def log_message(self, fmt: str, *args: object) -> None:
        print(f"{self.address_string()} {fmt % args}", flush=True)

    # --- helpers ---------------------------------------------------------
    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data:; connect-src 'self'",
        )
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, obj: object) -> None:
        self._send(
            status,
            json.dumps(obj, ensure_ascii=False).encode("utf-8"),
            "application/json; charset=utf-8",
        )

    def _error(self, status: int, message: str) -> None:
        self._json(status, {"error": message})

    def _read_json(self) -> dict:
        content_type = self.headers.get("Content-Type", "")
        if "application/json" not in content_type:
            raise ValidationError("Content-Type は application/json が必要です")
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > 64 * 1024:
            raise ValidationError("リクエストボディのサイズが不正です")
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValidationError("JSONの解析に失敗しました") from exc
        if not isinstance(payload, dict):
            raise ValidationError("JSONオブジェクトが必要です")
        return payload

    # --- routes ----------------------------------------------------------
    def _route_path(self) -> str | None:
        """BASE_PATH を取り除いたパスを返す。範囲外なら応答済みで None。"""
        raw = urlparse(self.path).path
        if not BASE_PATH or raw == "/healthz":
            return raw
        if raw == BASE_PATH:
            if self.command == "GET":
                self.send_response(308)
                self.send_header("Location", BASE_PATH + "/")
                self.send_header("Content-Length", "0")
                self.end_headers()
            else:
                self._error(404, "not found")
            return None
        if raw.startswith(BASE_PATH + "/"):
            return raw[len(BASE_PATH):]
        self._error(404, "not found")
        return None

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = self._route_path()
        if path is None:
            return
        if path == "/healthz":
            self._json(200, {"status": "ok"})
            return
        if path in STATIC_FILES:
            filename, content_type = STATIC_FILES[path]
            file_path = STATIC_DIR / filename
            if not file_path.exists():
                self._error(404, "not found")
                return
            self._send(200, file_path.read_bytes(), content_type)
        elif path == "/api/entries":
            query = parse_qs(parsed.query).get("q", [""])[0]
            self._json(
                200,
                {"domain": store.domain, "entries": store.list_entries(query)},
            )
        elif path == "/api/suggestion":
            self._json(200, {"email": store.suggest_email(), "domain": store.domain})
        else:
            self._error(404, "not found")

    def do_POST(self) -> None:
        path = self._route_path()
        if path is None:
            return
        try:
            if path == "/api/entries":
                entry = store.create_entry(self._read_json())
                self._json(201, entry)
            else:
                self._error(404, "not found")
        except ValidationError as exc:
            self._error(400, str(exc))

    def do_PUT(self) -> None:
        path = self._route_path()
        if path is None:
            return
        try:
            if path.startswith("/api/entries/"):
                entry_id = path.removeprefix("/api/entries/")
                entry = store.update_entry(entry_id, self._read_json())
                if entry is None:
                    self._error(404, "対象が見つかりません")
                else:
                    self._json(200, entry)
            else:
                self._error(404, "not found")
        except ValidationError as exc:
            self._error(400, str(exc))

    def do_DELETE(self) -> None:
        path = self._route_path()
        if path is None:
            return
        if path.startswith("/api/entries/"):
            entry_id = path.removeprefix("/api/entries/")
            entry = store.delete_entry(entry_id)
            if entry is not None:
                self._json(200, {"deleted": entry_id, "entry": entry})
            else:
                self._error(404, "対象が見つかりません")
        else:
            self._error(404, "not found")


def main() -> None:
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"aliaslist listening on :{PORT}{BASE_PATH}/, data={DATA_FILE}, domain={store.domain}",
          flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
