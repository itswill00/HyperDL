#!/usr/bin/env python3

import os
import sys
import re
import json
import time
import base64
import hashlib
import subprocess
import shutil
import threading
import socket
import signal
import html as pyhtml
import urllib.request
import urllib.parse
import urllib.error
import http.cookiejar

socket.setdefaulttimeout(15)

STATUS_FILE = "/data/local/tmp/hyperdl_status.json"
PID_FILE = "/data/local/tmp/hyperdl.pid"
PROBE_FILE = "/data/local/tmp/hyperdl_probe.json"
PROBE_PID = "/data/local/tmp/hyperdl_probe.pid"
CACHE_DIR = "/data/adb/hyperdl/cache"
# yt-dlp keeps its own cache (signatures, player scripts, extractor data) under
# this dir so a resolution probe warms the download that follows it. Runs as
# root leave HOME unset, so without an explicit dir yt-dlp caches nothing and
# the same video is extracted twice.
YTDLP_CACHE_DIR = os.path.join(CACHE_DIR, "ytdlp")
# Stream URLs carry short-lived signatures, so a cached resolution list is only
# useful for picking a format. The signed URL itself is always re-resolved at
# download time, which is what keeps the HTTP 416 fix intact.
PROBE_CACHE_TTL = 6 * 60 * 60
CONF_DIR = "/data/adb/hyperdl"
ACTIVE_TASK_FILE = "/data/adb/hyperdl/active_task.json"
DEFAULT_OUTDIR = "/storage/emulated/0/Download/HyperDL"
COOKIES_PATH = "/data/adb/hyperdl/cookies.txt"
UPDATE_METADATA_URL = "https://raw.githubusercontent.com/itswill00/HyperDL/main/update.json"

CURRENT_URL = ""
CURRENT_FMT = "video"
CURRENT_FORMAT_ID = ""
CURRENT_HEIGHT = ""

_last_status = {
    "percent": 0,
    "downloaded": "",
    "total": "",
    "title": ""
}

def handle_sigterm(signum, frame):
    try:
        update_status("paused", title=_last_status.get("title") or "Download paused")
    except Exception:
        pass
    sys.exit(0)

try:
    signal.signal(signal.SIGTERM, handle_sigterm)
    signal.signal(signal.SIGINT, handle_sigterm)
except Exception:
    pass

def get_effective_outdir(preferred=DEFAULT_OUTDIR):
    # Work profiles and secondary users do not own /storage/emulated/0, so
    # probe each candidate for a real write instead of assuming user 0.
    candidates = [
        preferred,
        "/storage/emulated/0/Download/HyperDL",
        "/data/media/0/Download/HyperDL",
        "/sdcard/Download/HyperDL"
    ]
    for c in candidates:
        if not c:
            continue
        try:
            os.makedirs(c, exist_ok=True)
            test_f = os.path.join(c, f".perm_test_{os.getpid()}")
            with open(test_f, "w") as f:
                f.write("ok")
            os.remove(test_f)
            return c
        except Exception:
            continue
    return preferred

def clean_media_url(raw_url):
    if not raw_url:
        return ""
    m = re.search(r'(?i)https?://[^\s<>"]+', raw_url)
    clean = (m.group(0) if m else raw_url.strip()).rstrip(".,;:!?)]}'\"")
    try:
        parsed = urllib.parse.urlparse(clean)
        if not parsed.query:
            return clean
        qs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
        host = (parsed.hostname or "").lower().rstrip(".")
        def _has(domain):
            return host == domain or host.endswith("." + domain)
        is_yt = _has("youtube.com") or _has("youtu.be")
        is_ig = _has("instagram.com") or _has("instagr.am")
        is_tt = _has("tiktok.com") or _has("douyin.com")
        is_x = _has("x.com") or _has("twitter.com")
        is_bili = _has("bilibili.com") or _has("b23.tv")

        new_qs = []
        for k, v in qs:
            kl = k.lower()
            if kl.startswith("utm_") or kl in ("ref", "ref_src"):
                continue
            if kl in ("si", "feature") and is_yt:
                continue
            if kl == "igsh" and is_ig:
                continue
            if kl in ("_t", "_r") and is_tt:
                continue
            if is_x and (kl == "s" or (kl == "t" and not is_yt)):
                continue
            if is_bili and kl in ("spm_id_from", "vd_source", "share_source",
                                  "share_medium", "share_plat", "from_spmid", "unique_k"):
                continue
            new_qs.append((k, v))

        new_query = urllib.parse.urlencode(new_qs)
        return urllib.parse.urlunparse((
            parsed.scheme,
            parsed.netloc,
            parsed.path,
            parsed.params,
            new_query,
            parsed.fragment
        ))
    except Exception:
        return clean

def check_storage_space(outdir, required_bytes=100 * 1024 * 1024):
    try:
        st = os.statvfs(outdir)
        free_bytes = st.f_bavail * st.f_frsize
        if free_bytes < required_bytes:
            free_mb = free_bytes // (1024 * 1024)
            return False, f"Low storage space: only {free_mb} MB available (< 100 MB free)"
        return True, ""
    except Exception:
        return True, ""


def _url_host(url):
    raw = (url or "").strip()
    if not raw:
        return ""
    if "://" not in raw:
        raw = "//" + raw
    try:
        return (urllib.parse.urlsplit(raw).hostname or "").lower().rstrip(".")
    except Exception:
        return ""


def _host_in(host, domains):
    return any(d == "*" or host == d or host.endswith("." + d) for d in domains)


VAULT_FLAG = "/data/adb/hyperdl/vault.enabled"
VAULT_CONF = "/data/adb/hyperdl/vault_domains.conf"


def load_vault_domains():
    """Return the vault domain allowlist, or [] when the vault is disabled.

    Both the extractor and the clipboard daemon read the same file, so this is
    the single place that decides whether a URL belongs in the private vault.
    The flag controls whether the vault is enabled. If the flag exists but the
    list is missing or unreadable, treat every host as private rather than
    leaking an adult page into the public gallery; toggling the vault in the
    UI recreates the default list.
    """
    if not os.path.exists(VAULT_FLAG):
        return []
    if not os.path.exists(VAULT_CONF):
        return ["*"]
    try:
        with open(VAULT_CONF, "r") as vf:
            domains = []
            for line in vf:
                d = line.strip().lower().lstrip(".")
                if d and not d.startswith("#"):
                    domains.append(d)
            return domains or ["*"]
    except Exception:
        return ["*"]


def url_is_vault(url, domains=None):
    domains = load_vault_domains() if domains is None else domains
    if not domains:
        return False
    host = _url_host(url)
    if not host:
        return False
    # Match the domain and real subdomains only. A substring test also sent
    # lookalikes such as "notpornhub.com" and URLs that merely mention a vault
    # domain in their query string into the private folder.
    return _host_in(host, domains)


def vault_stream_dir(base_outdir):
    """Create and return ``<outdir>/.vault/Stream`` with its .nomedia marker."""
    base_outdir = os.path.abspath(base_outdir)
    # Callers sometimes already hold the vault root itself. Treating that as
    # a public outdir used to create ``.vault/.vault/Stream``.
    if os.path.basename(base_outdir) == ".vault":
        vault_root = base_outdir
    else:
        vault_root = os.path.join(base_outdir, ".vault")
    target = os.path.join(vault_root, "Stream")
    os.makedirs(target, exist_ok=True)
    for d in (vault_root, target):
        try:
            os.chmod(d, 0o700)
        except Exception:
            pass
    nm = os.path.join(vault_root, ".nomedia")
    if not os.path.exists(nm):
        try:
            with open(nm, "w") as f:
                pass
        except Exception:
            pass
    try:
        os.chmod(nm, 0o644)
    except Exception:
        pass
    return target


def _is_inside_vault(path):
    return ".vault" in os.path.abspath(path).split(os.sep)


def _media_file_mode(path):
    return 0o600 if _is_inside_vault(path) else 0o644


def resolve_ytdlp_target(outdir, url, vault_hint=None):
    """Return ``(target_dir, is_vault)`` without nesting the vault twice.

    A resolver can fall back to yt-dlp after the caller already resolved the
    output path inside ``.vault/Stream``. Re-appending ``.vault/Stream`` there
    used to produce ``.vault/Stream/.vault/Stream`` and leak the layout.

    ``vault_hint`` lets the caller preserve the privacy decision made for the
    original page URL. Resolver fallbacks often hand us a CDN URL whose host is
    not in the vault list, and testing only that URL would send the file to the
    public folder.
    """
    outdir = os.path.abspath(outdir)
    if _is_inside_vault(outdir):
        if os.path.basename(outdir) == ".vault":
            return vault_stream_dir(outdir), True
        return outdir, True
    if vault_hint is None:
        vault_hint = url_is_vault(url)
    if vault_hint:
        return vault_stream_dir(outdir), True
    return outdir, False


def get_target_directory(base_outdir, info, url=""):
    if url_is_vault(url):
        return vault_stream_dir(base_outdir)

    platform = info.get("platform")
    if not platform:
        host = _url_host(url)
        if _host_in(host, ("instagram.com", "instagr.am")):
            platform = "Instagram"
        elif _host_in(host, ("tiktok.com", "douyin.com")):
            platform = "TikTok"
        elif _host_in(host, ("youtube.com", "youtu.be")):
            platform = "YouTube"
        elif _host_in(host, ("twitter.com", "x.com", "t.co")):
            platform = "Twitter"
        elif _host_in(host, ("facebook.com", "fb.watch", "fb.com")):
            platform = "Facebook"
        elif _host_in(host, ("pinterest.com", "pin.it")):
            platform = "Pinterest"
        elif _host_in(host, ("reddit.com", "redd.it")):
            platform = "Reddit"
        elif _host_in(host, ("threads.net", "threads.com")):
            platform = "Threads"
        elif _host_in(host, ("bilibili.com", "b23.tv")):
            platform = "Bilibili"
        elif _host_in(host, ("streamable.com",)):
            platform = "Streamable"
        elif _host_in(host, ("bsky.app",)):
            platform = "Bluesky"
        elif _host_in(host, ("tube8.com",)):
            platform = "Tube8"
        elif _host_in(host, ("beeg.com",)):
            platform = "Beeg"
        elif _host_in(host, ("japaneseporn.xxx",)):
            platform = "Japaneseporn"
        else:
            ext_key = str(info.get("extractor_key") or info.get("extractor") or "").strip()
            platform = ext_key if ext_key else "Media"

    # Extractor keys are normally safe, but never trust a metadata string as a
    # path component: sanitize it before it reaches os.path.join().
    platform = sanitize_filename(str(platform or "Media"))

    author = info.get("channel") or info.get("uploader") or info.get("uploader_id") or info.get("author") or info.get("creator")
    if not author:
        m_ig = re.search(r'instagram\.com/([^/?#]+)/(?:p|reel|reels)/', url or "")
        if m_ig and m_ig.group(1) not in ("p", "reel", "reels", "tv", "explore"):
            author = m_ig.group(1)
        m_tt = re.search(r'tiktok\.com/@([^/?#]+)', url or "")
        if m_tt:
            author = m_tt.group(1)
        m_x = re.search(r'(?:twitter|x)\.com/([^/?#]+)/status', url or "")
        if m_x:
            author = m_x.group(1)
        m_bsky = re.search(r'bsky\.app/profile/([^/?#]+)', url or "")
        if m_bsky:
            author = m_bsky.group(1)
        m_th = re.search(r'threads\.(?:com|net)/@([^/?#]+)/post', url or "")
        if m_th:
            author = m_th.group(1)

    clean_author = sanitize_filename(str(author).strip().lstrip("@")) if author else ""
    if clean_author.lower() in ("unknown", "null", "none", ""):
        clean_author = ""

    if platform and clean_author:
        target = os.path.join(base_outdir, platform, clean_author)
    elif platform:
        target = os.path.join(base_outdir, platform)
    else:
        target = base_outdir

    try:
        os.makedirs(target, exist_ok=True)
        os.chmod(target, 0o755)
    except Exception:
        pass
    return target

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/127.0.0.0 Safari/537.36"

def expand_shortlink_fast(url, timeout=3.5):
    """
    Ultra-fast shortlink expansion using HTTP HEAD/Range 0-0.
    Avoids downloading megabytes of landing page HTML just to get target URL.
    """
    low = url.lower()
    parsed_src = urllib.parse.urlparse(url)
    src_host = (parsed_src.hostname or "").lower().rstrip(".")
    src_path = parsed_src.path or ""
    short_hosts = {
        "vt.tiktok.com", "vm.tiktok.com", "v.douyin.com",
        "fb.watch", "t.co", "pin.it", "redd.it",
        "b23.tv", "bili2233.cn", "bili22.cn", "bili23.cn",
        "bit.ly", "tinyurl.com", "is.gd",
    }
    # Never trigger on a substring: "t.co" is contained in "reddit.com".
    needs_expansion = _host_in(src_host, tuple(short_hosts))
    if not needs_expansion and _host_in(src_host, ("facebook.com",)) and "/share/" in src_path:
        needs_expansion = True
    if not needs_expansion and _host_in(src_host, ("reddit.com",)) and "/s/" in src_path:
        needs_expansion = True
    if not needs_expansion:
        return url

    class FastRedirectHandler(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, hdrs, newurl):
            if code in (301, 302, 303, 307, 308):
                return urllib.request.Request(newurl, headers=req.headers, method=req.get_method())
            return None

    nav_headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.5",
        "Referer": "https://www.facebook.com/",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "none",
        "Sec-Fetch-User": "?1",
        "Upgrade-Insecure-Requests": "1",
    }
    opener = urllib.request.build_opener(FastRedirectHandler)
    req = urllib.request.Request(url, method="HEAD", headers=nav_headers)
    res = url
    try:
        with opener.open(req, timeout=timeout) as r:
            res = r.geturl()
    except urllib.error.HTTPError as e:
        loc = e.headers.get("Location") or e.headers.get("location")
        if loc:
            if not loc.startswith("http"):
                loc = urllib.parse.urljoin(url, loc)
            res = loc
    except Exception:
        try:
            get_headers = dict(nav_headers)
            get_headers["Range"] = "bytes=0-0"
            req_get = urllib.request.Request(url, headers=get_headers)
            with urllib.request.urlopen(req_get, timeout=timeout) as r:
                res = r.geturl()
        except Exception:
            res = url

    try:
        res_parsed = urllib.parse.urlparse(res)
        res_path = (res_parsed.path or "").lower()
        if any(bad in res_path for bad in ("/login", "/accounts/login", "/register", "/prefs")):
            return url
    except Exception:
        pass

    # t.co answers browser-like clients with a 200 meta-refresh page instead
    # of a 301, so a HEAD/redirect pass alone never sees the destination.
    if "t.co" in low and "t.co" in res.lower():
        try:
            tco_req = urllib.request.Request(url, headers={"User-Agent": "curl/8.23.0", "Accept": "*/*"})
            with urllib.request.urlopen(tco_req, timeout=timeout) as r:
                final_u = r.geturl()
                if final_u and "t.co" not in final_u:
                    res = final_u
                else:
                    body = r.read(8192).decode("utf-8", errors="ignore")
                    meta = re.search(r'URL=(https?://[^"\'>\s]+)', body, re.I)
                    if meta:
                        res = pyhtml.unescape(meta.group(1)).replace("&amp;", "&")
        except Exception:
            pass

    if "tiktok.com" in res.lower() and "/video/" not in res.lower() and "/photo/" not in res.lower():
        return url
    if "instagram.com" in res.lower() and "/p/" not in res.lower() and "/reel/" not in res.lower() and "/tv/" not in res.lower():
        return url
    if "pinterest.com" in res.lower() and "/pin/" not in res.lower():
        return url
    return res

def humanize_error(e):
    if not e:
        return ""
    msg = str(e)
    low = msg.lower()
    if any(k in low for k in [
        "temporary failure in name resolution",
        "no address associated with hostname",
        "network is unreachable",
        "connection refused",
        "connection timed out",
        "timed out",
        "gaierror",
        "getaddrinfo failed",
        "connection reset",
        "remotedisconnected",
        "networkerror",
        "urlopen error"
    ]):
        return "No internet connection or network is unreachable. Please check your connection."
    if "certificate_verify_failed" in low or ("ssl" in low and "verify" in low):
        return "Network security error: SSL certificate verification failed. Check device date/time."
    if "http error 403" in low or "forbidden" in low:
        if has_cookies_for_current():
            return "Access denied by platform (HTTP 403). Session cookies may have expired, try refreshing them."
        return "Access denied by platform (HTTP 403). Public links work without cookies, but this one may need session cookies."
    if ("exceeded the rate-limit" in low or "rate-limit for accessing posts" in low
            or "redirected to the login page" in low or "please wait a few minutes" in low):
        suffix = ", or refresh your cookies." if has_cookies_for_current() else ", or add session cookies in the Cookies tab."
        return "Instagram rate-limited anonymous access. Wait a few minutes, then retry" + suffix
    if ("empty media response" in low or "require_login" in low or "login_required" in low
            or "http error 401" in low):
        host = (_url_host(CURRENT_URL) if CURRENT_URL else "") or ""
        if _host_in(host, ("instagram.com", "instagr.am")):
            return "Instagram now requires a logged-in session. Open the Cookies tab, add a valid cookies.txt, then retry."
        if _host_in(host, ("threads.net", "threads.com")):
            return "Threads now requires a logged-in session. Open the Cookies tab, add a valid cookies.txt, then retry."
        return "This platform requires a logged-in session. Open the Cookies tab, add a valid cookies.txt, then retry."
    if "unsupported url" in low:
        host = (_url_host(CURRENT_URL) if CURRENT_URL else "") or ""
        if _host_in(host, ("threads.net", "threads.com")):
            return "Threads posts need a logged-in session. Add cookies in the Cookies tab, then retry."
    if "ffmpeg" in low and ("not found" in low or "not installed" in low):
        return "FFmpeg postprocessing failed. Please verify module installation, reboot, then try again."
    if "ffprobe" in low and ("not found" in low or "not installed" in low):
        return "FFmpeg postprocessing failed. Please verify module installation, reboot, then try again."
    if "postprocessing" in low and ("ffmpeg" in low or "ffprobe" in low):
        return "FFmpeg postprocessing failed. Please verify module installation, reboot, then try again."
    if "http error 404" in low or "404 not found" in low or "404: not found" in low:
        return "Media not found (HTTP 404). Link may be expired or deleted."
    if "private video" in low or "login required" in low:
        if has_cookies_for_current():
            return "Content is private or the session expired. Try refreshing session cookies."
        return "Content is private or requires login. Public links work without cookies — for this one, adding session cookies may help."
    return msg

_last_notif_time = 0.0
_last_notif_pct = -1
_last_notif_milestone = -1

# Framework status-bar icons, valid on every Android OEM we ship to.
_NOTIF_ICON = {
    "resolving": "@android:drawable/stat_sys_download",
    "downloading": "@android:drawable/stat_sys_download",
    "paused": "@android:drawable/stat_sys_download",
    "completed": "@android:drawable/stat_sys_download_done",
    "error": "@android:drawable/stat_notify_error",
}

# Placeholder values yt-dlp writes into the status payload when a field is
# unknown; they must never reach the notification body.
_NOTIF_EMPTY = ("", "N/A", "NA", "None", "null", "?", "Unknown")


def _notif_has(value):
    return bool(value) and str(value) not in _NOTIF_EMPTY


def _notif_single_line(text, limit=70):
    """Collapse a value to one trimmed line safe for a notification title."""
    text = (text or "").replace("\r", " ").replace("\n", " ").strip()
    text = re.sub(r'\s+', ' ', text)
    if len(text) > limit:
        text = text[:limit - 3] + "..."
    return text


def _human_size(num):
    """Render a byte count as a short human-readable string."""
    try:
        value = float(num)
    except (TypeError, ValueError):
        return ""
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return ""


def _notif_progress_text(percent, downloaded, total, speed, eta):
    """Build the two-line BigText body for an in-progress download.

    The first line always carries the live numbers (percent, speed, ETA) so the
    collapsed notification stays useful, while the expanded BigText shows the
    transferred size on a second line instead of clipping it away.
    """
    first = []
    if percent and percent > 0:
        first.append(f"{int(percent)}%")
    if _notif_has(speed):
        first.append(str(speed))
    if _notif_has(eta):
        first.append(f"ETA {eta}")

    second = []
    if _notif_has(downloaded):
        second.append(f"{downloaded} of {total}" if _notif_has(total) else str(downloaded))

    lines = [" • ".join(first)] if first else []
    if second:
        lines.append(" • ".join(second))
    return "\n".join(lines) if lines else "Downloading media..."


