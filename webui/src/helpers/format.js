// Pure formatting / parsing helpers for the HyperDL WebUI.
// No Vue reactivity here — safe to unit test and reuse.

export const STANDARD_RESOLUTIONS = [
  { height: 2160, format_id: '2160', label: '2160p (4K Ultra HD)', badge: '4K', desc: 'Ultra HD', ext: 'mp4' },
  { height: 1440, format_id: '1440', label: '1440p (2K QHD)', badge: '2K', desc: 'Quad HD', ext: 'mp4' },
  { height: 1080, format_id: '1080', label: '1080p Full HD', badge: 'FHD', desc: 'Recommended', ext: 'mp4' },
  { height: 720, format_id: '720', label: '720p HD', badge: 'HD', desc: 'Fast & Crisp', ext: 'mp4' },
  { height: 480, format_id: '480', label: '480p SD', badge: 'SD', desc: 'Standard', ext: 'mp4' },
  { height: 360, format_id: '360', label: '360p Data Saver', badge: 'SD', desc: 'Data Saver', ext: 'mp4' }
]

export function isNetworkError(err) {
  if (!err) return false
  const str = String(err).toLowerCase()
  return (
    str.includes('name resolution') ||
    str.includes('temporary failure') ||
    str.includes('no address associated') ||
    str.includes('unreachable') ||
    str.includes('refused') ||
    str.includes('timed out') ||
    str.includes('timeout') ||
    str.includes('gaierror') ||
    str.includes('getaddrinfo') ||
    str.includes('connection reset') ||
    str.includes('remotedisconnected') ||
    str.includes('networkerror') ||
    str.includes('urlopen error') ||
    str.includes('no internet connection')
  )
}

export function formatErrorMessage(err) {
  if (!err) return 'Unknown error occurred'
  if (isNetworkError(err)) {
    return 'No internet connection or network unreachable. Please check your Wi-Fi/data and retry.'
  }
  const str = String(err)
  const low = str.toLowerCase()
  if (low.includes('certificate_verify_failed') || (low.includes('ssl') && low.includes('verify'))) {
    return 'Network security error: SSL certificate verification failed. Check device date and time.'
  }
  if (str.includes('HTTP Error 403') || low.includes('forbidden')) {
    return 'Access blocked by platform (HTTP 403). Public links work without cookies — this one may need session cookies, or yours may have expired.'
  }
  if (str.includes('HTTP Error 404') || low.includes('not found')) {
    return 'Media not found (HTTP 404). The link may be broken or deleted.'
  }
  return str
}

export function formatProgressInfo(t) {
  if (!t) return ''
  if (t.status === 'resolving') {
    return t.title || 'Connecting to source...'
  }
  if (t.status === 'paused') {
    return 'Download paused'
  }
  if (t.downloaded) {
    const tot = String(t.total || '').trim()
    if (tot && tot !== 'N/A' && tot !== 'NA' && tot !== 'None' && tot !== 'null' && tot !== '?') {
      return `${t.downloaded} / ${tot}`
    }
    return (t.percent && t.percent > 0) ? `${t.downloaded} (${t.percent}%)` : t.downloaded
  }
  return ''
}

export function formatSpeedInfo(t) {
  if (!t) return ''
  const spd = String(t.speed || '').trim()
  const eta = String(t.eta || '').trim()
  const hasSpeed = spd && spd !== 'N/A' && spd !== 'NA' && spd !== 'None' && spd !== 'null'
  const hasEta = eta && eta !== 'N/A' && eta !== 'NA' && eta !== 'None' && eta !== 'null'

  if (hasSpeed && hasEta) {
    return `${spd} • ETA ${eta}`
  }
  if (hasSpeed) {
    return spd
  }
  if (hasEta) {
    return `ETA ${eta}`
  }
  if (t.status === 'paused') {
    return `${t.percent || 0}% ready`
  }
  return ''
}

export function formatFileSize(bytes) {
  if (!bytes || bytes <= 0) return ''
  if (bytes >= 1024 * 1024 * 1024) return (bytes / (1024 * 1024 * 1024)).toFixed(1) + ' GB'
  if (bytes >= 1024 * 1024) return (bytes / (1024 * 1024)).toFixed(0) + ' MB'
  return (bytes / 1024).toFixed(0) + ' KB'
}

export function formatTruncatedUrl(u) {
  if (!u) return ''
  try {
    const parsed = new URL(u)
    const host = parsed.hostname.replace('www.', '')
    const path = parsed.pathname.length > 20 ? parsed.pathname.slice(0, 18) + '...' : parsed.pathname
    return `${host}${path}`
  } catch {
    return u.length > 35 ? u.slice(0, 32) + '...' : u
  }
}

