#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <dirent.h>
#include <signal.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/statvfs.h>
#include <sys/wait.h>
#include <errno.h>
#include <dlfcn.h>
#include <libgen.h>
#include <limits.h>
#include <poll.h>
#include "embedded_engine.h"

#define STATUS_FILE        "/data/local/tmp/hyperdl_status.json"
#define PID_FILE           "/data/local/tmp/hyperdl.pid"
#define PROBE_PID_FILE     "/data/local/tmp/hyperdl_probe.pid"
#define PROBE_FILE         "/data/local/tmp/hyperdl_probe.json"
#define LOG_FILE           "/data/local/tmp/hyperdl_engine.log"
#define CONF_DIR           "/data/adb/hyperdl"
#define ACTIVE_TASK_FILE   "/data/adb/hyperdl/active_task.json"
#define COOKIES_FILE       "/data/adb/hyperdl/cookies.txt"
#define AUTODL_FILE        "/data/adb/hyperdl/autodl.enabled"
#define OUTDIR_FALLBACK    "/storage/emulated/0/Download/HyperDL"

/* Secondary and work-profile users do not own /storage/emulated/0, so the
 * output directory is resolved once at startup and cached. The first candidate
 * we can actually create and write to wins, matching the Python side's
 * get_effective_outdir(). */
static char g_outdir[512] = {0};

static const char *outdir(void) {
    if (g_outdir[0]) return g_outdir;
    static const char *candidates[] = {
        OUTDIR_FALLBACK,
        "/data/media/0/Download/HyperDL",
        "/sdcard/Download/HyperDL",
        NULL
    };
    for (int i = 0; candidates[i]; i++) {
        mkdir(candidates[i], 0777);
        if (access(candidates[i], W_OK) != 0) continue;
        struct stat st;
        if (stat(candidates[i], &st) != 0 || !S_ISDIR(st.st_mode)) continue;
        snprintf(g_outdir, sizeof(g_outdir), "%s", candidates[i]);
        return g_outdir;
    }
    snprintf(g_outdir, sizeof(g_outdir), "%s", OUTDIR_FALLBACK);
    return g_outdir;
}

/* The media tools are Termux dynamic binaries, so an executable bit alone
 * says nothing. They only run when their backing shared libraries resolve:
 * either bundled next to them or provided by a local Termux install. */
static int dir_has_prefix(const char *dir, const char *prefix) {
    DIR *d = opendir(dir);
    if (!d) return 0;
    size_t n = strlen(prefix);
    struct dirent *e;
    int found = 0;
    while ((e = readdir(d)) != NULL) {
        if (strncmp(e->d_name, prefix, n) == 0) { found = 1; break; }
    }
    closedir(d);
    return found;
}

static int runtime_libs_present(const char *runtime_dir) {
    char libdir[512];
    snprintf(libdir, sizeof(libdir), "%s/lib", runtime_dir);
    /* Only the bundled closure counts. The wrapper script pins LD_LIBRARY_PATH
     * to /system/lib64:/system/lib:<module>/lib, so a libav found anywhere else
     * would never load and reporting it as present would hide a broken install. */
    return dir_has_prefix(libdir, "libavformat.so");
}

static int has_working_ffmpeg(void) {
    static const char *roots[] = {
        "/data/adb/modules/hyperdl",
        "/data/adb/modules_update/hyperdl",
        NULL
    };
    for (int i = 0; roots[i]; i++) {
        char wrap_f[512], bin_f[512], wrap_p[512], bin_p[512], rd[512];
        snprintf(wrap_f, sizeof(wrap_f), "%s/runtime/bin/ffmpeg", roots[i]);
        snprintf(bin_f, sizeof(bin_f), "%s/runtime/bin/ffmpeg.bin", roots[i]);
        snprintf(wrap_p, sizeof(wrap_p), "%s/runtime/bin/ffprobe", roots[i]);
        snprintf(bin_p, sizeof(bin_p), "%s/runtime/bin/ffprobe.bin", roots[i]);
        snprintf(rd, sizeof(rd), "%s/runtime", roots[i]);
        if (access(wrap_f, X_OK) == 0 && access(bin_f, X_OK) == 0 &&
            access(wrap_p, X_OK) == 0 && access(bin_p, X_OK) == 0 &&
            runtime_libs_present(rd))
            return 1;
    }
    if (access("/system/bin/ffmpeg", X_OK) == 0 &&
        access("/system/bin/ffprobe", X_OK) == 0)
        return 1;
    return 0;
}
static int path_is_managed(const char *path);
static void json_escape(const char *src, char *dst, size_t dst_size);
static int pid_is_hyperdl(pid_t pid);

static const char *PYTHON_PATHS[] = {
    "/data/adb/modules/hyperdl/runtime/bin/python3",
    "/data/adb/modules_update/hyperdl/runtime/bin/python3",
    "/system/bin/python3",
    "/system/xbin/python3",
    "/data/adb/modules/python/bin/python3",
    "/data/adb/ap/bin/python3",
    "/data/adb/ksu/bin/python3",
    NULL
};