def post_android_notification(status, percent=0, speed="", downloaded="", total="", title="", file_path="", error="", eta="", tag="hyperdl_task"):
    """Post a download update to the Android notification shade.

    Runs as UID 2000 (com.android.shell) so NotificationManager enqueues it
    cleanly. `cmd notification post` has no silent/ongoing/progress flags, so
    progress is only pushed at coarse milestones (25/50/75%) unless
    /data/adb/hyperdl/verbose_notifications exists; state changes
    (resolving/completed/error/paused) always post. Every body uses the BigText
    style, so percent, speed, size, and ETA stay readable when expanded. Live
    per-tick progress still lives in the WebUI.
    """
    global _last_notif_time, _last_notif_pct, _last_notif_milestone

    if os.path.exists("/data/adb/hyperdl/disable_notifications"):
        return

    now = time.time()
    clean_title = _notif_single_line(title or "Media")

    try:
        vault_mode = bool(_is_inside_vault(file_path)) or url_is_vault(CURRENT_URL)
    except Exception:
        vault_mode = False
    if vault_mode:
        # Notifications are visible on the lock screen; never expose a vault
        # title, filename, URL, or error there.
        title = "HyperDL"
        file_path = ""
        error = ""
        clean_title = "HyperDL"

    icon = _NOTIF_ICON.get(status, "@android:drawable/stat_sys_download")
    notif_title = "HyperDL"
    notif_text = ""

    if status == "resolving":
        if now - _last_notif_time < 3.0:
            return
        _last_notif_milestone = -1
        notif_text = f"Connecting to source • {clean_title}" if clean_title != "Media" else "Connecting to media source..."
    elif status == "downloading":
        if os.path.exists("/data/adb/hyperdl/verbose_notifications"):
            if (now - _last_notif_time < 2.0) and (abs(percent - _last_notif_pct) < 10):
                return
            if (now - _last_notif_time < 1.0):
                return
        else:
            low_title = clean_title.lower()
            is_stage = any(k in low_title for k in ("merg", "mux", "encod", "extract", "retry"))
            milestone = (int(percent) // 25) * 25
            if not is_stage and (milestone <= _last_notif_milestone or milestone <= 0 or milestone >= 100):
                return
            if not is_stage:
                _last_notif_milestone = milestone

        # Platform scrapers prefix some states with "Downloading: "; the
        # notification already conveys that, so drop the redundant prefix.
        display_title = clean_title
        if display_title.lower().startswith("downloading:"):
            display_title = display_title.split(":", 1)[1].strip() or "HyperDL"
        notif_title = display_title if clean_title != "Media" else "HyperDL • Downloading"
        notif_text = _notif_progress_text(percent, downloaded, total, speed, eta)
        _last_notif_pct = percent
    elif status == "completed":
        notif_title = _notif_single_line(os.path.basename(file_path) if file_path else clean_title) or "HyperDL"
        if vault_mode:
            notif_text = "Download complete"
        else:
            try:
                size = _human_size(os.path.getsize(file_path))
            except Exception:
                size = ""
            notif_text = "Saved to Download/HyperDL" + (f" • {size}" if size else "")
    elif status == "error":
        notif_title = "HyperDL • Download failed"
        notif_text = _notif_single_line(humanize_error(error) if error else "An unexpected error occurred", limit=180)
    elif status == "paused":
        notif_title = "HyperDL • Download paused"
        notif_text = f"{clean_title} • {percent}% ready" if clean_title != "Media" else f"Download paused • {percent}% ready"
    else:
        return

    _last_notif_time = now

    def _send():
        cmd = [
            "/system/bin/cmd", "notification", "post",
            "-t", notif_title,
            "-i", icon,
            "-S", "bigtext",
            tag,
            notif_text
        ]

        def _run(args):
            kwargs = {
                "stdout": subprocess.DEVNULL,
                "stderr": subprocess.DEVNULL,
                "timeout": 2,
            }
            if os.getuid() == 0:
                # Drop to the shell UID for NotificationManager. `user=` is
                # implemented inside subprocess and avoids preexec_fn, which
                # can deadlock when this notification thread forks alongside
                # the stderr-drain thread.
                try:
                    return subprocess.run(args, user=2000, group=2000,
                                          extra_groups=[], **kwargs)
                except TypeError:
                    return subprocess.run(
                        args,
                        preexec_fn=lambda: (os.setresgid(2000, 2000, 2000),
                                            os.setresuid(2000, 2000, 2000)),
                        **kwargs)
            return subprocess.run(args, **kwargs)

        try:
            _run(cmd)
        except Exception:
            pass

    try:
        t = threading.Thread(target=_send, daemon=True)
        t.start()
        if status in ("completed", "error"):
            t.join(timeout=2.0)
    except Exception:
        pass

def update_status(status, percent=0, speed="", downloaded="", total="", title="", file_path="", error="", eta=""):
    global _last_status
    if percent > 0:
        _last_status["percent"] = percent
    elif percent == 0 and status in ("error", "paused") and _last_status.get("percent", 0) > 0:
        percent = _last_status["percent"]

    if downloaded:
        _last_status["downloaded"] = downloaded
    elif not downloaded and status in ("error", "paused") and _last_status.get("downloaded"):
        downloaded = _last_status["downloaded"]

    if total:
        _last_status["total"] = total
    elif not total and status in ("error", "paused") and _last_status.get("total"):
        total = _last_status["total"]

    if eta:
        _last_status["eta"] = eta
    elif not eta and status in ("error", "paused") and _last_status.get("eta"):
        eta = _last_status["eta"]

    if title:
        _last_status["title"] = title
    elif not title and _last_status.get("title"):
        title = _last_status["title"]

    data = {
        "status": status,
        "percent": percent,
        "speed": speed,
        "downloaded": downloaded,
        "total": total,
        "eta": eta if status == "downloading" else "",
        "title": title,
        "file_path": file_path,
        "error": humanize_error(error) if error else "",
        "timestamp": int(time.time()),
        "url": CURRENT_URL,
        "fmt": CURRENT_FMT,
        "format_id": CURRENT_FORMAT_ID,
        "height": CURRENT_HEIGHT
    }
    try:
        os.makedirs(os.path.dirname(STATUS_FILE), exist_ok=True)
        tmp_status = f"{STATUS_FILE}.tmp.{os.getpid()}"
        fd = os.open(tmp_status, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)
        os.replace(tmp_status, STATUS_FILE)
        try:
            os.chmod(STATUS_FILE, 0o600)
        except Exception:
            pass
    except Exception:
        pass

    try:
        os.makedirs(CONF_DIR, exist_ok=True)
        tmp_active = f"{ACTIVE_TASK_FILE}.tmp.{os.getpid()}"
        fd = os.open(tmp_active, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)
        os.replace(tmp_active, ACTIVE_TASK_FILE)
        try:
            os.chmod(ACTIVE_TASK_FILE, 0o600)
        except Exception:
            pass
    except Exception:
        pass

    print(json.dumps(data), flush=True)

    try:
        post_android_notification(
            status=status,
            percent=percent,
            speed=speed,
            downloaded=downloaded,
            total=total,
            title=title,
            file_path=file_path,
            error=error,
            eta=eta
        )
    except Exception:
        pass

def sanitize_filename(name):
    if not name:
        return "Media"
    clean = re.sub(r'[\x00-\x1f\x7f]', ' ', name)
    clean = clean.replace('#', ' ')
    clean = re.sub(r'[/\\:*?"<>|\n\r\t%&+=`$\'{}\[\]@;]', ' ', clean)
    clean = re.sub(r'\s+', ' ', clean).strip(' ._-')
    return clean[:60] if clean else "Media"


def safe_ext(value, default="mp4"):
    """Return a short alphanumeric extension safe for a filename."""
    ext = re.sub(r"[^a-z0-9]", "", str(value or "").lower())[:8]
    return ext or default


def _image_ext_from_url(url, default="jpg"):
    """Read the real image extension from a CDN path instead of assuming jpg."""
    try:
        path = urllib.parse.urlparse(str(url or "")).path.lower()
    except Exception:
        path = str(url or "").lower()
    for ext in (".jpeg", ".jpg", ".png", ".webp", ".gif", ".avif"):
        if path.endswith(ext):
            return "jpg" if ext == ".jpeg" else ext[1:]
    return default


def _twimg_orig(url):
    """Ask pbs.twimg.com for the original-resolution image."""
    u = str(url or "")
    if "pbs.twimg.com" in u and "name=" not in u:
        return u + ("&name=orig" if "?" in u else "?name=orig")
    return u


def _meta_content(html, prop):
    """Return a meta tag value regardless of attribute order / name= usage."""
    for tag in re.findall(r'<meta\b[^>]*>', html or ""):
        if re.search(r'(?:property|name)=["\']' + re.escape(prop) + r'["\']', tag):
            cm = re.search(r'content=["\']([^"\']+)["\']', tag)
            if cm:
                return cm.group(1)
    return ""


# Extensions yt-dlp can leave in the output directory. The post-download
# fallback must never mistake a subtitle or metadata sidecar for the media,
# and a video/audio request must never adopt a thumbnail image.
VIDEO_FILE_EXTS = (
    ".mp4", ".mkv", ".webm", ".mov", ".avi", ".flv", ".m4v", ".ts", ".3gp",
)
AUDIO_FILE_EXTS = (
    ".mp3", ".m4a", ".opus", ".ogg", ".oga", ".flac", ".wav", ".aac",
    ".webm", ".mka", ".weba",
)
IMAGE_FILE_EXTS = (
    ".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".heic",
)

def save_source_sidecar(file_path, url=""):
    if not file_path or not url:
        return
    url = (url or "").strip()
    if not url:
        return
    try:
        side = file_path + ".url.txt"
        if os.path.exists(side):
            return
        with open(side, "w") as f:
            f.write(url + "\n")
        try:
            os.chmod(side, 0o600 if _is_inside_vault(file_path) else 0o644)
        except Exception:
            pass
    except Exception:
        pass

def remove_media_file(file_path):
    """Remove a media file together with the source URL sidecar we created."""
    if not file_path:
        return
    for candidate in (file_path, file_path + ".url.txt"):
        try:
            os.remove(candidate)
        except Exception:
            pass

def scan_media_file(file_path):
    if not file_path or not os.path.exists(file_path):
        return
    # Never insert vault media into MediaStore: .nomedia only hides the
    # directory, but an explicit content insert still makes Gallery see it.
    if _is_inside_vault(file_path):
        return
    try:
        os.chmod(file_path, 0o644)
    except Exception:
        pass
    try:
        quoted = urllib.parse.quote(file_path)
        # Shell-free scan so remote filenames can never break out into a root shell.
        scan_args = [
            "am", "broadcast",
            "-a", "android.intent.action.MEDIA_SCANNER_SCAN_FILE",
            "-d", f"file://{quoted}",
        ]
        insert_args = [
            "content", "insert",
            "--uri", "content://media/external/file",
            "--bind", f"_data:s:{file_path}",
        ]
        for args in (scan_args, insert_args):
            try:
                subprocess.Popen(
                    args,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            except Exception:
                continue
    except Exception:
        pass

def send_android_notification(title, text):
    try:
        post_android_notification(status="completed", title=title, file_path=text)
    except Exception:
        pass

def load_cookies(domain=""):
    if not os.path.exists(COOKIES_PATH):
        return {}
    
    cookies = {}
    try:
        with open(COOKIES_PATH, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if line.startswith("#HttpOnly_"):
                    # Browser exports mark HttpOnly cookies this way; dropping
                    # them removes the session (xs, reddit_session, auth_token).
                    line = line[len("#HttpOnly_"):]
                elif not line or line.startswith("#"):
                    continue
                parts = line.split("\t")
                if len(parts) >= 7:
                    c_domain = parts[0].strip().lower().lstrip(".")
                    c_name = parts[5].strip()
                    c_val = parts[6].strip()
                    if domain:
                        d = domain.lower().lstrip(".")
                        if not (c_domain == d or c_domain.endswith("." + d)):
                            continue
                    if c_name and c_val:
                        cookies[c_name] = c_val
                    continue
                if "=" in line:
                    k, v = line.split("=", 1)
                    cookies[k.strip()] = v.strip()
    except Exception as e:
        print(f"Failed to read cookies: {e}", file=sys.stderr)
    return cookies

def get_cookie_header(domain=""):
    c = load_cookies(domain)
    return "; ".join(f"{k}={v}" for k, v in c.items()) if c else ""

def has_cookies_for_current():
    try:
        host = _url_host(CURRENT_URL)
        domains = []
        if _host_in(host, ("tiktok.com", "douyin.com")):
            domains = ["tiktok.com"]
        elif _host_in(host, ("instagram.com", "instagr.am")):
            domains = ["instagram.com"]
        elif _host_in(host, ("facebook.com", "fb.watch", "fb.com")):
            domains = ["facebook.com"]
        elif _host_in(host, ("pinterest.com", "pin.it")):
            domains = ["pinterest.com"]
        elif _host_in(host, ("reddit.com", "redd.it")):
            domains = ["reddit.com"]
        elif _host_in(host, ("twitter.com", "x.com", "t.co")):
            domains = ["x.com", "twitter.com"]
        elif _host_in(host, ("youtube.com", "youtu.be")):
            domains = ["youtube.com", "google.com"]
        elif _host_in(host, ("threads.net", "threads.com")):
            domains = ["threads.net", "threads.com"]
        elif _host_in(host, ("bilibili.com", "b23.tv")):
            domains = ["bilibili.com"]
        for d in domains:
            if load_cookies(d):
                return True
        return bool(load_cookies())
    except Exception:
        return False

def decode_base64_padded(val):
    padding = (4 - len(val) % 4) % 4
    return base64.b64decode(val + ("=" * padding))

def solve_tiktok_challenge(html_text):
    def _class_for_id(elem_id):
        m = re.search(rf'(?is)<[^>]*\bid=["\']{re.escape(elem_id)}["\'][^>]*>', html_text)
        if not m:
            return ""
        c = re.search(r'(?is)\bclass=["\']([^"\']*)["\']', m.group(0))
        return c.group(1).strip() if c else ""

    chal_name = _class_for_id("wci")
    chal_enc = _class_for_id("cs")
    rci_name = _class_for_id("rci")
    rs_val = _class_for_id("rs")

    if not chal_name or not chal_enc:
        return ""

    try:
        chal_data = json.loads(decode_base64_padded(chal_enc))
        v = chal_data.get("v", {})
        base_val = decode_base64_padded(v.get("a", ""))
        expected_digest = decode_base64_padded(v.get("c", ""))

        solution = ""
        for i in range(1_000_001):
            candidate = base_val + str(i).encode('utf-8')
            if hashlib.sha256(candidate).digest() == expected_digest:
                solution = str(i)
                break

        if not solution:
            return ""

        chal_data["d"] = base64.b64encode(solution.encode('utf-8')).decode('utf-8')
        chal_val = base64.b64encode(json.dumps(chal_data, separators=(',', ':')).encode('utf-8')).decode('utf-8')
        cookies = [f"{chal_name}={chal_val}"]
        if rci_name and rs_val:
            cookies.append(f"{rci_name}={rs_val}")
        return "; ".join(cookies)
    except Exception as e:
        print(f"PoW challenge solver error: {e}", file=sys.stderr)
        return ""

def download_file(url, out_path, title="Media", headers=None, emit_error=True, emit_complete=True):
    url = str(url or "").strip()
    if not re.match(r'(?i)^https?://', url):
        raise RuntimeError("Unsupported media URL scheme")
    if os.path.exists(out_path) and os.path.getsize(out_path) > 0:
        save_source_sidecar(out_path, CURRENT_URL or url)
        if emit_complete:
            update_status("completed", percent=100, title=title, file_path=out_path)
        return out_path

    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    part_path = out_path + ".part"

    hdrs = {
        "User-Agent": USER_AGENT,
        "Accept": "*/*",
        "Connection": "keep-alive"
    }
    if headers:
        hdrs.update(headers)

    existing_bytes = 0
    if os.path.exists(part_path):
        try:
            existing_bytes = os.path.getsize(part_path)
        except Exception:
            existing_bytes = 0
        if existing_bytes > 0:
            hdrs["Range"] = f"bytes={existing_bytes}-"

    req = urllib.request.Request(url, headers=hdrs)
    try:
        try:
            resp = urllib.request.urlopen(req, timeout=40)
        except urllib.error.HTTPError as e:
            if e.code == 416 and existing_bytes > 0:
                # Signed URL moved on, so the stale partial is junk. Drop it
                # and retry once from the start instead of blessing it complete.
                # A fresh failure here propagates outward as a real error.
                try:
                    os.remove(part_path)
                except Exception:
                    pass
                existing_bytes = 0
                if "Range" in hdrs:
                    del hdrs["Range"]
                req = urllib.request.Request(url, headers=hdrs)
                resp = urllib.request.urlopen(req, timeout=40)
            elif e.code in (400, 416) and "Range" in hdrs:
                del hdrs["Range"]
                if os.path.exists(part_path):
                    try:
                        os.remove(part_path)
                    except Exception:
                        pass
                existing_bytes = 0
                req = urllib.request.Request(url, headers=hdrs)
                resp = urllib.request.urlopen(req, timeout=40)
            else:
                raise

        with resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if "text/html" in ctype or "application/xhtml" in ctype:
                raise RuntimeError("The server returned an HTML page instead of media. "
                                   "The link may need login or has expired.")
            is_resume = (resp.status == 206)
            if is_resume:
                open_mode = "ab"
                downloaded = existing_bytes
                total_bytes = 0
                cr = resp.headers.get('content-range')
                if cr and '/' in cr:
                    tot_str = cr.split('/')[-1].strip()
                    if tot_str.isdigit():
                        total_bytes = int(tot_str)
                if not total_bytes:
                    cl = int(resp.headers.get('content-length', 0) or 0)
                    total_bytes = downloaded + cl if cl > 0 else 0
            else:
                open_mode = "wb"
                downloaded = 0
                total_bytes = int(resp.headers.get('content-length', 0) or 0)

            start_time = time.time()
            last_update = 0
            bytes_this_session = 0

            with open(part_path, open_mode, buffering=1024 * 1024) as f:
                while True:
                    read_size = 512 * 1024
                    if total_bytes > 0:
                        remaining = total_bytes - downloaded
                        if remaining <= 0:
                            break
                        if remaining < read_size:
                            read_size = remaining

                    chunk = resp.read(read_size)
                    if not chunk:
                        break
                    f.write(chunk)
                    downloaded += len(chunk)
                    bytes_this_session += len(chunk)

                    now = time.time()
                    if now - last_update >= 0.25:
                        last_update = now
                        elapsed = max(now - start_time, 0.001)
                        speed_bps = bytes_this_session / elapsed
                        speed_str = f"{speed_bps / (1024*1024):.1f} MB/s" if speed_bps >= 1024*1024 else f"{speed_bps / 1024:.0f} KB/s"
                        
                        pct = int((downloaded / total_bytes * 100)) if total_bytes > 0 else 50
                        dl_str = f"{downloaded / (1024*1024):.1f} MB"
                        tot_str = f"{total_bytes / (1024*1024):.1f} MB" if total_bytes > 0 else ""
                        
                        rem = max(total_bytes - downloaded, 0) if total_bytes > 0 else 0
                        eta_str = ""
                        if rem > 0 and speed_bps > 0:
                            s = int(rem / speed_bps)
                            eta_str = f"{s // 60:02d}:{s % 60:02d}" if s < 3600 else f"{s // 3600}h {s % 3600 // 60}m"

                        update_status("downloading", percent=pct, speed=speed_str, downloaded=dl_str, total=tot_str, title=title, eta=eta_str)

                    if total_bytes > 0 and downloaded >= total_bytes:
                        break

            if not os.path.exists(part_path) or os.path.getsize(part_path) == 0:
                raise RuntimeError("Downloaded file is empty")
            if total_bytes > 0 and downloaded < total_bytes:
                raise RuntimeError(f"Downloaded file is incomplete ({downloaded}/{total_bytes} bytes)")

            os.replace(part_path, out_path)

            try:
                os.chmod(out_path, _media_file_mode(out_path))
            except Exception:
                pass

            scan_media_file(out_path)
            save_source_sidecar(out_path, CURRENT_URL)

            if emit_complete:
                update_status("completed", percent=100, title=title, file_path=out_path)
            return out_path
    except Exception as e:
        if emit_error:
            update_status("error", error=str(e), title=title)
        raise

def _is_hls_url(url):
    """True for HLS playlists even when a signed query string is attached."""
    try:
        path = urllib.parse.urlsplit(str(url or "")).path.lower()
    except Exception:
        path = str(url or "").lower()
    return path.endswith(".m3u8") or "/hls/" in path or "manifest" in path


def download_hls(m3u8_url, out_path, title="Media", headers=None, emit_complete=True, fmt="video"):
    m3u8_url = str(m3u8_url or "").strip()
    if not re.match(r'(?i)^https?://', m3u8_url):
        raise RuntimeError("Unsupported media URL scheme")
    ffmpeg_bin = get_ffmpeg_binary()
    env = get_ffmpeg_env()
    if ffmpeg_bin:
        os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
        part_path = os.path.join(
            os.path.dirname(out_path) or ".",
            f".tmp_{os.path.basename(out_path)}.hls.mp4")
        if os.path.exists(part_path):
            try:
                os.remove(part_path)
            except Exception:
                pass
        
        hdr_args = []
        user_agent = (headers or {}).get("User-Agent") or USER_AGENT
        hdr_str = f"User-Agent: {user_agent}\r\n"
        if headers:
            for k, v in headers.items():
                if k.lower() != "user-agent":
                    hdr_str += f"{k}: {v}\r\n"
        hdr_args = ["-headers", hdr_str]

        cmd = [
            ffmpeg_bin,
            "-y",
            "-reconnect", "1",
            "-reconnect_streamed", "1",
            "-reconnect_delay_max", "5",
        ] + hdr_args + [
            "-i", m3u8_url,
            "-map", "0:v:0?", "-map", "0:a:0?",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart",
            "-f", "mp4",
            part_path
        ]
        update_status("downloading", percent=35, title=f"Downloading: {title}")
        try:
            res = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=21600)
        except (subprocess.TimeoutExpired, OSError):
            res = None
        if res and res.returncode == 0 and os.path.exists(part_path) and os.path.getsize(part_path) > 1024:
            os.replace(part_path, out_path)
            try:
                os.chmod(out_path, _media_file_mode(out_path))
            except Exception:
                pass
            scan_media_file(out_path)
            save_source_sidecar(out_path, CURRENT_URL or m3u8_url)
            if emit_complete:
                update_status("completed", percent=100, title=title, file_path=out_path)
            return out_path

        # A failed remux can leave a large `.tmp.mp4` fragment that would show
        # up as a finished video in the library. Drop it before the yt-dlp
        # fallback starts its own download.
        if os.path.exists(part_path):
            try:
                os.remove(part_path)
            except Exception:
                pass

    outdir = os.path.dirname(out_path) or "."
    return download_with_ytdlp_direct(m3u8_url, outdir, fmt=fmt,
                                      headers=headers, out_path=out_path)

def download_media_candidates(item, out_path, title, emit_complete=True):
    if item.get("direct_ytdlp"):
        outdir = os.path.dirname(out_path) or "."
        return download_with_ytdlp_direct(item["url"], outdir, fmt=item.get("fmt", "video"), is_yt=item.get("is_yt"), is_playlist=item.get("is_playlist", False), format_id=item.get("format_id"), height=item.get("height"), audio_format=item.get("audio_format"))

    if item.get("is_m3u8") or _is_hls_url(item.get("url", "")):
        return download_hls(item["url"], out_path, title=title, headers=item.get("headers"),
                            emit_complete=emit_complete, fmt=item.get("fmt", "video"))

    if item.get("audio_url"):
        ffmpeg_bin = get_ffmpeg_binary()
        if ffmpeg_bin:
            tmp_v = out_path + ".tmp_v.mp4"
            tmp_a = out_path + ".tmp_a.m4a"
            mux_path = os.path.join(
                os.path.dirname(out_path) or ".",
                f".tmp_{os.path.basename(out_path)}.mux.mp4")
            hdrs = item.get("headers") or {}
            try:
                download_file(item["url"], tmp_v, title=f"{title} [Video]", headers=hdrs, emit_error=True, emit_complete=False)
                download_file(item["audio_url"], tmp_a, title=f"{title} [Audio]", headers=hdrs, emit_error=True, emit_complete=False)
                update_status("downloading", percent=98, title=f"{title} (Muxing audio & video...)")
                remove_media_file(mux_path)
                try:
                    res = subprocess.run([ffmpeg_bin, "-y", "-i", tmp_v, "-i", tmp_a, "-c", "copy", mux_path],
                                         env=get_ffmpeg_env(), capture_output=True, timeout=300)
                except (subprocess.TimeoutExpired, OSError):
                    res = None
            finally:
                # Also clean up when one of the source downloads fails, not
                # only after a completed mux attempt.
                remove_media_file(tmp_v)
                remove_media_file(tmp_a)
            # Write the mux to a hidden temp file so a failed remux cannot
            # destroy an older good copy of the same title.
            if res is None or res.returncode != 0 or not os.path.exists(mux_path) or os.path.getsize(mux_path) == 0:
                remove_media_file(mux_path)
            else:
                try:
                    os.replace(mux_path, out_path)
                finally:
                    remove_media_file(mux_path)
            if os.path.exists(out_path) and os.path.getsize(out_path) > 0:
                try:
                    os.chmod(out_path, _media_file_mode(out_path))
                except Exception:
                    pass
                scan_media_file(out_path)
                save_source_sidecar(out_path, CURRENT_URL)
                if emit_complete:
                    update_status("completed", percent=100, title=title, file_path=out_path)
                return out_path
        return download_file(item["url"], out_path, title=title, headers=item.get("headers"), emit_error=True, emit_complete=emit_complete)

    candidates = item.get("candidates", [])
    if "url" in item and not candidates:
        candidates = [{"url": item["url"], "headers": item.get("headers"), "label": "Primary"}]

    last_err = None
    for idx, cand in enumerate(candidates, start=1):
        url = cand.get("url")
        if not url:
            continue
        hdrs = cand.get("headers") or item.get("headers") or {}
        label = cand.get("label", f"Candidate {idx}")
        print(f"Attempting stream source [{label}]...", file=sys.stderr)
        try:
            return download_file(url, out_path, title=title, headers=hdrs, emit_error=False, emit_complete=emit_complete)
        except Exception as e:
            last_err = e
            print(f"Stream source [{label}] failed: {e}", file=sys.stderr)
            continue

    fallback_func = item.get("fallback")
    if callable(fallback_func):
        print("Direct stream sources failed. Invoking mirror resolver...", file=sys.stderr)
        update_status("resolving", title="Connecting to mirror stream...")
        try:
            fb_item = fallback_func()
            if fb_item:
                if fb_item.get("direct_ytdlp"):
                    outdir = os.path.dirname(out_path) or "."
                    return download_with_ytdlp_direct(fb_item["url"], outdir, fmt=fb_item.get("fmt", "video"), is_yt=fb_item.get("is_yt"), is_playlist=fb_item.get("is_playlist", False), format_id=fb_item.get("format_id"), height=fb_item.get("height"), audio_format=fb_item.get("audio_format"))
                return download_media_candidates(fb_item, out_path, title, emit_complete=emit_complete)
        except Exception as fe:
            last_err = fe
            print(f"Mirror resolver failed: {fe}", file=sys.stderr)

    raise RuntimeError(f"Unable to download stream: {last_err}")

def build_slideshow_video(images, audio_url, out_path, title="Media", headers=None, emit_complete=True):
    """Mux photo carousel images plus background audio into a single MP4.

    Photo posts are swipeable in the app, but a video request expects one
    playable file. Each image is shown for an equal share of the audio
    duration (clamped to a watchable range) and remuxed with ffmpeg.
    """
    if not images:
        raise RuntimeError("Cannot build slideshow: no images resolved")
    ffmpeg_bin = get_ffmpeg_binary()
    if not ffmpeg_bin:
        raise RuntimeError("FFmpeg postprocessing failed. Please verify module installation, reboot, then try again.")
    hdrs = dict(headers or {})

    tmpdir = f"{out_path}.slideshow_tmp.{os.getpid()}"
    os.makedirs(tmpdir, exist_ok=True)
    local_images = []
    try:
        for idx, img_url in enumerate(images):
            if not img_url:
                continue
            local_path = os.path.join(tmpdir, f"slide_{idx:03d}.jpg")
            update_status("downloading", percent=int((idx + 1) / max(len(images), 1) * 40),
                          title=f"{title} ({idx + 1}/{len(images)})")
            download_file(img_url, local_path, title=f"{title} [{idx + 1}/{len(images)}]",
                          headers=hdrs, emit_error=True, emit_complete=False)
            local_images.append(local_path)
        if not local_images:
            raise RuntimeError("Downloaded slideshow images are empty")

        audio_path = None
        if audio_url:
            try:
                audio_path = os.path.join(tmpdir, "audio.m4a")
                download_file(audio_url, audio_path, title=f"{title} [Audio]",
                              headers=hdrs, emit_error=False, emit_complete=False)
                if not os.path.exists(audio_path) or os.path.getsize(audio_path) == 0:
                    audio_path = None
            except Exception:
                audio_path = None

        per_image = 3.0
        if audio_path:
            try:
                ffprobe_bin = get_ffprobe_binary()
                if ffprobe_bin:
                    res = subprocess.run(
                        [ffprobe_bin, "-v", "error", "-show_entries", "format=duration",
                         "-of", "default=noprint_wrappers=1:nokey=1", audio_path],
                        env=get_ffmpeg_env(), capture_output=True, text=True, timeout=10)
                    dur = float((res.stdout or "").strip())
                    if dur > 0 and len(local_images) > 0:
                        per_image = dur / len(local_images)
            except Exception:
                pass

        n = len(local_images)
        cmd_inputs = []
        for p in local_images:
            cmd_inputs += ["-loop", "1", "-t", f"{per_image:.2f}", "-i", p]
        if audio_path:
            cmd_inputs += ["-i", audio_path]

        # Normalize every image to one canvas BEFORE concat. The old order
        # concatenated originals first, so a mixed portrait/landscape carousel
        # failed with "Input link parameters do not match".
        chains = []
        for i in range(n):
            chains.append(
                f"[{i}:v]scale=1080:1920:force_original_aspect_ratio=decrease,"
                f"pad=1080:1920:(ow-iw)/2:(oh-ih)/2:color=black,"
                f"setsar=1,format=yuv420p[v{i}]"
            )
        filt = ";".join(chains) + ";" + "".join(f"[v{i}]" for i in range(n)) + \
               f"concat=n={n}:v=1:a=0[v]"

        os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
        update_status("downloading", percent=85, title=f"{title} (Building slideshow...)")

        def _run(cmd):
            return subprocess.run(cmd, env=get_ffmpeg_env(), capture_output=True, text=True, timeout=300)

        mux_path = os.path.join(tmpdir, "slideshow.mp4")
        base = [ffmpeg_bin, "-y"] + cmd_inputs + [
            "-filter_complex", filt, "-map", "[v]",
        ]
        if audio_path:
            base += ["-map", f"{n}:a"]
        cmd = base + ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                      "-c:a", "aac", "-movflags", "+faststart", "-shortest", mux_path]
        res = None
        try:
            res = _run(cmd)
        except subprocess.TimeoutExpired:
            try:
                os.remove(mux_path)
            except Exception:
                pass
            raise RuntimeError("Slideshow mux timed out")
        if res.returncode != 0 and "Unknown encoder" in (res.stderr or ""):
            cmd = base + ["-c:v", "mpeg4", "-q:v", "3",
                          "-c:a", "aac", "-movflags", "+faststart", "-shortest", mux_path]
            try:
                res = _run(cmd)
            except subprocess.TimeoutExpired:
                try:
                    os.remove(mux_path)
                except Exception:
                    pass
                raise RuntimeError("Slideshow mux timed out")
        if res.returncode != 0 or not os.path.exists(mux_path) or os.path.getsize(mux_path) <= 1024:
            try:
                os.remove(mux_path)
            except Exception:
                pass
            raise RuntimeError(f"Slideshow mux failed: {(res.stderr or '')[-160:]}")
        # Only replace the final path after a complete mux. A failed attempt
        # must not clobber an older good copy of the same title.
        os.replace(mux_path, out_path)

        try:
            os.chmod(out_path, _media_file_mode(out_path))
        except Exception:
            pass
        scan_media_file(out_path)
        save_source_sidecar(out_path, CURRENT_URL)
        if emit_complete:
            update_status("completed", percent=100, title=title, file_path=out_path)
        return out_path
    finally:
        try:
            shutil.rmtree(tmpdir, ignore_errors=True)
        except Exception:
            pass

def fetch_tikwm(clean_url, fmt="video"):
    endpoints = ["https://www.tikwm.com/api/"]
    last_err = None
    for ep in endpoints:
        res = None
        for attempt in range(2):
            try:
                req = urllib.request.Request(
                    ep,
                    data=urllib.parse.urlencode({"url": clean_url, "hd": 1}).encode("utf-8"),
                    headers={
                        "User-Agent": USER_AGENT,
                        "Accept": "application/json",
                        "Referer": "https://www.tikwm.com/",
                    }
                )
                # TikWM routinely answers in 3.8-5.2s; a 5s cap caused random
                # fallbacks to the slower page scrape.
                with urllib.request.urlopen(req, timeout=15) as resp:
                    res = json.loads(resp.read().decode("utf-8"))
                break
            except Exception as e:
                last_err = e
                if attempt == 0:
                    time.sleep(0.5)
        if not isinstance(res, dict):
            continue
        if res.get("code") != 0:
            last_err = RuntimeError(res.get("msg") or f"TikWM code {res.get('code')}")
            continue
        d = res.get("data")
        if not isinstance(d, dict):
            continue

        title = d.get("title") or "TikTok Media"
        media_id = str(d.get("id") or "")
        author_info = d.get("author") or {}
        author = (author_info.get("unique_id") or author_info.get("nickname") or "") if isinstance(author_info, dict) else ""
        tt_headers = {"User-Agent": USER_AGENT, "Referer": "https://www.tiktok.com/"}

        def _abs(u):
            u = str(u or "").strip()
            if not u:
                return ""
            if u.startswith("/"):
                u = "https://www.tikwm.com" + u
            return u

        images = []
        for im in (d.get("images") or []):
            im = _abs(im)
            if im:
                images.append(im)
        music = d.get("music")
        if not music:
            mi = d.get("music_info") or {}
            music = mi.get("play") if isinstance(mi, dict) else None
        music_url = _abs(music)

        if images:
            if fmt == "audio":
                if music_url:
                    return {
                        "title": title, "ext": "mp3", "kind": "audio", "id": media_id,
                        "channel": author, "platform": "TikTok",
                        "candidates": [{"url": music_url, "headers": tt_headers, "label": "TikWM Audio"}]
                    }
            if fmt in ("album", "photo", "image"):
                return {
                    "title": title, "ext": "jpg", "kind": "album", "id": media_id,
                    "channel": author, "platform": "TikTok",
                    "images": images, "headers": tt_headers
                }
            if fmt == "video":
                return {
                    "title": title, "ext": "mp4", "kind": "slideshow", "id": media_id,
                    "channel": author, "platform": "TikTok",
                    "images": images, "audio_url": music_url, "headers": tt_headers,
                    "fallback": lambda: {"direct_ytdlp": True, "url": clean_url, "fmt": fmt,
                                         "is_yt": False, "title": title, "platform": "TikTok",
                                         "channel": author, "id": media_id}
                }
            return {
                "title": title, "ext": "jpg", "kind": "album", "id": media_id,
                "channel": author, "platform": "TikTok",
                "images": images, "headers": tt_headers
            }

        candidates = []
        hd = _abs(d.get("hdplay"))
        if hd:
            candidates.append({"url": hd, "headers": tt_headers, "label": "TikWM HD Mirror"})
        play = _abs(d.get("play"))
        if play:
            candidates.append({"url": play, "headers": tt_headers, "label": "TikWM Standard Mirror"})
        # wmplay is watermarked, so it is never used automatically.
        if candidates:
            return {
                "title": title, "ext": "mp4", "kind": "video", "id": media_id,
                "channel": author, "platform": "TikTok",
                "candidates": candidates,
                "fallback": lambda: {"direct_ytdlp": True, "url": clean_url, "fmt": fmt,
                                     "is_yt": False, "title": title, "platform": "TikTok",
                                     "channel": author, "id": media_id}
            }

    raise RuntimeError(f"TikWM mirror failed: {last_err}")


def resolve_tiktok(url, fmt="video"):
    update_status("resolving", title="Resolving TikTok media...")
    clean_url = expand_shortlink_fast(url, timeout=3.5)
    if "/photo/" in clean_url.lower():
        try:
            return fetch_tikwm(clean_url, fmt)
        except Exception as e:
            print(f"TikWM photo path note: {e}", file=sys.stderr)
    cookie_hdr = get_cookie_header("tiktok.com")

    if not cookie_hdr:
        try:
            update_status("resolving", title="Contacting fast resolver...")
            return fetch_tikwm(clean_url, fmt)
        except Exception as e:
            print(f"Fast TikWM path note: {e}, attempting direct scrape...", file=sys.stderr)

    update_status("resolving", title="Reading TikTok page...")

    hdrs = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": "https://www.tiktok.com/"
    }
    if cookie_hdr:
        hdrs["Cookie"] = cookie_hdr

    try:
        req = urllib.request.Request(clean_url, headers=hdrs)
        with urllib.request.urlopen(req, timeout=7) as resp:
            html = resp.read().decode("utf-8", errors="ignore")

        if 'id="cs"' in html and 'id="wci"' in html:
            chal_cookie = solve_tiktok_challenge(html)
            if chal_cookie:
                hdrs["Cookie"] = f"{cookie_hdr}; {chal_cookie}" if cookie_hdr else chal_cookie
                req = urllib.request.Request(clean_url, headers=hdrs)
                with urllib.request.urlopen(req, timeout=7) as resp2:
                    html = resp2.read().decode("utf-8", errors="ignore")

        m = re.search(r'<script[^>]+id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>', html, re.S)
        if m:
            data = json.loads(m.group(1))
            scope = (data.get("__DEFAULT_SCOPE__") or {})
            detail = (scope.get("webapp.video-detail") or {})
            item = ((detail.get("itemInfo") or {}).get("itemStruct") or {})

            if item:
                title = item.get("desc") or "TikTok Video"
                media_id = str(item.get("id") or item.get("aweme_id") or "")
                author = (item.get("author") or {}).get("unique_id") or (item.get("author") or {}).get("nickname") or ""
                
                image_post = item.get("imagePost") or {}
                if image_post and image_post.get("images"):
                    images = []
                    for img in (image_post.get("images") or []):
                        img = (img or {})
                        url_list = ((img.get("imageURL") or {}).get("urlList")
                                    or (img.get("displayImage") or {}).get("urlList") or [])
                        if url_list:
                            images.append(url_list[0])
                    if images:
                        music = (item.get("music") or {})
                        music_url = music.get("playUrl") or music.get("play_url")
                        tt_img_headers = {"User-Agent": USER_AGENT, "Referer": "https://www.tiktok.com/"}
                        if fmt == "audio":
                            if music_url:
                                tt_headers_audio = {
                                    "User-Agent": USER_AGENT,
                                    "Referer": "https://www.tiktok.com/",
                                    "Origin": "https://www.tiktok.com",
                                    "Range": "bytes=0-",
                                    "Accept": "*/*",
                                    "Connection": "keep-alive"
                                }
                                if cookie_hdr:
                                    tt_headers_audio["Cookie"] = cookie_hdr
                                return {
                                    "title": title,
                                    "ext": "mp3",
                                    "kind": "audio",
                                    "id": media_id,
                                    "channel": author,
                                    "platform": "TikTok",
                                    "candidates": [{"url": music_url, "headers": tt_headers_audio, "label": "Direct Audio"}],
                                    "fallback": lambda: fetch_tikwm(clean_url, "audio")
                                }
                        if fmt in ("album", "photo", "image"):
                            return {
                                "images": images,
                                "title": title,
                                "ext": "jpg",
                                "kind": "album",
                                "id": media_id,
                                "channel": author,
                                "platform": "TikTok",
                                "headers": tt_img_headers
                            }
                        if fmt == "video":
                            return {
                                "images": images,
                                "audio_url": music_url,
                                "title": title,
                                "ext": "mp4",
                                "kind": "slideshow",
                                "id": media_id,
                                "channel": author,
                                "platform": "TikTok",
                                "headers": tt_img_headers,
                                "fallback": lambda: fetch_tikwm(clean_url, fmt)
                            }
                        return {
                            "images": images,
                            "title": title,
                            "ext": "jpg",
                            "kind": "album",
                            "id": media_id,
                            "channel": author,
                            "platform": "TikTok",
                            "headers": tt_img_headers
                        }

                tt_headers = {
                    "User-Agent": USER_AGENT,
                    "Referer": "https://www.tiktok.com/",
                    "Origin": "https://www.tiktok.com",
                    "Range": "bytes=0-",
                    "Accept": "*/*",
                    "Connection": "keep-alive"
                }
                if cookie_hdr:
                    tt_headers["Cookie"] = cookie_hdr

                # A normal video's `music` field is the licensed sound, not the
                # mixed video audio. Let the audio dispatcher download the video
                # stream and extract its real audio track.
                video = item.get("video") or {}
                candidates = []
                seen_urls = set()

                bitrates = [b for b in (video.get("bitrateInfo") or []) if isinstance(b, dict)]
                if bitrates:
                    bitrates.sort(key=lambda x: int(x.get("Bitrate") or x.get("bitrate") or 0), reverse=True)
                    for b in bitrates:
                        p_addr = b.get("PlayAddr") or b.get("playAddr") or {}
                        if isinstance(p_addr, dict):
                            for u in p_addr.get("UrlList", []) or p_addr.get("urlList", []):
                                if u and u not in seen_urls:
                                    seen_urls.add(u)
                                    candidates.append({"url": u, "headers": tt_headers, "label": f"Direct Bitrate ({b.get('Bitrate', '')})"})

                for k in ("playAddr", "downloadAddr"):
                    u = video.get(k)
                    if u and u not in seen_urls:
                        seen_urls.add(u)
                        candidates.append({"url": u, "headers": tt_headers, "label": f"Direct {k}"})

                if candidates:
                    return {
                        "title": title,
                        "ext": "mp4",
                        "kind": "video",
                        "id": media_id,
                        "channel": author,
                        "platform": "TikTok",
                        "candidates": candidates,
                        "fallback": lambda: fetch_tikwm(clean_url, fmt)
                    }
    except Exception as e:
        print(f"Direct TikTok scrape note: {e}, using mirror resolver...", file=sys.stderr)

    try:
        update_status("resolving", title="Trying mirror resolver...")
        return fetch_tikwm(clean_url, fmt)
    except Exception as te:
        print(f"TikWM mirror fallback note: {te}", file=sys.stderr)
        update_status("resolving", title="Preparing fallback player...")
        return {
            "direct_ytdlp": True,
            "url": clean_url if clean_url != url else url,
            "fmt": fmt,
            "is_yt": False,
            "title": "TikTok Media"
        }

