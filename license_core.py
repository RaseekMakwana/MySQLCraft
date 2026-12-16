r"""Product key creation and checking.

Key format:   DBCL-2026-A8F2-K9P4-X7M2
              |    |    \____________/
              |    |     12 characters = 60 bits:
              |    |       9 bits  day of the year the key expires (1-366)
              |    |      16 bits  random number (makes every key different)
              |    |      35 bits  HMAC-SHA256 signature over all of the above
              |    expiry year
              fixed prefix
The software works up to and including the expiry date, then reports
'expired'. Optionally a key can be tied to a customer name: it then only
works with that exact name (case and extra spaces are ignored).

Keep SECRET private and never change it after you have issued keys
(changing it invalidates every key already sold).
"""
import datetime as dt
import hashlib
import hmac
import json
import os
import re
import secrets

SECRET = bytes.fromhex("34c61845eb15a9e661dff8514eb5611c98c64ece33ef85a04a14428c6ecfac6e")
APP_NAME = "MySQLCraft"
# Internal product code: part of every key. Never change it, or issued keys stop working.
PRODUCT = b"DBCL-MySQLQueryTool-v2"
PREFIX = "DBCL"
ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford base32: no I, L, O, U
_LOOKALIKE = str.maketrans({"O": "0", "I": "1", "L": "1", "U": "V"})
MIN_YEAR, MAX_YEAR = 2020, 2199

# Data folder: %APPDATA%\MySQLCraftTool (connections.json, license.json, settings.json).
_APPDATA = os.environ.get("APPDATA", os.path.expanduser("~"))
APP_DIR = os.path.join(_APPDATA, "MySQLCraftTool")
# folders of older versions, newest first: their data moves into APP_DIR
OLD_APP_DIRS = [os.path.join(_APPDATA, "SQLCraftTool"),       # versions 55 - 64
                os.path.join(_APPDATA, "MySQLQueryTool")]   # before version 55
LICENSE_FILE = os.path.join(APP_DIR, "license.json")


def migrate_app_dir():
    """Move the data of older versions into MySQLCraftTool (once).
    The newest old folder is renamed; older ones only fill in files that are missing.
    Saved passwords stay readable: they are protected per Windows user, not per folder."""
    import shutil
    for old in OLD_APP_DIRS:
        if not os.path.isdir(old):
            continue
        if not os.path.exists(APP_DIR):
            try:
                os.replace(old, APP_DIR)  # rename the whole folder
                continue
            except OSError:
                pass  # e.g. a file is in use: copy instead
        try:
            os.makedirs(APP_DIR, exist_ok=True)
            for name in os.listdir(old):
                src, dst = os.path.join(old, name), os.path.join(APP_DIR, name)
                if os.path.isfile(src) and not os.path.exists(dst):
                    shutil.copy2(src, dst)  # never overwrite newer data
        except OSError:
            pass


migrate_app_dir()


def normalize_name(name):
    return " ".join((name or "").split()).casefold()


def _mac(year, doy, nonce, name):
    msg = b"|".join([PRODUCT, str(year).encode(), str(doy).encode(), str(nonce).encode(),
                     normalize_name(name).encode("utf-8")])
    return int.from_bytes(hmac.new(SECRET, msg, hashlib.sha256).digest()[:5], "big") >> 5  # 35 bits


def _encode(value, length):
    out = []
    for _ in range(length):
        out.append(ALPHABET[value & 31])
        value >>= 5
    return "".join(reversed(out))


def _decode(text):
    value = 0
    for ch in text:
        i = ALPHABET.find(ch)
        if i < 0:
            raise ValueError(ch)
        value = (value << 5) | i
    return value


def format_key(raw):
    """Uppercase, drop separators and group as DBCL-YYYY-XXXX-XXXX-XXXX."""
    s = re.sub(r"[^A-Z0-9]", "", (raw or "").upper())
    return "-".join(s[i:i + 4] for i in range(0, len(s), 4))


def make_key(expires, name="", exclude=()):
    """Key valid up to and including date `expires`; optionally only for `name`.
    `exclude`: keys already issued - a different key is generated if one matches."""
    if not MIN_YEAR <= expires.year <= MAX_YEAR:
        raise ValueError(f"Expiry year must be between {MIN_YEAR} and {MAX_YEAR}")
    doy = expires.timetuple().tm_yday                # 1..366  (9 bits)
    used = {format_key(k) for k in exclude}
    for _ in range(1000):
        nonce = secrets.randbelow(1 << 16)           # 16 bits
        mac = _mac(expires.year, doy, nonce, name)   # 35 bits
        body = _encode((doy << 51) | (nonce << 35) | mac, 12)
        key = f"{PREFIX}-{expires.year}-{body[0:4]}-{body[4:8]}-{body[8:12]}"
        if key not in used:
            return key
    raise ValueError("Could not find an unused key for this date")


def check_key(name, key, today=None):
    """Return (status, expiry_date). status: 'valid', 'expired' or 'invalid'."""
    today = today or dt.date.today()
    s = re.sub(r"[^A-Z0-9]", "", (key or "").upper())
    if len(s) != 20 or not s.startswith(PREFIX) or not s[4:8].isdigit():
        return "invalid", None
    year = int(s[4:8])
    try:
        value = _decode(s[8:].translate(_LOOKALIKE))
    except ValueError:
        return "invalid", None
    doy, nonce, mac = value >> 51, (value >> 35) & 0xFFFF, value & ((1 << 35) - 1)
    if not MIN_YEAR <= year <= MAX_YEAR or not 1 <= doy <= 366:
        return "invalid", None
    # a key made with a customer name, or one made without a name
    if not any(hmac.compare_digest(mac.to_bytes(5, "big"),
                                   _mac(year, doy, nonce, n).to_bytes(5, "big"))
               for n in ({name, ""} if normalize_name(name) else {""})):
        return "invalid", None
    try:
        expires = dt.date(year, 1, 1) + dt.timedelta(days=doy - 1)
    except OverflowError:
        return "invalid", None
    if expires.year != year:  # day 366 in a non-leap year
        return "invalid", None
    return ("valid" if today <= expires else "expired"), expires


# ---------------- saved registration ----------------
def load_license():
    try:
        with open(LICENSE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_license(name, key):
    os.makedirs(APP_DIR, exist_ok=True)
    data = load_license()
    data.update({"name": " ".join(name.split()), "key": format_key(key)})
    with open(LICENSE_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def current_status():
    """(status, name, expiry). status: valid / expired / invalid / unregistered / clock.
    'clock' means the PC date was moved back to before the last time the app ran."""
    data = load_license()
    today = dt.date.today()
    # remember the latest date seen, to catch the clock being set back
    last = data.get("last_seen")
    try:
        last_date = dt.date.fromisoformat(last) if last else None
    except ValueError:
        last_date = None
    if not last_date or today > last_date:
        data["last_seen"] = today.isoformat()
        try:
            os.makedirs(APP_DIR, exist_ok=True)
            with open(LICENSE_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except OSError:
            pass
    if not data.get("key"):
        return "unregistered", None, None
    status, expires = check_key(data.get("name", ""), data["key"])
    if status == "valid" and last_date and today < last_date - dt.timedelta(days=1):
        return "clock", data.get("name"), expires
    return status, data.get("name"), expires
