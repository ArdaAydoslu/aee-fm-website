
import hmac
import secrets
import time
import os
import re
from functools import wraps

from flask import abort, current_app, g, redirect, request, session, url_for

IMAGE_MAX_BYTES = 5 * 1024 * 1024


def csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_urlsafe(32)
    return session["_csrf"]


def check_csrf():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        sent = request.form.get("_csrf") or request.headers.get("X-CSRF-Token") or ""
        expected = session.get("_csrf", "")
        if not sent or not expected or not hmac.compare_digest(sent, expected):
            abort(400, "Invalid or missing security token. Reload the page and try again.")


def login_required(view):
    @wraps(view)
    def wrapped(*a, **kw):
        if g.user is None:
            return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
        return view(*a, **kw)
    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*a, **kw):
        if g.user is None:
            return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
        if g.user["role"] != "admin":
            abort(403)
        return view(*a, **kw)
    return wrapped


def safe_next(target):
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return url_for("public.feed")


class RateLimiter:
    def __init__(self):
        self.hits = {}

    def _recent(self, key, window):
        now = time.time()
        items = [t for t in self.hits.get(key, []) if now - t < window]
        self.hits[key] = items
        return items

    def blocked(self, key, limit, window):
        if not current_app.config.get("RATELIMIT_ENABLED", True):
            return False
        return len(self._recent(key, window)) >= limit

    def hit(self, key, window):
        self._recent(key, window).append(time.time())

    def reset(self, key):
        self.hits.pop(key, None)


limiter = RateLimiter()


def apply_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    resp.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; img-src 'self' data: https://a.espncdn.com; connect-src 'self'; style-src 'self'; script-src 'self'; "
        "frame-ancestors 'none'; form-action 'self'; base-uri 'self'",
    )
    if request.endpoint and not request.endpoint.endswith("media") and (g.get("user") is not None):
        resp.headers.setdefault("Cache-Control", "no-store")
    return resp


class UploadError(ValueError):
    pass


def sniff_image(head):
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return None


MEDIA_RE = re.compile(
    r"^(posts|avatars|crests|transfers)/[0-9a-f]{32}\.(png|jpg|gif|webp)$"
)


def save_image(file_storage, subdir):
    from .db import get_db

    if subdir not in ("posts", "avatars", "crests", "transfers"):
        raise UploadError("Invalid image directory.")

    data = file_storage.read(IMAGE_MAX_BYTES + 1)

    if not data:
        raise UploadError("The uploaded file is empty.")

    if len(data) > IMAGE_MAX_BYTES:
        raise UploadError("Image is too large (max 5 MB).")

    ext = sniff_image(data[:16])

    if not ext:
        raise UploadError("Only PNG, JPEG, GIF or WebP images are allowed.")

    name = f"{secrets.token_hex(16)}.{ext}"
    path = f"{subdir}/{name}"

    if current_app.config["DATABASE"].startswith(
        ("postgresql://", "postgres://")
    ):
        db = get_db()
        db.execute(
            "INSERT INTO media_files (name, content) VALUES (?, ?)",
            (path, data)
        )
        db.commit()

    else:
        folder = os.path.join(
            current_app.config["UPLOAD_DIR"], subdir
        )
        os.makedirs(folder, exist_ok=True)

        with open(os.path.join(folder, name), "wb") as fh:
            fh.write(data)

    return path


def valid_media_path(path):
    from .db import get_db

    if not path or not MEDIA_RE.fullmatch(path):
        return False

    if current_app.config["DATABASE"].startswith(
        ("postgresql://", "postgres://")
    ):
        row = get_db().execute(
            "SELECT 1 FROM media_files WHERE name = ?",
            (path,)
        ).fetchone()

        if row is not None:
            return True

    return os.path.exists(
        os.path.join(current_app.config["UPLOAD_DIR"], path)
    )