def is_progressive_instagram_format(f):
    if not f or not f.get("url"):
        return False
    fid = str(f.get("format_id", "")).lower()
    if fid.startswith("dash-") or fid.endswith("a") or fid.endswith("v"):
        return False
    vcodec = str(f.get("vcodec", "")).lower()
    acodec = str(f.get("acodec", "")).lower()
    if vcodec == "none" or acodec == "none":
        return False
    ext = str(f.get("ext", "")).lower()
    vext = str(f.get("video_ext", "")).lower()
    return ext == "mp4" or vext == "mp4"

def resolve_instagram(url, fmt="video"):
    update_status("resolving", title="Resolving Instagram media...")
    clean_url = expand_shortlink_fast(url, timeout=3.5)
    shortcode_match = re.search(r'/(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)', clean_url)
    if not shortcode_match:
        return {
            "direct_ytdlp": True,
            "url": clean_url,
            "fmt": fmt,
            "is_yt": False,
            "title": "Instagram Media"
        }
    shortcode = shortcode_match.group(1)

    try:
        update_status("resolving", title="Extracting Instagram media...")
        ytdlp_bin = get_or_download_ytdlp()
        if ytdlp_bin and ytdlp_bin not in sys.path:
            sys.path.insert(0, ytdlp_bin)
        from yt_dlp import YoutubeDL

        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "extract_flat": False,
            # Share yt-dlp's cache so repeated Instagram extractions reuse the
            # signature/player work instead of starting cold every time.
            "cachedir": YTDLP_CACHE_DIR,
            # Single-photo posts have zero formats; let the extractor return
            # metadata/thumbnails instead of raising "There is no video".
            "ignore_no_formats_error": True,
        }
        if os.path.exists(COOKIES_PATH):
            ydl_opts["cookiefile"] = COOKIES_PATH

        ydl = YoutubeDL(ydl_opts)
        ie = ydl.get_info_extractor("Instagram")
        info_box = {}

        def _extract_ig():
            try:
                info_box["info"] = ie.extract(clean_url)
            except Exception as ex:
                info_box["error"] = ex

        extractor_thread = threading.Thread(target=_extract_ig, daemon=True)
        extractor_thread.start()
        extractor_thread.join(timeout=25)
        if extractor_thread.is_alive():
            raise TimeoutError("Instagram extractor timed out")
        if "error" in info_box:
            raise info_box["error"]
        if not info_box.get("info"):
            raise RuntimeError("Instagram extractor returned no data")
        info = info_box["info"]

        raw_title = info.get("title") or f"Instagram_{shortcode}"
        title = sanitize_filename(re.sub(r'[\r\n\t]+', ' ', raw_title).strip()) or f"Instagram_{shortcode}"

        if info.get("_type") == "playlist":
            entries = list(info.get("entries") or [])
            items = []
            for e in entries:
                if not e:
                    continue
                vurl = None
                aurl = None
                e_formats = e.get("formats") or []
                prog = [f for f in e_formats if is_progressive_instagram_format(f)]
                if prog:
                    best_prog = max(prog, key=lambda f: (f.get("width") or 0) * (f.get("height") or 0) or (f.get("tbr") or 0))
                    vurl = best_prog.get("url")
                elif e_formats:
                    v_fmts = [f for f in e_formats if (f.get("vcodec") and f.get("vcodec") != "none") or str(f.get("format_id", "")).endswith("v") or ".mp4" in str(f.get("url", "")).lower()]
                    a_fmts = [f for f in e_formats if (f.get("acodec") and f.get("acodec") != "none") or str(f.get("format_id", "")).endswith("a") or f.get("ext") in ("m4a", "aac")]
                    if v_fmts:
                        best_v = max(v_fmts, key=lambda f: (f.get("height") or 0) * (f.get("width") or 0) or (f.get("tbr") or 0))
                        vurl = best_v.get("url")
                        if a_fmts:
                            best_a = max(a_fmts, key=lambda f: (f.get("abr") or 0) or (f.get("tbr") or 0))
                            aurl = best_a.get("url")
                elif e.get("url") and (".mp4" in str(e.get("url")).lower() or e.get("ext") == "mp4"):
                    vurl = e.get("url")

                if vurl:
                    items.append({"url": vurl, "audio_url": aurl, "ext": "mp4", "kind": "video"})
                else:
                    thumbs = e.get("thumbnails") or []
                    img_url = None
                    if thumbs:
                        if any((t.get("width") or 0) > 0 for t in thumbs):
                            best_t = max(thumbs, key=lambda t: (t.get("width") or 0) * (t.get("height") or 0))
                            img_url = best_t.get("url")
                        else:
                            img_url = thumbs[-1].get("url")
                    if not img_url and e.get("url"):
                        img_url = e.get("url")
                    if img_url:
                        items.append({"url": img_url, "ext": "jpg", "kind": "image"})

            if items:
                author_channel = info.get("channel") or info.get("uploader") or info.get("uploader_id")
                if fmt == "video" and not any(it.get("kind") == "video" for it in items):
                    raise RuntimeError("This Instagram post contains images only, not a video. Choose Album to save the photos.")
                if fmt == "audio" and not any(it.get("audio_url") or it.get("kind") == "video" for it in items):
                    raise RuntimeError("This Instagram post contains no audio track.")
                if fmt in ("photo", "image"):
                    photo_items = [it for it in items if it.get("kind") == "image"]
                    if photo_items:
                        return {
                            "items": photo_items, "title": title, "ext": "jpg", "kind": "album",
                            "id": shortcode, "platform": "Instagram", "channel": author_channel, "uploader": info.get("uploader")
                        }
                if fmt == "audio":
                    aud_item = next((it for it in items if it.get("audio_url") or it.get("kind") == "video"), None)
                    if aud_item:
                        return {
                            **aud_item, "title": title,
                            "id": shortcode, "platform": "Instagram", "channel": author_channel, "uploader": info.get("uploader")
                        }

                return {
                    "items": items,
                    "title": title,
                    "ext": "mp4" if any(it.get("kind") == "video" for it in items) else "jpg",
                    "kind": "album",
                    "id": shortcode,
                    "platform": "Instagram",
                    "channel": author_channel,
                    "uploader": info.get("uploader")
                }
        else:
            author_channel = info.get("channel") or info.get("uploader") or info.get("uploader_id")
            formats = info.get("formats") or []
            prog_formats = [f for f in formats if is_progressive_instagram_format(f)]
            v_fmts = [f for f in formats if (f.get("vcodec") and f.get("vcodec") != "none") or str(f.get("format_id", "")).endswith("v") or ".mp4" in str(f.get("url", "")).lower()]

            if prog_formats and fmt not in ("photo", "image"):
                best_prog = max(prog_formats, key=lambda f: (f.get("width") or 0) * (f.get("height") or 0) or (f.get("tbr") or 0))
                return {
                    "url": best_prog.get("url"), "title": title, "ext": "mp4", "kind": "video",
                    "id": shortcode, "platform": "Instagram", "channel": author_channel, "uploader": info.get("uploader"),
                    "fallback": lambda: {"direct_ytdlp": True, "url": clean_url, "fmt": fmt, "is_yt": False, "title": title, "platform": "Instagram", "channel": author_channel, "id": shortcode}
                }

            if v_fmts and fmt not in ("photo", "image"):
                return {
                    "direct_ytdlp": True,
                    "url": clean_url,
                    "fmt": fmt,
                    "is_yt": False,
                    "title": title,
                    "id": shortcode,
                    "platform": "Instagram",
                    "channel": author_channel,
                    "uploader": info.get("uploader")
                }

            info_url = info.get("url") or ""
            is_info_video = (
                (info.get("vcodec") and info.get("vcodec") != "none") or
                info.get("ext") == "mp4" or
                ".mp4" in info_url.lower() or
                ".m3u8" in info_url.lower()
            )
            if info_url and is_info_video and fmt not in ("photo", "image"):
                return {
                    "url": info_url, "title": title, "ext": "mp4", "kind": "video",
                    "id": shortcode, "platform": "Instagram", "channel": author_channel, "uploader": info.get("uploader")
                }

            if fmt == "video":
                raise RuntimeError("This Instagram post contains no video. Choose Album to save the photos.")
            if fmt == "audio":
                raise RuntimeError("This Instagram post contains no audio track.")
            if fmt != "audio":
                img_url = None
                if info_url and not is_info_video:
                    img_url = info_url
                if not img_url:
                    thumbs = info.get("thumbnails") or []
                    if thumbs:
                        if any((t.get("width") or 0) > 0 for t in thumbs):
                            best = max(thumbs, key=lambda t: (t.get("width") or 0) * (t.get("height") or 0))
                        else:
                            best = thumbs[-1]
                        img_url = best.get("url")
                if img_url:
                    return {
                        "url": img_url, "title": title, "ext": _image_ext_from_url(img_url), "kind": "image",
                        "id": shortcode, "platform": "Instagram", "channel": author_channel, "uploader": info.get("uploader")
                    }
    except Exception as e:
        low = str(e).lower()
        if any(k in low for k in ("rate-limit", "rate limit", "redirected to the login page",
                                  "require_login", "no video", "no audio", "contains images only",
                                  "contains no audio", "contains no video")):
            raise
        print(f"Instagram yt_dlp extractor note: {e}", file=sys.stderr)

    update_status("resolving", title="Preparing fallback player...")
    return {
        "direct_ytdlp": True,
        "url": clean_url,
        "fmt": fmt,
        "is_yt": False,
        "title": f"Instagram_{shortcode}",
        "platform": "Instagram"
    }

