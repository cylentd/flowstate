"""What may be published, and under which name. No network here."""
from fnmatch import fnmatch
from html.parser import HTMLParser
import re
from urllib.parse import unquote, urljoin, urlsplit

MAX_BYTES = 100 * 1000 * 1000  # Vercel Hobby: 100 MB of static files per deployment (vercel.com/docs/limits)
MAX_FILES = 15_000  # Vercel: source files per deployment (same page)
BYTES_PER_MB = 1000 * 1000
LABEL = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")  # one DNS label, RFC 1035
RESERVED = {"www"}
KEY = re.compile(r"[!-~]+")  # one run of printable ASCII
SECRET_NAMES = (".env*", "*.pem", "*.key", "*.p12", "id_rsa*", "id_ed25519*", ".npmrc", ".git",
                "*credentials*.json", "*secret*.json", "service-account*.json", "*.keystore", "*.jks")
SOURCE_NAMES = {"package.json", "node_modules"}
LOADED_TAGS = {"script", "img", "iframe", "audio", "video", "source", "embed"}
LOADED_RELS = {"stylesheet", "modulepreload"}


class Stop(Exception):
    """A reason not to go on, worded for the person launching."""


def host_for(name, domain):
    if not LABEL.fullmatch(name) or name in RESERVED:
        raise Stop(f"'{name}' cannot be the name: use lowercase letters, digits and dashes (not www)")
    return f"{name}.{domain}"


def game_files(folder):
    """The files to publish, as {path from the folder: Path}, once the folder passes every check."""
    linked = next((path for path in folder.rglob("*") if path.is_symlink()), None)
    if linked:
        raise Stop(f"{linked} is a link, and could publish something from outside the folder: use a real file")
    files = {path.relative_to(folder).as_posix(): path for path in folder.rglob("*") if path.is_file()}
    if "index.html" not in files:
        raise Stop(f"no index.html in {folder}: pass the folder the build wrote")
    for name in files:
        _refuse_name(name)
    size = sum(path.stat().st_size for path in files.values())
    if size > MAX_BYTES:
        raise Stop(f"{size / BYTES_PER_MB:.0f} MB is over the {MAX_BYTES // BYTES_PER_MB} MB limit of Vercel's free plan")
    if len(files) > MAX_FILES:
        raise Stop(f"{len(files)} files is over Vercel's limit of {MAX_FILES}")
    missing = missing_references(files["index.html"].read_text(encoding="utf-8", errors="replace"), files)
    if missing:
        raise Stop(f"index.html loads files that are not in the folder (capitals count online): {', '.join(missing)}")
    return files


def _refuse_name(name):
    parts = name.split("/")
    if any(fnmatch(part.lower(), pattern) for part in parts for pattern in SECRET_NAMES):
        raise Stop(f"{name} may hold a secret, and everything in the folder becomes public")
    if parts[0] in SOURCE_NAMES:
        raise Stop(f"{name} means this is the source: pass the built folder (often dist)")
    if parts[0] == "api" or name.startswith("middleware."):
        raise Stop(f"{name} looks like server code: this skill only publishes static games")


class _Loads(HTMLParser):
    """The addresses a page's own tags load: scripts, media, frames and styles. Text inside scripts is not a tag."""

    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        styles = tag == "link" and (values.get("rel") or "").lower() in LOADED_RELS
        link = values.get("href" if styles else "src") if styles or tag in LOADED_TAGS else None
        if link:
            self.links.append(link)


def own_references(page):
    """The page's references to its own folder, as paths from the folder."""
    reader = _Loads()
    reader.feed(page)
    parts = [urlsplit(link) for link in reader.links]
    return [unquote(urljoin("/", part.path)).lstrip("/") for part in parts
            if part.path and not part.scheme and not part.netloc]


def missing_references(page, files):
    """What the page loads that is not there by exact name. A folder counts when it has an index.html."""
    return [path for path in own_references(page) if not _file_for(path, files)]


def loaded_files(page, files):
    found = [_file_for(path, files) for path in own_references(page)]
    return [path for path in found if path]


def _file_for(path, files):
    front = f"{path.rstrip('/')}/index.html".lstrip("/")
    return path if path in files else front if front in files else None


def cname_target(config):
    choices = sorted(config.get("recommendedCNAME") or [], key=lambda choice: choice["rank"])
    if not choices:
        raise Stop("Vercel gave no CNAME target for this address: look at the project's Domains page")
    return choices[0]["value"].rstrip(".")


def refuse_proxied(records, host):
    if any(record.get("proxied") for record in records):
        raise Stop(f"{host} is behind Cloudflare's proxy, which breaks Vercel's certificate: "
                   "switch the record to DNS only (grey cloud)")


def needs_record(records, host, target):
    """False when the right record exists. A record pointing anywhere else is somebody's: stop."""
    for record in records:
        if record["type"] != "CNAME" or record["content"].rstrip(".").lower() != target.lower():
            raise Stop(f"{host} already points to {record['content']} ({record['type']}): "
                       "pick another name")
    return not records


def clean_key(raw, name):
    """The key in a file's bytes. Never repeats what it read, since that may be most of a key."""
    key = raw.decode("utf-8-sig", errors="replace").strip()
    if not KEY.fullmatch(key):
        raise Stop(f"{name} does not hold one key: it must be a single line of plain characters")
    return key


def others_served(hosts, host):
    """The project's real addresses besides this one. Every project also has free vercel.app ones."""
    return sorted(name for name in hosts if name != host and not name.endswith(".vercel.app"))
