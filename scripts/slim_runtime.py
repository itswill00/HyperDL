#!/usr/bin/env python3
"""Shrink runtime/ by swapping Termux's full FFmpeg closure for the minimal build.

The stock Termux ffmpeg pulls in every encoder it ships (x265, aom, SVT-AV1,
rav1e, jxl, glslang, ...), which is roughly 90 MB of the module. HyperDL only
copies/remuxes, re-encodes audio (aac/mp3/opus/flac), reads HLS over TLS, and
builds image slideshows, so `scripts/build_ffmpeg_min.sh` produces a tiny
ffmpeg. This script replaces the media closure with that build while leaving
the Python runtime untouched.

Usage:
    ./scripts/build_ffmpeg_min.sh          # once, produces scripts/ffmpeg-min/out
    python3 scripts/slim_runtime.py        # swap it into runtime/

`bundle_runtime.py` calls the same slim step automatically whenever the
minimal build exists.
"""
import argparse
import glob
import os
import shutil
import subprocess
import sys

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RT = os.path.join(PROJECT_DIR, "runtime")
LIB = os.path.join(RT, "lib")
BIN = os.path.join(RT, "bin")
TERMUX_LIB = "/data/data/com.termux/files/usr/lib"
DEFAULT_FFMPEG_DIR = os.path.join(PROJECT_DIR, "scripts", "ffmpeg-min", "out")

# Libraries the Android platform provides; never bundle these.
SYSTEM = {
    "libc.so", "libm.so", "libdl.so", "liblog.so",
    "libandroid.so", "libmediandk.so",
}


def _needed(path):
    out = subprocess.run(["readelf", "-d", path], capture_output=True, text=True)
    if out.returncode != 0:
        raise SystemExit(f"error: readelf failed on {path}")
    return [l.split("[")[1].split("]")[0] for l in out.stdout.splitlines() if "NEEDED" in l]


def _resolve(roots, dirs):
    """Map every transitive NEEDED name to the file that provides it."""
    resolved = {}
    queue = list(roots)
    while queue:
        path = queue.pop()
        if not os.path.exists(path):
            continue
        for name in _needed(path):
            if name in SYSTEM or name in resolved:
                continue
            for directory in dirs:
                candidate = os.path.join(directory, name)
                if os.path.exists(candidate):
                    resolved[name] = os.path.realpath(candidate)
                    queue.append(os.path.realpath(candidate))
                    break
            else:
                raise SystemExit(f"error: {name} needed by {path} is not available")
    return resolved


def _rpath(path, value):
    subprocess.run(["patchelf", "--set-rpath", value, path], check=False)


def _run_bare(cmd, env=None):
    bare = {"PATH": "/system/bin"}
    if env:
        bare.update(env)
    return subprocess.run(cmd, env=bare, capture_output=True, text=True)


def slim(ffmpeg_dir=DEFAULT_FFMPEG_DIR):
    new_bin = os.path.join(ffmpeg_dir, "bin")
    new_lib = os.path.join(ffmpeg_dir, "lib")
    if not (os.path.isfile(os.path.join(new_bin, "ffmpeg")) and os.path.isdir(new_lib)):
        raise SystemExit(f"error: minimal ffmpeg build not found at {ffmpeg_dir}")
    if not os.path.isfile(os.path.join(BIN, "python3")):
        raise SystemExit("error: run scripts/bundle_runtime.py first")

    py_roots = [os.path.join(BIN, "python3")] + glob.glob(
        os.path.join(LIB, "python3.14", "lib-dynload", "*.so*"))
    py_closure = _resolve(py_roots, [LIB, TERMUX_LIB])
    ff_closure = _resolve(
        [os.path.join(new_bin, "ffmpeg"), os.path.join(new_bin, "ffprobe")],
        [new_lib, TERMUX_LIB])

    union = dict(py_closure)
    union.update(ff_closure)

    staging = LIB + ".new"
    shutil.rmtree(staging, ignore_errors=True)
    os.makedirs(staging)
    for name, src in union.items():
        shutil.copyfile(src, os.path.join(staging, name))
        os.chmod(os.path.join(staging, name), 0o755)

    # Runtime-only payloads that live beside the libraries.
    shutil.copytree(os.path.join(LIB, "python3.14", "lib-dynload"),
                    os.path.join(staging, "python3.14", "lib-dynload"))
    shutil.copy2(os.path.join(LIB, "python3.14", "sitecustomize.py"),
                 os.path.join(staging, "python3.14", "sitecustomize.py"))
    shutil.copy2(os.path.join(LIB, "python314.zip"), os.path.join(staging, "python314.zip"))
    if os.path.exists(os.path.join(LIB, "cacert.pem")):
        shutil.copy2(os.path.join(LIB, "cacert.pem"), os.path.join(staging, "cacert.pem"))

    shutil.rmtree(LIB)
    os.rename(staging, LIB)

    for tool in ("ffmpeg", "ffprobe"):
        shutil.copyfile(os.path.join(new_bin, tool), os.path.join(BIN, tool + ".bin"))
        os.chmod(os.path.join(BIN, tool + ".bin"), 0o755)

    _rpath(os.path.join(BIN, "python3"), "$ORIGIN/../lib")
    for tool in ("ffmpeg.bin", "ffprobe.bin"):
        _rpath(os.path.join(BIN, tool), "$ORIGIN/../lib")
    for path in glob.glob(os.path.join(LIB, "*.so*")):
        if not os.path.islink(path):
            _rpath(path, "$ORIGIN")
    for path in glob.glob(os.path.join(LIB, "python3.14", "lib-dynload", "*.so*")):
        _rpath(path, "$ORIGIN/../..")
    shutil.rmtree(os.path.join(LIB, "python3.14", "__pycache__"), ignore_errors=True)

    total = sum(os.path.getsize(os.path.join(root, f))
                for root, _, files in os.walk(RT) for f in files)
    print(f"slim runtime: {total / (1024 * 1024):.1f} MB in {RT}")

    checks = [
        ([os.path.join(BIN, "ffmpeg"), "-version"], "ffmpeg"),
        ([os.path.join(BIN, "ffprobe"), "-version"], "ffprobe"),
    ]
    for cmd, label in checks:
        res = _run_bare(cmd)
        if res.returncode != 0:
            raise SystemExit(f"error: standalone {label} check failed: {res.stderr.strip()}")
        print(f"standalone {label} ok")

    py_env = {
        "PYTHONHOME": RT,
        "PYTHONPATH": f"{LIB}/python314.zip:{LIB}/python3.14",
        "SSL_CERT_FILE": f"{LIB}/cacert.pem",
        "LD_LIBRARY_PATH": LIB,
    }
    res = _run_bare([os.path.join(BIN, "python3"), "-c",
                     "import ssl, urllib.request, json, hashlib, zlib, sqlite3"], py_env)
    if res.returncode != 0:
        raise SystemExit(f"error: runtime self-test failed: {res.stderr.strip()}")
    print("standalone python ok")
    return total


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ffmpeg-dir", default=DEFAULT_FFMPEG_DIR,
                        help="directory produced by build_ffmpeg_min.sh")
    args = parser.parse_args()
    slim(args.ffmpeg_dir)


if __name__ == "__main__":
    main()