static const char b64_table[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

static char *base64_encode(const unsigned char *data, size_t input_len) {
    size_t output_len = 4 * ((input_len + 2) / 3);
    char *encoded = malloc(output_len + 1);
    if (!encoded) return NULL;

    size_t j = 0;
    for (size_t i = 0; i < input_len; i += 3) {
        uint32_t octet_a = data[i];
        uint32_t octet_b = (i + 1 < input_len) ? data[i + 1] : 0;
        uint32_t octet_c = (i + 2 < input_len) ? data[i + 2] : 0;
        uint32_t triple = (octet_a << 16) + (octet_b << 8) + octet_c;
        encoded[j++] = b64_table[(triple >> 18) & 0x3F];
        encoded[j++] = b64_table[(triple >> 12) & 0x3F];
        encoded[j++] = (i + 1 < input_len) ? b64_table[(triple >> 6) & 0x3F] : '=';
        encoded[j++] = (i + 2 < input_len) ? b64_table[triple & 0x3F] : '=';
    }
    encoded[output_len] = '\0';
    return encoded;
}

static unsigned char *base64_decode(const char *data, size_t input_len, size_t *output_len) {
    if (input_len % 4 != 0) return NULL;

    size_t out_len = input_len / 4 * 3;
    if (input_len > 0 && data[input_len - 1] == '=') out_len--;
    if (input_len > 1 && data[input_len - 2] == '=') out_len--;

    unsigned char *decoded = malloc(out_len + 1);
    if (!decoded) return NULL;

    int dtable[256];
    memset(dtable, 0x80, 256);
    for (int i = 0; i < 64; i++) dtable[(unsigned char)b64_table[i]] = i;
    dtable['='] = 0;

    size_t i, j;
    for (i = 0, j = 0; i < input_len;) {
        uint32_t a = data[i] == '=' ? 0 : dtable[(unsigned char)data[i]]; i++;
        uint32_t b = data[i] == '=' ? 0 : dtable[(unsigned char)data[i]]; i++;
        uint32_t c = data[i] == '=' ? 0 : dtable[(unsigned char)data[i]]; i++;
        uint32_t d = data[i] == '=' ? 0 : dtable[(unsigned char)data[i]]; i++;
        uint32_t triple = (a << 18) + (b << 12) + (c << 6) + d;

        if (j < out_len) decoded[j++] = (triple >> 16) & 0xFF;
        if (j < out_len) decoded[j++] = (triple >> 8) & 0xFF;
        if (j < out_len) decoded[j++] = triple & 0xFF;
    }
    decoded[out_len] = '\0';
    *output_len = out_len;
    return decoded;
}

static const char *find_first(const char * const *paths, int mode) {
    for (int i = 0; paths[i] != NULL; i++) {
        if (access(paths[i], mode) == 0) return paths[i];
    }
    return NULL;
}

static const char *find_python(void) {
    return find_first(PYTHON_PATHS, X_OK);
}

static void setup_python_env(const char *python_bin) {
    if (strstr(python_bin, "runtime")) {
        char moddir[512];
        const char *p = strstr(python_bin, "/bin/python3");
        if (!p) return;
        size_t len = p - python_bin;
        snprintf(moddir, sizeof(moddir), "%.*s", (int)len, python_bin);
        char libdir[550], pypath[650], cacert[550], path_env[1024];
        snprintf(libdir, sizeof(libdir), "%s/lib", moddir);
        snprintf(pypath, sizeof(pypath), "%s/lib/python314.zip:%s/lib/python3.14/lib-dynload:%s/lib/python3.14", moddir, moddir, moddir);
        snprintf(cacert, sizeof(cacert), "%s/lib/cacert.pem", moddir);
        snprintf(path_env, sizeof(path_env), "%s/bin:/data/adb/modules/hyperdl/bin:/data/adb/modules/hyperdl/system/bin:/system/bin:/system/xbin", moddir);
        setenv("PATH", path_env, 1);
        setenv("PYTHONHOME", moddir, 1);
        setenv("PYTHONPATH", pypath, 1);
        setenv("LD_LIBRARY_PATH", libdir, 1);
        setenv("SSL_CERT_FILE", cacert, 1);
    } else if (strstr(python_bin, "py2droid")) {
        setenv("PYTHONHOME", "/data/adb/py2droid/usr", 1);
        setenv("PATH", "/data/adb/py2droid/usr/bin:/system/bin:/system/xbin", 1);
        setenv("LD_LIBRARY_PATH", "/data/adb/py2droid/usr/lib", 1);
        setenv("SSL_CERT_FILE", "/data/adb/py2droid/usr/etc/ssl/cacert.pem", 1);
    }
}

static void atomic_write_text(const char *path, const char *text) {
    char tmp[1024];
    snprintf(tmp, sizeof(tmp), "%s.tmp.%d", path, (int)getpid());
    unlink(tmp);
    int fd = open(tmp, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0600);
    if (fd < 0) return;
    FILE *f = fdopen(fd, "w");
    if (!f) {
        close(fd);
        unlink(tmp);
        return;
    }
    int ok = (fputs(text, f) >= 0);
    if (fflush(f) != 0) ok = 0;
    if (fclose(f) != 0) ok = 0;
    /* Root-owned control files must not be writable by other apps: a spoofed
     * PID or status file would let a local app steer the root bridge. */
    chmod(tmp, 0600);
    if (ok && rename(tmp, path) == 0) {
        chmod(path, 0600);
        return;
    }
    unlink(tmp);
}

/* Write a PID atomically and avoid adopting a file that another app may have
 * pre-created in /data/local/tmp. The bridge later trusts this PID for pause
 * and cancel, so it must not be left half-written or owned by the shell user. */
static void atomic_write_pid(const char *path, pid_t pid) {
    char tmp[512];
    char line[64];
    snprintf(tmp, sizeof(tmp), "%s.tmp.%d", path, (int)getpid());
    unlink(tmp);
    int fd = open(tmp, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0644);
    if (fd < 0) return;
    int n = snprintf(line, sizeof(line), "%d\n", (int)pid);
    size_t len = n > 0 ? (size_t)n : 0;
    size_t off = 0;
    while (off < len) {
        ssize_t wrote = write(fd, line + off, len - off);
        if (wrote < 0) {
            if (errno == EINTR) continue;
            break;
        }
        if (wrote == 0) break;
        off += (size_t)wrote;
    }
    int ok = (off == len);
    if (ok && fchmod(fd, 0644) != 0) ok = 0;
    if (close(fd) != 0) ok = 0;
    if (ok && rename(tmp, path) == 0) {
        chmod(path, 0644);
        return;
    }
    unlink(tmp);
}

static void run_detached(char *const argv[]) {
    pid_t pid = fork();
    if (pid != 0) return;
    setsid();
    int dev_null = open("/dev/null", O_RDWR);
    if (dev_null >= 0) {
        dup2(dev_null, STDIN_FILENO);
        dup2(dev_null, STDOUT_FILENO);
        dup2(dev_null, STDERR_FILENO);
        if (dev_null > 2) close(dev_null);
    }
    execvp(argv[0], argv);
    _exit(0);
}

static size_t capture_argv_output(char *const argv[], char *out, size_t out_size) {
    int fds[2];
    if (pipe(fds) != 0) return 0;
    pid_t pid = fork();
    if (pid < 0) {
        close(fds[0]);
        close(fds[1]);
        return 0;
    }
    if (pid == 0) {
        close(fds[0]);
        dup2(fds[1], STDOUT_FILENO);
        int dev_null = open("/dev/null", O_RDWR);
        if (dev_null >= 0) {
            dup2(dev_null, STDIN_FILENO);
            dup2(dev_null, STDERR_FILENO);
            if (dev_null > 2) close(dev_null);
        }
        close(fds[1]);
        execvp(argv[0], argv);
        _exit(127);
    }
    close(fds[1]);
    size_t total = 0;
    while (total + 1 < out_size) {
        ssize_t r = read(fds[0], out + total, out_size - 1 - total);
        if (r <= 0) break;
        total += (size_t)r;
    }
    close(fds[0]);
    int st = 0;
    waitpid(pid, &st, 0);
    out[total] = '\0';
    return total;
}

static void percent_encode_path(const char *src, char *dst, size_t dst_size) {
    size_t ei = 0;
    for (size_t i = 0; src && src[i] && ei + 4 < dst_size; i++) {
        unsigned char c = (unsigned char)src[i];
        if ((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
            (c >= '0' && c <= '9') || c == '/' || c == '.' || c == '_' || c == '-') {
            dst[ei++] = (char)c;
        } else {
            snprintf(&dst[ei], 4, "%%%02X", c);
            ei += 3;
        }
    }
    dst[ei] = '\0';
}

static void ensure_directories(void) {
    const char *od = outdir();
    mkdir(od, 0777);
    chmod(od, 0777);
    /* Cookies live in here, so keep the directory root-only instead of the
     * world-writable default. The bridge always runs as root, so nothing
     * legitimate loses access. */
    mkdir(CONF_DIR, 0700);
    chmod(CONF_DIR, 0700);
    /* /data/local/tmp is system-managed and normally sticky. Forcing 0777
     * here would strip that protection and let any app replace our status
     * and PID files. Never relax it. */
    mkdir("/data/local/tmp", 01777);
}

static void format_file_size(off_t bytes, char *buf, size_t buf_len) {
    if (bytes >= 1024 * 1024 * 1024) {
        snprintf(buf, buf_len, "%.1f GB", (double)bytes / (1024 * 1024 * 1024));
    } else if (bytes >= 1024 * 1024) {
        snprintf(buf, buf_len, "%.1f MB", (double)bytes / (1024 * 1024));
    } else if (bytes >= 1024) {
        snprintf(buf, buf_len, "%.0f KB", (double)bytes / 1024);
    } else {
        snprintf(buf, buf_len, "%ld B", (long)bytes);
    }
}

/* Python writes JSON with the default separator (": "), while the native
 * bridge writes compact JSON (":"). Parse the status value instead of
 * matching one exact byte layout, otherwise a dead or paused task written by
 * Python is never recognised and the WebUI keeps showing "downloading". */
static const char *json_find_status(const char *buf) {
    const char *p = strstr(buf, "\"status\"");
    if (!p) return NULL;
    p += 8; /* strlen("\"status\"") */
    while (*p == ' ' || *p == '\t') p++;
    if (*p != ':') return NULL;
    p++;
    while (*p == ' ' || *p == '\t') p++;
    if (*p != '"') return NULL;
    return p + 1;
}

static int json_status_is(const char *buf, const char *value) {
    const char *p = json_find_status(buf);
    if (!p || !value || !*value) return 0;
    size_t len = strlen(value);
    if (strncmp(p, value, len) != 0) return 0;
    p += len;
    while (*p == ' ' || *p == '\t') p++;
    return *p == '"';
}

static void json_set_status(char *buf, const char *value) {
    const char *found = json_find_status(buf);
    if (!found || !value || !*value) return;
    char *start = (char *)found;
    char *end = strchr(start, '"');
    if (!end) return;
    size_t old_len = (size_t)(end - start);
    size_t new_len = strlen(value);
    if (new_len > old_len) return;
    memcpy(start, value, new_len);
    start[new_len] = '"';
    /* Keep the object byte length stable so the rest of the JSON stays where
     * it is; pad over the old closing quote with insignificant whitespace. */
    for (char *q = start + new_len + 1; q <= end; q++) *q = ' ';
}

static void cmd_status(void) {
    char buf[8192] = "";
    int has_status = 0;

    FILE *f = fopen(STATUS_FILE, "r");
    if (f) {
        size_t r = fread(buf, 1, sizeof(buf) - 1, f);
        fclose(f);
        buf[r] = '\0';
        has_status = (r > 0 && strstr(buf, "\"status\"") != NULL);
    }

    FILE *pf = fopen(PID_FILE, "r");
    pid_t pid = 0;
    int pid_alive = 0;
    if (pf) {
        if (fscanf(pf, "%d", &pid) == 1 && pid > 1) {
            pid_alive = pid_is_hyperdl(pid);
        }
        fclose(pf);
    }

    if (pid > 1 && !pid_alive) {
        unlink(PID_FILE);
    }

    if (pid_alive) {
        if (has_status) {
            printf("%s\n", buf);
        } else {
            FILE *af = fopen(ACTIVE_TASK_FILE, "r");
            if (af) {
                char abuf[8192];
                size_t ar = fread(abuf, 1, sizeof(abuf) - 1, af);
                fclose(af);
                abuf[ar] = '\0';
                if (ar > 0 && strstr(abuf, "\"status\"") != NULL) {
                    printf("%s\n", abuf);
                    return;
                }
            }
            printf("{\"status\":\"resolving\",\"percent\":0}\n");
        }
        return;
    }

    if (has_status && (json_status_is(buf, "completed") || json_status_is(buf, "error"))) {
        printf("%s\n", buf);
        return;
    }

    FILE *af = fopen(ACTIVE_TASK_FILE, "r");
    if (af) {
        char abuf[8192];
        size_t ar = fread(abuf, 1, sizeof(abuf) - 1, af);
        fclose(af);
        abuf[ar] = '\0';

        if (json_status_is(abuf, "downloading") || json_status_is(abuf, "resolving") ||
            json_status_is(abuf, "paused")) {
            if (!json_status_is(abuf, "paused")) {
                json_set_status(abuf, "paused");
                atomic_write_text(ACTIVE_TASK_FILE, abuf);
                atomic_write_text(STATUS_FILE, abuf);
            }
            printf("%s\n", abuf);
            return;
        }
    }

    if (has_status && json_status_is(buf, "paused")) {
        printf("%s\n", buf);
        return;
    }

    printf("{\"status\":\"idle\",\"percent\":0}\n");
}

static const char *get_bundle_path(void) {
    static const char *candidates[] = {
        "/data/adb/modules/hyperdl/bin/hyperdl.bundle",
        "/data/adb/modules/hyperdl/system/bin/hyperdl.bundle",
        "/data/adb/modules_update/hyperdl/bin/hyperdl.bundle",
        "/data/adb/modules_update/hyperdl/system/bin/hyperdl.bundle",
        NULL
    };
    for (int i = 0; candidates[i]; i++) {
        if (access(candidates[i], R_OK) == 0) return candidates[i];
    }
    return NULL;
}

static int pid_is_alive(pid_t pid) {
    if (pid <= 1) return 0;
    char proc_path[64];
    snprintf(proc_path, sizeof(proc_path), "/proc/%d", pid);
    errno = 0;
    return (kill(pid, 0) == 0 || errno == EPERM) && access(proc_path, F_OK) == 0;
}

static int proc_file_contains(pid_t pid, const char *name, const char *needle) {
    char path[96];
    snprintf(path, sizeof(path), "/proc/%d/%s", pid, name);
    int fd = open(path, O_RDONLY);
    if (fd < 0) return 0;
    char buf[8192];
    ssize_t n = read(fd, buf, sizeof(buf) - 1);
    close(fd);
    if (n <= 0) return 0;
    for (ssize_t i = 0; i < n; i++) {
        if (buf[i] == '\0') buf[i] = ' ';
    }
    buf[n] = '\0';
    return strstr(buf, needle) != NULL;
}

/* A stale PID file must never let us signal an unrelated root process. Check
 * that the target is actually one of our Python/daemon processes first. The
 * environment marker covers the embedded-launcher path where the command line
 * contains no HyperDL path at all. */
static int pid_is_hyperdl(pid_t pid) {
    if (!pid_is_alive(pid)) return 0;
    return proc_file_contains(pid, "cmdline", "hyperdl") ||
           proc_file_contains(pid, "environ", "HYPERDL_BRIDGE=1");
}

static void kill_probe_if_running(void) {
    FILE *pf = fopen(PROBE_PID_FILE, "r");
    if (pf) {
        pid_t ppid = 0;
        if (fscanf(pf, "%d", &ppid) == 1 && pid_is_hyperdl(ppid)) {
            kill(-ppid, SIGKILL);
            kill(ppid, SIGKILL);
        }
        fclose(pf);
        unlink(PROBE_PID_FILE);
    }
}

static void cmd_cancel_probe(void) {
    kill_probe_if_running();
    unlink(PROBE_FILE);
    printf("{\"status\":\"cancelled\"}\n");
}

static void cmd_probe_start(const char *url) {
    if (!url || !*url) {
        printf("{\"error\":\"missing_url\"}\n");
        return;
    }
    if (strncasecmp(url, "http://", 7) != 0 && strncasecmp(url, "https://", 8) != 0) {
        printf("{\"error\":\"unsupported_url\"}\n");
        return;
    }

    ensure_directories();
    kill_probe_if_running();
    unlink(PROBE_FILE);

    atomic_write_text(PROBE_FILE, "{\"status\":\"probing\",\"resolutions\":[]}\n");

    const char *python_bin = find_python();
    if (!python_bin) {
        atomic_write_text(PROBE_FILE, "{\"status\":\"error\",\"error\":\"Python 3 runtime not found\",\"resolutions\":[]}\n");
        printf("{\"status\":\"error\",\"error\":\"Python not found\"}\n");
        return;
    }

    const char *bundle_path = get_bundle_path();

    pid_t pid = fork();
    if (pid < 0) {
        printf("{\"error\":\"fork_failed\"}\n");
        return;
    }

    if (pid == 0) {
        nice(10);
        setsid();

        int dev_null = open("/dev/null", O_RDWR);
        if (dev_null >= 0) {
            dup2(dev_null, STDIN_FILENO);
            dup2(dev_null, STDOUT_FILENO);
            dup2(dev_null, STDERR_FILENO);
            close(dev_null);
        }

        setup_python_env(python_bin);
        setenv("HYPERDL_BRIDGE", "1", 1);

        if (bundle_path) {
            execl(python_bin, python_bin, bundle_path, "probe", url, (char *)NULL);
        } else {
            char launcher[sizeof(EMBEDDED_ENGINE_B64) + 128];
            snprintf(launcher, sizeof(launcher),
                     "import zlib,base64;exec(zlib.decompress(base64.b64decode('%s')))",
                     EMBEDDED_ENGINE_B64);
            execl(python_bin, python_bin, "-c", launcher, "probe", url, (char *)NULL);
        }
        _exit(127);
    }

    atomic_write_pid(PROBE_PID_FILE, pid);

    printf("{\"status\":\"probing\",\"pid\":%d}\n", pid);
}

static void cmd_probe_result(void) {
    char buf[65536] = "";
    size_t n = 0;
    FILE *f = fopen(PROBE_FILE, "r");
    if (f) {
        n = fread(buf, 1, sizeof(buf) - 1, f);
        fclose(f);
        if (n > 0) {
            buf[n] = '\0';
            /* A "probing" file is only meaningful while the worker is alive.
             * If Android killed it, returning the stale file keeps the WebUI
             * spinner running forever with no way to recover. */
            if (!json_status_is(buf, "probing")) {
                printf("%s\n", buf);
                return;
            }
        }
    }

    FILE *pf = fopen(PROBE_PID_FILE, "r");
    if (pf) {
        pid_t ppid = 0;
        if (fscanf(pf, "%d", &ppid) == 1 && pid_is_hyperdl(ppid)) {
            fclose(pf);
            if (n > 0) {
                printf("%s\n", buf);
            } else {
                printf("{\"status\":\"probing\",\"resolutions\":[]}\n");
            }
            return;
        }
        fclose(pf);
    }

    printf("{\"status\":\"idle\",\"resolutions\":[]}\n");
}

static void cmd_download(const char *url, const char *fmt, const char *format_id, const char *height, const char *audio_format, int is_playlist, const char *pl_start, const char *pl_end, const char *sub_langs) {
    if (!url || !*url) {
        printf("{\"success\":false,\"error\":\"missing_url\"}\n");
        return;
    }
    if (strncasecmp(url, "http://", 7) != 0 && strncasecmp(url, "https://", 8) != 0) {
        printf("{\"success\":false,\"error\":\"unsupported_url\"}\n");
        return;
    }
    ensure_directories();
    kill_probe_if_running();
    unlink(PROBE_FILE);

    FILE *pf = fopen(PID_FILE, "r");
    if (pf) {
        pid_t old_pid = 0;
        if (fscanf(pf, "%d", &old_pid) == 1 && pid_is_hyperdl(old_pid)) {
            kill(-old_pid, SIGKILL);
            kill(old_pid, SIGKILL);
        }
        fclose(pf);
        unlink(PID_FILE);
    }

    const char *python_bin = find_python();
    if (!python_bin) {
        atomic_write_text(STATUS_FILE, "{\"status\":\"error\",\"error\":\"Python 3 runtime not found on system\"}\n");
        printf("{\"error\":\"python_not_found\"}\n");
        return;
    }

    const char *bundle_path = get_bundle_path();

    {
        char esc_url[1024], esc_fmt[64];
        json_escape(url ? url : "", esc_url, sizeof(esc_url));
        json_escape(fmt ? fmt : "video", esc_fmt, sizeof(esc_fmt));
        char resolving[2048];
        snprintf(resolving, sizeof(resolving),
                 "{\"status\":\"resolving\",\"percent\":0,\"title\":\"Connecting to platform...\",\"url\":\"%s\",\"fmt\":\"%s\"}\n",
                 esc_url, esc_fmt);
        atomic_write_text(STATUS_FILE, resolving);
        atomic_write_text(ACTIVE_TASK_FILE, resolving);
    }
    const char *last_clip_path = "/data/local/tmp/hyperdl_last_clip.txt";
    /* Remove first so a file pre-created by the shell user cannot stay owned
     * by that user (and readable) after root writes the URL into it. */
    unlink(last_clip_path);
    int lcfd = open(last_clip_path, O_WRONLY | O_CREAT | O_TRUNC | O_NOFOLLOW, 0600);
    if (lcfd >= 0) {
        FILE *lcf = fdopen(lcfd, "w");
        if (lcf) {
            fprintf(lcf, "%s\n", url ? url : "");
            fchmod(fileno(lcf), 0600);
            fclose(lcf);
        } else {
            close(lcfd);
        }
    }

    pid_t pid = fork();
    if (pid < 0) {
        printf("{\"error\":\"fork_failed\"}\n");
        return;
    }

    if (pid == 0) {
        nice(10);
        setsid();

        int dev_null = open("/dev/null", O_RDWR);
        if (dev_null >= 0) {
            dup2(dev_null, STDIN_FILENO);
        }
        int log_fd = open(LOG_FILE, O_WRONLY | O_CREAT | O_APPEND, 0640);
        if (log_fd >= 0) {
            fchmod(log_fd, 0640);
            dup2(log_fd, STDOUT_FILENO);
            dup2(log_fd, STDERR_FILENO);
            close(log_fd);
        } else if (dev_null >= 0) {
            /* Never leave the bridge's stdout pipe open in the long-lived
             * download child: the WebUI waits for EOF after the JSON reply. */
            dup2(dev_null, STDOUT_FILENO);
            dup2(dev_null, STDERR_FILENO);
        }
        if (dev_null >= 0 && dev_null > STDERR_FILENO) close(dev_null);

        setup_python_env(python_bin);
        setenv("HYPERDL_BRIDGE", "1", 1);

        char fid_arg[256] = "";
        char ht_arg[64] = "";
        char af_arg[64] = "";
        char pls_arg[64] = "";
        char ple_arg[64] = "";
        char sub_arg[128] = "";
        if (format_id && *format_id) {
            snprintf(fid_arg, sizeof(fid_arg), "--format-id=%s", format_id);
        }
        if (height && *height) {
            snprintf(ht_arg, sizeof(ht_arg), "--height=%s", height);
        }
        if (audio_format && *audio_format) {
            snprintf(af_arg, sizeof(af_arg), "--audio-format=%s", audio_format);
        }
        if (is_playlist) {
            if (pl_start && *pl_start) snprintf(pls_arg, sizeof(pls_arg), "--playlist-start=%s", pl_start);
            if (pl_end && *pl_end) snprintf(ple_arg, sizeof(ple_arg), "--playlist-end=%s", pl_end);
        }
        if (sub_langs && *sub_langs) {
            snprintf(sub_arg, sizeof(sub_arg), "--sub-langs=%s", sub_langs);
        }

        char launcher[sizeof(EMBEDDED_ENGINE_B64) + 128];
        char *exec_args[40];
        int ai = 0;
        exec_args[ai++] = (char *)python_bin;

        if (bundle_path) {
            exec_args[ai++] = (char *)bundle_path;
        } else {
            snprintf(launcher, sizeof(launcher),
                     "import zlib,base64;exec(zlib.decompress(base64.b64decode('%s')))",
                     EMBEDDED_ENGINE_B64);
            exec_args[ai++] = "-c";
            exec_args[ai++] = launcher;
        }

        exec_args[ai++] = "download";
        exec_args[ai++] = (char *)url;
        exec_args[ai++] = "--format";
        exec_args[ai++] = fmt && *fmt ? (char *)fmt : "video";
        exec_args[ai++] = "--outdir";
        exec_args[ai++] = (char *)outdir();
        if (fid_arg[0]) exec_args[ai++] = fid_arg;
        if (ht_arg[0]) exec_args[ai++] = ht_arg;
        if (af_arg[0]) exec_args[ai++] = af_arg;
        if (is_playlist) exec_args[ai++] = "--playlist";
        if (pls_arg[0]) exec_args[ai++] = pls_arg;
        if (ple_arg[0]) exec_args[ai++] = ple_arg;
        if (sub_arg[0]) exec_args[ai++] = sub_arg;
        exec_args[ai] = NULL;

        execv(python_bin, exec_args);

        fprintf(stderr, "HyperDL child exec failed: %s (%s)\n", strerror(errno), python_bin);
        fflush(stderr);
        _exit(127);
    }

    atomic_write_pid(PID_FILE, pid);

    printf("{\"status\":\"started\",\"pid\":%d}\n", pid);
}

static void run_python_action(const char *subaction, const char *extra_arg) {
    const char *python_bin = find_python();
    if (!python_bin) {
        printf("{\"error\":\"python_not_found\"}\n");
        return;
    }

    const char *bundle_path = get_bundle_path();

    setup_python_env(python_bin);

    int pipefd[2];
    if (pipe(pipefd) < 0) {
        printf("{\"error\":\"pipe_failed\"}\n");
        return;
    }

    pid_t pid = fork();
    if (pid < 0) {
        printf("{\"error\":\"fork_failed\"}\n");
        return;
    }

    if (pid == 0) {
        close(pipefd[0]);
        dup2(pipefd[1], STDOUT_FILENO);
        int dev_null = open("/dev/null", O_WRONLY);
        if (dev_null >= 0) {
            dup2(dev_null, STDERR_FILENO);
            close(dev_null);
        }
        close(pipefd[1]);
        setenv("HYPERDL_BRIDGE", "1", 1);

        if (bundle_path) {
            if (extra_arg && extra_arg[0]) {
                execl(python_bin, python_bin, bundle_path, subaction, extra_arg, (char *)NULL);
            } else {
                execl(python_bin, python_bin, bundle_path, subaction, (char *)NULL);
            }
        } else {
            char launcher[sizeof(EMBEDDED_ENGINE_B64) + 128];
            snprintf(launcher, sizeof(launcher),
                     "import zlib,base64;exec(zlib.decompress(base64.b64decode('%s')))",
                     EMBEDDED_ENGINE_B64);
            if (extra_arg && extra_arg[0]) {
                execl(python_bin, python_bin, "-c", launcher, subaction, extra_arg, (char *)NULL);
            } else {
                execl(python_bin, python_bin, "-c", launcher, subaction, (char *)NULL);
            }
        }
        _exit(127);
    }

    close(pipefd[1]);

    char output[65536] = "";
    size_t total = 0;
    int child_exited = 0;
    int status = 0;

    while (total < sizeof(output) - 1) {
        if (!child_exited) {
            pid_t w = waitpid(pid, &status, WNOHANG);
            if (w == pid || w < 0) {
                child_exited = 1;
            }
        }

        struct pollfd pfd;
        pfd.fd = pipefd[0];
        pfd.events = POLLIN | POLLHUP | POLLERR;
        pfd.revents = 0;

        int poll_timeout = child_exited ? 100 : 300;
        int ret = poll(&pfd, 1, poll_timeout);

        if (ret > 0 && (pfd.revents & POLLIN)) {
            ssize_t n = read(pipefd[0], output + total, sizeof(output) - total - 1);
            if (n > 0) {
                total += n;
            } else if (n == 0) {
                break;
            }
        }

        if (child_exited && (ret <= 0 || !(pfd.revents & POLLIN))) {
            break;
        }
    }
    output[total] = '\0';
    close(pipefd[0]);

    if (!child_exited) {
        waitpid(pid, &status, 0);
    }

    if (total > 0) {
        printf("%s\n", output);
    } else {
        printf("{\"error\":\"no_output\"}\n");
    }
}


static int is_junk_filename(const char *name) {
    if (!name || !*name) return 0;
    if (strncmp(name, ".tmp", 4) == 0 || strncmp(name, ".trashed", 8) == 0) return 1;
    size_t len = strlen(name);
    if (len > 4 && strcmp(name + len - 4, ".tmp") == 0) return 1;
    if (len > 5 && strcmp(name + len - 5, ".part") == 0) return 1;
    if (len > 5 && strcmp(name + len - 5, ".ytdl") == 0) return 1;
    if (len > 4 && strcmp(name + len - 4, ".raw") == 0) return 1;
    return 0;
}

static void scan_dir_recursive(const char *base_dir, const char *rel_prefix, int *first, int depth) {
    if (depth > 4) return;
    DIR *d = opendir(base_dir);
    if (!d) return;

    struct dirent *entry;
    char full_path[1024];
    struct stat st;
    char size_str[32];

    while ((entry = readdir(d)) != NULL) {
        if (entry->d_name[0] == '.') continue;

        snprintf(full_path, sizeof(full_path), "%s/%s", base_dir, entry->d_name);
        if (lstat(full_path, &st) != 0) continue;
        /* Never follow links out of the output tree: a media app could create
         * a link to a private root file and make it appear in the library. */
        if (S_ISLNK(st.st_mode)) continue;

        if (S_ISDIR(st.st_mode)) {
            char next_rel[512];
            if (rel_prefix && *rel_prefix) {
                snprintf(next_rel, sizeof(next_rel), "%s/%s", rel_prefix, entry->d_name);
            } else {
                snprintf(next_rel, sizeof(next_rel), "%s", entry->d_name);
            }
            scan_dir_recursive(full_path, next_rel, first, depth + 1);
        } else if (S_ISREG(st.st_mode)) {
            if (is_junk_filename(entry->d_name)) continue;
            size_t nlen = strlen(entry->d_name);
            if (nlen > 8 && strcmp(entry->d_name + nlen - 8, ".url.txt") == 0) continue;

            format_file_size(st.st_size, size_str, sizeof(size_str));
            const char *dot = strrchr(entry->d_name, '.');
            const char *ext = dot ? dot + 1 : "";

            char url_b64[8192] = "";
            char side_path[1124];
            snprintf(side_path, sizeof(side_path), "%s.url.txt", full_path);
            struct stat sst;
            if (lstat(side_path, &sst) == 0 && S_ISREG(sst.st_mode)) {
                FILE *sf = fopen(side_path, "r");
                if (sf) {
                    char ubuf[4096] = {0};
                    size_t rn = fread(ubuf, 1, sizeof(ubuf)-1, sf);
                    fclose(sf);
                    while (rn > 0 && (ubuf[rn-1]=='\n' || ubuf[rn-1]=='\r' || ubuf[rn-1]==' ')) ubuf[--rn]='\0';
                    char *sp = ubuf;
                    while (*sp==' ' || *sp=='\n' || *sp=='\r' || *sp=='\t') sp++;
                    if (*sp) {
                        char *enc = base64_encode((const unsigned char *)sp, strlen(sp));
                        if (enc) { snprintf(url_b64, sizeof(url_b64), "%s", enc); free(enc); }
                    }
                }
            }

            if (!*first) printf(",\n");
            *first = 0;

            char esc_name[1024], esc_path[1024], esc_folder[512], esc_ext[32];
            json_escape(entry->d_name, esc_name, sizeof(esc_name));
            json_escape(full_path, esc_path, sizeof(esc_path));
            json_escape(rel_prefix ? rel_prefix : "", esc_folder, sizeof(esc_folder));
            json_escape(ext, esc_ext, sizeof(esc_ext));
            printf("  {\"name\":\"%s\",\"folder\":\"%s\",\"size\":\"%s\",\"ext\":\"%s\",\"path\":\"%s\",\"mtime\":%ld,\"bytes\":%lld,\"source_url_b64\":\"%s\"}",
                   esc_name, esc_folder, size_str, esc_ext, esc_path, (long)st.st_mtime, (long long)st.st_size, url_b64);
        }
    }
    closedir(d);
}

static void cmd_list(const char *sub) {
    ensure_directories();
    printf("[\n");
    int first = 1;
    if (sub && strcmp(sub, "vault") == 0) {
        char vault_path[512];
        snprintf(vault_path, sizeof(vault_path), "%s/.vault", outdir());
        scan_dir_recursive(vault_path, "Vault", &first, 0);
    } else {
        scan_dir_recursive(outdir(), "", &first, 0);
    }
    printf("\n]\n");
}

static void count_storage_recursive(const char *dir_path, long long *media_count, long long *media_bytes,
                                   long long *junk_count, long long *junk_bytes, int depth) {
    if (depth > 4) return;
    DIR *d = opendir(dir_path);
    if (!d) return;

    struct dirent *entry;
    char full_path[1024];
    struct stat st;

    while ((entry = readdir(d)) != NULL) {
        if (strcmp(entry->d_name, ".") == 0 || strcmp(entry->d_name, "..") == 0) continue;

        snprintf(full_path, sizeof(full_path), "%s/%s", dir_path, entry->d_name);
        if (lstat(full_path, &st) != 0) continue;
        if (S_ISLNK(st.st_mode)) continue;

        if (S_ISDIR(st.st_mode)) {
            if (entry->d_name[0] != '.') {
                count_storage_recursive(full_path, media_count, media_bytes, junk_count, junk_bytes, depth + 1);
            }
        } else if (S_ISREG(st.st_mode)) {
            size_t nlen = strlen(entry->d_name);
            if (nlen > 8 && strcmp(entry->d_name + nlen - 8, ".url.txt") == 0) {
                continue;
            }
            if (is_junk_filename(entry->d_name)) {
                (*junk_count)++;
                (*junk_bytes) += st.st_size;
            } else if (entry->d_name[0] != '.') {
                (*media_count)++;
                (*media_bytes) += st.st_size;
            }
        }
    }
    closedir(d);
}

static void cmd_storage_info(void) {
    ensure_directories();

    long long media_count = 0;
    long long media_bytes = 0;
    long long junk_count = 0;
    long long junk_bytes = 0;

    count_storage_recursive(outdir(), &media_count, &media_bytes, &junk_count, &junk_bytes, 0);

    struct statvfs sv;
    unsigned long long free_bytes = 0;
    unsigned long long total_bytes = 0;
    if (statvfs(outdir(), &sv) == 0) {
        free_bytes = (unsigned long long)sv.f_bavail * sv.f_frsize;
        total_bytes = (unsigned long long)sv.f_blocks * sv.f_frsize;
    } else if (statvfs("/data", &sv) == 0) {
        free_bytes = (unsigned long long)sv.f_bavail * sv.f_frsize;
        total_bytes = (unsigned long long)sv.f_blocks * sv.f_frsize;
    }

    char media_sz[32], junk_sz[32], free_sz[32], total_sz[32];
    format_file_size(media_bytes, media_sz, sizeof(media_sz));
    format_file_size(junk_bytes, junk_sz, sizeof(junk_sz));
    format_file_size(free_bytes, free_sz, sizeof(free_sz));
    format_file_size(total_bytes, total_sz, sizeof(total_sz));

    printf("{\"media_count\":%lld,\"media_bytes\":%lld,\"media_size\":\"%s\","
           "\"junk_count\":%lld,\"junk_bytes\":%lld,\"junk_size\":\"%s\","
           "\"free_bytes\":%llu,\"free_size\":\"%s\","
           "\"total_bytes\":%llu,\"total_size\":\"%s\"}\n",
           media_count, media_bytes, media_sz,
           junk_count, junk_bytes, junk_sz,
           free_bytes, free_sz,
           total_bytes, total_sz);
}

static void clean_junk_recursive(const char *dir_path, int *deleted, long long *freed_bytes, int depth) {
    if (depth > 4) return;
    DIR *d = opendir(dir_path);
    if (!d) return;

    struct dirent *entry;
    char full_path[1024];
    struct stat st;

    while ((entry = readdir(d)) != NULL) {
        if (strcmp(entry->d_name, ".") == 0 || strcmp(entry->d_name, "..") == 0) continue;

        snprintf(full_path, sizeof(full_path), "%s/%s", dir_path, entry->d_name);
        if (lstat(full_path, &st) != 0) continue;
        if (S_ISLNK(st.st_mode)) continue;

        if (S_ISDIR(st.st_mode)) {
            if (entry->d_name[0] != '.') {
                clean_junk_recursive(full_path, deleted, freed_bytes, depth + 1);
                rmdir(full_path);
            }
        } else if (S_ISREG(st.st_mode)) {
            if (is_junk_filename(entry->d_name)) {
                off_t fsz = st.st_size;
                if (unlink(full_path) == 0) {
                    (*deleted)++;
                    (*freed_bytes) += fsz;
                }
            }
        }
    }
    closedir(d);
}

static void cmd_clean_junk(void) {
    ensure_directories();

    int deleted = 0;
    long long freed_bytes = 0;

    clean_junk_recursive(outdir(), &deleted, &freed_bytes, 0);

    char freed_sz[32];
    format_file_size(freed_bytes, freed_sz, sizeof(freed_sz));
    printf("{\"success\":true,\"deleted\":%d,\"freed_bytes\":%lld,\"freed_size\":\"%s\"}\n",
           deleted, freed_bytes, freed_sz);
}

static void cmd_preview(const char *path) {
    if (!path || !*path) {
        printf("{\"success\":false,\"error\":\"missing_path\"}\n");
        return;
    }
    if (!path_is_managed(path)) {
        printf("{\"success\":false,\"error\":\"path_outside_output_dir\"}\n");
        return;
    }

    struct stat st;
    if (stat(path, &st) != 0 || !S_ISREG(st.st_mode)) {
        printf("{\"success\":false,\"error\":\"not_found\"}\n");
        return;
    }

    const char *dot = strrchr(path, '.');
    const char *ext = dot ? dot + 1 : "";
    const char *mime = "application/octet-stream";
    const char *type = "other";

    if (strcasecmp(ext, "jpg") == 0 || strcasecmp(ext, "jpeg") == 0) {
        mime = "image/jpeg"; type = "image";
    } else if (strcasecmp(ext, "png") == 0) {
        mime = "image/png"; type = "image";
    } else if (strcasecmp(ext, "webp") == 0) {
        mime = "image/webp"; type = "image";
    } else if (strcasecmp(ext, "gif") == 0) {
        mime = "image/gif"; type = "image";
    } else if (strcasecmp(ext, "mp4") == 0 || strcasecmp(ext, "mkv") == 0 || strcasecmp(ext, "webm") == 0) {
        mime = "video/mp4"; type = "video";
    } else if (strcasecmp(ext, "mp3") == 0) {
        mime = "audio/mpeg"; type = "audio";
    } else if (strcasecmp(ext, "m4a") == 0 || strcasecmp(ext, "aac") == 0) {
        mime = "audio/mp4"; type = "audio";
    }

    char sz_str[32];
    format_file_size(st.st_size, sz_str, sizeof(sz_str));

    if (strcmp(type, "image") != 0) {
        printf("{\"success\":true,\"type\":\"%s\",\"mime\":\"%s\",\"size\":\"%s\",\"data\":\"\"}\n",
               type, mime, sz_str);
        return;
    }

    if ((size_t)st.st_size > (6 * 1024 * 1024)) {
        printf("{\"success\":false,\"type\":\"image\",\"error\":\"too_large\",\"size\":\"%s\"}\n", sz_str);
        return;
    }

    FILE *f = fopen(path, "rb");
    if (!f) {
        printf("{\"success\":false,\"error\":\"open_failed\"}\n");
        return;
    }

    unsigned char *buf = malloc(st.st_size);
    if (!buf) {
        fclose(f);
        printf("{\"success\":false,\"error\":\"out_of_memory\"}\n");
        return;
    }

    size_t rd = fread(buf, 1, st.st_size, f);
    fclose(f);

    char *b64 = base64_encode(buf, rd);
    free(buf);

    if (!b64) {
        printf("{\"success\":false,\"error\":\"encode_failed\"}\n");
        return;
    }

    printf("{\"success\":true,\"type\":\"%s\",\"mime\":\"%s\",\"size\":\"%s\",\"data\":\"data:%s;base64,%s\"}\n",
           type, mime, sz_str, mime, b64);
    free(b64);
}

/* Deletion, preview, and open are only ever meant to touch files HyperDL
 * produced, so every path must resolve strictly inside the output directory.
 * Comparing the unresolved string is not enough: a symlinked parent (created
 * by any app, since Download/HyperDL is world-writable) could otherwise point
 * at /data/adb/hyperdl/cookies.txt and pass the prefix check. realpath()
 * collapses every symlink before the comparison. */
static int path_is_managed(const char *path) {
    if (!path || path[0] != '/') return 0;
    if (strstr(path, "/../") || strstr(path, "/./")) return 0;
    size_t plen = strlen(path);
    if (plen >= 3 && strcmp(path + plen - 3, "/..") == 0) return 0;
    if (plen >= 2 && strcmp(path + plen - 2, "/.") == 0) return 0;

    char od_real[PATH_MAX];
    char path_real[PATH_MAX];
    if (!realpath(outdir(), od_real)) return 0;
    if (!realpath(path, path_real)) return 0;

    size_t n = strlen(od_real);
    if (strncmp(path_real, od_real, n) != 0) return 0;
    return path_real[n] == '/';
}

static void prune_empty_parents(const char *file_path) {
    if (!file_path) return;
    /* The file itself is already gone by the time this runs, so resolve its
     * parent instead of the deleted path. Resolving first keeps a symlinked
     * output directory from making us rmdir the unresolved FUSE alias. */
    char path_buf[1024];
    snprintf(path_buf, sizeof(path_buf), "%s", file_path);
    char *slash = strrchr(path_buf, '/');
    if (!slash || slash == path_buf) return;
    *slash = '\0';

    char parent_real[PATH_MAX];
    char od_real[PATH_MAX];
    if (!realpath(path_buf, parent_real)) return;
    if (!realpath(outdir(), od_real)) return;
    if (!path_is_managed(parent_real)) return;

    char *parent = parent_real;
    while (parent && strcmp(parent, od_real) != 0 && strcmp(parent, "/") != 0 &&
           strlen(parent) > strlen(od_real)) {
        if (rmdir(parent) != 0) {
            break;
        }
        parent = dirname(parent);
    }
}

static void safe_sql_escape(const char *src, char *dst, size_t dst_size) {
    size_t j = 0;
    for (size_t i = 0; src && src[i] && j + 2 < dst_size; i++) {
        if (src[i] == '\'') {
            dst[j++] = '\'';
            dst[j++] = '\'';
        } else {
            dst[j++] = src[i];
        }
    }
    dst[j] = '\0';
}

static void json_escape(const char *src, char *dst, size_t dst_size) {
    if (!dst || dst_size == 0) return;
    size_t j = 0;
    for (size_t i = 0; src && src[i]; i++) {
        unsigned char c = (unsigned char)src[i];
        const char *esc = NULL;
        char unicode[7];
        if (c == '"') esc = "\\\"";
        else if (c == '\\') esc = "\\\\";
        else if (c == '\n') esc = "\\n";
        else if (c == '\r') esc = "\\r";
        else if (c == '\t') esc = "\\t";
        else if (c == '\b') esc = "\\b";
        else if (c == '\f') esc = "\\f";
        else if (c < 0x20) {
            snprintf(unicode, sizeof(unicode), "\\u%04x", c);
            esc = unicode;
        }
        if (esc) {
            size_t el = strlen(esc);
            if (j + el >= dst_size) break;
            memcpy(dst + j, esc, el);
            j += el;
        } else {
            if (j + 1 >= dst_size) break;
            dst[j++] = (char)c;
        }
    }
    dst[j] = '\0';
}

static void cmd_delete(int count, char **paths) {
    if (count <= 0) {
        printf("{\"success\":false,\"error\":\"missing_path\"}\n");
        return;
    }
    int deleted = 0;
    int rejected = 0;
    int last_err = 0;
    for (int i = 0; i < count; i++) {
        const char *path = paths[i];
        if (!path || !*path) continue;
        if (!path_is_managed(path)) {
            rejected++;
            continue;
        }
        char side_del[1124];
        snprintf(side_del, sizeof(side_del), "%s.url.txt", path);
        unlink(side_del);
        if (unlink(path) == 0) {
            deleted++;
            char safe_data[1024];
            safe_sql_escape(path, safe_data, sizeof(safe_data));
            char where[1120];
            snprintf(where, sizeof(where), "_data='%s'", safe_data);
            char *del_argv[] = {
                "content", "delete",
                "--uri", "content://media/external/file",
                "--where", where,
                NULL
            };
            run_detached(del_argv);
            char enc[1024];
            percent_encode_path(path, enc, sizeof(enc));
            char scan_uri[1120];
            snprintf(scan_uri, sizeof(scan_uri), "file://%s", enc);
            char *scan_argv[] = {
                "am", "broadcast",
                "-a", "android.intent.action.MEDIA_SCANNER_SCAN_FILE",
                "-d", scan_uri,
                NULL
            };
            run_detached(scan_argv);
            prune_empty_parents(path);
        } else {
            last_err = errno;
        }
    }
    if (deleted > 0) {
        printf("{\"success\":true,\"deleted\":%d}\n", deleted);
    } else if (rejected > 0) {
        printf("{\"success\":false,\"error\":\"path_outside_output_dir\"}\n");
    } else {
        printf("{\"success\":false,\"error\":\"%s\"}\n",
               last_err ? strerror(last_err) : "not_found");
    }
}

static void cmd_open_folder(void) {
    ensure_directories();
    char *folder_argv[] = {
        "am", "start",
        "-a", "android.intent.action.VIEW",
        "-d", "content://com.android.externalstorage.documents/document/primary%3ADownload%2FHyperDL",
        "-t", "resource/folder",
        "-f", "0x10000000",
        NULL
    };
    run_detached(folder_argv);
    printf("{\"success\":true}\n");
}

typedef void sqlite3;
typedef void sqlite3_stmt;

typedef int (*fn_open_v2)(const char *, sqlite3 **, int, const char *);
typedef int (*fn_prepare_v2)(sqlite3 *, const char *, int, sqlite3_stmt **, const char **);
typedef int (*fn_bind_text)(sqlite3_stmt *, int, const char *, int, void(*)(void*));
typedef int (*fn_step)(sqlite3_stmt *);
typedef long long (*fn_col_int64)(sqlite3_stmt *, int);
typedef int (*fn_finalize)(sqlite3_stmt *);
typedef int (*fn_close)(sqlite3 *);

static long long query_sqlite_media_id(const char *path) {
    static const char *lib_paths[] = {
        "/system/lib64/libsqlite.so",
        "/system/lib/libsqlite.so",
        "/apex/com.android.runtime/lib64/bionic/libsqlite.so",
        "/apex/com.android.runtime/lib/bionic/libsqlite.so",
        NULL
    };

    void *lib = NULL;
    for (int i = 0; lib_paths[i]; i++) {
        lib = dlopen(lib_paths[i], RTLD_NOW);
        if (lib) break;
    }
    if (!lib) return -1;

    fn_open_v2 s_open = (fn_open_v2)dlsym(lib, "sqlite3_open_v2");
    fn_prepare_v2 s_prep = (fn_prepare_v2)dlsym(lib, "sqlite3_prepare_v2");
    fn_bind_text s_bind = (fn_bind_text)dlsym(lib, "sqlite3_bind_text");
    fn_step s_step = (fn_step)dlsym(lib, "sqlite3_step");
    fn_col_int64 s_col = (fn_col_int64)dlsym(lib, "sqlite3_column_int64");
    fn_finalize s_fin = (fn_finalize)dlsym(lib, "sqlite3_finalize");
    fn_close s_close = (fn_close)dlsym(lib, "sqlite3_close");

    if (!s_open || !s_prep || !s_bind || !s_step || !s_col || !s_fin || !s_close) {
        dlclose(lib);
        return -1;
    }

    static const char *dbs[] = {
        "/data/data/com.google.android.providers.media.module/databases/external.db",
        "/data/data/com.android.providers.media.module/databases/external.db",
        "/data/data/com.android.providers.media/databases/external.db",
        "/data/user_de/0/com.google.android.providers.media.module/databases/external.db",
        "/data/user_de/0/com.android.providers.media.module/databases/external.db",
        NULL
    };

    long long id = -1;
    for (int i = 0; dbs[i]; i++) {
        sqlite3 *db = NULL;
        if (s_open(dbs[i], &db, 0x00000001, NULL) == 0 && db) {
            sqlite3_stmt *stmt = NULL;
            const char *sql = "SELECT _id FROM files WHERE _data = ? LIMIT 1;";
            if (s_prep(db, sql, -1, &stmt, NULL) == 0 && stmt) {
                s_bind(stmt, 1, path, -1, (void*)0);
                if (s_step(stmt) == 100) {
                    id = s_col(stmt, 0);
                }
                s_fin(stmt);
            }
            s_close(db);
            if (id > 0) break;
        }
    }

    dlclose(lib);
    return id;
}

static void cmd_open(const char *path) {
    if (!path || !*path) {
        printf("{\"success\":false,\"error\":\"missing_path\"}\n");
        return;
    }
    if (!path_is_managed(path)) {
        printf("{\"success\":false,\"error\":\"path_outside_output_dir\"}\n");
        return;
    }

    struct stat st;
    if (stat(path, &st) != 0) {
        printf("{\"success\":false,\"error\":\"file_not_found\"}\n");
        return;
    }

    if (S_ISDIR(st.st_mode)) {
        cmd_open_folder();
        return;
    }

    chmod(path, 0644);

    const char *mime = "video/*";
    const char *dot = strrchr(path, '.');
    if (dot) {
        if (strcasecmp(dot, ".mp3") == 0 || strcasecmp(dot, ".m4a") == 0 ||
            strcasecmp(dot, ".aac") == 0 || strcasecmp(dot, ".ogg") == 0 ||
            strcasecmp(dot, ".flac") == 0 || strcasecmp(dot, ".wav") == 0) {
            mime = "audio/*";
        } else if (strcasecmp(dot, ".jpg") == 0 || strcasecmp(dot, ".jpeg") == 0 ||
                   strcasecmp(dot, ".png") == 0 || strcasecmp(dot, ".webp") == 0) {
            mime = "image/*";
        }
    }

    long long media_id = query_sqlite_media_id(path);

    char enc_path[1024];
    percent_encode_path(path, enc_path, sizeof(enc_path));

    if (media_id <= 0) {
        char sql_path[1024];
        safe_sql_escape(path, sql_path, sizeof(sql_path));
        char where[1120];
        snprintf(where, sizeof(where), "_data='%s'", sql_path);
        char *query_argv[] = {
            "content", "query",
            "--uri", "content://media/external/file",
            "--projection", "_id",
            "--where", where,
            NULL
        };
        char qbuf[512] = {0};
        if (capture_argv_output(query_argv, qbuf, sizeof(qbuf)) > 0) {
            char *p = strstr(qbuf, "_id=");
            if (p) {
                long long qid = strtoll(p + 4, NULL, 10);
                if (qid > 0) media_id = qid;
            }
        }
    }

    if (media_id > 0) {
        char id_uri[96];
        snprintf(id_uri, sizeof(id_uri), "content://media/external/file/%lld", media_id);
        char *view_argv[] = {
            "am", "start",
            "-a", "android.intent.action.VIEW",
            "-d", id_uri,
            "-t", (char *)mime,
            "--grant-read-uri-permission",
            "-f", "0x10000000",
            NULL
        };
        run_detached(view_argv);
        printf("{\"success\":true,\"mode\":\"content\",\"id\":%lld}\n", media_id);
    } else {
        char file_uri[1120];
        snprintf(file_uri, sizeof(file_uri), "file://%s", enc_path);
        char *scan_argv[] = {
            "am", "broadcast",
            "-a", "android.intent.action.MEDIA_SCANNER_SCAN_FILE",
            "-d", file_uri,
            NULL
        };
        run_detached(scan_argv);
        char *view_argv[] = {
            "am", "start",
            "-a", "android.intent.action.VIEW",
            "-d", file_uri,
            "-t", (char *)mime,
            "--grant-read-uri-permission",
            "-f", "0x10000000",
            NULL
        };
        run_detached(view_argv);
        printf("{\"success\":true,\"mode\":\"file\"}\n");
    }
}

static void cmd_info(void) {
    char storage_free[32] = "Unknown";
    struct statvfs vfs;
    if (statvfs("/storage/emulated/0", &vfs) == 0 || statvfs("/sdcard", &vfs) == 0 || statvfs("/data", &vfs) == 0) {
        double free_gb = (double)(vfs.f_bavail * vfs.f_frsize) / (1024.0 * 1024.0 * 1024.0);
        if (free_gb >= 1.0) {
            snprintf(storage_free, sizeof(storage_free), "%.1f GB", free_gb);
        } else {
            snprintf(storage_free, sizeof(storage_free), "%.0f MB", free_gb * 1024.0);
        }
    }

    char mod_version[32] = "v1.3.64";
    FILE *mp = fopen("/data/adb/modules/hyperdl/module.prop", "r");
    if (!mp) mp = fopen("/data/adb/modules_update/hyperdl/module.prop", "r");
    if (mp) {
        char line[256];
        while (fgets(line, sizeof(line), mp)) {
            if (strncmp(line, "version=", 8) == 0) {
                char *nl = strchr(line + 8, '\n');
                if (nl) *nl = '\0';
                char *cr = strchr(line + 8, '\r');
                if (cr) *cr = '\0';
                strncpy(mod_version, line + 8, sizeof(mod_version) - 1);
                mod_version[sizeof(mod_version) - 1] = '\0';
                break;
            }
        }
        fclose(mp);
    }

    char audio_fmt[16] = "mp3";
    FILE *afp = fopen("/data/adb/hyperdl/audio_format.conf", "r");
    if (afp) {
        if (fscanf(afp, "%15s", audio_fmt) == 1) {
            char *nl = strchr(audio_fmt, '\n');
            if (nl) *nl = '\0';
        }
        fclose(afp);
    }

    const char *python_bin = find_python();
    int has_cookies = (access(COOKIES_FILE, F_OK) == 0);
    int has_ffmpeg = has_working_ffmpeg();

    printf("{\"version\":\"%s\",\"storage_free\":\"%s\",\"outdir\":\"%s\",\"python\":\"%s\",\"has_cookies\":%s,\"has_ffmpeg\":%s,\"audio_format\":\"%s\"}\n",
           mod_version, storage_free, outdir(), python_bin ? python_bin : "None", has_cookies ? "true" : "false", has_ffmpeg ? "true" : "false", audio_fmt);
}

static void cmd_set_audio_format(const char *fmt) {
    if (!fmt || !*fmt) {
        printf("{\"error\":\"missing_format\"}\n");
        return;
    }
    if (strcmp(fmt, "mp3") != 0 && strcmp(fmt, "flac") != 0 &&
        strcmp(fmt, "m4a") != 0 && strcmp(fmt, "opus") != 0) {
        printf("{\"success\":false,\"error\":\"unsupported_format\"}\n");
        return;
    }
    ensure_directories();
    const char *conf_path = "/data/adb/hyperdl/audio_format.conf";
    char content[32];
    snprintf(content, sizeof(content), "%s\n", fmt);
    atomic_write_text(conf_path, content);
    if (access(conf_path, R_OK) == 0) {
        printf("{\"success\":true,\"audio_format\":\"%s\"}\n", fmt);
    } else {
        printf("{\"success\":false,\"error\":\"file_write_failed\"}\n");
    }
}

static void cmd_get_cookies(void) {
    FILE *f = fopen(COOKIES_FILE, "rb");
    if (!f) {
        printf("{\"exists\":false,\"lines\":0,\"content_b64\":\"\"}\n");
        return;
    }

    fseek(f, 0, SEEK_END);
    long sz = ftell(f);
    fseek(f, 0, SEEK_SET);

    if (sz <= 0) {
        fclose(f);
        printf("{\"exists\":false,\"lines\":0,\"content_b64\":\"\"}\n");
        return;
    }

    unsigned char *buf = malloc(sz);
    if (!buf) {
        fclose(f);
        printf("{\"exists\":false,\"lines\":0,\"content_b64\":\"\"}\n");
        return;
    }

    size_t read_bytes = fread(buf, 1, sz, f);
    fclose(f);

    int lines = 0;
    for (size_t i = 0; i < read_bytes; i++) {
        if (buf[i] == '\n') lines++;
    }

    char *b64 = base64_encode(buf, read_bytes);
    free(buf);

    if (b64) {
        printf("{\"exists\":true,\"lines\":%d,\"content_b64\":\"%s\"}\n", lines, b64);
        free(b64);
    } else {
        printf("{\"exists\":false,\"lines\":0,\"content_b64\":\"\"}\n");
    }
}

static void cmd_save_cookies(const char *b64_data) {
    ensure_directories();

    if (!b64_data || !*b64_data) {
        unlink(COOKIES_FILE);
        printf("{\"success\":true,\"lines\":0}\n");
        return;
    }

    size_t out_len = 0;
    unsigned char *decoded = base64_decode(b64_data, strlen(b64_data), &out_len);
    if (!decoded) {
        printf("{\"success\":false,\"error\":\"decode_failed\"}\n");
        return;
    }

    char tmp_path[256];
    snprintf(tmp_path, sizeof(tmp_path), "%s.tmp.%d", COOKIES_FILE, (int)getpid());
    FILE *f = fopen(tmp_path, "wb");
    if (!f) {
        free(decoded);
        printf("{\"success\":false,\"error\":\"open_failed\"}\n");
        return;
    }

    size_t wrote = fwrite(decoded, 1, out_len, f);
    int flush_ok = (fflush(f) == 0);
    int close_ok = (fclose(f) == 0);
    if (wrote != out_len || !flush_ok || !close_ok) {
        unlink(tmp_path);
        free(decoded);
        printf("{\"success\":false,\"error\":\"write_failed\"}\n");
        return;
    }

    /* A cookie file is a live login session, so it stays owner-only. Write to
     * a temp file first: an interrupted save must not leave a truncated jar
     * that breaks every platform until the user pastes cookies again. */
    chmod(tmp_path, 0600);
    if (rename(tmp_path, COOKIES_FILE) != 0) {
        unlink(tmp_path);
        free(decoded);
        printf("{\"success\":false,\"error\":\"write_failed\"}\n");
        return;
    }
    chmod(COOKIES_FILE, 0600);

    int lines = 0;
    for (size_t i = 0; i < out_len; i++) {
        if (decoded[i] == '\n') lines++;
    }
    free(decoded);

    printf("{\"success\":true,\"lines\":%d}\n", lines);
}

static void cmd_clear_cookies(void) {
    unlink(COOKIES_FILE);
    printf("{\"success\":true}\n");
}

static void cmd_get_logs(void) {
    FILE *f = fopen(LOG_FILE, "r");
    if (!f) {
        printf("No log entries recorded yet.\n");
        return;
    }

    char line[1024];
    char ring[60][1024];
    int count = 0;

    while (fgets(line, sizeof(line), f)) {
        snprintf(ring[count % 60], sizeof(ring[0]), "%s", line);
        count++;
    }
    fclose(f);

    int start = count > 60 ? count % 60 : 0;
    int total = count > 60 ? 60 : count;

    for (int i = 0; i < total; i++) {
        fputs(ring[(start + i) % 60], stdout);
    }
}

static void cmd_clear_logs(void) {
    FILE *f = fopen(LOG_FILE, "w");
    if (f) fclose(f);
    /* Recreating the log must not relax the 0640 privacy mode the download
     * child applies: URLs and media titles can be sensitive. */
    chmod(LOG_FILE, 0640);
    printf("{\"success\":true}\n");
}

static void run_daemon_cmd(const char *action) {
    pid_t p = fork();
    if (p == 0) {
        setsid();
        close(STDIN_FILENO);
        close(STDOUT_FILENO);
        close(STDERR_FILENO);
        int devnull = open("/dev/null", O_RDWR);
        if (devnull >= 0) {
            dup2(devnull, STDIN_FILENO);
            dup2(devnull, STDOUT_FILENO);
            dup2(devnull, STDERR_FILENO);
            if (devnull > STDERR_FILENO) close(devnull);
        }
        const char *daemon_paths[] = {
            "/data/adb/modules/hyperdl/bin/hyperdl_daemon",
            "/data/adb/modules/hyperdl/system/bin/hyperdl_daemon",
            "/data/adb/modules_update/hyperdl/bin/hyperdl_daemon",
            "/data/adb/modules_update/hyperdl/system/bin/hyperdl_daemon",
            "/system/bin/hyperdl_daemon",
            NULL
        };
        for (int i = 0; daemon_paths[i]; i++) {
            if (access(daemon_paths[i], X_OK) == 0) {
                execl("/system/bin/sh", "sh", daemon_paths[i], action, (char *)NULL);
            }
        }
        _exit(0);
    } else if (p > 0) {
        if (strcmp(action, "stop") == 0) {
            waitpid(p, NULL, 0);
        }
    }
}

static void cmd_get_clipboard(void) {
    const char *jar = NULL;
    const char *jar_candidates[] = {
        "/data/adb/modules/hyperdl/bin/clip.jar",
        "/data/adb/modules/hyperdl/system/bin/clip.jar",
        "/data/adb/modules_update/hyperdl/bin/clip.jar",
        "/data/adb/modules_update/hyperdl/system/bin/clip.jar",
        "/data/adb/hyperdl/clip.jar",
        "/system/bin/clip.jar",
        NULL
    };
    for (int i = 0; jar_candidates[i]; i++) {
        if (access(jar_candidates[i], R_OK) == 0) {
            jar = jar_candidates[i];
            break;
        }
    }
    if (!jar) {
        printf("{\"clipboard\":\"\"}\n");
        return;
    }

    int fds[2];
    if (pipe(fds) != 0) {
        printf("{\"clipboard\":\"\"}\n");
        return;
    }
    pid_t cpid = fork();
    if (cpid < 0) {
        close(fds[0]);
        close(fds[1]);
        printf("{\"clipboard\":\"\"}\n");
        return;
    }
    if (cpid == 0) {
        close(fds[0]);
        dup2(fds[1], STDOUT_FILENO);
        int dev_null = open("/dev/null", O_RDWR);
        if (dev_null >= 0) {
            dup2(dev_null, STDIN_FILENO);
            dup2(dev_null, STDERR_FILENO);
            if (dev_null > 2) close(dev_null);
        }
        close(fds[1]);
        setenv("ANDROID_ROOT", "/system", 1);
        setenv("ANDROID_DATA", "/data", 1);
        setenv("CLASSPATH", jar, 1);
        execl("/system/bin/app_process", "app_process", "/system/bin", "Clip", (char *)NULL);
        _exit(127);
    }
    close(fds[1]);
    char buf[4096] = {0};
    size_t n = 0;
    int idle_rounds = 0;
    while (idle_rounds < 10) {
        struct pollfd pfd;
        pfd.fd = fds[0];
        pfd.events = POLLIN;
        pfd.revents = 0;
        int pr = poll(&pfd, 1, 500);
        if (pr < 0) {
            if (errno == EINTR) continue;
            break;
        }
        if (pr == 0) {
            idle_rounds++;
            continue;
        }
        idle_rounds = 0;
        char chunk[4096];
        ssize_t r = read(fds[0], chunk, sizeof(chunk));
        if (r <= 0) break;
        size_t copy = (size_t)r;
        if (n + copy > sizeof(buf) - 1) copy = sizeof(buf) - 1 - n;
        memcpy(buf + n, chunk, copy);
        n += copy;
    }
    if (idle_rounds >= 10) {
        /* Clipboard content can be arbitrarily large. Keep draining so the
         * child never blocks on a full pipe, but never wait forever. */
        kill(cpid, SIGKILL);
    }
    close(fds[0]);
    int st = 0;
    waitpid(cpid, &st, 0);
    buf[n] = '\0';

    while (n > 0 && (buf[n - 1] == '\r' || buf[n - 1] == '\n')) {
        buf[--n] = '\0';
    }

    char *b64 = base64_encode((const unsigned char *)buf, n);
    if (b64) {
        printf("{\"clipboard_b64\":\"%s\"}\n", b64);
        free(b64);
    } else {
        printf("{\"clipboard\":\"\"}\n");
    }
}

static void cmd_toggle_autodl(const char *val) {
    ensure_directories();
    if (val && (strcmp(val, "1") == 0 || strcmp(val, "on") == 0)) {
        int fd = open(AUTODL_FILE, O_WRONLY | O_CREAT | O_TRUNC, 0644);
        if (fd >= 0) close(fd);
        run_daemon_cmd("start");
        printf("{\"autodl\":true}\n");
    } else {
        unlink(AUTODL_FILE);
        run_daemon_cmd("stop");
        printf("{\"autodl\":false}\n");
    }
}

static void cmd_get_autodl(void) {
    int active = (access(AUTODL_FILE, F_OK) == 0);
    if (active) {
        FILE *pf = fopen("/data/local/tmp/hyperdl_clip.pid", "r");
        int running = 0;
        if (pf) {
            pid_t pid = 0;
            if (fscanf(pf, "%d", &pid) == 1 && pid_is_hyperdl(pid)) {
                running = 1;
            }
            fclose(pf);
        }
        if (!running) {
            run_daemon_cmd("start");
        }
    }
    printf("{\"autodl\":%s}\n", active ? "true" : "false");
}

static void cmd_get_vault_status(void) {
    int active = (access("/data/adb/hyperdl/vault.enabled", F_OK) == 0);
    printf("{\"vault_enabled\":%s}\n", active ? "true" : "false");
}

static void cmd_set_notify_mode(const char *mode) {
    ensure_directories();
    const char *disable_f = "/data/adb/hyperdl/disable_notifications";
    const char *verbose_f = "/data/adb/hyperdl/verbose_notifications";
    if (mode && strcmp(mode, "silent") == 0) {
        int fd = open(disable_f, O_WRONLY | O_CREAT | O_TRUNC, 0644);
        if (fd >= 0) close(fd);
        unlink(verbose_f);
    } else if (mode && strcmp(mode, "verbose") == 0) {
        unlink(disable_f);
        int fd = open(verbose_f, O_WRONLY | O_CREAT | O_TRUNC, 0644);
        if (fd >= 0) close(fd);
    } else {
        unlink(disable_f);
        unlink(verbose_f);
    }
    printf("{\"success\":true}\n");
}

static void cmd_get_notify_mode(void) {
    const char *mode = "normal";
    if (access("/data/adb/hyperdl/disable_notifications", F_OK) == 0) mode = "silent";
    else if (access("/data/adb/hyperdl/verbose_notifications", F_OK) == 0) mode = "verbose";
    printf("{\"notify_mode\":\"%s\"}\n", mode);
}

static void cmd_get_vault_domains(void) {
    const char *conf_path = "/data/adb/hyperdl/vault_domains.conf";
    printf("{\"exists\":%s,\"domains\":[", access(conf_path, F_OK) == 0 ? "true" : "false");
    FILE *f = fopen(conf_path, "r");
    if (f) {
        char line[256];
        int first = 1;
        while (fgets(line, sizeof(line), f)) {
            size_t n = strlen(line);
            while (n && (line[n-1] == '\n' || line[n-1] == '\r' || line[n-1] == ' ' || line[n-1] == '\t')) line[--n] = '\0';
            char *s = line;
            while (*s == ' ' || *s == '\t') s++;
            if (!*s) continue;
            if (!first) printf(",");
            char esc[512];
            json_escape(s, esc, sizeof(esc));
            printf("\"%s\"", esc);
            first = 0;
        }
        fclose(f);
    }
    printf("]}\n");
}

static int valid_vault_domain(const char *d) {
    size_t n = strlen(d);
    if (n < 4 || n > 253) return 0;
    int has_dot = 0;
    for (size_t i = 0; i < n; i++) {
        char c = d[i];
        if (c == '.') { has_dot = 1; continue; }
        if ((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-') continue;
        return 0;
    }
    if (!has_dot || d[0] == '.' || d[0] == '-' || d[n-1] == '.' || d[n-1] == '-') return 0;
    return 1;
}

static void cmd_save_vault_domains(const char *b64_data) {
    ensure_directories();
    if (!b64_data || !*b64_data) {
        printf("{\"success\":false,\"error\":\"missing_data\"}\n");
        return;
    }
    size_t out_len = 0;
    unsigned char *decoded = base64_decode(b64_data, strlen(b64_data), &out_len);
    if (!decoded) {
        printf("{\"success\":false,\"error\":\"decode_failed\"}\n");
        return;
    }
    char *text = malloc(out_len + 1);
    if (!text) {
        free(decoded);
        printf("{\"success\":false,\"error\":\"decode_failed\"}\n");
        return;
    }
    memcpy(text, decoded, out_len);
    text[out_len] = '\0';
    free(decoded);
    char clean[8192] = {0};
    size_t ci = 0;
    int count = 0;
    char *saveptr = NULL;
    char *line = strtok_r(text, "\n", &saveptr);
    while (line && count < 200) {
        while (*line == ' ' || *line == '\t' || *line == '\r') line++;
        size_t ll = strlen(line);
        while (ll && (line[ll-1] == ' ' || line[ll-1] == '\t' || line[ll-1] == '\r')) line[--ll] = '\0';
        for (char *p = line; *p; p++) if (*p >= 'A' && *p <= 'Z') *p += 32;
        if (*line && valid_vault_domain(line) && ci + ll + 2 < sizeof(clean)) {
            if (ci) clean[ci++] = '\n';
            memcpy(clean + ci, line, ll);
            ci += ll;
            count++;
        }
        line = strtok_r(NULL, "\n", &saveptr);
    }
    free(text);
    if (count == 0) {
        printf("{\"success\":false,\"error\":\"no_valid_domains\"}\n");
        return;
    }
    clean[ci++] = '\n';
    clean[ci] = '\0';
    const char *conf_path = "/data/adb/hyperdl/vault_domains.conf";
    char tmp_path[256];
    snprintf(tmp_path, sizeof(tmp_path), "%s.tmp.%d", conf_path, (int)getpid());
    FILE *f = fopen(tmp_path, "w");
    if (!f) {
        printf("{\"success\":false,\"error\":\"open_failed\"}\n");
        return;
    }
    size_t wrote = fwrite(clean, 1, ci, f);
    int flush_ok = (fflush(f) == 0);
    int close_ok = (fclose(f) == 0);
    if (wrote != ci || !flush_ok || !close_ok || rename(tmp_path, conf_path) != 0) {
        unlink(tmp_path);
        printf("{\"success\":false,\"error\":\"write_failed\"}\n");
        return;
    }
    chmod(conf_path, 0644);
    printf("{\"success\":true,\"domains\":%d}\n", count);
}

static int conf_has_domain(const char *buf, const char *domain) {
    size_t dlen = strlen(domain);
    if (!dlen) return 0;
    const char *p = buf;
    while ((p = strstr(p, domain)) != NULL) {
        int start_ok = (p == buf || p[-1] == '\n' || p[-1] == '\r');
        char after = p[dlen];
        int end_ok = (after == '\0' || after == '\n' || after == '\r');
        if (start_ok && end_ok) return 1;
        p += dlen;
    }
    return 0;
}

static void cmd_toggle_vault(const char *val) {
    ensure_directories();
    const char *flag_path = "/data/adb/hyperdl/vault.enabled";
    int target = -1;
    if (val && *val) {
        if (strcmp(val, "1") == 0 || strcmp(val, "on") == 0 || strcasecmp(val, "true") == 0) target = 1;
        else if (strcmp(val, "0") == 0 || strcmp(val, "off") == 0 || strcasecmp(val, "false") == 0) target = 0;
    }
    if (target == -1) {
        target = (access(flag_path, F_OK) != 0);
    }

    if (target) {
        int fd = open(flag_path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
        if (fd >= 0) close(fd);
        chmod(flag_path, 0644);

        char vault_dir[512];
        char nomedia[512];
        snprintf(vault_dir, sizeof(vault_dir), "%s/.vault", outdir());
        snprintf(nomedia, sizeof(nomedia), "%s/.vault/.nomedia", outdir());
        mkdir(vault_dir, 0755);
        chmod(vault_dir, 0755);

        int nfd = open(nomedia, O_WRONLY | O_CREAT | O_TRUNC, 0644);
        if (nfd >= 0) close(nfd);
        chmod(nomedia, 0644);

        const char *conf_path = "/data/adb/hyperdl/vault_domains.conf";
        {
            static const char b64_domains[] = "cG9ybmh1Yi5jb20KeG54eC5jb20KeHZpZGVvcy5jb20KcmVkdHViZS5jb20KeGhhbXN0ZXIuY29tCmVwb3JuZXIuY29tCnlvdXBvcm4uY29tCnZqYXYuY29tCmphcGFuaGR2LmNvbQpqYXBhbmVzZXBvcm4ueHh4Cnhoc29jaWFsLmNvbQpiZHNtc3RyZWFrLmNvbQpiZWVnLmNvbQpzcGFua2JhbmcuY29tCnR1YmU4LmNvbQp5b3VqaXp6LmNvbQo0dHViZS5jb20KbnV2aWQuY29tCnN1bnBvcm5vLmNvbQp0bmFmbGl4LmNvbQpudXZpZC5jbHViCg==";
            size_t out_len = 0;
            unsigned char *dec = base64_decode(b64_domains, strlen(b64_domains), &out_len);
            if (dec) {
                FILE *existing = fopen(conf_path, "r");
                if (!existing) {
                    FILE *cf = fopen(conf_path, "w");
                    if (cf) { fwrite(dec, 1, out_len, cf); fclose(cf); chmod(conf_path, 0644); }
                } else {
                    char existing_buf[8192] = {0};
                    size_t existing_len = fread(existing_buf, 1, sizeof(existing_buf)-1, existing);
                    fclose(existing);
                    char required[4096];
                    size_t cpy = out_len < sizeof(required)-1 ? out_len : sizeof(required)-1;
                    memcpy(required, dec, cpy); required[cpy] = '\0';
                    char *saveptr = NULL;
                    char *line = strtok_r(required, "\n", &saveptr);
                    char to_append[4096] = {0};
                    size_t used = 0;
                    int need = 0;
                    while (line) {
                        while (*line==' '||*line=='\t'||*line=='\r') line++;
                        size_t ll = strlen(line);
                        while (ll && (line[ll-1]==' '||line[ll-1]=='\t'||line[ll-1]=='\r')) line[--ll]='\0';
                        if (*line && !conf_has_domain(existing_buf, line)) {
                            int w = snprintf(to_append + used, sizeof(to_append) - used,
                                             "%s%s", used ? "\n" : "", line);
                            if (w < 0 || (size_t)w >= sizeof(to_append) - used) break;
                            used += (size_t)w;
                            need = 1;
                        }
                        line = strtok_r(NULL, "\n", &saveptr);
                    }
                    if (need) {
                        FILE *af = fopen(conf_path, "a");
                        if (af) {
                            if (existing_len && existing_buf[existing_len-1] != '\n') fputc('\n', af);
                            fputs(to_append, af); fputc('\n', af);
                            fclose(af); chmod(conf_path, 0644);
                        }
                    }
                }
                free(dec);
            }
        }
        printf("{\"success\":true,\"vault_enabled\":true}\n");
    } else {
        unlink(flag_path);
        printf("{\"success\":true,\"vault_enabled\":false}\n");
    }
}

static void cmd_pause(void) {
    FILE *pf = fopen(PID_FILE, "r");
    pid_t old_pid = 0;
    if (pf) {
        if (fscanf(pf, "%d", &old_pid) == 1 && pid_is_hyperdl(old_pid)) {
            kill(-old_pid, SIGTERM);
            kill(old_pid, SIGTERM);
            usleep(50000);
            /* Re-check identity after the grace period: a process that already
             * exited must not let a recycled PID steer SIGKILL at an unrelated
             * process group. */
            if (pid_is_hyperdl(old_pid)) {
                kill(-old_pid, SIGKILL);
                kill(old_pid, SIGKILL);
            }
        }
        fclose(pf);
        unlink(PID_FILE);
    }

    char buf[8192] = "";
    /* The active task is written on every progress tick and is the freshest
     * source here; a completed STATUS_FILE can otherwise mask a live task. */
    FILE *f = fopen(ACTIVE_TASK_FILE, "r");
    if (!f) f = fopen(STATUS_FILE, "r");
    if (f) {
        size_t r = fread(buf, 1, sizeof(buf) - 1, f);
        fclose(f);
        buf[r] = '\0';

        if (json_status_is(buf, "downloading") || json_status_is(buf, "resolving")) {
            json_set_status(buf, "paused");
        }

        atomic_write_text(STATUS_FILE, buf);
        atomic_write_text(ACTIVE_TASK_FILE, buf);
    } else {
        atomic_write_text(STATUS_FILE, "{\"status\":\"paused\",\"percent\":0,\"title\":\"Download paused\"}\n");
        atomic_write_text(ACTIVE_TASK_FILE, "{\"status\":\"paused\",\"percent\":0,\"title\":\"Download paused\"}\n");
    }
    printf("{\"success\":true,\"paused\":true}\n");
}

static void cmd_cancel(void) {
    kill_probe_if_running();
    unlink(PROBE_FILE);

    FILE *pf = fopen(PID_FILE, "r");
    pid_t old_pid = 0;
    if (pf) {
        if (fscanf(pf, "%d", &old_pid) == 1 && pid_is_hyperdl(old_pid)) {
            kill(-old_pid, SIGTERM);
            kill(old_pid, SIGTERM);
            usleep(30000);
            if (pid_is_hyperdl(old_pid)) {
                kill(-old_pid, SIGKILL);
                kill(old_pid, SIGKILL);
            }
        }
        fclose(pf);
        unlink(PID_FILE);
    }
    atomic_write_text(STATUS_FILE, "{\"status\":\"idle\",\"percent\":0,\"title\":\"\",\"speed\":\"\",\"downloaded\":\"\",\"total\":\"\",\"file_path\":\"\",\"error\":\"\"}\n");
    atomic_write_text(ACTIVE_TASK_FILE, "{\"status\":\"idle\",\"percent\":0}\n");

    pid_t npid = fork();
    if (npid == 0) {
        /* Detach the notification helper from the bridge's stdout pipe: the
         * WebUI waits for EOF, so an inherited descriptor would defeat the
         * point of not waiting here. */
        int dev_null = open("/dev/null", O_RDWR);
        if (dev_null >= 0) {
            dup2(dev_null, STDOUT_FILENO);
            dup2(dev_null, STDERR_FILENO);
            if (dev_null > STDERR_FILENO) close(dev_null);
        }
        setsid();
        setresgid(2000, 2000, 2000);
        setresuid(2000, 2000, 2000);
        execl("/system/bin/cmd", "cmd", "notification", "post",
              "-t", "HyperDL • Download cancelled",
              "-i", "@android:drawable/stat_sys_download",
              "-S", "bigtext",
              "hyperdl_task",
              "Download cancelled by user", (char *)NULL);
        _exit(0);
    }
    /* Do not wait for the notification helper: the bridge must return to the
     * WebUI immediately, and init reaps the short-lived child after we exit. */

    printf("{\"success\":true,\"cancelled\":true}\n");
}

int main(int argc, char *argv[]) {
    if (argc < 2) {
        printf("Usage: %s <action> [args...]\n", argv[0]);
        return 1;
    }

    const char *action = argv[1];

    if (strcmp(action, "status") == 0) {
        cmd_status();
    } else if (strcmp(action, "download") == 0) {
        const char *url = argc > 2 ? argv[2] : "";
        const char *fmt = argc > 3 ? argv[3] : "video";
        const char *format_id = NULL;
        const char *height = NULL;
        const char *audio_format = NULL;
        int is_playlist = 0;
        const char *pl_start = NULL;
        const char *pl_end = NULL;
        const char *sub_langs = NULL;
        char conf_af[16] = "mp3";
        for (int i = 4; i < argc; i++) {
            if (strncmp(argv[i], "--format-id=", 12) == 0) format_id = argv[i] + 12;
            else if (strncmp(argv[i], "--height=", 9) == 0) height = argv[i] + 9;
            else if (strncmp(argv[i], "--audio-format=", 15) == 0) audio_format = argv[i] + 15;
            else if (strcmp(argv[i], "--playlist") == 0) is_playlist = 1;
            else if (strncmp(argv[i], "--playlist-start=", 17) == 0) pl_start = argv[i] + 17;
            else if (strncmp(argv[i], "--playlist-end=", 15) == 0) pl_end = argv[i] + 15;
            else if (strncmp(argv[i], "--sub-langs=", 12) == 0) sub_langs = argv[i] + 12;
        }
        if (!audio_format) {
            FILE *afp = fopen("/data/adb/hyperdl/audio_format.conf", "r");
            if (afp) {
                if (fscanf(afp, "%15s", conf_af) == 1) {
                    audio_format = conf_af;
                }
                fclose(afp);
            }
        }
        if (!audio_format ||
            (strcmp(audio_format, "mp3") != 0 &&
             strcmp(audio_format, "flac") != 0 &&
             strcmp(audio_format, "m4a") != 0 &&
             strcmp(audio_format, "opus") != 0)) {
            audio_format = "mp3";
        }
        if (!fmt || (strcmp(fmt, "video") != 0 &&
                     strcmp(fmt, "audio") != 0 &&
                     strcmp(fmt, "album") != 0)) {
            fmt = "video";
        }
        cmd_download(url, fmt, format_id, height, audio_format, is_playlist, pl_start, pl_end, sub_langs);
    } else if (strcmp(action, "set_audio_format") == 0) {
        cmd_set_audio_format(argc > 2 ? argv[2] : "mp3");
    } else if (strcmp(action, "pause") == 0) {
        cmd_pause();
    } else if (strcmp(action, "cancel") == 0) {
        cmd_cancel();
    } else if (strcmp(action, "probe_start") == 0) {
        cmd_probe_start(argc > 2 ? argv[2] : "");
    } else if (strcmp(action, "probe_result") == 0) {
        cmd_probe_result();
    } else if (strcmp(action, "cancel_probe") == 0) {
        cmd_cancel_probe();
    } else if (strcmp(action, "list") == 0) {
        cmd_list(argc > 2 ? argv[2] : NULL);
    } else if (strcmp(action, "delete") == 0) {
        if (argc > 2) {
            cmd_delete(argc - 2, argv + 2);
        } else {
            printf("{\"success\":false,\"error\":\"missing_path\"}\n");
        }
    } else if (strcmp(action, "open") == 0) {
        cmd_open(argc > 2 ? argv[2] : "");
    } else if (strcmp(action, "open_folder") == 0) {
        cmd_open_folder();
    } else if (strcmp(action, "info") == 0) {
        cmd_info();
    } else if (strcmp(action, "get_cookies") == 0) {
        cmd_get_cookies();
    } else if (strcmp(action, "save_cookies") == 0) {
        cmd_save_cookies(argc > 2 ? argv[2] : "");
    } else if (strcmp(action, "clear_cookies") == 0) {
        cmd_clear_cookies();
    } else if (strcmp(action, "get_logs") == 0) {
        cmd_get_logs();
    } else if (strcmp(action, "clear_logs") == 0) {
        cmd_clear_logs();
    } else if (strcmp(action, "toggle_autodl") == 0) {
        cmd_toggle_autodl(argc > 2 ? argv[2] : "0");
    } else if (strcmp(action, "notify_mode") == 0) {
        cmd_set_notify_mode(argc > 2 ? argv[2] : "normal");
    } else if (strcmp(action, "get_notify_mode") == 0) {
        cmd_get_notify_mode();
    } else if (strcmp(action, "get_vault_domains") == 0) {
        cmd_get_vault_domains();
    } else if (strcmp(action, "save_vault_domains") == 0) {
        cmd_save_vault_domains(argc > 2 ? argv[2] : "");
    } else if (strcmp(action, "get_autodl") == 0) {
        cmd_get_autodl();
    } else if (strcmp(action, "toggle_vault") == 0) {
        cmd_toggle_vault(argc > 2 ? argv[2] : "");
    } else if (strcmp(action, "get_vault_status") == 0) {
        cmd_get_vault_status();
    } else if (strcmp(action, "get_clipboard") == 0) {
        cmd_get_clipboard();
    } else if (strcmp(action, "storage_info") == 0) {
        cmd_storage_info();
    } else if (strcmp(action, "clean_junk") == 0) {
        cmd_clean_junk();
    } else if (strcmp(action, "preview") == 0) {
        cmd_preview(argc > 2 ? argv[2] : "");
    } else if (strcmp(action, "check_ytdlp") == 0) {
        run_python_action("check_ytdlp", NULL);
    } else if (strcmp(action, "update_ytdlp") == 0) {
        run_python_action("update_ytdlp", NULL);
    } else if (strcmp(action, "check_update") == 0) {
        run_python_action("check_update", NULL);
    } else if (strcmp(action, "notify_test") == 0) {
        run_python_action("notify_test", NULL);
    } else if (strcmp(action, "warm") == 0) {
        run_python_action("warm", argc > 2 ? argv[2] : "");
    } else {
        printf("{\"error\":\"unknown_action\"}\n");
        return 1;
    }

    return 0;
}
