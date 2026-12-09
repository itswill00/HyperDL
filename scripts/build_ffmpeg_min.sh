#!/system/bin/sh
# Build a deliberately small FFmpeg for HyperDL.
#
# The stock Termux ffmpeg links every encoder it ships (x265, aom, SVT-AV1,
# rav1e, jxl, glslang, ...), which is about 90 MB. HyperDL only copies and
# remuxes, re-encodes audio (aac/mp3/opus/flac), streams HLS over TLS, and
# builds image slideshows, so this configures FFmpeg with just those parts.
#
# After it finishes, run:  python3 scripts/slim_runtime.py
set -e

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PREFIX=/data/data/com.termux/files/usr
VER="${FFMPEG_VERSION:-9.1}"
WORK="$PROJECT_DIR/scripts/ffmpeg-min/src"
OUT="$PROJECT_DIR/scripts/ffmpeg-min/out"

for h in zlib.h openssl/ssl.h lame/lame.h opus/opus.h x264.h; do
    if [ ! -f "$PREFIX/include/$h" ]; then
        echo "error: missing $h" >&2
        echo "       run: pkg reinstall zlib openssl libmp3lame libopus libx264" >&2
        exit 1
    fi
done
for t in clang make curl tar patchelf; do
    command -v "$t" >/dev/null 2>&1 || { echo "error: $t is required" >&2; exit 1; }
done

mkdir -p "$WORK"
cd "$WORK"
if [ ! -d "ffmpeg-$VER" ]; then
    echo "-> downloading ffmpeg $VER..."
    curl -L --max-time 240 -o "ffmpeg-$VER.tar.xz" "https://ffmpeg.org/releases/ffmpeg-$VER.tar.xz"
    tar xf "ffmpeg-$VER.tar.xz"
fi
cd "ffmpeg-$VER"

echo "-> configuring minimal ffmpeg..."
./configure \
    --prefix="$OUT" --target-os=android --arch=aarch64 --cc=clang --cxx=clang++ --enable-cross-compile \
    --disable-static --enable-shared --enable-pic --disable-autodetect --enable-zlib \
    --disable-doc --disable-htmlpages --disable-manpages --disable-podpages --disable-debug \
    --enable-gpl --enable-version3 --enable-openssl --enable-libmp3lame --enable-libopus --enable-libx264 \
    --disable-everything --enable-ffmpeg --enable-ffprobe \
    --enable-protocol=file,pipe,http,https,tls,tcp,hls,crypto,data \
    --enable-demuxer=mov,matroska,mp3,flac,ogg,wav,aac,hls,image2,png_pipe,mjpeg,webp_pipe,mpegts,concat \
    --enable-decoder=h264,hevc,mpeg4,aac,mp3,opus,vorbis,flac,ac3,eac3,alac,pcm_s16le,pcm_s16be,pcm_u8,png,mjpeg,webp,wavpack \
    --enable-encoder=aac,flac,libmp3lame,libopus,libx264,mpeg4,png,mjpeg \
    --enable-muxer=mp4,matroska,mp3,ipod,flac,ogg,image2 \
    --enable-filter=scale,pad,concat,setsar,aresample,anull,format,fps,setpts,overlay,atrim,trim,crop,transpose,vstack,hstack,amix,volume,split,null \
    --enable-parser=h264,hevc,aac,mp3,opus,vorbis,mjpeg,png,av1,vp9 \
    --enable-bsf=extract_extradata,aac_adtstoasc,h264_mp4toannexb,hevc_mp4toannexb \
    --enable-swscale --enable-swresample

echo "-> compiling..."
make -j"$(nproc)"
make install

echo "-> minimal ffmpeg ready:"
du -sh "$OUT"
echo "   now run: python3 scripts/slim_runtime.py"