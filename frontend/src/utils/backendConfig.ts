/**
 * Backend ka pata — ek jagah, config se badla ja sake.
 *
 * Pehle extension sirf localhost:8000 se bandha tha, isliye live
 * backend (Render) extension me chal hi nahi sakta tha. Ab:
 * - Default: live backend (extension/packaged ke liye sahi default).
 * - Live web par UI aur API ek hi origin se aate hain, wahi default.
 * - Local dev page (localhost) par local backend default.
 * - User panel se pata badal sakta hai; galat/asurakshit pata
 *   (http bahari site, password wala link, path wala) kabhi nahi
 *   maana jata — imaandaar galti dikhti hai, chupke se purana
 *   pata nahi chal jata.
 */

export const LIVE_BACKEND_URL = 'https://vaani-ai-tddf.onrender.com'
export const LOCAL_BACKEND_URL = 'http://localhost:8000'
export const BACKEND_URL_STORAGE_KEY = 'vaani.backendUrl'

const LOOPBACK = ['localhost', '127.0.0.1', '[::1]']

/** Pata saaf karo ya null. Sirf origin chalega: https kahin bhi,
 *  http sirf apni machine (localhost) par. */
export function normalizeBackendUrl(raw: unknown): string | null {
  if (typeof raw !== 'string') return null
  const value = raw.trim().replace(/\/+$/, '')
  if (!value || value.length > 300 || /\s/.test(value)) return null
  try {
    const url = new URL(value.includes('://') ? value : `https://${value}`)
    if (url.username || url.password || url.search || url.hash) return null
    if (url.pathname !== '/' && url.pathname !== '') return null
    const loopback = LOOPBACK.includes(url.hostname)
    if (url.protocol === 'http:' && !loopback) return null
    if (url.protocol !== 'https:' && url.protocol !== 'http:') return null
    if (!loopback && !url.hostname.includes('.')) return null
    return url.origin
  } catch {
    return null
  }
}

export interface BackendLocation {
  protocol: string
  hostname: string
  origin: string
}

/** Kaunsa backend chalega: user ka set kiya pata pehle, phir
 *  jagah ke hisaab se sahi default. */
export function resolveBackendUrl(
  stored: unknown,
  location?: BackendLocation | null,
): string {
  const chosen = normalizeBackendUrl(stored)
  // Live page par purana localhost pata chal jaye to har request
  // wahi girti hai aur voice band lagti hai. Loopback pata sirf
  // loopback page/extension par maano, live origin par nahi.
  const chosenLoopback = chosen ? LOOPBACK.includes(new URL(chosen).hostname) : false
  const pageLoopback = location ? LOOPBACK.includes(location.hostname) : false
  if (chosen && !(chosenLoopback && location && /^https?:$/.test(location.protocol) && !pageLoopback)) return chosen
  if (location && /^https?:$/.test(location.protocol)) {
    if (LOOPBACK.includes(location.hostname)) return LOCAL_BACKEND_URL
    // Live web: UI jis origin se aaya, API bhi wahi.
    return location.origin
  }
  // Extension (chrome-extension:) aur packaged app: live default.
  return LIVE_BACKEND_URL
}

export function storedBackendUrl(): string | null {
  try {
    if (typeof localStorage === 'undefined') return null
    return normalizeBackendUrl(localStorage.getItem(BACKEND_URL_STORAGE_KEY))
  } catch {
    return null
  }
}

export function saveBackendUrl(raw: string): string | null {
  const clean = normalizeBackendUrl(raw)
  if (!clean) return null
  try {
    if (typeof localStorage !== 'undefined') {
      localStorage.setItem(BACKEND_URL_STORAGE_KEY, clean)
    }
  } catch { /* storage band ho to bhi is session me chalega */ }
  return clean
}

export function clearBackendUrl(): void {
  try {
    if (typeof localStorage !== 'undefined') {
      localStorage.removeItem(BACKEND_URL_STORAGE_KEY)
    }
  } catch { /* kuch nahi */ }
}
