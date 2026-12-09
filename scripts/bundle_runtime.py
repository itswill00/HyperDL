#!/usr/bin/env python3
import os
import sys
import glob
import shutil
import zipfile
import subprocess
import tempfile
import compileall

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TARGET_DIR = os.path.join(PROJECT_DIR, "runtime")
TERMUX_USR = "/data/data/com.termux/files/usr"

# Shared libraries every Android 10+ device provides in /system/lib64. The
# Termux copies of libandroid/libmediandk are namespace shims that only work
# inside Termux, so the module must resolve these names from the system.
SYSTEM_LIBS = {
    "libc.so", "libm.so", "libdl.so", "liblog.so",
    "libandroid.so", "libmediandk.so",
}


def _elf_strings(path, tag):
    out = subprocess.run(["readelf", "-d", path], capture_output=True, text=True)
    if out.returncode != 0:
        print(f"error: readelf failed on {path}", file=sys.stderr)
        sys.exit(1)
    found = []
    for line in out.stdout.splitlines():
        if tag in line and "[" in line:
            found.append(line.split("[")[1].split("]")[0])
    return found


def bundle_ffmpeg_libs(bin_dir, lib_dir):
    """Copy the full shared-library closure of ffmpeg/ffprobe into lib_dir.

    The media tools are Termux dynamic binaries. Without their libav* closure
    they only run on phones that have Termux installed, which is exactly the
    failure seen on clean devices. Anything not found in the Termux lib dir
    and not in SYSTEM_LIBS aborts the build loudly instead of shipping a
    module that dies at runtime.
    """
    print("bundling ffmpeg shared-library closure...")
    queue = [os.path.join(bin_dir, "ffmpeg.bin"), os.path.join(bin_dir, "ffprobe.bin")]
    visited = set()
    bundled = 0
    while queue:
        current = queue.pop()
        real = os.path.realpath(current)
        if real in visited:
            continue
        visited.add(real)
        for name in _elf_strings(real, "(NEEDED)"):
            if name in SYSTEM_LIBS:
                continue
            if name in visited:
                continue
            src = os.path.join(f"{TERMUX_USR}/lib", name)
            if not os.path.exists(src):
                print(f"error: {name} needed by {current} is neither bundled nor a system lib",
                      file=sys.stderr)
                sys.exit(1)
            sonames = _elf_strings(os.path.realpath(src), "(SONAME)")
            dst_name = sonames[0] if sonames else name
            dst = os.path.join(lib_dir, dst_name)
            if not os.path.exists(dst):
                shutil.copyfile(os.path.realpath(src), dst, follow_symlinks=True)
                os.chmod(dst, 0o755)
                bundled += 1
            visited.add(name)
            queue.append(os.path.realpath(src))
    print(f"bundled {bundled} ffmpeg support libraries")