def resolve_facebook(url, fmt="video"):
    update_status("resolving", title="Resolving Facebook media...")
    clean_url = expand_shortlink_fast(url, timeout=3.5)
    # Rewrite only the host, never substring-replace it: a query value or path
    # that happens to contain "m.facebook.com" must survive untouched.
    try:
        _p = urllib.parse.urlparse(clean_url)
        _host = (_p.hostname or "").lower().rstrip(".")
        if _host in ("m.facebook.com", "mbasic.facebook.com", "mobile.facebook.com"):
            clean_url = urllib.parse.urlunparse(
                (_p.scheme or "https", "www.facebook.com", _p.path, _p.params, _p.query, _p.fragment))
    except Exception:
        pass
    
    cookie_hdr = get_cookie_header("facebook.com")
    hdrs = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.5",
        "Referer": "https://www.facebook.com/",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "none",
        "Sec-Fetch-User": "?1",
        "Upgrade-Insecure-Requests": "1"
    }
    if cookie_hdr:
        hdrs["Cookie"] = cookie_hdr

    try:
        update_status("resolving", title="Reading Facebook page...")
        req = urllib.request.Request(clean_url, headers=hdrs)
        with urllib.request.urlopen(req, timeout=6) as resp:
            html = resp.read().decode("utf-8", errors="ignore")

        hd_m = re.search(r'"progressive_url"\s*:\s*"([^"\\]*(?:\\.[^"\\]*)*)"\s*,\s*"failure_reason"\s*:\s*[^,]+\s*,\s*"metadata"\s*:\s*\{\s*"quality"\s*:\s*"HD"\s*\}', html, re.S)
        sd_m = re.search(r'"progressive_url"\s*:\s*"([^"\\]*(?:\\.[^"\\]*)*)"\s*,\s*"failure_reason"\s*:\s*[^,]+\s*,\s*"metadata"\s*:\s*\{\s*"quality"\s*:\s*"SD"\s*\}', html, re.S)
        native_hd_m = re.search(r'"browser_native_hd_url"\s*:\s*"([^"\\]*(?:\\.[^"\\]*)*)"', html, re.S)
        native_sd_m = re.search(r'"browser_native_sd_url"\s*:\s*"([^"\\]*(?:\\.[^"\\]*)*)"', html, re.S)
        playable_hd_m = re.search(r'"playable_url_quality_hd"\s*:\s*"([^"\\]*(?:\\.[^"\\]*)*)"', html, re.S)
        playable_sd_m = re.search(r'"playable_url"\s*:\s*"([^"\\]*(?:\\.[^"\\]*)*)"', html, re.S)
        hd_src_m = re.search(r'"hd_src"\s*:\s*"([^"\\]*(?:\\.[^"\\]*)*)"', html)
        sd_src_m = re.search(r'"sd_src"\s*:\s*"([^"\\]*(?:\\.[^"\\]*)*)"', html)

        def unescape_fb(val):
            val = val.replace(r"\/", "/").replace(r"\u0026", "&")
            return re.sub(r'\\u([0-9a-fA-F]{4})', lambda x: chr(int(x.group(1), 16)), val)

        fb_media_hdrs = {"User-Agent": USER_AGENT, "Referer": "https://www.facebook.com/"}
        candidates = []
        if hd_m:
            candidates.append({"url": unescape_fb(hd_m.group(1)), "headers": fb_media_hdrs, "label": "Facebook HD"})
        if native_hd_m and not hd_m:
            candidates.append({"url": unescape_fb(native_hd_m.group(1)), "headers": fb_media_hdrs, "label": "Facebook HD"})
        if playable_hd_m and not hd_m and not native_hd_m:
            candidates.append({"url": unescape_fb(playable_hd_m.group(1)), "headers": fb_media_hdrs, "label": "Facebook HD"})
        if hd_src_m and not hd_m and not native_hd_m and not playable_hd_m:
            candidates.append({"url": unescape_fb(hd_src_m.group(1)), "headers": fb_media_hdrs, "label": "Facebook HD"})
        if sd_m:
            candidates.append({"url": unescape_fb(sd_m.group(1)), "headers": fb_media_hdrs, "label": "Facebook SD"})
        if native_sd_m and not sd_m:
            candidates.append({"url": unescape_fb(native_sd_m.group(1)), "headers": fb_media_hdrs, "label": "Facebook SD"})
        if playable_sd_m and not sd_m and not native_sd_m:
            candidates.append({"url": unescape_fb(playable_sd_m.group(1)), "headers": fb_media_hdrs, "label": "Facebook SD"})
        if sd_src_m and not sd_m and not native_sd_m and not playable_sd_m:
            candidates.append({"url": unescape_fb(sd_src_m.group(1)), "headers": fb_media_hdrs, "label": "Facebook SD"})

        og_type_m = (re.search(r'property=["\']og:type["\'][^>]+content=["\']([^"\']+)["\']', html)
                     or re.search(r'content=["\']([^"\']+)["\'][^>]+property=["\']og:type["\']', html))
        og_type = pyhtml.unescape(og_type_m.group(1)).lower() if og_type_m else ""
        is_video_page = "video" in og_type or bool(candidates)

        title_m = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']', html) or \
                  re.search(r'<title[^>]*>(.*?)</title>', html, re.S)
        title = "Facebook Video"
        author = ""
        if title_m:
            t = pyhtml.unescape(title_m.group(1)).strip()
            t = re.sub(r'\s*\|\s*Facebook.*$', '', t, flags=re.I).strip()
            # Social cards prepend counters such as "79K views · 705 reactions".
            t = re.sub(r'^(?:[\d.,]+\s*[KMB]?\s*(?:views?|reactions?|shares?|comments?|likes?)\s*(?:·\s*)?)+',
                       '', t, flags=re.I).strip()
            head, sep, tail = t.rpartition(" | ")
            if sep and head.strip():
                t = head.strip()
                author = tail.strip()
            if t and t.lower() not in ("facebook", "watch", "reel"):
                title = t

        video_id_m = re.search(r'"video_id"\s*:\s*"(\d+)"', html)
        media_id = video_id_m.group(1) if video_id_m else ""
        if not media_id:
            photo_id_m = re.search(r'/(?:photos?/[^/]+/)?(\d{8,})/?', urllib.parse.urlparse(clean_url).path)
            if photo_id_m:
                media_id = photo_id_m.group(1)

        if candidates:
            return {
                "title": title,
                "ext": "mp4",
                "kind": "video",
                "id": media_id,
                "channel": author,
                "platform": "Facebook",
                "candidates": candidates,
                "fallback": lambda: {"direct_ytdlp": True, "url": clean_url, "fmt": fmt, "is_yt": False,
                                     "title": title, "id": media_id, "channel": author, "platform": "Facebook"}
            }

        if fmt in ("video", "audio"):
            og_vid = (re.search(r'<meta[^>]+property=["\']og:video(?::secure_url)?["\'][^>]+content=["\']([^"\']+)["\']', html)
                      or re.search(r'content=["\']([^"\']+)["\'][^>]+property=["\']og:video(?::secure_url)?["\']', html))
            if og_vid:
                vurl = pyhtml.unescape(og_vid.group(1)).replace("&amp;", "&")
                if vurl and vurl.startswith("http"):
                    return {
                        "title": title,
                        "ext": "mp4",
                        "kind": "video",
                        "id": media_id,
                        "channel": author,
                        "url": vurl,
                        "platform": "Facebook",
                        "headers": fb_media_hdrs,
                        "fallback": lambda: {"direct_ytdlp": True, "url": clean_url, "fmt": fmt, "is_yt": False,
                                             "title": title, "id": media_id, "channel": author, "platform": "Facebook"}
                    }

        # A non-video page's og:image is the post media itself, not a video
        # cover. Video pages still never reach this branch.
        if not is_video_page and fmt != "audio":
            og_img = (re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']', html)
                      or re.search(r'content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']', html))
            if og_img:
                img_u = pyhtml.unescape(og_img.group(1)).replace("&amp;", "&")
                if img_u and not any(bad in img_u.lower() for bad in ("facebook_logo", "rsrc.php", "fb_logo")):
                    return {"url": img_u, "title": title, "ext": "jpg", "kind": "image",
                            "id": media_id, "channel": author, "platform": "Facebook"}

        # Some /photo?fbid=... pages omit OG tags entirely; the canonical file
        # URI still lives in the currMedia preloader.
        if not is_video_page and fmt != "audio":
            idx = html.find('"currMedia"')
            if idx != -1:
                seg = html[idx:idx + 40000].replace("\\/", "/")
                cm = (re.search(r'"uri":"(https:[^"]+?\.jpg[^"]*)"', seg)
                      or re.search(r'"uri":"(https:[^"]+)"', seg))
                if cm:
                    img_u = pyhtml.unescape(cm.group(1)).replace("&amp;", "&").replace("\\u0026", "&")
                    return {"url": img_u, "title": title, "ext": "jpg", "kind": "image",
                            "id": media_id, "channel": author, "platform": "Facebook"}
    except Exception as e:
        print(f"Facebook direct scrape note: {e}", file=sys.stderr)

    update_status("resolving", title="Preparing fallback player...")
    return {
        "direct_ytdlp": True,
        "url": clean_url,
        "fmt": fmt,
        "is_yt": False,
        "title": "Facebook Video"
    }

def resolve_pinterest(url, fmt="video"):
    update_status("resolving", title="Resolving Pinterest media...")
    clean_url = expand_shortlink_fast(url, timeout=3.5)

    if "pin.it" in clean_url.lower():
        try:
            req = urllib.request.Request(clean_url, headers={
                "User-Agent": USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
            })
            with urllib.request.urlopen(req, timeout=5) as resp:
                final_u = resp.geturl()
                if "/pin/" in final_u:
                    clean_url = final_u
        except urllib.error.HTTPError as e:
            loc = e.headers.get("Location") or e.headers.get("location")
            if loc and "/pin/" in loc:
                clean_url = loc
        except Exception:
            pass

    m = re.search(r'pin/(?:[\w-]+--)?([A-Za-z0-9_-]+)', clean_url)
    if not m:
        return {"direct_ytdlp": True, "url": clean_url, "fmt": fmt,
                "is_yt": False, "title": "Pinterest Media"}
    pin_id = m.group(1)
    pin_loaded = False

    try:
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
            "Referer": "https://www.pinterest.com/",
            "X-Pinterest-Pws-Handler": "www/[username].js",
        }
        cookie_hdr = get_cookie_header("pinterest.com")
        if cookie_hdr:
            headers["Cookie"] = cookie_hdr

        payload = {"options": {"field_set_key": "unauth_react_main_pin", "id": pin_id}}
        api_url = "https://www.pinterest.com/resource/PinResource/get/?" + urllib.parse.urlencode({
            "source_url": f"/pin/{pin_id}/",
            "data": json.dumps(payload, separators=(',', ':')),
        })
        req = urllib.request.Request(api_url, headers=headers)
        with urllib.request.urlopen(req, timeout=5) as resp:
            d = json.loads(resp.read().decode("utf-8"))
        pin = ((d.get("resource_response") or {}).get("data") or {})
        pin_loaded = True
        raw_title = pin.get("title") or pin.get("grid_title") or pin.get("description") or f"Pinterest_{pin_id}"
        title = pyhtml.unescape(re.sub(r'[\r\n\t]+', ' ', raw_title)).strip() or f"Pinterest_{pin_id}"
        author = ((pin.get("pinner") or {}).get("username") or "")
        base = {"title": title, "platform": "Pinterest", "id": pin_id, "channel": author}

        videos = (pin.get("videos") or {}).get("video_list") or {}
        if fmt not in ("image", "photo", "album") and isinstance(videos, dict) and videos:
            mp4s = [v.get("url") for k, v in videos.items() if v.get("url") and not _is_hls_url(v.get("url"))]
            if mp4s:
                return {**base, "url": mp4s[0], "ext": "mp4", "kind": "video"}
            m3u8s = [v.get("url") for k, v in videos.items() if v.get("url")]
            if m3u8s:
                return {**base, "url": m3u8s[0], "ext": "mp4", "kind": "video", "is_m3u8": True}

        story = pin.get("story_pin_data") or {}
        if fmt not in ("image", "photo", "album") and isinstance(story, dict):
            for page in (story.get("pages") or []):
                for block in (page.get("blocks") or []):
                    if int(block.get("block_type") or 0) == 3 and isinstance(block.get("video"), dict):
                        vlist = (block.get("video") or {}).get("video_list") or {}
                        mp4s = [v.get("url") for k, v in vlist.items() if v.get("url") and not _is_hls_url(v.get("url"))]
                        if mp4s:
                            return {**base, "url": mp4s[0], "ext": "mp4", "kind": "video"}
                        m3u8s = [v.get("url") for k, v in vlist.items() if v.get("url")]
                        if m3u8s:
                            return {**base, "url": m3u8s[0], "ext": "mp4", "kind": "video", "is_m3u8": True}

        if isinstance(story, dict) and fmt != "audio":
            story_imgs = []
            for page in (story.get("pages") or []):
                for block in (page.get("blocks") or []):
                    img_obj = block.get("image") or {}
                    if isinstance(img_obj, dict):
                        imgs = img_obj.get("images") or {}
                        i_url = ((imgs.get("originals") or imgs.get("orig") or {}).get("url"))
                        if i_url:
                            story_imgs.append(i_url)
            if story_imgs:
                if fmt == "video":
                    raise RuntimeError("This Pinterest pin contains images, not a video. Choose Album/Image to download it.")
                if len(story_imgs) == 1:
                    return {**base, "url": story_imgs[0], "ext": _image_ext_from_url(story_imgs[0]),
                            "kind": "image"}
                items = [{"url": u, "ext": _image_ext_from_url(u), "kind": "image"} for u in story_imgs]
                return {**base, "kind": "album", "items": items, "ext": "jpg"}

        if fmt not in ("audio", "video"):
            images = pin.get("images") or {}
            orig = images.get("orig") or {} if isinstance(images, dict) else {}
            if orig.get("url"):
                return {**base, "url": orig["url"], "ext": _image_ext_from_url(orig["url"]),
                        "kind": "image"}
        if fmt == "video" and pin_loaded:
            raise RuntimeError("This Pinterest pin contains an image, not a video. Choose Album/Image to download it.")
    except RuntimeError:
        raise
    except Exception as e:
        print(f"Pinterest API note: {e}", file=sys.stderr)

    if fmt in ("video", "audio"):
        try:
            req_html = urllib.request.Request(clean_url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req_html, timeout=4) as resp:
                p_html = resp.read().decode("utf-8", errors="ignore")
            og_vid = _meta_content(p_html, "og:video") or _meta_content(p_html, "og:video:secure_url")
            if og_vid:
                vurl = pyhtml.unescape(og_vid).replace("&amp;", "&")
                if vurl and vurl.startswith("http"):
                    return {"url": vurl, "title": f"Pinterest_{pin_id}", "ext": "mp4",
                            "kind": "video", "platform": "Pinterest", "id": pin_id}
        except Exception:
            pass

    if fmt not in ("audio", "video"):
        try:
            req_html = urllib.request.Request(clean_url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req_html, timeout=4) as resp:
                p_html = resp.read().decode("utf-8", errors="ignore")
            og_img = _meta_content(p_html, "og:image") or _meta_content(p_html, "og:image:secure_url")
            if og_img:
                img_u = pyhtml.unescape(og_img).replace("&amp;", "&")
                if img_u:
                    return {"url": img_u, "title": f"Pinterest_{pin_id}",
                            "ext": _image_ext_from_url(img_u), "kind": "image",
                            "platform": "Pinterest", "id": pin_id}
        except Exception:
            pass

    return {
        "direct_ytdlp": True,
        "url": clean_url,
        "fmt": fmt,
        "is_yt": False,
        "title": "Pinterest Media"
    }

def _reddit_post_id(url):
    m = re.search(r'/(?:comments|comment|gallery)/([A-Za-z0-9]{5,7})(?:/|$)', url or "", re.I)
    if m:
        return m.group(1)
    m = re.search(r'redd\.it/([A-Za-z0-9]{5,7})(?:/|$)', url or "", re.I)
    return m.group(1) if m else ""


def _reddit_title_from_url(url, post_id=""):
    m = re.search(r'/comments/[A-Za-z0-9]+/([^/?#]+)', url or "")
    if m:
        slug = urllib.parse.unquote(m.group(1)).replace("_", " ").strip()
        if slug:
            return slug
    return f"Reddit_{post_id}" if post_id else "Reddit Media"


def _reddit_media_from_post(post, fmt="video", url=""):
    """Normalise a Reddit post JSON object (live or archive) into media info."""
    if not isinstance(post, dict):
        return None
    title = (post.get("title") or _reddit_title_from_url(url)).strip() or "Reddit Media"
    pid = str(post.get("id") or "")
    chain = [post]
    for cp in (post.get("crosspost_parent_list") or []):
        if isinstance(cp, dict):
            chain.append(cp)

    for p in chain:
        if not isinstance(p, dict):
            continue
        gallery = p.get("media_metadata") or {}
        if isinstance(gallery, dict) and gallery and fmt != "audio":
            gallery_order = (p.get("gallery_data") or {}).get("items") or []
            ordered_ids = [it.get("media_id") for it in gallery_order
                           if isinstance(it, dict) and it.get("media_id") in gallery]
            ids = ordered_ids or list(gallery.keys())
            items = []
            for mid in ids:
                meta = (gallery.get(mid) or {})
                s_obj = (meta.get("s") or {})
                e = str(meta.get("e") or "").lower()
                if e in ("animatedimage", "redditvideo") or s_obj.get("mp4"):
                    src = s_obj.get("mp4") or s_obj.get("gif") or s_obj.get("u")
                    kind = "video" if s_obj.get("mp4") else "image"
                else:
                    src = s_obj.get("u") or s_obj.get("gif")
                    kind = "image"
                if not src:
                    continue
                src = pyhtml.unescape(str(src)).replace("&amp;", "&")
                ext = "mp4" if kind == "video" else _image_ext_from_url(src)
                items.append({"url": src, "ext": ext, "kind": kind})
            if items:
                return {"kind": "album", "items": items, "title": title,
                        "ext": "jpg", "platform": "Reddit", "id": pid,
                        "channel": p.get("author") or p.get("subreddit") or ""}

        post_url = pyhtml.unescape(p.get("url") or "").replace("&amp;", "&")
        low = post_url.lower()
        if fmt != "audio" and post_url:
            if any(e in low for e in (".jpg", ".jpeg", ".png", ".webp", ".gif")):
                ext = "png" if ".png" in low else ("gif" if ".gif" in low else "jpg")
                return {"url": post_url, "title": title, "ext": ext,
                        "kind": "image", "platform": "Reddit", "id": pid}

        for media_key in ("media", "secure_media"):
            media = p.get(media_key) or {}
            rv = media.get("reddit_video") if isinstance(media, dict) else None
            if not isinstance(rv, dict) or not rv:
                continue
            # HLS carries the separate audio track; fallback_url is video-only.
            hls_url = rv.get("hls_url")
            if hls_url:
                return {"url": hls_url, "title": title, "ext": "mp4", "kind": "video",
                        "is_m3u8": True, "platform": "Reddit", "id": pid,
                        "headers": {"User-Agent": USER_AGENT}}
            fallback = rv.get("fallback_url")
            if fallback:
                return {"url": fallback, "title": title, "ext": "mp4", "kind": "video",
                        "platform": "Reddit", "id": pid,
                        "headers": {"User-Agent": USER_AGENT}}

        preview_video = (((p.get("preview") or {}).get("reddit_video_preview")) or {})
        if isinstance(preview_video, dict) and preview_video.get("fallback_url"):
            return {"url": preview_video["fallback_url"], "title": title, "ext": "mp4",
                    "kind": "video", "platform": "Reddit", "id": pid,
                    "headers": {"User-Agent": USER_AGENT}}

        if fmt in ("photo", "image", "album"):
            preview_imgs = ((p.get("preview") or {}).get("images")) or []
            if preview_imgs:
                src_u = (((preview_imgs[0] or {}).get("source")) or {}).get("url")
                if src_u:
                    clean_src = pyhtml.unescape(src_u).replace("&amp;", "&")
                    ext = "png" if ".png" in clean_src.lower() else "jpg"
                    return {"url": clean_src, "title": title, "ext": ext,
                            "kind": "image", "platform": "Reddit", "id": pid}
    return None


def _fetch_reddit_archive(post_id):
    """Read post metadata from a public Reddit archive when reddit.com blocks us."""
    if not post_id:
        return None
    endpoints = [
        f"https://arctic-shift.photon-reddit.com/api/posts/ids?ids={urllib.parse.quote(post_id)}",
        f"https://api.pullpush.io/reddit/search/submission/?ids={urllib.parse.quote(post_id)}",
    ]
    for ep in endpoints:
        try:
            req = urllib.request.Request(ep, headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/json",
            })
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            rows = data.get("data") if isinstance(data, dict) else None
            if not isinstance(rows, list):
                continue
            for row in rows:
                if isinstance(row, dict) and (not post_id or str(row.get("id")) == post_id):
                    return row
        except Exception as e:
            print(f"Reddit archive source note ({urllib.parse.urlparse(ep).hostname}): {e}", file=sys.stderr)
    return None


def resolve_reddit(url, fmt="video"):
    update_status("resolving", title="Resolving Reddit media...")
    clean_url = expand_shortlink_fast(url, timeout=3.5)
    post_id = _reddit_post_id(clean_url)

    p = urllib.parse.urlparse(clean_url)
    clean_path = p.path.rstrip("/")
    # Reddit's JSON endpoint accepts a trailing slash before `.json` but the
    # path segment must not be empty, so normalise both shapes explicitly.
    if clean_path.endswith("/.json"):
        clean_path = clean_path[:-6] + ".json"
    elif clean_path.endswith(".json"):
        pass
    elif clean_path:
        clean_path += "/.json"

    cookie_hdr = get_cookie_header("reddit.com")
    hdrs = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/127.0.0.0 Safari/537.36",
        "Accept": "application/json,text/html,*/*",
        "Referer": "https://www.reddit.com/"
    }
    if cookie_hdr:
        hdrs["Cookie"] = cookie_hdr

    try:
        rs_url = f"https://rapidsave.com/info?url={urllib.parse.quote(clean_url)}"
        rs_req = urllib.request.Request(rs_url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(rs_req, timeout=5) as r:
            rs_html = r.read().decode("utf-8", errors="ignore")
        # rapidsave reshuffles its markup regularly, so match on the download
        # URL shape first (stable) and fall back to a class-based anchor.
        rs_match = (
            re.search(r'href=["\'](https?://(?:sd|d)\.rapidsave\.com/download\.php\?[^"\']+)["\']', rs_html)
            or re.search(r'href=["\']([^"\']*rapidsave\.com/download\.php\?[^"\']+)["\']', rs_html)
            or re.search(r'<a[^>]+class=["\'][^"\']*download[^"\']*["\'][^>]+href=["\']([^"\']+)["\']', rs_html)
        )
        if rs_match:
            dl_url = pyhtml.unescape(rs_match.group(1)).replace("&amp;", "&")
            if dl_url.startswith("//"):
                dl_url = "https:" + dl_url
            if not dl_url.startswith("http"):
                dl_url = urllib.parse.urljoin(rs_url, dl_url)
            query = urllib.parse.parse_qs(urllib.parse.urlparse(dl_url).query)
            video_url = (query.get("video_url") or [""])[0].strip()
            audio_url = (query.get("audio_url") or [""])[0].strip()
            if audio_url.lower() in ("false", "0", "none", "null"):
                audio_url = ""
            media_re = r'^https?://v\.redd\.it/[A-Za-z0-9]+/.+\.mp4(?:\?.*)?$'
            if not re.match(media_re, video_url):
                raise RuntimeError("rapidsave returned no playable video")
            if audio_url and not re.match(media_re, audio_url):
                audio_url = ""
            h2 = re.search(r'<h2[^>]*>(.*?)</h2>', rs_html, re.S)
            if h2:
                title = pyhtml.unescape(re.sub(r'<[^>]+>', '', h2.group(1))).strip()
            else:
                title = _reddit_title_from_url(clean_url, post_id)
            item = {"url": video_url, "title": title or _reddit_title_from_url(clean_url, post_id),
                    "ext": "mp4", "kind": "video", "platform": "Reddit", "id": post_id,
                    "headers": {"User-Agent": USER_AGENT, "Referer": "https://www.reddit.com/"}}
            if audio_url:
                item["audio_url"] = audio_url
            return item
    except Exception as re_err:
        print(f"Reddit rapidsave mirror note: {re_err}", file=sys.stderr)

    candidates_urls = [
        f"https://old.reddit.com{clean_path}",
        f"https://www.reddit.com{clean_path}"
    ]

    def fetch_reddit_candidate(c_url):
        req = urllib.request.Request(c_url, headers=hdrs)
        with urllib.request.urlopen(req, timeout=3.5) as resp:
            raw_text = resp.read().decode("utf-8", errors="ignore")
            if raw_text.strip().startswith(("[", "{")):
                return json.loads(raw_text)
        return None

    try:
        from concurrent.futures import ThreadPoolExecutor, as_completed
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(fetch_reddit_candidate, cu) for cu in candidates_urls]
            for f in as_completed(futures):
                try:
                    data = f.result()
                    if isinstance(data, list) and data:
                        post_root = ((data[0] or {}).get("data") or {})
                        children = post_root.get("children") or [{}]
                        post = ((children[0] or {}).get("data")) or {}
                        info = _reddit_media_from_post(post, fmt, clean_url)
                        if info:
                            return info
                except Exception:
                    continue
    except Exception as e:
        print(f"Reddit JSON candidates note: {e}", file=sys.stderr)

    # reddit.com frequently answers 403 to mobile/carrier IPs. The public
    # archives keep the same post JSON (including hls_url), so use them when
    # the live endpoint is unavailable.
    if post_id:
        update_status("resolving", title="Checking Reddit archive...")
        archived = _fetch_reddit_archive(post_id)
        if archived:
            info = _reddit_media_from_post(archived, fmt, clean_url)
            if info:
                return info

    return {
        "direct_ytdlp": True,
        "url": clean_url,
        "fmt": fmt,
        "is_yt": False,
        "title": _reddit_title_from_url(clean_url, post_id)
    }