// The extractor names files `{title}_{media_id}` where media_id is either a
// numeric platform id or an 8-char hex digest, and album items additionally
// carry a `_{index}` before the extension. Anything else that merely looks
// identifier-ish must survive: a title like `Best_Song_ABCDEFGH` used to lose
// its real suffix because any 8+ character run was treated as an id.
const ALBUM_ITEM_RE = /^(.*)_([A-Za-z0-9]{6,})_(\d{1,3})$/
const MEDIA_ID_RE = /^(.*)_([A-Za-z0-9]{6,})$/
const NUMERIC_ID_RE = /^\d{9,}$/
// A hex digest id always contains at least one letter in practice; requiring
// that keeps numeric title fragments like `_12345678` intact.
const HEX_ID_RE = /^(?=.*[a-f])[0-9a-f]{8}$/i

function looksLikeMediaId(token) {
  return NUMERIC_ID_RE.test(token) || HEX_ID_RE.test(token)
}

export function cleanDisplayName(name) {
  if (!name) return ''
  let base = String(name)
  const dot = base.lastIndexOf('.')
  if (dot > 0) base = base.slice(0, dot)

  const album = ALBUM_ITEM_RE.exec(base)
  if (album && looksLikeMediaId(album[2])) {
    const cleaned = album[1].trim()
    return cleaned || base
  }

  const single = MEDIA_ID_RE.exec(base)
  if (single && looksLikeMediaId(single[2])) {
    const cleaned = single[1].trim()
    return cleaned || base
  }

  return base
}

export function isVideoExt(ext) {
  const e = (ext || '').toLowerCase()
  return ['mp4', 'mkv', 'webm', 'mov', 'avi', 'flv'].includes(e)
}

export function isImageExt(ext) {
  const e = (ext || '').toLowerCase()
  return ['jpg', 'jpeg', 'png', 'webp', 'gif', 'bmp'].includes(e)
}

export function isAudioExt(ext) {
  const e = (ext || '').toLowerCase()
  return ['mp3', 'm4a', 'aac', 'ogg', 'flac', 'wav', 'opus'].includes(e)
}

export function getExtIcon(ext) {
  const e = (ext || '').toLowerCase()
  if (['mp4', 'mkv', 'webm', 'mov', 'avi'].includes(e)) return 'video'
  if (['flac', 'wav', 'mp3', 'm4a', 'aac', 'ogg', 'opus'].includes(e)) return 'music'
  return 'image'
}

export function needsResolutionPicker(u) {
  const raw = String(u || '').trim()
  if (!raw) return false
  try {
    const parsed = new URL(/^[a-z][a-z0-9+.-]*:\/\//i.test(raw) ? raw : `https://${raw}`)
    const host = parsed.hostname.toLowerCase().replace(/\.$/, '')
    const hasHost = (domain) => host === domain || host.endsWith('.' + domain)
    return hasHost('youtube.com') || hasHost('youtu.be')
  } catch (e) {
    return false
  }
}

export function platformOfFolder(folder) {
  const trimmed = String(folder || '').trim()
  return trimmed ? trimmed.split('/')[0] : 'Root'
}

export function shellEscape(arg) {
  return "'" + String(arg).replace(/'/g, "'\\''") + "'"
}

export function extractUrl(text) {
  if (!text) return ''
  const match = String(text).match(/https?:\/\/[^\s<>"]+/i)
  const raw = match ? match[0].trim() : text.trim()
  if (!/^https?:\/\//i.test(raw)) return raw

  try {
    const parsed = new URL(raw)
    const params = new URLSearchParams(parsed.search)
    const host = parsed.hostname.toLowerCase().replace(/\.$/, '')
    const hasHost = (domain) => host === domain || host.endsWith('.' + domain)
    const isYt = hasHost('youtube.com') || hasHost('youtu.be')
    const isIg = hasHost('instagram.com') || hasHost('instagr.am')
    const isTt = hasHost('tiktok.com') || hasHost('douyin.com')
    const isX = hasHost('x.com') || hasHost('twitter.com')

    const toRemove = []
    for (const key of params.keys()) {
      const k = key.toLowerCase()
      if (k.startsWith('utm_') || k === 'ref' || k === 'ref_src') {
        toRemove.push(key)
      } else if ((k === 'si' || k === 'feature') && isYt) {
        toRemove.push(key)
      } else if (k === 'igsh' && isIg) {
        toRemove.push(key)
      } else if ((k === '_t' || k === '_r') && isTt) {
        toRemove.push(key)
      } else if ((k === 's' || (k === 't' && !isYt)) && isX) {
        toRemove.push(key)
      }
    }

    for (const key of toRemove) {
      params.delete(key)
    }

    parsed.search = params.toString() ? `?${params.toString()}` : ''
    return parsed.toString()
  } catch (e) {
    return raw
  }
}

export function extractUrls(text) {
  if (!text) return []
  const matches = String(text).match(/https?:\/\/[^\s<>"']+/gi) || []
  const out = []
  for (const raw of matches) {
    const clean = extractUrl(raw)
    if (clean && /^https?:\/\//i.test(clean) && !out.includes(clean)) {
      out.push(clean)
    }
  }
  return out
}
