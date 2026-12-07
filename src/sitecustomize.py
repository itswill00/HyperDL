import os
import sys
import time
import socket
import urllib.parse

_orig_getaddrinfo = socket.getaddrinfo
_doh_cache = {}
_doh_decision = {}
_vault_conf_state = {"sig": None, "domains": ()}

# DoH answers are shared across the short-lived module processes (a probe warms
# the download that follows it) so a blocked or hijacked host is not looked up
# twice. DNS records are short-lived, so the on-disk copy expires quickly.
_DOH_CACHE_FILE = "/data/adb/hyperdl/cache/doh_cache.json"
_DOH_CACHE_TTL = 300
_doh_disk = None


def _is_ip(host):
    try:
        socket.inet_aton(host)
        return True
    except Exception:
        return False


def _load_disk_cache():
    global _doh_disk
    if _doh_disk is not None:
        return _doh_disk
    _doh_disk = {}
    try:
        import json
        with open(_DOH_CACHE_FILE, "r") as f:
            data = json.load(f)
        if isinstance(data, dict):
            _doh_disk = data
    except Exception:
        _doh_disk = {}
    return _doh_disk


def _store_disk(host, answers):
    cache = _load_disk_cache()
    cache[host] = {"ips": answers, "ts": int(time.time())}
    # Keep the file bounded: drop the oldest quarter once it gets large.
    if len(cache) > 256:
        for k in sorted(cache, key=lambda k: cache[k].get("ts", 0))[:64]:
            cache.pop(k, None)
    try:
        import json
        os.makedirs(os.path.dirname(_DOH_CACHE_FILE), mode=0o700, exist_ok=True)
        tmp = _DOH_CACHE_FILE + f".tmp.{os.getpid()}"
        with open(tmp, "w") as f:
            json.dump(cache, f)
        os.replace(tmp, _DOH_CACHE_FILE)
    except Exception:
        pass


def _doh_query(host):
    import json
    import threading
    import urllib.request
    if not host or _is_ip(host):
        return None
    if host in _doh_cache:
        return _doh_cache[host]

    now = time.time()
    entry = _load_disk_cache().get(host)
    if isinstance(entry, dict) and entry.get("ips"):
        if now - entry.get("ts", 0) <= _DOH_CACHE_TTL:
            _doh_cache[host] = entry["ips"]
            return entry["ips"]

    endpoints = [
        ("https://1.1.1.1/dns-query?name={}&type=A", {"Accept": "application/dns-json", "User-Agent": "Mozilla/5.0"}),
        ("https://8.8.8.8/resolve?name={}&type=A", {"Accept": "application/json", "User-Agent": "Mozilla/5.0"}),
    ]

    found = []
    lock = threading.Lock()

    def _try(ep_fmt, headers):
        try:
            url = ep_fmt.format(urllib.parse.quote(host, safe=""))
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=2.5) as resp:
                data = json.loads(resp.read().decode("utf-8", "ignore"))
            answers = [
                a["data"] for a in data.get("Answer", [])
                if a.get("type") == 1 and "data" in a and _is_ip(a["data"])
            ]
            if answers:
                with lock:
                    if not found:
                        found.append(answers)
        except Exception:
            pass

    # Race both resolvers so a slow or blackholed endpoint cannot stall the
    # whole lookup: the first answer wins and the loser is abandoned.
    threads = [threading.Thread(target=_try, args=(ep, h), daemon=True)
               for ep, h in endpoints]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=3.0)

    if found:
        answers = found[0]
        if len(_doh_cache) >= 256:
            _doh_cache.clear()
        _doh_cache[host] = answers
        _store_disk(host, answers)
        return answers
    return None


def _vault_domains(conf_path="/data/adb/hyperdl/vault_domains.conf"):
    """Read the shared vault list, refreshing only when the file changes."""
    try:
        st = os.stat(conf_path)
    except Exception:
        return ()
    sig = (st.st_mtime_ns, st.st_size)
    if sig == _vault_conf_state["sig"]:
        return _vault_conf_state["domains"]
    try:
        with open(conf_path, "r") as f:
            domains = tuple(
                line.strip().lower().lstrip(".") for line in f
                if line.strip() and not line.lstrip().startswith("#")
            )
    except Exception:
        domains = ()
    _vault_conf_state["sig"] = sig
    _vault_conf_state["domains"] = domains
    return domains


def _should_use_doh(host):
    low = (host or "").lower().rstrip(".")
    # The decision needs an OS lookup to spot DNS hijacking, so remember it for
    # the rest of this process instead of re-resolving the same host each time.
    if low in _doh_decision:
        return _doh_decision[low]

    result = False
    for dom in _vault_domains():
        # Match the domain itself and real subdomains only. A plain substring
        # check also matched lookalikes such as "notpornhub.com".
        if low == dom or low.endswith("." + dom):
            result = True
            break

    if not result:
        try:
            res = _orig_getaddrinfo(host, None)
            if res:
                ip = res[0][4][0]
                if (ip.startswith("103.177.") or ip.startswith("103.10.") or
                    ip.startswith("118.98.") or ip.startswith("36.86.") or
                    ip.startswith("180.250.") or ip.startswith("202.152.")):
                    result = True
        except Exception:
            result = True

    if len(_doh_decision) < 1024:
        _doh_decision[low] = result
    return result


def _hooked_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    if isinstance(host, bytes):
        host = host.decode("ascii", "ignore")
    if not host or host in ("1.1.1.1", "1.0.0.1", "8.8.8.8", "8.8.4.4", "localhost", "127.0.0.1"):
        return _orig_getaddrinfo(host, port, family, type, proto, flags)

    if _should_use_doh(host):
        doh_ips = _doh_query(host)
        if doh_ips:
            try:
                return _orig_getaddrinfo(doh_ips[0], port, family, type, proto, flags)
            except Exception:
                pass

    return _orig_getaddrinfo(host, port, family, type, proto, flags)


socket.getaddrinfo = _hooked_getaddrinfo
