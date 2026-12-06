import re
from datetime import datetime

SOURCES = ("manual_admin", "fm_export", "simulated")
RESERVED = {"aeesports", "aeesport", "aee", "admin", "administrator", "official", "support", "moderator", "staff", "system"}
USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,20}$")
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")


class ValidationError(ValueError):
    pass


def audit(db, actor_id, action, entity, entity_id=None, detail=""):
    db.execute("INSERT INTO activity_log (actor_id, action, entity, entity_id, detail) VALUES (?,?,?,?,?)",
               (actor_id, action, entity, entity_id, detail[:500]))


def parse_date(value, label="Date"):
    try:
        return datetime.strptime((value or "").strip(), "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError:
        raise ValidationError(f"{label} must be a valid date (YYYY-MM-DD).")


def parse_score(value, label="Score"):
    value = (value or "").strip()
    if not value.isdigit() or len(value) > 2:
        raise ValidationError(f"{label} must be a whole number between 0 and 99.")
    return int(value)


def parse_int(value, label):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        raise ValidationError(f"{label} is invalid.")


def clean_text(value, label, max_len, required=True):
    value = (value or "").replace("\r\n", "\n").strip()
    if required and not value:
        raise ValidationError(f"{label} is required.")
    if len(value) > max_len:
        raise ValidationError(f"{label} must be at most {max_len} characters.")
    if "\x00" in value:
        raise ValidationError(f"{label} contains invalid characters.")
    return value


def normalise_username(name):
    return re.sub(r"[^a-z0-9]", "", name.lower())


def username_problem(name):
    if not USERNAME_RE.match(name or ""):
        return "Username must be 3–20 characters: letters, numbers and underscores."
    n = normalise_username(name)
    if n in RESERVED or n.startswith("aeesport"):
        return "This username is reserved."
    return None


def parse_fee(value):
    """Blank -> None (not available). Accepts 85, 85m, 85.5m, 500k, 85000000, 0/free."""
    v = (value or "").strip().lower().replace(",", "").replace("€", "").replace(" ", "")
    if v == "":
        return None
    if v in ("free", "0"):
        return 0
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(m|k)?", v)
    if not m:
        raise ValidationError("Transfer fee must look like 85, 85.5m, 500k or a full amount in euros. Leave blank if unknown.")
    num, unit = float(m.group(1)), m.group(2)
    if unit == "m":
        return int(round(num * 1_000_000))
    if unit == "k":
        return int(round(num * 1_000))
    # bare number: values below 1000 are read as millions (FM style "85"), else full euros
    return int(round(num * 1_000_000)) if num < 1000 else int(num)


def fmt_fee(amount, kind="permanent"):
    if amount is None:
        return "Undisclosed" if kind == "permanent" else "Not available"
    if amount == 0:
        return "Free transfer" if kind == "permanent" else "Loan (no fee)"
    if amount >= 1_000_000:
        s = f"{amount / 1_000_000:.2f}".rstrip("0").rstrip(".")
        s = f"€{s}m"
    elif amount >= 1000:
        s = f"€{amount // 1000}k"
    else:
        s = f"€{amount}"
    return s + (" (loan fee)" if kind == "loan" else "")