def resolve_twitter(url, fmt="video"):
    update_status("resolving", title="Resolving X/Twitter post...")
    clean_url = expand_shortlink_fast(url, timeout=3.5)

    m = re.search(r'status/(\d+)', clean_url)
    if not m:
        return {
            "direct_ytdlp": True,
            "url": clean_url,
            "fmt": fmt,
            "is_yt": False,
            "title": "X Media"
        }
    status_id = m.group(1)
    m_auth = re.search(r'(?:twitter|x)\.com/([^/?#]+)/status', clean_url)
    author = m_auth.group(1) if m_auth and m_auth.group(1) not in ("i", "intent", "search") else ""

    # Pick one cookie jar and keep it consistent. Mixing `ct0` from one domain
    # with an `auth_token` from another produces a session X always rejects, and
    # a header built from a different filter can leak an unrelated cookie.
    jars = [load_cookies("x.com"), load_cookies("twitter.com")]
    cookies_map = next((j for j in jars if j.get("auth_token") and j.get("ct0")), {}) \
        or next((j for j in jars if j), {})
    cookie_hdr = "; ".join(f"{k}={v}" for k, v in cookies_map.items()) if cookies_map else ""

    csrf = cookies_map.get("ct0")
    auth_token = cookies_map.get("auth_token")

    if csrf and auth_token and cookie_hdr:
        try:
            update_status("resolving", title="Contacting X API...")
            bearer = "AAAAAAAAAAAAAAAAAAAAANRILgAAAAAAnNwIzUejRCOuH5E6I8xnZz4puTs%3D1Zv7ttfk8LF81IUq16cHjhLTvJu4FA33AGWWjCpTnA"
            api_endpoint = "https://x.com/i/api/graphql/2ICDjqPd81tulZcYrtpTuQ/TweetResultByRestId"
            variables = {"tweetId": status_id, "withCommunity": False, "includePromotedContent": False, "withVoice": False}
            features = {
                "creator_subscriptions_tweet_preview_api_enabled": True,
                "tweetypie_unmention_optimization_enabled": True,
                "responsive_web_edit_tweet_api_enabled": True,
                "graphql_is_translatable_rweb_tweet_is_translatable_enabled": True,
                "view_counts_everywhere_api_enabled": True,
                "longform_notetweets_consumption_enabled": True,
                "responsive_web_graphql_exclude_directive_enabled": True,
                "verified_phone_label_enabled": False,
                "responsive_web_graphql_timeline_navigation_enabled": True,
            }
            query = urllib.parse.urlencode({
                "variables": json.dumps(variables, separators=(",", ":")),
                "features": json.dumps(features, separators=(",", ":"))
            })
            req_url = f"{api_endpoint}?{query}"
            gql_hdrs = {
                "authorization": f"Bearer {bearer}",
                "x-twitter-auth-type": "OAuth2Session",
                "x-twitter-client-language": "en",
                "x-twitter-active-user": "yes",
                "x-csrf-token": csrf,
                "cookie": cookie_hdr,
                "user-agent": USER_AGENT,
                "accept": "*/*",
                "referer": "https://x.com/"
            }
            req = urllib.request.Request(req_url, headers=gql_hdrs)
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            result = ((data.get("data") or {}).get("tweetResult") or {}).get("result") or {}
            legacy = ((result.get("tweet") or {}).get("legacy") if isinstance(result.get("tweet"), dict) else result.get("legacy")) or {}
            media_list = (legacy.get("extended_entities") or {}).get("media") or (legacy.get("entities") or {}).get("media") or []
            if not media_list:
                quoted = ((result.get("quoted_status_result") or {}).get("result") or {})
                quoted = quoted.get("tweet") if isinstance(quoted.get("tweet"), dict) else quoted
                qlegacy = (quoted.get("legacy") or {})
                media_list = (qlegacy.get("extended_entities") or {}).get("media") or (qlegacy.get("entities") or {}).get("media") or []
            if media_list:
                title = legacy.get("full_text") or f"Tweet_{status_id}"
                fb_lambda = lambda: {"direct_ytdlp": True, "url": clean_url, "fmt": fmt, "is_yt": False, "title": title, "channel": author, "id": status_id, "platform": "Twitter"}
                has_video_in_media = False
                images = []
                for media in media_list:
                    mtype = str(media.get("type") or "").lower()
                    if mtype in ("video", "animated_gif"):
                        has_video_in_media = True
                        variants = (media.get("video_info") or {}).get("variants", [])
                        mp4s = [v for v in variants if v.get("content_type") == "video/mp4" and v.get("url")]
                        if mp4s:
                            mp4s.sort(key=lambda x: int(x.get("bitrate") or 0), reverse=True)
                            if fmt == "audio":
                                return {"url": mp4s[-1]["url"], "title": title, "ext": "mp4", "kind": "video", "id": status_id, "channel": author, "platform": "Twitter", "fallback": fb_lambda}
                            return {"url": mp4s[0]["url"], "title": title, "ext": "mp4", "kind": "video", "id": status_id, "channel": author, "platform": "Twitter", "fallback": fb_lambda}
                    elif mtype == "photo":
                        p_url = media.get("media_url_https")
                        if p_url:
                            images.append(_twimg_orig(p_url))
                if has_video_in_media:
                    return fb_lambda()
                if images and fmt != "audio":
                    fb_album = lambda: {"direct_ytdlp": True, "url": clean_url, "fmt": "album", "is_yt": False, "title": title, "channel": author, "id": status_id, "platform": "Twitter"}
                    if len(images) == 1:
                        return {"url": images[0], "title": title, "ext": "jpg", "kind": "image", "id": status_id, "channel": author, "platform": "Twitter", "fallback": fb_album}
                    return {"images": images, "title": title, "ext": "jpg", "kind": "album", "id": status_id, "channel": author, "platform": "Twitter", "fallback": fb_album}
        except Exception as e:
            print(f"Twitter GraphQL API note: {e}", file=sys.stderr)

    # Only fxtwitter is kept as a guest mirror. vxtwitter answers 403 to every
    # request and the syndication endpoint returns `{}` without a valid signed
    # token, so querying them only added latency before falling through.
    guest_endpoints = [
        f"https://api.fxtwitter.com/status/{status_id}",
    ]

    def query_guest_ep(ep):
        req = urllib.request.Request(ep, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=3.5) as resp:
            return ep, json.loads(resp.read().decode("utf-8"))

    results = []
    update_status("resolving", title="Trying mirror endpoints...")
    from concurrent.futures import ThreadPoolExecutor, as_completed
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = {pool.submit(query_guest_ep, ep): ep for ep in guest_endpoints}
        for f in as_completed(futures):
            try:
                ep, data = f.result()
                if data and isinstance(data, dict):
                    results.append((ep, data))
            except Exception:
                continue

    def _pick_mp4(candidates, want_audio=False):
        """Return the best MP4 from variant dicts; lowest for audio requests."""
        mp4s = []
        for c in candidates:
            if not isinstance(c, dict):
                continue
            formats = c.get("formats") or []
            if isinstance(formats, list):
                for f in formats:
                    if not isinstance(f, dict) or not f.get("url"):
                        continue
                    if str(f.get("container") or f.get("content_type") or "").lower() in ("mp4", "video/mp4") or str(f.get("url","")).lower().split("?")[0].endswith(".mp4"):
                        mp4s.append(f)
            url = c.get("url")
            if url and str(url).lower().split("?")[0].endswith(".mp4"):
                mp4s.append(c)
        if not mp4s:
            return None
        mp4s.sort(key=lambda c: int(c.get("bitrate") or 0), reverse=not want_audio)
        return mp4s[0].get("url")

    def _fx_media(data):
        """Normalise an fxtwitter v2 payload into (videos, photos).

        fxtwitter moved from flat `video_url` / `media_extended` fields to a
        nested `tweet.media.{videos,photos}` object. Both shapes are accepted
        so older mirror deployments keep working.
        """
        tweet = (data.get("tweet") or {})
        media = (tweet.get("media") or {})
        videos = list(media.get("videos") or [])
        photos = [_twimg_orig(p.get("url")) for p in (media.get("photos") or []) if (p or {}).get("url")]
        # A quote/repost can carry the only downloadable media. Prefer the
        # outer post when it has media; otherwise fall back to the quote.
        quote_media = (((tweet.get("quote") or {}).get("media")) or {})
        if not videos:
            videos = list(quote_media.get("videos") or [])
        if not photos:
            photos = [_twimg_orig(p.get("url")) for p in (quote_media.get("photos") or []) if (p or {}).get("url")]

        for m in (data.get("media_extended") or []):
            m = (m or {})
            mtype = str(m.get("type", "")).lower()
            if mtype in ("video", "gif", "animated_gif"):
                videos.append(m)
            elif mtype == "image" and m.get("url"):
                photos.append(_twimg_orig(m.get("url")))

        if data.get("video_url"):
            videos.append({"url": data["video_url"]})
        if not photos and data.get("mediaURLs"):
            photos = [_twimg_orig(u) for u in (data.get("mediaURLs") or []) if u and u not in photos]
        return videos, photos

    has_video_indicator = False
    for ep, data in results:
        data = (data or {})
        if data.get("code") not in (None, 200):
            continue
        tweet_fallback = (data.get("tweet") or {})
        title = data.get("text") or tweet_fallback.get("text") or f"Tweet_{status_id}"
        g_auth = ((((data.get("tweet") or {}).get("author") or {}).get("screen_name"))
                  or ((data.get("author") or {}).get("screen_name"))
                  or data.get("user_screen_name") or author)
        fb_lambda = lambda: {"direct_ytdlp": True, "url": clean_url, "fmt": fmt, "is_yt": False, "title": title, "channel": g_auth, "id": status_id, "platform": "Twitter"}

        v_url = None
        if "fxtwitter" in ep or "vxtwitter" in ep:
            videos, _ = _fx_media(data)
            if videos:
                has_video_indicator = True
                v_url = _pick_mp4(videos, want_audio=(fmt == "audio"))
        elif "syndication" in ep:
            for md in (data.get("mediaDetails") or []):
                md = (md or {})
                if str(md.get("type", "")).lower() in ("video", "animated_gif"):
                    has_video_indicator = True
                    variants = ((md.get("video_info") or {}).get("variants")) or []
                    if not v_url:
                        v_url = _pick_mp4(variants)
            if ((data.get("video") or {}).get("variants")):
                has_video_indicator = True
                if not v_url:
                    v_url = _pick_mp4(((data.get("video") or {}).get("variants")) or [])

        if v_url:
            return {"url": v_url, "title": title, "ext": "mp4", "kind": "video", "id": status_id, "channel": g_auth, "platform": "Twitter", "fallback": fb_lambda}

    if has_video_indicator:
        return {
            "direct_ytdlp": True,
            "url": clean_url,
            "fmt": fmt,
            "is_yt": False,
            "title": f"Tweet_{status_id}",
            "id": status_id,
            "channel": author,
            "platform": "Twitter"
        }

    if fmt == "audio":
        for ep, data in results:
            data = (data or {})
            if "fxtwitter" in ep or "vxtwitter" in ep:
                _, photos = _fx_media(data)
                if photos:
                    raise RuntimeError("Cannot extract audio: this post only contains photos/images.")

    if fmt != "audio":
        for ep, data in results:
            data = (data or {})
            tweet_fallback_p = (data.get("tweet") or {})
            title = data.get("text") or tweet_fallback_p.get("text") or f"Tweet_{status_id}"
            g_auth = ((((data.get("tweet") or {}).get("author") or {}).get("screen_name"))
                      or ((data.get("author") or {}).get("screen_name"))
                      or data.get("user_screen_name") or author)
            fb_lambda = lambda: {"direct_ytdlp": True, "url": clean_url, "fmt": fmt, "is_yt": False, "title": title, "channel": g_auth, "id": status_id, "platform": "Twitter"}

            photos = []
            if "fxtwitter" in ep or "vxtwitter" in ep:
                _, photos = _fx_media(data)
            elif "syndication" in ep:
                photos = [(p or {}).get("url") for p in (data.get("photos") or []) if (p or {}).get("url")]

            if photos:
                fb_album = lambda: {"direct_ytdlp": True, "url": clean_url, "fmt": "album", "is_yt": False, "title": title, "channel": g_auth, "id": status_id, "platform": "Twitter"}
                if len(photos) == 1:
                    return {"url": photos[0], "title": title, "ext": "jpg", "kind": "image", "id": status_id, "channel": g_auth, "platform": "Twitter", "fallback": fb_album}
                return {"images": photos, "title": title, "ext": "jpg", "kind": "album", "id": status_id, "channel": g_auth, "platform": "Twitter", "fallback": fb_album}

    return {
        "direct_ytdlp": True,
        "url": clean_url,
        "fmt": fmt,
        "is_yt": False,
        "title": f"Tweet_{status_id}",
        "id": status_id,
        "channel": author,
        "platform": "Twitter"
    }

YTDLP_DOWNLOAD_URL = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp"
YTDLP_SUMS_URL = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/SHA2-256SUMS"
YTDLP_ASSET_NAME = "yt-dlp"