def main():
    if not os.path.exists(f"{TERMUX_USR}/bin/python3"):
        print("error: Termux python3 not found", file=sys.stderr)
        sys.exit(1)

    print("packaging standalone python runtime...")
    shutil.rmtree(TARGET_DIR, ignore_errors=True)

    bin_dir = os.path.join(TARGET_DIR, "bin")
    lib_dir = os.path.join(TARGET_DIR, "lib")
    dyn_dir = os.path.join(lib_dir, "python3.14", "lib-dynload")

    os.makedirs(bin_dir, exist_ok=True)
    os.makedirs(lib_dir, exist_ok=True)
    os.makedirs(dyn_dir, exist_ok=True)

    shutil.copy(f"{TERMUX_USR}/bin/python3", f"{bin_dir}/python3")
    os.chmod(f"{bin_dir}/python3", 0o755)

    for tool in ["ffmpeg", "ffprobe"]:
        tool_bin = f"{bin_dir}/{tool}.bin"
        tool_wrap = f"{bin_dir}/{tool}"
        if not os.path.exists(tool_bin):
            tool_src = f"{TERMUX_USR}/bin/{tool}"
            if os.path.exists(tool_src):
                shutil.copy(tool_src, tool_bin)
                os.chmod(tool_bin, 0o755)
                print(f"Bundled {tool} into {tool_bin}")
            else:
                print(f"warning: Termux {tool} not found at {tool_src}, "
                      f"wrapper will fall back to system {tool}", file=sys.stderr)
        wrapper_sh = f'''#!/system/bin/sh
case "$0" in
    */*) DIR="${{0%/*}}" ;;
    *) DIR="$(command -v "$0" 2>/dev/null)"; DIR="${{DIR%/*}}" ;;
esac
export LD_LIBRARY_PATH="/system/lib64:/system/lib:$DIR/../lib"
if [ -n "$DIR" ] && [ -x "$DIR/{tool}.bin" ]; then
    exec "$DIR/{tool}.bin" "$@"
fi
for cand in /data/adb/modules/hyperdl/runtime/bin/{tool}.bin /data/adb/modules_update/hyperdl/runtime/bin/{tool}.bin; do
    if [ -x "$cand" ]; then
        exec "$cand" "$@"
    fi
done
if [ -x /system/bin/{tool} ]; then
    exec /system/bin/{tool} "$@"
fi
exec "$DIR/{tool}.bin" "$@"
'''
        with open(tool_wrap, "w") as wf:
            wf.write(wrapper_sh)
        os.chmod(tool_wrap, 0o755)

    core_libs = [
        "libpython3.14.so", "libandroid-support.so", "libcrypto.so.3", "libssl.so.3",
        "libz.so.1", "libz.so", "liblzma.so.5", "liblzma.so",
        "libbz2.so.1.0", "libbz2.so", "libexpat.so.1", "libexpat.so",
        "libsqlite3.so", "libsqlite3.so.0", "libffi.so",
        "libzstd.so.1", "libzstd.so", "libandroid-posix-semaphore.so"
    ]
    for lib in core_libs:
        src = f"{TERMUX_USR}/lib/{lib}"
        if os.path.exists(src):
            dst = f"{lib_dir}/{lib}"
            if os.path.islink(src):
                shutil.copyfile(src, dst, follow_symlinks=True)
            else:
                shutil.copy2(src, dst)
            os.chmod(dst, 0o755)

    bundle_ffmpeg_libs(bin_dir, lib_dir)

    ca_candidates = [
        f"{TERMUX_USR}/etc/tls/cert.pem",
        f"{TERMUX_USR}/etc/ssl/cert.pem",
        "/system/etc/security/cacerts"
    ]
    for ca in ca_candidates:
        if os.path.isfile(ca):
            shutil.copy(ca, f"{lib_dir}/cacert.pem")
            break

    dyn_src = f"{TERMUX_USR}/lib/python3.14/lib-dynload"
    skip_dyn = (
        "_test",
        "_ctypes_test",
        "_xxtest",
        "xx",
        "_curses",
        "_dbm",
        "_gdbm",
        "_remote_debugging",
        "_lsprof",
        "_interp",
        "readline",
        "_readline",
    )
    for f in glob.glob(f"{dyn_src}/*.so"):
        base = os.path.basename(f)
        if any(base.startswith(s) for s in skip_dyn):
            continue
        dst = os.path.join(dyn_dir, base)
        shutil.copy(f, dst)
        os.chmod(dst, 0o755)

    zip_path = os.path.join(lib_dir, "python314.zip")
    src_stdlib = f"{TERMUX_USR}/lib/python3.14"
    skip_dirs = {
        "lib-dynload", "site-packages", "test", "tests",
        "tkinter", "idlelib", "turtledemo", "pydoc_data",
        "_pyrepl", "unittest", "ensurepip", "__pycache__",
        # Nothing on device ever creates a virtualenv, and the module is
        # supposed to stay lean: venv only adds weight to the shipped zip.
        # asyncio stays: yt-dlp's websocket downloader imports it.
        "venv", "distutils", "lib2to3",
    }

    with tempfile.TemporaryDirectory() as tmp_stdlib:
        for root, dirs, files in os.walk(src_stdlib):
            dirs[:] = [d for d in dirs if d not in skip_dirs and not d.startswith("__")]
            if any(s in root for s in skip_dirs):
                continue
            rel_dir = os.path.relpath(root, src_stdlib)
            dst_dir = os.path.join(tmp_stdlib, rel_dir) if rel_dir != "." else tmp_stdlib
            os.makedirs(dst_dir, exist_ok=True)
            for f in files:
                if f.endswith(".py") and not f.endswith("_test.py") and not f.startswith("test_"):
                    shutil.copy2(os.path.join(root, f), os.path.join(dst_dir, f))

        compileall.compile_dir(tmp_stdlib, force=True, quiet=1, legacy=True)

        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for root, dirs, files in os.walk(tmp_stdlib):
                for f in files:
                    if f.endswith(".pyc"):
                        full = os.path.join(root, f)
                        rel = os.path.relpath(full, tmp_stdlib)
                        z.write(full, rel)

    sitecustomize_src = os.path.join(PROJECT_DIR, "src", "sitecustomize.py")
    py_ver_dir = os.path.join(lib_dir, "python3.14")
    if os.path.exists(sitecustomize_src):
        os.makedirs(py_ver_dir, exist_ok=True)
        shutil.copy2(sitecustomize_src, os.path.join(py_ver_dir, "sitecustomize.py"))

    patchelf_bin = shutil.which("patchelf")
    if patchelf_bin:
        print("patching ELF runpaths for 100% standalone isolation...")
        py_bin = os.path.join(bin_dir, "python3")
        subprocess.run([patchelf_bin, "--set-rpath", "$ORIGIN/../lib", py_bin], check=False)
        for f in glob.glob(f"{dyn_dir}/*.so"):
            subprocess.run([patchelf_bin, "--set-rpath", "$ORIGIN/../..", f], check=False)
        for f in glob.glob(f"{lib_dir}/*.so*"):
            if not os.path.islink(f):
                subprocess.run([patchelf_bin, "--set-rpath", "$ORIGIN", f], check=False)
        for tool_bin in (os.path.join(bin_dir, "ffmpeg.bin"), os.path.join(bin_dir, "ffprobe.bin")):
            if os.path.exists(tool_bin):
                subprocess.run([patchelf_bin, "--set-rpath", "$ORIGIN/../lib", tool_bin], check=False)
    else:
        print("error: patchelf not found, cannot guarantee standalone isolation", file=sys.stderr)
        sys.exit(1)

    env = {
        "PATH": f"{bin_dir}:/system/bin",
        "LD_LIBRARY_PATH": lib_dir,
        "PYTHONHOME": TARGET_DIR,
        "PYTHONPATH": f"{zip_path}:{dyn_dir}:{py_ver_dir}",
        "SSL_CERT_FILE": f"{lib_dir}/cacert.pem"
    }
    test_cmd = [f"{bin_dir}/python3", "-c", "import ssl, urllib.request, json, hashlib, zlib; print('Runtime verification passed.')"]
    res = subprocess.run(test_cmd, env=env, capture_output=True, text=True)
    if res.returncode != 0:
        print(f"Runtime self-test failed: {res.stderr}", file=sys.stderr)
        sys.exit(1)

    # Prove the media tools run without any Termux path: a bare system
    # environment is exactly what a clean device (no Termux) looks like. The
    # wrappers are tested (not the raw binaries) because that is the real
    # deployment path, including its library ordering.
    bare_env = {"PATH": "/system/bin", "LD_LIBRARY_PATH": "/system/lib64:/system/lib"}
    for tool in ("ffmpeg", "ffprobe"):
        tool_path = os.path.join(bin_dir, tool)
        res = subprocess.run([tool_path, "-version"], env=bare_env, capture_output=True, text=True)
        if res.returncode != 0:
            print(f"Standalone {tool} check failed: {res.stderr.strip()}", file=sys.stderr)
            sys.exit(1)
    print("Standalone ffmpeg/ffprobe verification passed.")

    # Swap in the minimal FFmpeg build when it exists. This is what takes the
    # module from ~116 MB to ~38 MB; without it the Termux media closure ships.
    slim_dir = os.path.join(PROJECT_DIR, "scripts", "ffmpeg-min", "out")
    if os.path.isdir(slim_dir):
        try:
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            import slim_runtime
            print("slim ffmpeg build found, shrinking the media closure...")
            slim_runtime.slim(slim_dir)
        except Exception as exc:
            print(f"warning: slim runtime failed ({exc}); keeping the full closure", file=sys.stderr)
    else:
        print("hint: run scripts/build_ffmpeg_min.sh then scripts/slim_runtime.py to shrink FFmpeg")

    total_bytes = sum(os.path.getsize(os.path.join(r, f)) for r, d, files in os.walk(TARGET_DIR) for f in files)
    print(f"Standalone Python runtime bundled ({total_bytes / (1024*1024):.1f} MB in {TARGET_DIR})")

if __name__ == "__main__":
    main()