def _repack_pyc(src_zip, dst_zip):
    import tempfile
    import compileall
    import zipfile
    with tempfile.TemporaryDirectory() as tmpdir:
        with zipfile.ZipFile(src_zip, "r") as z:
            z.extractall(tmpdir)
        compileall.compile_dir(tmpdir, force=True, quiet=1, legacy=True)
        for root, dirs, files in os.walk(tmpdir):
            for f in files:
                if f.endswith(".py"):
                    os.remove(os.path.join(root, f))
        with open(dst_zip, "wb") as of:
            of.write(b"#!/usr/bin/env python3\n")
            with zipfile.ZipFile(of, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
                for root, dirs, files in os.walk(tmpdir):
                    for f in files:
                        full = os.path.join(root, f)
                        z.write(full, os.path.relpath(full, tmpdir))

def get_or_download_ytdlp():
    candidates = [
        "/data/adb/modules/hyperdl/bin/yt-dlp",
        "/data/adb/modules/hyperdl/system/bin/yt-dlp",
        "/data/adb/modules_update/hyperdl/bin/yt-dlp",
        "/data/adb/modules_update/hyperdl/system/bin/yt-dlp",
        os.path.join(CONF_DIR, "bin", "yt-dlp"),
        os.path.join(CONF_DIR, "yt-dlp"),
    ]
    for c in candidates:
        if os.path.isfile(c) and os.access(c, os.X_OK):
            return c

    # Do not fall back to whatever `yt-dlp` happens to be on PATH: that
    # executable runs as root and may be an unverified host/Termux copy. The
    # module always ships a pinned build; a missing one is repaired with the
    # verified download below.
    target_dir = os.path.join(CONF_DIR, "bin")
    os.makedirs(target_dir, exist_ok=True)
    target_path = os.path.join(target_dir, "yt-dlp")
    tmp_path = target_path + ".downloading"

    update_status("resolving", title="Downloading utility components...")
    try:
        # The extractor runs with root privileges, so an unverified payload is
        # not acceptable. Verify against the published SHA2-256SUMS first.
        payload, digest = _fetch_verified_ytdlp()
    except Exception as exc:
        try:
            os.remove(tmp_path)
        except Exception:
            pass
        raise RuntimeError(f"Could not download a verified media utility: {exc}")

    try:
        with open(tmp_path, "wb") as f:
            f.write(payload)
        os.chmod(tmp_path, 0o755)

        try:
            opt_path = tmp_path + ".opt"
            _repack_pyc(tmp_path, opt_path)
            os.replace(opt_path, tmp_path)
            os.chmod(tmp_path, 0o755)
        except Exception as opt_err:
            print(f"Bytecode optimizer note: {opt_err}", file=sys.stderr)

        os.replace(tmp_path, target_path)

        try:
            digest_path = os.path.join(CONF_DIR, "ytdlp.sha256")
            tmp_digest = digest_path + f".tmp.{os.getpid()}"
            with open(tmp_digest, "w") as f:
                f.write(digest + "\n")
            os.replace(tmp_digest, digest_path)
            os.chmod(digest_path, 0o644)
        except Exception:
            pass

        return target_path
    except Exception:
        try:
            os.remove(tmp_path)
        except Exception:
            pass
        raise

def get_ytdlp_local_version():
    ytdlp_bin = get_or_download_ytdlp()
    py_bin = get_python_binary()
    try:
        res = subprocess.run([py_bin, ytdlp_bin, "--version"], capture_output=True, text=True, timeout=5, env=get_runtime_env())
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    except Exception:
        pass
    return "Unknown"

def check_ytdlp_version_api():
    cur_ver = get_ytdlp_local_version()
    latest_ver = cur_ver
    try:
        req = urllib.request.Request("https://github.com/yt-dlp/yt-dlp/releases/latest", method="HEAD", headers={"User-Agent": USER_AGENT})
        opener = urllib.request.build_opener(urllib.request.HTTPRedirectHandler)
        with opener.open(req, timeout=6) as r:
            latest_ver = r.geturl().split("/")[-1].strip()
    except Exception as e:
        print(f"Check ytdlp release note: {e}", file=sys.stderr)

    has_update = bool(cur_ver and latest_ver and cur_ver != "Unknown" and cur_ver != latest_ver)
    return {
        "current": cur_ver,
        "latest": latest_ver,
        "has_update": has_update
    }

def _fetch_verified_ytdlp():
    """Download the latest yt-dlp and verify it against the published checksum.

    The extractor runs with full root privileges on the device, so an
    unverified payload is an unacceptable supply-chain risk. Returns the
    sha256 digest that the caller can record once the update lands.
    """
    def _get(url, timeout):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()

    sums = _get(YTDLP_SUMS_URL, 20).decode("utf-8", "replace")
    want = ""
    for line in sums.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[-1].lstrip("*") == YTDLP_ASSET_NAME:
            want = parts[0].strip().lower()
            break
    if not want:
        raise RuntimeError("Could not read the yt-dlp checksum list")

    payload = _get(YTDLP_DOWNLOAD_URL, 90)
    got = hashlib.sha256(payload).hexdigest()
    if got != want:
        raise RuntimeError("yt-dlp checksum mismatch, refusing to install")
    return payload, got


def perform_ytdlp_update():
    import tempfile
    target_paths = [
        "/data/adb/modules/hyperdl/bin/yt-dlp",
        "/data/adb/modules/hyperdl/system/bin/yt-dlp",
        "/data/adb/modules_update/hyperdl/bin/yt-dlp",
        "/data/adb/modules_update/hyperdl/system/bin/yt-dlp",
        os.path.join(CONF_DIR, "bin", "yt-dlp"),
    ]

    with tempfile.TemporaryDirectory() as tmpdir:
        raw_dl = os.path.join(tmpdir, "raw_ytdlp")
        try:
            payload, digest = _fetch_verified_ytdlp()
        except Exception as e:
            return {"success": False, "error": humanize_error(e)}
        with open(raw_dl, "wb") as f:
            f.write(payload)

        opt_path = os.path.join(tmpdir, "opt_ytdlp")
        _repack_pyc(raw_dl, opt_path)

        py_bin = get_python_binary()
        ver_res = subprocess.run([py_bin, opt_path, "--version"], capture_output=True, text=True, timeout=5, env=get_runtime_env())
        if ver_res.returncode != 0 or not ver_res.stdout.strip():
            return {"success": False, "error": "Verification failed after optimization"}

        new_ver = ver_res.stdout.strip()

        updated_any = False
        for tp in target_paths:
            if not os.path.isdir(os.path.dirname(tp)):
                continue
            tmp_tp = tp + ".updating"
            try:
                shutil.copyfile(opt_path, tmp_tp)
                os.chmod(tmp_tp, 0o755)
                # Atomic replacement avoids ETXTBSY when the old binary is
                # still mapped by a running download.
                os.replace(tmp_tp, tp)
                updated_any = True
            except Exception:
                try:
                    os.remove(tmp_tp)
                except Exception:
                    pass

        if not updated_any:
            cb = os.path.join(CONF_DIR, "bin")
            os.makedirs(cb, exist_ok=True)
            tp = os.path.join(cb, "yt-dlp")
            tmp_tp = tp + ".updating"
            shutil.copyfile(opt_path, tmp_tp)
            os.chmod(tmp_tp, 0o755)
            os.replace(tmp_tp, tp)

        try:
            digest_path = os.path.join(CONF_DIR, "ytdlp.sha256")
            tmp_digest = digest_path + f".tmp.{os.getpid()}"
            with open(tmp_digest, "w") as f:
                f.write(digest + "\n")
            os.replace(tmp_digest, digest_path)
            os.chmod(digest_path, 0o644)
        except Exception:
            pass

        return {"success": True, "version": new_ver}

def get_module_local_prop():
    candidates = [
        "/data/adb/modules/hyperdl/module.prop",
        "/data/adb/modules_update/hyperdl/module.prop",
    ]
    # Fallbacks only matter when module.prop is unreadable. Keep them at 0 so a
    # failed read reports "update available" instead of silently pretending the
    # device is current and hiding a real release.
    props = {"version": "", "versionCode": "0"}
    for p in candidates:
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if "=" in line and not line.startswith("#"):
                            k, v = line.split("=", 1)
                            props[k.strip()] = v.strip()
                break
            except Exception:
                pass
    return props

def check_module_update():
    local_props = get_module_local_prop()
    cur_ver = local_props.get("version") or ""
    try:
        cur_code = int(local_props.get("versionCode") or 0)
    except (ValueError, TypeError):
        cur_code = 0

    res = {
        "current_version": cur_ver,
        "current_code": cur_code,
        "latest_version": cur_ver,
        "latest_code": cur_code,
        "has_update": False,
        "zip_url": "",
        "changelog": "",
        "notes": ""
    }

    try:
        req = urllib.request.Request(UPDATE_METADATA_URL, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            latest_ver = data.get("version", cur_ver)
            try:
                latest_code = int(data.get("versionCode", cur_code))
            except (ValueError, TypeError):
                latest_code = cur_code
            res["latest_version"] = latest_ver
            res["latest_code"] = latest_code
            res["zip_url"] = data.get("zipUrl", "")
            res["changelog"] = data.get("changelog", "")
            res["notes"] = data.get("notes", "")

            if latest_code > cur_code or (latest_code == cur_code and latest_ver != cur_ver):
                res["has_update"] = True
    except Exception as e:
        print(f"Check module update error: {e}", file=sys.stderr)
        res["error"] = str(e)

    return res

def get_python_binary():
    py_candidates = [
        "/data/adb/modules/hyperdl/runtime/bin/python3",
        "/data/adb/modules_update/hyperdl/runtime/bin/python3",
        sys.executable,
        "/system/bin/python3",
        "/system/xbin/python3",
        "/data/adb/modules/python/bin/python3",
        "/data/adb/ap/bin/python3",
        "/data/adb/ksu/bin/python3",
        "python3"
    ]
    for p in py_candidates:
        if p and os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return "python3"

def _resolve_runtime_dir():
    for d in (
        "/data/adb/modules/hyperdl/runtime",
        "/data/adb/modules_update/hyperdl/runtime"
    ):
        if os.path.isdir(d):
            return d
    return None

def get_runtime_env():
    env = dict(os.environ)
    rd = _resolve_runtime_dir()
    if rd:
        env["PATH"] = f"{rd}/bin:/data/adb/modules/hyperdl/bin:/data/adb/modules/hyperdl/system/bin:" + env.get("PATH", "/system/bin")
        env["LD_LIBRARY_PATH"] = f"{rd}/lib"
        env["PYTHONHOME"] = rd
        env["PYTHONPATH"] = f"{rd}/lib/python314.zip:{rd}/lib/python3.14/lib-dynload:{rd}/lib/python3.14"
        env["SSL_CERT_FILE"] = f"{rd}/lib/cacert.pem"
    return env


def ytdlp_tls_args():
    """Disable certificate checks only when no CA bundle is available.

    The module ships ``cacert.pem``, so normal installs keep full TLS
    verification. A development checkout without ``runtime/`` still works,
    which is why the old unconditional ``--no-check-certificates`` existed.
    """
    cert = get_runtime_env().get("SSL_CERT_FILE")
    if cert and os.path.isfile(cert):
        return []
    return ["--no-check-certificates"]

def ytdlp_cache_args():
    """Point yt-dlp at a persistent cache directory.

    Running as root leaves HOME unset, so yt-dlp otherwise keeps no filesystem
    cache. A shared, module-owned cache lets the resolution probe warm the
    signature/player work that the following download would repeat, which is
    most of the gap between "resolve" and the first byte for YouTube and other
    yt-dlp sources.
    """
    try:
        os.makedirs(YTDLP_CACHE_DIR, mode=0o700, exist_ok=True)
    except Exception:
        # Let yt-dlp create it itself; a non-writable path only costs the cache.
        pass
    return ["--cache-dir", YTDLP_CACHE_DIR]

def get_ffmpeg_env():
    env = dict(os.environ)
    rd = _resolve_runtime_dir()
    if not rd:
        rd = "/data/adb/modules/hyperdl/runtime"
    # System paths come first so platform libraries (e.g. liblzma needed by
    # libunwindstack) always resolve to the system copy. The bundled dir stays
    # as fallback for libraries only the module provides (libav* and friends).
    # Bundled-first ordering is known to break linking on stock devices.
    env["LD_LIBRARY_PATH"] = f"/system/lib64:/system/lib:{rd}/lib"
    env["PATH"] = f"{rd}/bin:/data/adb/modules/hyperdl/bin:/data/adb/modules/hyperdl/system/bin:/system/bin:/system/xbin:" + env.get("PATH", "")
    return env

def get_ffmpeg_binary():
    candidates = [
        "/data/adb/modules/hyperdl/runtime/bin/ffmpeg",
        "/data/adb/modules_update/hyperdl/runtime/bin/ffmpeg",
        "/data/adb/modules/hyperdl/runtime/bin/ffmpeg.bin",
        "/data/adb/modules_update/hyperdl/runtime/bin/ffmpeg.bin",
        "/data/adb/modules/hyperdl/bin/ffmpeg",
        "/data/adb/modules/hyperdl/system/bin/ffmpeg",
        "/system/bin/ffmpeg",
        "/system/xbin/ffmpeg",
    ]
    env = get_ffmpeg_env()
    for c in candidates:
        if os.path.isfile(c) and os.access(c, os.X_OK):
            try:
                r = subprocess.run([c, "-version"], capture_output=True, timeout=5, env=env)
                if r.returncode == 0:
                    return c
            except Exception:
                pass
    w = shutil.which("ffmpeg")
    if w:
        try:
            r = subprocess.run([w, "-version"], capture_output=True, timeout=5, env=env)
            if r.returncode == 0:
                return w
        except Exception:
            pass
    return None

def get_ffprobe_binary():
    candidates = [
        "/data/adb/modules/hyperdl/runtime/bin/ffprobe",
        "/data/adb/modules_update/hyperdl/runtime/bin/ffprobe",
        "/data/adb/modules/hyperdl/runtime/bin/ffprobe.bin",
        "/data/adb/modules_update/hyperdl/runtime/bin/ffprobe.bin",
        "/data/adb/modules/hyperdl/bin/ffprobe",
        "/data/adb/modules/hyperdl/system/bin/ffprobe",
        "/system/bin/ffprobe",
        "/system/xbin/ffprobe",
    ]
    env = get_ffmpeg_env()
    for c in candidates:
        if os.path.isfile(c) and os.access(c, os.X_OK):
            try:
                r = subprocess.run([c, "-version"], capture_output=True, timeout=5, env=env)
                if r.returncode == 0:
                    return c
            except Exception:
                pass
    w = shutil.which("ffprobe")
    if w:
        try:
            r = subprocess.run([w, "-version"], capture_output=True, timeout=5, env=env)
            if r.returncode == 0:
                return w
        except Exception:
            pass
    return None

def _bsky_image_url(url):
    """Force the Bluesky CDN to serve JPEG instead of WebP bytes."""
    u = str(url or "")
    if "cdn.bsky.app" in u and not u.endswith("@jpeg"):
        return u + "@jpeg"
    return u


def resolve_bluesky(url, fmt="video"):
    update_status("resolving", title="Resolving Bluesky media...")
    m = re.search(r'bsky\.app/profile/([^/?#]+)/post/([^/?#]+)', url)
    if not m:
        return {"direct_ytdlp": True, "url": url, "fmt": fmt, "platform": "Bluesky"}
    actor, rkey = m.group(1), m.group(2)
    api_url = f"https://public.api.bsky.app/xrpc/app.bsky.feed.getPostThread?uri=at://{actor}/app.bsky.feed.post/{rkey}&depth=0"
    try:
        req = urllib.request.Request(api_url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8"))

        post = (data.get("thread") or {}).get("post") or {}
        author_info = post.get("author") or {}
        author = author_info.get("handle") or actor
        author_did = author_info.get("did") or ""
        raw_text = ((post.get("record") or {}).get("text") or "").strip()
        clean_text = re.sub(r'[\r\n\t]+', ' ', raw_text).strip()
        title = clean_text[:60].strip() if clean_text else f"Bluesky post by {author}"
        title = title or f"Bluesky_{rkey}"

        embed = post.get("embed") or {}
        if embed.get("$type") == "app.bsky.embed.recordWithMedia#view":
            embed = embed.get("media") or {}

        embed_type = embed.get("$type", "")
        playlist_url = embed.get("playlist") if isinstance(embed, dict) else None

        # Prefer the original blob: the HLS master caps most videos at 720p.
        record_embed = ((post.get("record") or {}).get("embed") or {})
        if isinstance(record_embed, dict) and record_embed.get("$type") == "app.bsky.embed.recordWithMedia":
            record_embed = record_embed.get("media") or {}
        blob_cid = ""
        if isinstance(record_embed, dict):
            video_rec = record_embed.get("video") or {}
            if isinstance(video_rec, dict):
                ref = video_rec.get("ref") or {}
                if isinstance(ref, dict):
                    blob_cid = ref.get("$link") or ""
        blob_url = ""
        if blob_cid and author_did:
            blob_url = "https://bsky.social/xrpc/com.atproto.sync.getBlob?" + urllib.parse.urlencode({
                "did": author_did, "cid": blob_cid,
            })

        if fmt not in ("photo", "image", "album") and (blob_url or playlist_url or "video" in embed_type):
            if blob_url:
                item = {"url": blob_url, "title": title, "id": rkey, "ext": "mp4",
                        "kind": "video", "platform": "Bluesky", "author": author,
                        "channel": author}
                if playlist_url:
                    item["fallback"] = lambda: {"url": playlist_url, "title": title, "id": rkey,
                                                "ext": "mp4", "kind": "video", "is_m3u8": True,
                                                "platform": "Bluesky", "author": author,
                                                "channel": author}
                return item
            if playlist_url:
                return {
                    "url": playlist_url,
                    "title": title,
                    "id": rkey,
                    "ext": "mp4",
                    "is_m3u8": True,
                    "platform": "Bluesky",
                    "author": author,
                    "channel": author
                }

        images = embed.get("images") or []
        if images and fmt == "audio":
            raise RuntimeError("This Bluesky post only contains photos; there is no audio track.")
        if images and fmt == "video":
            raise RuntimeError("This Bluesky post only contains photos, not a video. Choose Album/Image to download it.")
        if images and fmt != "audio":
            if len(images) == 1:
                img0 = (images[0] or {})
                img_url = _bsky_image_url(img0.get("fullsize") or img0.get("thumb"))
                if img_url:
                    return {
                        "url": img_url,
                        "title": title,
                        "id": rkey,
                        "ext": "jpg",
                        "kind": "image",
                        "platform": "Bluesky",
                        "author": author,
                        "channel": author
                    }
            items = []
            for img in images:
                img = (img or {})
                i_url = _bsky_image_url(img.get("fullsize") or img.get("thumb"))
                if i_url:
                    items.append({"url": i_url, "ext": "jpg", "kind": "image"})
            return {
                "kind": "album",
                "items": items,
                "title": title,
                "id": rkey,
                "ext": "jpg",
                "platform": "Bluesky",
                "author": author,
                "channel": author
            }

    except RuntimeError:
        raise
    except Exception as e:
        print(f"Bluesky API note: {e}", file=sys.stderr)

    return {"direct_ytdlp": True, "url": url, "fmt": fmt, "is_yt": False, "title": f"Bluesky_{rkey}", "platform": "Bluesky"}


def resolve_threads(url, fmt="video"):
    update_status("resolving", title="Resolving Threads media...")
    m = re.search(r'threads\.(?:net|com)/(?:@[^/]+/post|t)/([A-Za-z0-9_-]+)', url)
    post_id = m.group(1) if m else hashlib.md5(url.encode()).hexdigest()[:8]
    m_auth = re.search(r'threads\.(?:net|com)/@([^/]+)', url)
    author = m_auth.group(1) if m_auth else None

    hdrs = {
        "User-Agent": "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9"
    }
    cookie_hdr = get_cookie_header("threads.net") or get_cookie_header("threads.com")
    if cookie_hdr:
        hdrs["Cookie"] = cookie_hdr

    def _fetch(page_url):
        req = urllib.request.Request(page_url, headers=hdrs)
        with urllib.request.urlopen(req, timeout=6) as resp:
            return resp.geturl(), resp.read().decode("utf-8", errors="ignore")

    parsed = urllib.parse.urlparse(url)
    title = ""
    html = ""
    try:
        final_url, html = _fetch(url)
        if not author:
            fa = re.search(r'threads\.(?:net|com)/@([^/]+)/post', final_url)
            if fa:
                author = fa.group(1)
        raw_title = (_meta_content(html, "og:description")
                     or _meta_content(html, "og:title")
                     or _meta_content(html, "twitter:description") or "")
        title = pyhtml.unescape(re.sub(r'[\r\n\t]+', ' ', raw_title)).strip()
        if title.lower() in ("threads", "threads • log in"):
            title = ""
    except Exception as e:
        print(f"Threads page note: {e}", file=sys.stderr)

    # Meta removed og:video from Threads pages, but the public /embed endpoint
    # still server-renders the real <video><source> tags for a post.
    base = parsed._replace(query="", fragment="").geturl().rstrip("/")
    if not base.endswith("/embed"):
        base += "/embed"
    embed_html = ""
    try:
        _, embed_html = _fetch(base)
    except Exception as e:
        print(f"Threads embed note: {e}", file=sys.stderr)

    sources = []
    if embed_html:
        for src in re.findall(r'<source[^>]+src=["\']([^"\']+)["\']', embed_html):
            src = pyhtml.unescape(src).replace("&amp;", "&")
            if src.startswith("http") and src not in sources:
                sources.append(src)
        if not sources:
            for src in re.findall(r'"video_versions"\s*:\s*\[.*?"url"\s*:\s*"([^"]+)"', embed_html, re.S):
                src = src.replace("\\/", "/")
                if src.startswith("http") and src not in sources:
                    sources.append(src)

    if sources:
        base_info = {"title": title or f"Threads_{post_id}", "id": post_id,
                     "channel": author, "platform": "Threads"}
        if len(sources) == 1:
            return {**base_info, "url": sources[0], "ext": "mp4", "kind": "video"}
        return {**base_info, "kind": "album", "ext": "mp4",
                "items": [{"url": src, "ext": "mp4", "kind": "video"} for src in sources]}

    if fmt in ("photo", "image", "album"):
        images = []
        if embed_html:
            for src in re.findall(r'<img[^>]+src=["\']([^"\']+)["\']', embed_html):
                src = pyhtml.unescape(src).replace("&amp;", "&")
                if src.startswith("http") and "cdninstagram" in src and src not in images:
                    images.append(src)
        if not images:
            images = [pyhtml.unescape(u).replace("&amp;", "&")
                      for u in re.findall(r'property=["\']og:image["\']\s+content=["\']([^"\']+)["\']', html)]
        if images:
            if len(images) == 1:
                return {"url": images[0], "title": title or f"Threads_{post_id}",
                        "ext": "jpg", "kind": "image", "id": post_id, "channel": author,
                        "platform": "Threads"}
            return {"images": images, "title": title or f"Threads_{post_id}",
                    "ext": "jpg", "kind": "album", "id": post_id, "channel": author,
                    "platform": "Threads"}

    if fmt == "audio":
        raise RuntimeError("This Threads post only contains photos; there is no audio track.")
    raise RuntimeError("Threads returned no downloadable media. The post may be private, deleted, or require login.")


def _dns_is_poisoned(host):
    """Detect ISP-level DNS poisoning for a known-good host.

    Indonesian ISPs (Kominfo trustpos blocking) answer some media domains with
    a sinkhole address that refuses connections, while public DNS resolvers
    still return the real CDN. Distinguishing the two matters because the fix
    (DoH) is automatic, and a plain `Connection refused` error reads like a
    module bug to the user.
    """
    try:
        local = {r[4][0] for r in socket.getaddrinfo(host, 443)}
    except Exception:
        return False
    if not local:
        return False
    trusted = set()
    try:
        import json as _json
        for ep in ("https://1.1.1.1/dns-query?name={}&type=A",
                   "https://8.8.8.8/resolve?name={}&type=A"):
            try:
                req = urllib.request.Request(
                    ep.format(host),
                    headers={"Accept": "application/dns-json", "User-Agent": USER_AGENT})
                with urllib.request.urlopen(req, timeout=3.5) as r:
                    data = _json.loads(r.read().decode("utf-8", "replace"))
                for a in data.get("Answer", []):
                    if a.get("type") == 1 and a.get("data"):
                        trusted.add(a["data"])
                if trusted:
                    break
            except Exception:
                continue
    except Exception:
        return False
    if not trusted:
        return False
    return not (local & trusted)


def _normalize_streamable_url(raw):
    """Repair the mixed absolute/relative URLs Streamable returns.

    The API now emits values such as ``https:https://cdn...`` and ``//cdn...``
    depending on the edge that served the request. Both shapes are valid JSON
    strings but unusable by urllib, so normalize them to one https URL.
    """
    u = str(raw or "").strip()
    for _ in range(3):
        low = u.lower()
        if low.startswith(("https:http://", "https:https://", "http:http://", "http:https://")):
            u = u.split(":", 1)[1]
        else:
            break
    if u.startswith("//"):
        u = "https:" + u
    elif u and not re.match(r'(?i)^https?://', u):
        u = "https://" + u.lstrip("/")
    return u


def resolve_streamable(url, fmt="video"):
    update_status("resolving", title="Resolving Streamable media...")
    m = re.search(r'streamable\.com/(?:(?:e|o)/)?([A-Za-z0-9]{2,})', url)
    if not m:
        return {"direct_ytdlp": True, "url": url, "fmt": fmt, "is_yt": False, "title": "Streamable Video"}
    vid_id = m.group(1)
    try:
        req = urllib.request.Request(f"https://api.streamable.com/videos/{vid_id}", headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=6) as resp:
            d = json.loads(resp.read().decode("utf-8"))
        title = d.get("title") or f"Streamable_{vid_id}"
        files = d.get("files") or {}
        for key in ("mp4", "mp4-720", "mp4-mobile", "original"):
            f = files.get(key) or {}
            if f.get("url"):
                mp4_url = _normalize_streamable_url(f["url"])
                if mp4_url and re.match(r'(?i)^https?://', mp4_url):
                    return {"url": mp4_url, "title": title, "ext": "mp4", "kind": "video", "id": vid_id, "platform": "Streamable"}
    except Exception as e:
        print(f"Streamable API note: {e}", file=sys.stderr)
        if _dns_is_poisoned("api.streamable.com"):
            raise RuntimeError(
                "Streamable is blocked by your network provider's DNS. "
                "Public DNS resolves it correctly, so this is not a module fault. "
                "Try a different network or a DNS-over-HTTPS / VPN setup.")
    return {"direct_ytdlp": True, "url": url, "fmt": fmt, "is_yt": False, "title": f"Streamable_{vid_id}", "platform": "Streamable"}


def _fetch_json_url(url, headers=None, timeout=8):
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json, text/plain, */*"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))

def resolve_tube8(url, fmt="video"):
    update_status("resolving", title="Resolving Tube8 media...")
    clean = url.split("#", 1)[0].split("?", 1)[0]
    ids = re.findall(r'/(\d{3,})(?:/|$)', clean)
    vid_id = ids[-1] if ids else hashlib.md5(url.encode()).hexdigest()[:8]
    base = {"title": f"Tube8_{vid_id}", "id": vid_id, "platform": "Tube8",
            "ext": "mp4", "kind": "video"}
    hdrs = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Cookie": "age_verified=1",
    }
    try:
        req = urllib.request.Request(url, headers=hdrs)
        with urllib.request.urlopen(req, timeout=8) as resp:
            page_url = resp.geturl()
            html = resp.read(600000).decode("utf-8", "ignore")
    except Exception as e:
        print(f"Tube8 page note: {e}", file=sys.stderr)
        return {"direct_ytdlp": True, "url": url, "fmt": fmt, "is_yt": False,
                "title": base["title"], "platform": "Tube8", "id": vid_id}

    raw_title = _meta_content(html, "og:title") or ""
    if not raw_title:
        mt = re.search(r'<title[^>]*>(.*?)</title>', html, re.I | re.S)
        raw_title = mt.group(1) if mt else ""
    if raw_title:
        base["title"] = re.sub(r'\s+', ' ', pyhtml.unescape(raw_title)).strip() or base["title"]

    m = re.search(r'"mediaDefinitions"\s*:', html)
    if not m:
        print("Tube8 page note: media definitions missing", file=sys.stderr)
        return {"direct_ytdlp": True, "url": url, "fmt": fmt, "is_yt": False,
                "title": base["title"], "platform": "Tube8", "id": vid_id}
    try:
        defs, _ = json.JSONDecoder().raw_decode(html[m.end():].lstrip())
    except Exception as e:
        print(f"Tube8 manifest note: {e}", file=sys.stderr)
        return {"direct_ytdlp": True, "url": url, "fmt": fmt, "is_yt": False,
                "title": base["title"], "platform": "Tube8", "id": vid_id}

    api_hdrs = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json, text/plain, */*",
        "Referer": page_url,
        "Cookie": "age_verified=1",
    }
    mp4_variants = []
    hls_master = ""
    for d in (defs if isinstance(defs, list) else []):
        if not isinstance(d, dict):
            continue
        api_url = d.get("videoUrl")
        if not api_url:
            continue
        try:
            payload = _fetch_json_url(api_url, api_hdrs)
        except Exception as e:
            print(f"Tube8 manifest fetch note: {e}", file=sys.stderr)
            continue
        entries = payload if isinstance(payload, list) else [payload]
        for ent in entries:
            if not isinstance(ent, dict):
                continue
            vurl = pyhtml.unescape(str(ent.get("videoUrl") or "").replace("\\/", "/"))
            if not vurl.startswith("http"):
                continue
            kind = str(ent.get("format") or d.get("format") or "").lower()
            if "hls" in kind or ".m3u8" in vurl.lower():
                if not hls_master:
                    hls_master = vurl
            else:
                try:
                    quality = int(ent.get("quality") or ent.get("height") or 0)
                except Exception:
                    quality = 0
                mp4_variants.append((quality, vurl))

    candidates = []
    seen = set()
    for quality, vurl in sorted(mp4_variants, key=lambda x: x[0], reverse=True):
        if vurl in seen:
            continue
        seen.add(vurl)
        candidates.append({"url": vurl, "label": f"MP4 {quality}p" if quality else "MP4"})
    if candidates:
        item = {**base, "url": candidates[0]["url"], "candidates": candidates}
        if hls_master:
            def _tube8_hls(base=base, hls_master=hls_master):
                return {**base, "url": hls_master, "is_m3u8": True}
            item["fallback"] = _tube8_hls
        return item
    if hls_master:
        return {**base, "url": hls_master, "is_m3u8": True}
    print("Tube8 resolution note: no streams found", file=sys.stderr)
    return {"direct_ytdlp": True, "url": url, "fmt": fmt, "is_yt": False,
            "title": base["title"], "platform": "Tube8", "id": vid_id}

def resolve_beeg(url, fmt="video"):
    update_status("resolving", title="Resolving Beeg media...")
    m = re.search(r'beeg\.com/(?:video/)?-?(\d+)', url)
    if not m:
        return {"direct_ytdlp": True, "url": url, "fmt": fmt, "is_yt": False,
                "title": "Beeg video", "platform": "Beeg"}
    vid_id = m.group(1)
    base = {"title": f"Beeg_{vid_id}", "id": vid_id, "platform": "Beeg",
            "ext": "mp4", "kind": "video"}
    facts = None
    try:
        facts = _fetch_json_url(f"https://store.externulls.com/facts/file/{vid_id}")
        file_info = facts.get("file") or {}
        for row in (file_info.get("data") or []):
            if (isinstance(row, dict) and row.get("cd_column") == "sf_name"
                    and row.get("cd_value")):
                base["title"] = str(row["cd_value"]).strip() or base["title"]
                break
    except Exception as e:
        print(f"Beeg metadata note: {e}", file=sys.stderr)

    try:
        play_req = urllib.request.Request(
            f"https://store.externulls.com/video/play_url/{vid_id}",
            headers={"User-Agent": USER_AGENT, "Accept": "*/*",
                     "Referer": "https://beeg.com/"})
        with urllib.request.urlopen(play_req, timeout=8) as resp:
            rel = resp.read().decode("utf-8", "replace").strip()
        if rel:
            m3u8_url = rel if rel.startswith("http") else "https://video.beeg.com/" + rel.lstrip("/")
            return {**base, "url": m3u8_url, "is_m3u8": True,
                    "headers": {"Referer": "https://beeg.com/"}}
    except Exception as e:
        print(f"Beeg play_url note: {e}", file=sys.stderr)

    # Older API responses carried hls_resources inline; keep that path alive.
    if isinstance(facts, dict):
        file_info = facts.get("file") or {}
        resources = file_info.get("hls_resources")
        if not resources:
            for fact in (facts.get("fc_facts") or []):
                if isinstance(fact, dict) and fact.get("hls_resources"):
                    resources = fact["hls_resources"]
                    break
        if isinstance(resources, dict):
            for _, uri in resources.items():
                if uri:
                    m3u8_url = "https://video.beeg.com/" + str(uri).lstrip("/")
                    return {**base, "url": m3u8_url, "is_m3u8": True,
                            "headers": {"Referer": "https://beeg.com/"}}

    return {"direct_ytdlp": True, "url": url, "fmt": fmt, "is_yt": False,
            "title": base["title"], "platform": "Beeg", "id": vid_id}

def resolve_japaneseporn(url, fmt="video"):
    update_status("resolving", title="Resolving Japaneseporn media...")
    m = re.search(r'japaneseporn\.xxx/(?:u|video)/(\d+)', url)
    vid_id = m.group(1) if m else hashlib.md5(url.encode()).hexdigest()[:8]
    base = {"title": f"Japaneseporn_{vid_id}", "id": vid_id,
            "platform": "Japaneseporn", "ext": "mp4", "kind": "video"}
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    base_hdrs = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }

    def _fetch(page_url, referer=None):
        hdrs = dict(base_hdrs)
        if referer:
            hdrs["Referer"] = referer
        req = urllib.request.Request(page_url, headers=hdrs)
        with opener.open(req, timeout=8) as resp:
            return resp.geturl(), resp.read(700000).decode("utf-8", "ignore")

    try:
        final_url, page = _fetch(url)
        if len(page) < 8000 and re.search(r'name=["\']wr["\']', page):
            sep = "&" if "?" in url else "?"
            final_url, page = _fetch(url + sep + "wr=noref", referer=url)
    except Exception as e:
        print(f"Japaneseporn page note: {e}", file=sys.stderr)
        return {"direct_ytdlp": True, "url": url, "fmt": fmt, "is_yt": False,
                "title": base["title"], "platform": "Japaneseporn", "id": vid_id}

    raw_title = _meta_content(page, "og:title") or ""
    if not raw_title:
        mt = re.search(r'<title[^>]*>(.*?)</title>', page, re.I | re.S)
        raw_title = mt.group(1) if mt else ""
    if raw_title:
        base["title"] = re.sub(r'\s+', ' ', pyhtml.unescape(raw_title)).strip() or base["title"]

    video_url = ""
    for key in ("video_url_hd", "video_url"):
        mk = re.search(rf'{key}\s*:\s*["\']([^"\']+)["\']', page)
        if not mk:
            continue
        val = pyhtml.unescape(mk.group(1).replace("\\/", "/"))
        if val.startswith("http"):
            video_url = val
            break
    if not video_url:
        mm = re.search(r'https?://[^"\'\s<>]+/get_file/[^"\'\s<>]+\.mp4[^"\'\s<>]*', page)
        if mm:
            video_url = pyhtml.unescape(mm.group(0).replace("\\/", "/"))
    if not video_url:
        print("Japaneseporn page note: no video url found", file=sys.stderr)
        return {"direct_ytdlp": True, "url": url, "fmt": fmt, "is_yt": False,
                "title": base["title"], "platform": "Japaneseporn", "id": vid_id}

    video_hdrs = {
        "User-Agent": USER_AGENT,
        "Referer": final_url,
        "Accept": "video/webm,video/mp4,*/*;q=0.8",
    }
    cookie_hdr = "; ".join(f"{c.name}={c.value}" for c in cj)
    if cookie_hdr:
        video_hdrs["Cookie"] = cookie_hdr
    return {**base, "url": video_url, "headers": video_hdrs}

def resolve_bilibili(url, fmt="video"):
    """Hand Bilibili to the native yt-dlp extractor.

    The public `web-interface/view` API answers HTTP 412 to every anonymous
    request unless the caller reproduces Bilibili's WBI request signature
    (`w_rid`/`wts` HMAC over the sorted query with keys scraped from `nav`).
    Cookies, a real `buvid3`, and a browser user agent are not enough. yt-dlp
    already implements that signing, so scraping here only produced a dead 412
    round trip before falling back anyway. Short links still get expanded so the
    cached probe key and the saved sidecar carry the canonical watch URL.
    """
    update_status("resolving", title="Resolving Bilibili media...")
    clean_url = url
    if "b23.tv" in url.lower():
        clean_url = expand_shortlink_fast(url, timeout=4.0)

    m_bv = re.search(r'/(BV[A-Za-z0-9]+)', clean_url)
    m_av = re.search(r'/av(\d+)', clean_url)
    title = f"Bilibili_{m_bv.group(1) if m_bv else ('av' + m_av.group(1) if m_av else 'Video')}"

    return {
        "direct_ytdlp": True,
        "url": clean_url,
        "fmt": fmt,
        "is_yt": False,
        "title": title,
        "platform": "Bilibili"
    }

def resolve_ytdlp(url, fmt="video", is_yt=False):
    return {
        "direct_ytdlp": True,
        "url": url,
        "fmt": fmt,
        "is_yt": is_yt,
        "title": "Media"
    }

def resolve_youtube_post(url):
    m = re.search(r'youtube\.com/post/([A-Za-z0-9_-]+)', url)
    post_id = m.group(1) if m else hashlib.md5(url.encode()).hexdigest()[:8]
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=5) as resp:
            html = resp.read().decode("utf-8", errors="ignore")

        m_data = re.search(r'var ytInitialData = ({.*?});</script>', html)
        if not m_data:
            return None
        data = json.loads(m_data.group(1))
        s = json.dumps(data)

        raw_thumbs = re.findall(r'\"backstageImageRenderer\":\s*\{\"image\":\s*\{\"thumbnails\":\s*(\[.*?\])', s)
        images = []
        for rt in raw_thumbs:
            try:
                th_list = json.loads(rt)
                if th_list:
                    images.append(th_list[-1]["url"])
            except Exception:
                pass

        title = "YouTube Post"
        content_m = re.search(r'\"contentText\":\s*\{\"runs\":\s*(\[.*?\])\}', s)
        if content_m:
            try:
                runs = json.loads(content_m.group(1))
                t = "".join(r.get("text", "") for r in runs).strip()
                if t:
                    title = t
            except Exception:
                pass

        author = "YouTube"
        author_m = re.search(r'\"authorText\":\s*\{.*?\"runs\":\s*\[\{\"text\":\s*\"(.*?)\"', s) or re.search(r'\"authorText\":\s*\{\"simpleText\":\s*\"(.*?)\"', s)
        if author_m:
            author = author_m.group(1)

        if images:
            if len(images) == 1:
                return {"url": images[0], "title": title, "ext": "jpg", "kind": "image", "id": post_id, "platform": "YouTube", "channel": author}
            return {"images": images, "title": title, "ext": "jpg", "kind": "album", "id": post_id, "platform": "YouTube", "channel": author}
    except Exception as e:
        print(f"YouTube community post note: {e}", file=sys.stderr)
    return None

def resolve_youtube(url, fmt="video"):
    if "/post/" in url.lower():
        post_res = resolve_youtube_post(url)
        if post_res:
            return post_res
    return {
        "direct_ytdlp": True,
        "url": url,
        "fmt": fmt,
        "is_yt": True,
        "title": "YouTube Media"
    }

def _is_range_error(err):
    """Return True only for a genuine HTTP 416 range failure.

    A loose `"416" in text and "range" in text` check also matched unrelated
    messages (a byte count such as `filesize 416 KB` next to the word "range"),
    which triggered a pointless full purge and restart of a healthy download.
    """
    low = (err or "").lower()
    if "416" not in low:
        return False
    return bool(
        re.search(r'http error 416', low)
        or re.search(r'416[^0-9]{0,12}range not satisfiable', low)
        or re.search(r'requested range not satisfiable', low)
    )


def _purge_stale_partials(outdir, since):
    """Delete partial files written by the failed attempt that started at `since`.

    Partials are junk only when the failed run just touched them: the signed
    stream URL moved on, so its byte offsets no longer line up. Anything older
    than the run (someone's earlier download still waiting to resume) must be
    left alone, so the comparison is `mtime >= since` matched against the run
    start rather than a fixed window.
    """
    try:
        for root, _, fnames in os.walk(outdir):
            for fn in fnames:
                if not fn.endswith((".part", ".ytdl", ".temp")):
                    continue
                full_p = os.path.join(root, fn)
                try:
                    if os.path.getmtime(full_p) >= (since - 1):
                        os.remove(full_p)
                except Exception:
                    pass
    except Exception:
        pass


def download_with_ytdlp_direct(url, outdir, fmt="video", format_id=None, height=None,
                               is_playlist=False, audio_format=None,
                               playlist_start=None, playlist_end=None,
                               sub_langs=None, is_yt=None, vault_hint=None,
                               headers=None, out_path=None):
    url = str(url or "").strip()
    if not re.match(r'(?i)^https?://', url):
        raise RuntimeError("Unsupported media URL scheme")
    ok, err_msg = check_storage_space(outdir, 100 * 1024 * 1024)
    if not ok:
        update_status("error", error=err_msg)
        return None

    ytdlp_bin = get_or_download_ytdlp()
    py_bin = get_python_binary()

    cookie_arg = ["--cookies", COOKIES_PATH] if os.path.exists(COOKIES_PATH) else []
    ffmpeg_bin = get_ffmpeg_binary()
    ffmpeg_arg = ["--ffmpeg-location", ffmpeg_bin] if ffmpeg_bin else []
    hdr_args = []
    for hk, hv in (headers or {}).items():
        if hv:
            hdr_args += ["--add-header", f"{hk}:{hv}"]

    # Audio extraction always shells out to FFmpeg, so bail out early with a
    # clear message instead of letting yt-dlp die mid-run on a cryptic note.
    if fmt == "audio" and not ffmpeg_bin:
        msg = "Audio conversion requires FFmpeg, but it is not working. Please verify module installation, reboot, then try again."
        update_status("error", error=msg)
        raise RuntimeError(msg)
    if fmt == "audio" and not get_ffprobe_binary():
        msg = "Audio conversion requires FFprobe, but it is not working. Please verify module installation, reboot, then try again."
        update_status("error", error=msg)
        raise RuntimeError(msg)

    node_bin = None
    for nc in ["/system/bin/node", "/system/xbin/node"]:
        if os.path.isfile(nc) and os.access(nc, os.X_OK):
            node_bin = nc
            break
    if not node_bin:
        node_bin = shutil.which("node")
    js_arg = ["--js-runtimes", f"node:{node_bin}"] if node_bin else []

    target_audio_fmt = audio_format
    if not target_audio_fmt:
        audio_conf = "/data/adb/hyperdl/audio_format.conf"
        if os.path.exists(audio_conf):
            try:
                with open(audio_conf, "r") as af:
                    c = af.read().strip().lower()
                    if c in ("mp3", "flac", "m4a", "opus"):
                        target_audio_fmt = c
            except Exception:
                pass
    if not target_audio_fmt:
        target_audio_fmt = "mp3"

    if fmt == "audio":
        # Never start these selectors with `ba/`: that alias matches
        # `bestaudio/best` first and makes every later [ext=...] preference
        # unreachable (m4a used to download Opus and re-encode it).
        if target_audio_fmt == "flac":
            format_arg = ["-f", "bestaudio/best", "-x", "--audio-format", "flac", "--audio-quality", "0"]
        elif target_audio_fmt == "m4a":
            format_arg = ["-f", "bestaudio[ext=m4a]/bestaudio/best", "-x", "--audio-format", "m4a", "--audio-quality", "0"]
        elif target_audio_fmt == "opus":
            format_arg = ["-f", "bestaudio[ext=webm]/bestaudio/best", "-x", "--audio-format", "opus", "--audio-quality", "0"]
        else:
            format_arg = ["-f", "bestaudio/best", "-x", "--audio-format", "mp3", "--audio-quality", "0"]
    elif fmt in ("album", "photo", "image"):
        format_arg = []
    elif format_id and not height:
        format_arg = ["-f", format_id]
    elif height:
        try:
            h = int(height)
        except (TypeError, ValueError):
            raise RuntimeError(f"Unsupported height value: {height}")
        if ffmpeg_bin:
            format_arg = [
                "-f",
                f"bestvideo[height<={h}][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<={h}]+bestaudio/bestvideo[width<={h}]+bestaudio/best[height<={h}]/best[width<={h}]/best",
                "--merge-output-format", "mp4"
            ]
        else:
            format_arg = ["-f", f"best[height<={h}][ext=mp4]/best[height<={h}]/best[width<={h}]/best"]
    else:
        if ffmpeg_bin:
            format_arg = ["-f", "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best[ext=mp4]/best", "--merge-output-format", "mp4"]
        else:
            format_arg = ["-f", "best[ext=mp4]/best"]

    target_dir, is_vault = resolve_ytdlp_target(outdir, url, vault_hint=vault_hint)
    os.makedirs(target_dir, exist_ok=True)
    if is_vault:
        out_tpl = os.path.join(target_dir, "%(title).60s_%(id)s.%(ext)s")
    else:
        out_tpl = os.path.join(
            target_dir,
            "%(extractor_key,extractor|Media)s/%(channel,uploader,uploader_id|Media)s/%(playlist_index)s_%(title).60s_%(id)s.%(ext)s"
        ) if is_playlist else os.path.join(
            target_dir,
            "%(extractor_key,extractor|Media)s/%(channel,uploader,uploader_id|Media)s/%(title).60s_%(id)s.%(ext)s"
        )
    if out_path:
        out_tpl = out_path

    extra_dl_args = []
    host = _url_host(url)
    # YouTube links ride on short-lived signed URLs, so a resumed Range
    # request often lands past the fresh file size and dies with HTTP 416.
    # Stick to default .part handling here and recover explicitly below.
    if _host_in(host, ("youtube.com", "youtu.be")):
        extra_dl_args = []
    elif not _is_hls_url(url):
        extra_dl_args = ["--continue", "--concurrent-fragments", "4", "--http-chunk-size", "10M"]
    else:
        # Keep yt-dlp's default .part handling for HLS too. `--no-part` wrote
        # the final .mp4 directly, so an interrupted run left a truncated file
        # that looked complete to the library scanner.
        extra_dl_args = []

    playlist_arg = ["--yes-playlist"] if is_playlist else ["--no-playlist"]
    range_arg = []
    if is_playlist:
        try:
            if playlist_start and int(playlist_start) > 0:
                range_arg += ["--playlist-start", str(int(playlist_start))]
        except (TypeError, ValueError):
            pass
        try:
            if playlist_end and int(playlist_end) > 0:
                range_arg += ["--playlist-end", str(int(playlist_end))]
        except (TypeError, ValueError):
            pass
    sub_arg = []
    if sub_langs and fmt == "video":
        langs = re.sub(r"[^A-Za-z0-9,_\-.]+", "", str(sub_langs)).strip(",")
        if langs:
            # Automatic captions are advertised by the probe, so request them
            # too and convert whatever yt-dlp downloads into real .srt files.
            sub_arg = [
                "--write-subs", "--write-auto-subs",
                "--sub-langs", langs,
                "--sub-format", "srt/best",
                "--convert-subs", "srt",
            ]

    if is_yt is None:
        _h = host
        is_yt = (_h == "youtu.be" or _h == "youtube.com"
                 or _h.endswith(".youtube.com"))
    else:
        is_yt = bool(is_yt)
    if is_yt:
        cookie_attempts = [[], cookie_arg] if cookie_arg else [[]]
    else:
        cookie_attempts = [cookie_arg, []] if cookie_arg else [[]]
    range_retry_done = False
    recovery_args = []
    attempt_idx = 0
    env = get_runtime_env()
    tls_args = ytdlp_tls_args()
    while attempt_idx < len(cookie_attempts):
        active_cookies = cookie_attempts[attempt_idx]
        cmd = [
            py_bin,
            ytdlp_bin,
            "--no-warnings",
        ] + tls_args + ytdlp_cache_args() + playlist_arg + range_arg + sub_arg + [
            "--no-mtime",
            "--buffer-size", "256k",
            "--extractor-retries", "3",
            "--socket-timeout", "15",
            "--newline",
            "--progress-template", "download:%(progress._percent_str)s|%(progress._downloaded_bytes_str)s|%(progress._total_bytes_str)s|%(progress._total_bytes_estimate_str)s|%(progress._speed_str)s|%(info.title)s|%(progress._eta_str)s",
            "-o", out_tpl,
        ] + extra_dl_args + recovery_args + js_arg + ffmpeg_arg + hdr_args + format_arg + active_cookies + [url]

        t_proc_start = time.time()
        init_title = "Connecting to YouTube..." if is_yt else "Connecting to media stream..."
        update_status("resolving", percent=0, title=init_title)
        proc = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

        stderr_lines = []
        def _drain_stderr():
            try:
                for eline in proc.stderr:
                    stderr_lines.append(eline)
                    # yt-dlp can emit thousands of warning lines on a broken
                    # playlist; keep the tail that the error message needs.
                    if len(stderr_lines) > 400:
                        del stderr_lines[:200]
            except Exception:
                pass

        t_err = threading.Thread(target=_drain_stderr, daemon=True)
        t_err.start()

        title = "Media"
        downloaded_file = None
        for line in proc.stdout:
            line = line.strip()
            if "|" in line:
                clean_l = line[9:] if line.startswith("download:") else line
                parts = clean_l.split("|")
                pct_str = parts[0].replace("%", "").strip()
                try:
                    pct = int(float(pct_str))
                except Exception:
                    pct = 0
                dl_str = parts[1].strip() if len(parts) > 1 else ""
                tot_str = parts[2].strip() if len(parts) > 2 else ""
                est_str = parts[3].strip() if len(parts) > 3 else ""
                spd_str = parts[4].strip() if len(parts) > 4 else ""
                if len(parts) > 5 and parts[5].strip() and title == "Media":
                    title = parts[5].strip()
                eta_str = parts[6].strip() if len(parts) > 6 else ""
                if eta_str in ("N/A", "NA", "none", "None", "null", "Unknown"):
                    eta_str = ""

                if tot_str in ("N/A", "NA", "none", "None", "null", ""):
                    if est_str and est_str not in ("N/A", "NA", "none", "None", "null"):
                        tot_str = est_str if est_str.startswith("~") else f"~{est_str.strip()}"
                    else:
                        tot_str = ""

                if dl_str in ("N/A", "NA", "none", "None", "null"):
                    dl_str = ""
                if spd_str in ("N/A", "NA", "none", "None", "null"):
                    spd_str = ""

                update_status("downloading", percent=pct, downloaded=dl_str, total=tot_str, speed=spd_str, title=title, eta=eta_str)
            elif "[download] Destination:" in line:
                downloaded_file = line.replace("[download] Destination:", "").strip()
                title = os.path.splitext(os.path.basename(downloaded_file))[0]
            elif "[Merger] Merging formats into" in line:
                downloaded_file = line.replace("[Merger] Merging formats into", "").strip().strip('"')
                title = os.path.splitext(os.path.basename(downloaded_file))[0]
                update_status("downloading", percent=99, speed="", title=f"{title} (Merging formats...)")
            elif "[ExtractAudio] Destination:" in line:
                downloaded_file = line.replace("[ExtractAudio] Destination:", "").strip().strip('"')
                title = os.path.splitext(os.path.basename(downloaded_file))[0]
                update_status("downloading", percent=99, speed="", title=f"{title} (Extracting audio...)")
            elif "[download]" in line and "has already been downloaded" in line:
                m_dl = re.search(r'\[download\]\s+(.*?)\s+has already been downloaded', line)
                if m_dl:
                    downloaded_file = m_dl.group(1).strip().strip('"')
                    title = os.path.splitext(os.path.basename(downloaded_file))[0]

        proc.wait()
        t_err.join(timeout=1.5)
        if proc.returncode != 0:
            err = "".join(stderr_lines).strip()
            if _is_range_error(err) and not range_retry_done:
                range_retry_done = True
                recovery_args = ["--no-continue"]
                _purge_stale_partials(target_dir, t_proc_start)
                update_status("downloading", percent=0, title="Retrying download from start...")
                continue
            if active_cookies and attempt_idx == 0:
                print(f"yt-dlp failed with cookies, retrying without cookies: {err[-120:]}", file=sys.stderr)
                update_status("downloading", percent=0, title="Retrying download without cookies...")
                attempt_idx += 1
                continue
            raise RuntimeError(f"yt-dlp failed: {err[-200:]}")
        break

    if fmt in ("album", "image", "photo", "gif"):
        allowed_exts = IMAGE_FILE_EXTS
    elif fmt == "audio":
        allowed_exts = AUDIO_FILE_EXTS
    else:
        allowed_exts = VIDEO_FILE_EXTS

    # With subtitle sidecars yt-dlp can print a Destination line for a .srt
    # after the real media file. Never let that replace the video/audio path,
    # and never adopt a directory or an unrelated thumbnail in the fallback.
    target_real = os.path.realpath(target_dir)
    target_prefix = target_real.rstrip(os.sep) + os.sep
    if downloaded_file:
        dl_real = os.path.realpath(downloaded_file)
        dl_ext = os.path.splitext(downloaded_file)[1].lower()
        inside_target = (dl_real == target_real or
                         dl_real.startswith(target_prefix))
        if not inside_target or not os.path.isfile(downloaded_file) or dl_ext not in allowed_exts:
            downloaded_file = None
        elif not _is_inside_vault(target_dir) and _is_inside_vault(dl_real):
            # A public request must never adopt a file that happens to sit in
            # the hidden vault tree, even if yt-dlp printed its path.
            downloaded_file = None

    if not downloaded_file:
        candidates = []
        for r, dnames, fnames in os.walk(target_dir):
            # Never wander into .vault or any other hidden staging directory.
            dnames[:] = [d for d in dnames if not d.startswith('.')]
            for fn in fnames:
                if fn.startswith('.') or not fn.lower().endswith(allowed_exts):
                    continue
                if any(fn.endswith(bad) for bad in ('.part', '.ytdl', '.temp', '.tmp', '.raw')):
                    continue
                full_p = os.path.join(r, fn)
                try:
                    if os.path.islink(full_p):
                        continue
                    if os.path.getmtime(full_p) >= t_proc_start - 10:
                        candidates.append(full_p)
                except Exception:
                    pass
        if candidates:
            candidates.sort(key=os.path.getmtime, reverse=True)
            downloaded_file = candidates[0]
            title = os.path.splitext(os.path.basename(downloaded_file))[0]

    if downloaded_file and os.path.exists(downloaded_file):
        scan_media_file(downloaded_file)
        save_source_sidecar(downloaded_file, url)
        update_status("completed", percent=100, title=title, file_path=downloaded_file)
        return downloaded_file

    raise RuntimeError("Media file not found after download completed")

def _probe_cache_path():
    return os.path.join(CACHE_DIR, "probe_cache.json")

def _load_probe_cache():
    try:
        with open(_probe_cache_path(), "r") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {}

def _save_probe_cache(cache):
    try:
        os.makedirs(CACHE_DIR, mode=0o700, exist_ok=True)
        tmp = _probe_cache_path() + f".tmp.{os.getpid()}"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(cache, f)
        os.replace(tmp, _probe_cache_path())
        try:
            os.chmod(_probe_cache_path(), 0o600)
        except Exception:
            pass
    except Exception:
        pass

def _pick_thumbnail(data):
    """Pick the single best thumbnail URL from a yt-dlp info dict.

    Returns "" when none is usable. Only the URL string is kept, so the
    probe cache never holds anything but a plain image link.
    """
    try:
        thumbs = data.get("thumbnails") or []
        best = None
        best_area = 0
        for t in thumbs:
            u = (t or {}).get("url") or ""
            if not u.startswith("http"):
                continue
            w = (t or {}).get("width") or 0
            h = (t or {}).get("height") or 0
            area = w * h
            if area > best_area:
                best_area = area
                best = u
        if best:
            return best
        direct = data.get("thumbnail") or ""
        return direct if direct.startswith("http") else ""
    except Exception:
        return ""


def _pick_subtitle_langs(data, limit=12):
    """Collect usable subtitle language codes, manual captions first."""
    try:
        langs = []
        for group in (data.get("subtitles") or {}, data.get("automatic_captions") or {}):
            if not isinstance(group, dict):
                continue
            for lang in group:
                if lang and lang not in langs:
                    langs.append(lang)
                if len(langs) >= limit:
                    return langs
        return langs
    except Exception:
        return []


def _cache_get_probe(url, ttl=PROBE_CACHE_TTL):
    entry = _load_probe_cache().get(url)
    if not isinstance(entry, dict):
        return None
    ts = entry.get("ts", 0)
    try:
        if time.time() - float(ts) > ttl:
            return None
    except (TypeError, ValueError):
        return None
    res = entry.get("resolutions")
    if not isinstance(res, list) or not res:
        return None
    # Strict cache policy: only the resolution/height list may be persisted.
    # Thumbnail and subtitle fields are intentionally not read back from disk.
    return {
        "resolutions": res,
        "thumbnail": "",
        "subtitles": [],
    }

def _cache_put_probe(url, resolutions, thumbnail="", subtitles=None):
    cache = _load_probe_cache()
    now = time.time()
    # Do not persist thumbnail or subtitle metadata: both can carry signed or
    # third-party URLs, and the cache is meant to hold only format heights.
    cache[url] = {
        "ts": now,
        "resolutions": resolutions,
    }
    def _entry_ts(value):
        if not isinstance(value, dict):
            return 0.0
        try:
            return float(value.get("ts", 0))
        except (TypeError, ValueError):
            return 0.0

    for k, v in list(cache.items()):
        if now - _entry_ts(v) > PROBE_CACHE_TTL:
            del cache[k]
    if len(cache) > 200:
        for k, _ in sorted(cache.items(), key=lambda kv: _entry_ts(kv[1]))[:len(cache) - 200]:
            cache.pop(k, None)
    _save_probe_cache(cache)

def _write_probe_result(data):
    try:
        os.makedirs(os.path.dirname(PROBE_FILE), exist_ok=True)
        tmp_file = f"{PROBE_FILE}.tmp.{os.getpid()}"
        fd = os.open(tmp_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)
        os.replace(tmp_file, PROBE_FILE)
        try:
            os.chmod(PROBE_FILE, 0o600)
        except Exception:
            pass
    except Exception:
        pass
    finally:
        try:
            own_pid = None
            with open(PROBE_PID, "r") as pf:
                own_pid = int((pf.read() or "").strip() or 0)
            if own_pid == os.getpid():
                os.unlink(PROBE_PID)
        except Exception:
            pass

def probe_resolutions(url):
    url = clean_media_url(url)
    if not re.match(r'(?i)^https?://', url):
        msg = "Unsupported media URL scheme"
        _write_probe_result({"status": "error", "url": url,
                             "error": msg, "resolutions": []})
        return {"url": url, "error": msg, "resolutions": [],
                "thumbnail": "", "subtitles": []}
    cached = _cache_get_probe(url)
    if cached:
        _write_probe_result({"status": "ready", "url": url, **cached})
        return {"url": url, **cached}

    try:
        os.nice(19)
    except Exception:
        pass

    try:
        with open(PROBE_PID, "w") as f:
            f.write(str(os.getpid()))
        os.chmod(PROBE_PID, 0o644)
    except Exception:
        pass

    ytdlp_bin = get_or_download_ytdlp()
    py_bin = get_python_binary()

    node_bin = None
    for nc in ["/system/bin/node", "/system/xbin/node"]:
        if os.path.isfile(nc) and os.access(nc, os.X_OK):
            node_bin = nc
            break
    if not node_bin:
        node_bin = shutil.which("node")
    js_arg = ["--js-runtimes", f"node:{node_bin}"] if node_bin else []

    cmd_base = [
        py_bin, ytdlp_bin,
        "-J", "--no-warnings",
        "--no-playlist", "--skip-download", "--socket-timeout", "10",
        "--extractor-retries", "1",
    ] + ytdlp_tls_args() + ytdlp_cache_args() + js_arg

    env = get_runtime_env()

    # Fast probe without cookies first to avoid expired Google session blocks
    res = subprocess.run(cmd_base + [url], env=env, capture_output=True, text=True, timeout=20)
    if (res.returncode != 0 or not res.stdout.strip()) and os.path.exists(COOKIES_PATH):
        res = subprocess.run(cmd_base + ["--cookies", COOKIES_PATH, url], env=env, capture_output=True, text=True, timeout=20)

    if res.returncode != 0 or not res.stdout.strip():
        tail = [line.strip() for line in (res.stderr or "").splitlines() if line.strip()]
        err = tail[-1][:240] if tail else "Resolution probe failed"
        _write_probe_result({"status": "error", "url": url, "error": err, "resolutions": []})
        return {"url": url, "error": err, "resolutions": [], "thumbnail": "", "subtitles": []}

    try:
        data = json.loads(res.stdout)
    except Exception:
        err = "Could not parse the extractor response"
        _write_probe_result({"status": "error", "url": url, "error": err, "resolutions": []})
        return {"url": url, "error": err, "resolutions": [], "thumbnail": "", "subtitles": []}

    if not isinstance(data, dict):
        err = "The extractor returned no metadata"
        _write_probe_result({"status": "error", "url": url, "error": err, "resolutions": []})
        return {"url": url, "error": err, "resolutions": [], "thumbnail": "", "subtitles": []}

    duration = data.get("duration") or 0
    formats = [f for f in (data.get("formats") or []) if isinstance(f, dict)]
    thumbnail = _pick_thumbnail(data)
    sub_langs = _pick_subtitle_langs(data)

    best_audio_size = 0
    for f in formats:
        if f.get("vcodec", "none") == "none" and f.get("acodec", "none") != "none":
            asize = f.get("filesize") or f.get("filesize_approx") or 0
            if asize == 0 and duration > 0:
                abr = f.get("abr") or f.get("tbr") or 128
                asize = int((abr * 1024 / 8) * duration)
            if asize > best_audio_size:
                best_audio_size = asize

    by_height = {}
    for f in formats:
        h = f.get("height")
        w = f.get("width")
        eff_h = min(h, w) if (h and w and w < h) else h
        if not eff_h or eff_h < 144:
            continue
        vcodec = f.get("vcodec", "none")
        if vcodec == "none":
            continue
        note = str(f.get("format_note", "")).lower()
        if "premium" in note:
            continue

        vsize = f.get("filesize") or f.get("filesize_approx") or 0
        tbr = f.get("tbr") or 0
        vbr = f.get("vbr") or 0
        fps = f.get("fps") or 30
        if vsize == 0 and duration > 0:
            br = vbr or tbr
            if br:
                vsize = int((br * 1024 / 8) * duration)

        if eff_h not in by_height or vsize > by_height[eff_h]["vsize"]:
            by_height[eff_h] = {"height": eff_h, "vsize": vsize, "fps": fps,
                                "format_id": str(f.get("format_id") or "")}

    if not by_height:
        err = "No downloadable video formats were found"
        _write_probe_result({"status": "error", "url": url, "error": err, "resolutions": []})
        return {"url": url, "error": err, "resolutions": [], "thumbnail": thumbnail, "subtitles": sub_langs}

    labels = {
        4320: "8K Ultra HD",
        2160: "4K Ultra HD",
        1440: "2K QHD",
        1080: "1080p Full HD",
        720: "720p HD",
        480: "480p SD",
        360: "360p",
        240: "240p",
        144: "144p"
    }

    results = []
    for h in sorted(by_height.keys(), reverse=True):
        entry = by_height[h]
        tot = entry["vsize"] + best_audio_size if entry["vsize"] > 0 else 0
        lbl = labels.get(h, f"{h}p")
        badge = "4K" if h >= 2160 else ("2K" if h >= 1440 else ("FHD" if h >= 1080 else ("HD" if h >= 720 else "SD")))
        results.append({
            "height": h,
            "format_id": entry.get("format_id") or str(h),
            "label": lbl,
            "badge": badge,
            "ext": "mp4",
            "filesize": tot,
            "fps": entry["fps"],
            "isRealStream": True
        })

    _cache_put_probe(url, results, thumbnail, sub_langs)
    payload = {"status": "ready", "url": url, "resolutions": results,
               "thumbnail": thumbnail, "subtitles": sub_langs}
    _write_probe_result(payload)
    return payload

AUDIO_OUTPUT_FORMATS = ("mp3", "flac", "m4a", "opus")


def audio_encode_args(fmt):
    """FFmpeg codec arguments for the audio format the user picked."""
    if fmt == "flac":
        return ["-c:a", "flac"]
    if fmt == "m4a":
        return ["-c:a", "aac", "-b:a", "256k"]
    if fmt == "opus":
        return ["-c:a", "libopus", "-b:a", "160k"]
    return ["-c:a", "libmp3lame", "-b:a", "320k"]


def main():
    import argparse
    parser = argparse.ArgumentParser(description="HyperDL Downloader")
    subparsers = parser.add_subparsers(dest="action")

    dl_parser = subparsers.add_parser("download")
    dl_parser.add_argument("url", help="Media link")
    dl_parser.add_argument("--format", default="video", choices=["video", "audio", "album"])
    dl_parser.add_argument("--outdir", default=DEFAULT_OUTDIR)
    dl_parser.add_argument("--height", default=None, help="Max height for video")
    dl_parser.add_argument("--format-id", default=None, dest="format_id", help="Specific yt-dlp format ID")
    dl_parser.add_argument("--audio-format", default=None, choices=AUDIO_OUTPUT_FORMATS, help="Target audio format")
    dl_parser.add_argument("--playlist", action="store_true", help="Treat the link as a playlist/series")
    dl_parser.add_argument("--playlist-start", default=None, dest="playlist_start", help="First playlist item (1-based)")
    dl_parser.add_argument("--playlist-end", default=None, dest="playlist_end", help="Last playlist item")
    dl_parser.add_argument("--sub-langs", default=None, dest="sub_langs", help="Subtitle languages, e.g. id,en (video only)")

    probe_parser = subparsers.add_parser("probe")
    probe_parser.add_argument("url", help="Media link to probe")

    subparsers.add_parser("check_ytdlp")
    subparsers.add_parser("update_ytdlp")
    subparsers.add_parser("check_update")
    subparsers.add_parser("notify_test")

    warm_parser = subparsers.add_parser("warm")
    warm_parser.add_argument("url")

    args, _ = parser.parse_known_args()

    if args.action == "probe":
        try:
            res = probe_resolutions(args.url)
            if isinstance(res, dict):
                print(json.dumps({"status": "ready", **res}), flush=True)
            else:
                print(json.dumps({"status": "ready", "url": args.url, "resolutions": res}), flush=True)
        except Exception as e:
            _write_probe_result({"status": "error", "error": humanize_error(e), "resolutions": []})
            print(json.dumps({"status": "error", "error": humanize_error(e), "resolutions": []}), flush=True)
            sys.exit(1)
        return

    if args.action == "check_ytdlp":
        try:
            res = check_ytdlp_version_api()
            print(json.dumps(res), flush=True)
        except Exception as e:
            print(json.dumps({"error": humanize_error(e)}), flush=True)
            sys.exit(1)
        return

    if args.action == "update_ytdlp":
        try:
            res = perform_ytdlp_update()
            print(json.dumps(res), flush=True)
        except Exception as e:
            print(json.dumps({"error": humanize_error(e)}), flush=True)
            sys.exit(1)
        return

    if args.action == "check_update":
        try:
            res = check_module_update()
            print(json.dumps(res), flush=True)
        except Exception as e:
            print(json.dumps({"error": humanize_error(e)}), flush=True)
            sys.exit(1)
        return

    if args.action == "notify_test":
        try:
            post_android_notification(
                status="downloading", percent=42, speed="9.8 MB/s",
                downloaded="27.4 MB", total="64.0 MB",
                title="Sample clip.mp4", eta="00:12",
                tag="hyperdl_preview",
            )
            # Keep the process alive so the detached notification thread can
            # finish; otherwise a short-lived preview exits before it posts.
            time.sleep(1.0)
        except Exception:
            pass
        print(json.dumps({"success": True}), flush=True)
        return

    if args.action == "warm":
        # Pre-resolve the link's host when it is pasted so the resolver that
        # follows gets a warm DNS/DoH answer instead of stalling on the first
        # connection. The sitecustomize hook does the DoH lookup and shares the
        # result through its on-disk cache.
        host = _url_host(getattr(args, "url", ""))
        if host:
            try:
                socket.getaddrinfo(host, 443)
            except Exception:
                pass
        print(json.dumps({"success": True}), flush=True)
        return

    if args.action != "download" and args.action is not None:
        print(json.dumps({"error": "unknown_action"}), flush=True)
        sys.exit(1)

    if not hasattr(args, 'url') or not args.url:
        parser.print_help()
        sys.exit(1)

    global CURRENT_URL, CURRENT_FMT, CURRENT_FORMAT_ID, CURRENT_HEIGHT
    url = clean_media_url(args.url.strip())
    fmt = args.format
    outdir = get_effective_outdir(args.outdir)
    height = args.height if hasattr(args, 'height') else None
    format_id = args.format_id if hasattr(args, 'format_id') else None

    if not re.match(r'(?i)^https?://', url):
        CURRENT_URL = url
        msg = "Please enter a valid http(s) media link."
        update_status("error", error=msg)
        print(json.dumps({"error": msg}), flush=True)
        return

    CURRENT_URL = url
    CURRENT_FMT = fmt
    CURRENT_FORMAT_ID = format_id or ""
    CURRENT_HEIGHT = height or ""

    target_audio_fmt = getattr(args, 'audio_format', None)
    if not target_audio_fmt:
        audio_conf = "/data/adb/hyperdl/audio_format.conf"
        if os.path.exists(audio_conf):
            try:
                with open(audio_conf, "r") as af:
                    c = af.read().strip().lower()
                    if c in ("mp3", "flac", "m4a", "opus"):
                        target_audio_fmt = c
            except Exception:
                pass
    if not target_audio_fmt:
        target_audio_fmt = "mp3"

    try:
        ok, err_msg = check_storage_space(outdir, 100 * 1024 * 1024)
        if not ok:
            update_status("error", error=err_msg)
            return

        update_status("resolving", title="Connecting to platform...")
        host = _url_host(url)

        want_playlist = bool(getattr(args, "playlist", False))
        pl_start = getattr(args, "playlist_start", None)
        pl_end = getattr(args, "playlist_end", None)
        sub_langs = getattr(args, "sub_langs", None)
        if want_playlist:
            download_with_ytdlp_direct(url, outdir, fmt=fmt, format_id=format_id, height=height,
                                       audio_format=target_audio_fmt, is_playlist=True,
                                       playlist_start=pl_start, playlist_end=pl_end,
                                       sub_langs=sub_langs)
            return

        if (format_id or height or sub_langs) and not _host_in(host, ("reddit.com", "redd.it")):
            download_with_ytdlp_direct(url, outdir, fmt=fmt, format_id=format_id, height=height, audio_format=target_audio_fmt, sub_langs=sub_langs)
            return

        if _host_in(host, ("tiktok.com", "douyin.com")):
            info = resolve_tiktok(url, fmt)
        elif _host_in(host, ("twitter.com", "x.com", "t.co")):
            info = resolve_twitter(url, fmt)
        elif _host_in(host, ("instagram.com", "instagr.am")):
            info = resolve_instagram(url, fmt)
        elif _host_in(host, ("facebook.com", "fb.watch", "fb.com")):
            info = resolve_facebook(url, fmt)
        elif _host_in(host, ("pinterest.com", "pin.it")):
            info = resolve_pinterest(url, fmt)
        elif _host_in(host, ("reddit.com", "redd.it")):
            info = resolve_reddit(url, fmt)
        elif _host_in(host, ("youtube.com", "youtu.be")):
            info = resolve_youtube(url, fmt)
        elif _host_in(host, ("threads.net", "threads.com")):
            info = resolve_threads(url, fmt)
        elif _host_in(host, ("streamable.com",)):
            info = resolve_streamable(url, fmt)
        elif _host_in(host, ("tube8.com",)):
            info = resolve_tube8(url, fmt)
        elif _host_in(host, ("beeg.com",)):
            info = resolve_beeg(url, fmt)
        elif _host_in(host, ("japaneseporn.xxx",)):
            info = resolve_japaneseporn(url, fmt)
        elif _host_in(host, ("bilibili.com", "b23.tv")):
            info = resolve_bilibili(url, fmt)
        elif _host_in(host, ("bsky.app",)):
            info = resolve_bluesky(url, fmt)
        else:
            info = resolve_ytdlp(url, fmt, is_yt=False)

        if info.get("direct_ytdlp"):
            # A resolver fallback can carry its own format selection (for
            # example a Twitter post whose API returned only a video). Keep
            # those hints instead of starting a fresh default download.
            download_with_ytdlp_direct(
                info["url"], outdir,
                fmt=info.get("fmt", fmt),
                is_yt=info.get("is_yt"),
                is_playlist=info.get("is_playlist", False),
                playlist_start=pl_start,
                playlist_end=pl_end,
                format_id=info.get("format_id") or format_id,
                height=info.get("height") or height,
                audio_format=target_audio_fmt if fmt == "audio" else info.get("audio_format"),
                sub_langs=sub_langs,
                vault_hint=url_is_vault(url),
            )
            return

        title = sanitize_filename(info.get("title", "Media"))
        ext = safe_ext(info.get("ext"), "jpg" if info.get("kind") == "image" else "mp4")
        media_id = re.sub(r"[^A-Za-z0-9._-]", "", str(info.get("id") or ""))[:80]
        if not media_id:
            media_id = hashlib.md5(url.encode()).hexdigest()[:8]
        target_dir = get_target_directory(outdir, info, url)
        base_title = re.sub(rf'[_ -]*{re.escape(media_id)}.*$', '', title).strip() or title

        if info.get("kind") == "slideshow" and info.get("images"):
            slide_images = info.get("images") or []
            slide_audio = info.get("audio_url")
            slide_headers = dict(info.get("headers") or {})
            filename = f"{base_title}_{media_id}.mp4"
            out_path = os.path.join(target_dir, filename)
            try:
                build_slideshow_video(slide_images, slide_audio, out_path,
                                      title=title, headers=slide_headers)
                return
            except Exception as se:
                print(f"Slideshow build note: {se}, falling back...", file=sys.stderr)
                fb = info.get("fallback")
                if callable(fb):
                    try:
                        fb_item = fb()
                        if fb_item and fb_item.get("direct_ytdlp"):
                            download_with_ytdlp_direct(fb_item["url"], target_dir,
                                                       fmt=fb_item.get("fmt", fmt))
                            return
                    except Exception:
                        pass
                for idx, img_url in enumerate(slide_images):
                    if not img_url:
                        continue
                    item_path = os.path.join(target_dir, f"{base_title}_{media_id}_{idx+1}.jpg")
                    try:
                        download_file(img_url, item_path, title=f"{base_title}_{media_id}_{idx+1}",
                                      headers=slide_headers, emit_error=False, emit_complete=False)
                        scan_media_file(item_path)
                        save_source_sidecar(item_path, url)
                    except Exception:
                        continue
                saved = [p for p in (
                    os.path.join(target_dir, f"{base_title}_{media_id}_{i+1}.jpg")
                    for i in range(len(slide_images))
                ) if os.path.exists(p) and os.path.getsize(p) > 0]
                if not saved:
                    raise RuntimeError("Slideshow images could not be downloaded")
                update_status("completed", percent=100, title=title, file_path=target_dir)
                return

        if info.get("kind") == "album" and (info.get("images") or info.get("items")):
            raw_items = info.get("items") or info.get("images") or []
            total = len(raw_items)
            for idx, it in enumerate(raw_items):
                if isinstance(it, dict):
                    item_url = it.get("url")
                    item_ext = safe_ext(
                        it.get("ext"),
                        "mp4" if it.get("kind") == "video" else ("jpg" if it.get("kind") == "image" else ext))
                else:
                    item_url = it
                    low_item = str(item_url).lower()
                    if any(f".{e}" in low_item for e in ("jpg", "jpeg", "png", "webp", "gif", "avif")):
                        item_ext = _image_ext_from_url(item_url, ext)
                    elif ".mp4" in low_item:
                        item_ext = "mp4"
                    else:
                        item_ext = ext

                if not item_url:
                    continue

                if item_ext == "mp4" and any(e in str(item_url).lower() for e in (".jpg", ".jpeg", ".png", ".webp")):
                    for e in (".jpg", ".jpeg", ".png", ".webp"):
                        if e in str(item_url).lower():
                            item_ext = e.lstrip(".")
                            break

                item_path = os.path.join(target_dir, f"{base_title}_{media_id}_{idx+1}.{item_ext}")
                update_status("downloading", percent=int((idx+1)/total*100), title=f"{title} ({idx+1}/{total})")
                hdrs = dict(info.get("headers") or {})
                if "tikwm.com" in str(item_url):
                    hdrs["Referer"] = "https://www.tikwm.com/"

                if isinstance(it, dict) and it.get("audio_url"):
                    it_cand = dict(it)
                    if "headers" not in it_cand and hdrs:
                        it_cand["headers"] = hdrs
                    download_media_candidates(it_cand, item_path, title=f"{base_title}_{media_id}_{idx+1}", emit_complete=False)
                else:
                    download_file(item_url, item_path, title=f"{base_title}_{media_id}_{idx+1}", headers=hdrs, emit_error=True, emit_complete=False)

                scan_media_file(item_path)
                save_source_sidecar(item_path, url)
            update_status("completed", percent=100, title=title, file_path=target_dir)
        else:
            if fmt == "audio":
                if info.get("kind") == "image" or ext in ("jpg", "jpeg", "png", "webp"):
                    raise RuntimeError("Cannot extract audio: this post only contains photos/images.")
                ffmpeg_bin = get_ffmpeg_binary()
                if not ffmpeg_bin:
                    raise RuntimeError(
                        "Audio conversion requires FFmpeg, but it is not working. "
                        "Please verify module installation, reboot, then try again.")
                tmp_raw = os.path.join(target_dir, f".tmp_{base_title}_{media_id}.mp4")
                source_path = download_media_candidates(
                    info, tmp_raw, title=title, emit_complete=False)
                if not source_path or not os.path.exists(source_path):
                    raise RuntimeError("Downloaded audio source is missing")
                source_ext = os.path.splitext(source_path)[1].lstrip(".").lower()
                out_ext = target_audio_fmt
                out_path = os.path.join(target_dir, f"{base_title}_{media_id}.{out_ext}")

                if source_ext == out_ext:
                    # The source is already the requested format (for example
                    # a resolver HLS fallback). Moving it avoids a lossy
                    # transcode and, more importantly, avoids reporting a path
                    # that the downloader never wrote.
                    if os.path.abspath(source_path) != os.path.abspath(out_path):
                        os.replace(source_path, out_path)
                        remove_media_file(source_path)
                else:
                    update_status("downloading", percent=95,
                                  title=f"Encoding audio to {out_ext.upper()}...")
                    encode_path = os.path.join(
                        os.path.dirname(out_path) or ".",
                        f".tmp_{os.path.basename(out_path)}.encode.{out_ext}")
                    remove_media_file(encode_path)
                    try:
                        try:
                            res = subprocess.run(
                                [ffmpeg_bin, "-y", "-i", source_path, "-vn"] +
                                audio_encode_args(out_ext) + [encode_path],
                                env=get_ffmpeg_env(), capture_output=True, timeout=300)
                        except (subprocess.TimeoutExpired, OSError):
                            res = None
                        encoded = (res is not None and res.returncode == 0 and
                                   os.path.exists(encode_path) and os.path.getsize(encode_path) > 0)
                        if encoded:
                            os.replace(encode_path, out_path)
                            remove_media_file(source_path)
                        else:
                            remove_media_file(encode_path)
                            fallback_ext = (source_ext if source_ext in
                                            ("mp3", "m4a", "aac", "wav", "flac", "opus", "ogg", "webm")
                                            else "mp4")
                            out_path = os.path.join(
                                target_dir, f"{base_title}_{media_id}.{fallback_ext}")
                            if not os.path.exists(source_path):
                                raise RuntimeError("FFmpeg could not encode the audio track")
                            if os.path.abspath(source_path) != os.path.abspath(out_path):
                                os.replace(source_path, out_path)
                                remove_media_file(source_path)
                    finally:
                        remove_media_file(encode_path)
                try:
                    os.chmod(out_path, _media_file_mode(out_path))
                except Exception:
                    pass
                scan_media_file(out_path)
                save_source_sidecar(out_path, url)
                update_status("completed", percent=100, title=title, file_path=out_path)
                return
            if info.get("kind") == "image":
                ext = _image_ext_from_url(info.get("url"), "jpg" if ext == "mp4" else ext)
            elif ext == "mp4" and any(e in str(info.get("url", "")).lower() for e in (".jpg", ".jpeg", ".png", ".webp")):
                for e in (".jpg", ".jpeg", ".png", ".webp"):
                    if e in str(info.get("url", "")).lower():
                        ext = e.lstrip(".")
                        break
            filename = f"{base_title}_{media_id}.{ext}"
            out_path = os.path.join(target_dir, filename)
            download_media_candidates(info, out_path, title=title)

    except Exception as e:
        print(f"Download Error: {e}", file=sys.stderr)
        update_status("error", error=str(e))
        sys.exit(1)
    finally:
        try:
            own_pid = None
            with open(PID_FILE, "r") as pf:
                own_pid = int((pf.read() or "").strip() or 0)
            if own_pid == os.getpid():
                os.remove(PID_FILE)
        except Exception:
            pass

if __name__ == "__main__":
    main()
