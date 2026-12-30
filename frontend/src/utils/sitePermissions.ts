/**
 * Per-site permission (parity A4 ka screen hissa).
 *
 * Backend API hai (PUT/GET /v1/site-permissions, POST /check) aur
 * panel usi se judta hai — maujooda token hi, naya anonymous
 * account kabhi nahi. Backend na mile/account na juda ho to panel
 * isi screen ki yaad par girta hai aur ye baat label me saaf
 * likhi rehti hai; server par save hone ka jhootha daava kabhi
 * nahi. Niyam wahi jo policy module ke hain: band list wali site
 * kabhi nahi, paiso wali site par pehle confirm, kharid/publish/
 * share/download jaise kaam par hamesha pakki haan.
 */

export type SitePermissionMode = 'allow' | 'block' | 'confirm'

export interface SitePermissionRule {
  host: string
  mode: SitePermissionMode
}

export const SITE_PERMISSION_MODE_LABELS: Record<SitePermissionMode, string> = {
  allow: 'Ja sakti hai',
  block: 'Bilkul nahi jayegi',
  confirm: 'Har baar pehle poochhegi',
}

/** Policy module wale paiso-wale sanket — host me mile to chetaavni. */
const FINANCIAL_HINTS = ['bank', 'pay', 'wallet', 'finance', 'trading', 'invest'] as const

export function isFinancialHost(host: string): boolean {
  const clean = host.toLowerCase()
  return FINANCIAL_HINTS.some((hint) => clean.includes(hint))
}

/**
 * User jo likhe (poora link ya sirf site ka naam) usse saaf host
 * nikalo. Galat/anjaan pata ho to null — guess kabhi nahi.
 * Password wala link, local/internal pata aur bina dot wala naam
 * nahi chalega.
 */
export function normalizeSiteHost(raw: string): string | null {
  const value = (raw || '').trim().toLowerCase()
  if (!value || value.length > 300 || /\s/.test(value)) return null
  try {
    const url = new URL(value.includes('://') ? value : `https://${value}`)
    if (url.protocol !== 'https:' && url.protocol !== 'http:') return null
    if (url.username || url.password) return null
    const host = url.hostname.replace(/^www\./, '').replace(/\.+$/, '')
    if (!host.includes('.')) return null
    if (/^(localhost|127\.|0\.|10\.|192\.168\.|169\.254\.|172\.(1[6-9]|2\d|3[01])\.)/.test(host)) return null
    if (/\.(localhost|local|internal)$/.test(host)) return null
    if (!/^[a-z0-9-]+(\.[a-z0-9-]+)+$/.test(host)) return null
    return host
  } catch {
    return null
  }
}

/** Ek site ka niyam set karo; wahi site dobara aaye to niyam badal jata hai, do entry nahi banti. */
export function upsertSiteRule(
  rules: SitePermissionRule[],
  host: string,
  mode: SitePermissionMode,
): SitePermissionRule[] {
  const rest = rules.filter((rule) => rule.host !== host)
  return [...rest, { host, mode }].sort((a, b) => a.host.localeCompare(b.host))
}

export function removeSiteRule(rules: SitePermissionRule[], host: string): SitePermissionRule[] {
  return rules.filter((rule) => rule.host !== host)
}

export interface SiteAccessDecision {
  /** 'allow' = ja sakti hai, 'block' = nahi jayegi, 'confirm' = pehle haan chahiye. */
  outcome: SitePermissionMode
  reason: string
  financial: boolean
}

/**
 * Screen par dikhane layak faisla — policy module ke niyam, plain
 * Hinglish wajah ke saath. Paiso wali site 'allow' par bhi confirm
 * maangegi; band list hamesha jeetegi.
 */
export function decideSiteAccess(rules: SitePermissionRule[], rawHost: string): SiteAccessDecision {
  const host = normalizeSiteHost(rawHost)
  if (!host) {
    return { outcome: 'block', reason: 'Site ka pata sahi nahi hai, wahan nahi jaungi.', financial: false }
  }
  const financial = isFinancialHost(host)
  // Server/panel se aaya rule host bhi wahi saaf roop le: www, bade
  // akshar ya aakhri dot ki wajah se band rule kabhi chhoote nahi.
  const matching = rules
    .map((item) => ({ ...item, host: normalizeSiteHost(item.host) || '' }))
    .filter((item) => item.host && (host === item.host || host.endsWith(`.${item.host}`)))
  // Band list hamesha jeetegi: upar wali site band ho to neeche wale
  // allow/confirm rule se wo khul nahi sakti.
  const rule = matching.find((item) => item.mode === 'block')
    || matching.sort((a, b) => b.host.length - a.host.length)[0]
  if (rule?.mode === 'block') {
    return { outcome: 'block', reason: `${host} aapki band list me hai (${rule.host}), isliye Vaani wahan nahi jayegi aur page khola nahi gaya.`, financial }
  }
  if (financial) {
    return {
      outcome: 'confirm',
      reason: 'Ye paiso wali site lagti hai, aage badhne se pehle aapki pakki haan chahiye.',
      financial,
    }
  }
  if (rule?.mode === 'confirm') {
    return { outcome: 'confirm', reason: `${host} ke liye aapne kaha hai: har baar pehle poochho.`, financial }
  }
  if (rule?.mode === 'allow') {
    return { outcome: 'allow', reason: `${host} par jaane ki izaazat aapne di hai. Kharid/download jaise kaam par phir bhi pehle poochhungi.`, financial }
  }
  return {
    outcome: 'confirm',
    reason: `${host} ke liye abhi koi niyam set nahi hai, isliye pehle poochhungi.`,
    financial,
  }
}

export const SITE_PERMISSIONS_LOCAL_NOTE =
  'Server se baat nahi hui, isliye ye setting abhi sirf isi screen par hai — server par save nahi hoti, page/panel band karne par mit jayegi. Server judte hi panel dobara kholo, phir niyam server par save honge aur saaf likha aayega.'

/**
 * Asal navigation se pehle ka band-list faisla. Sirf 'block' niyam
 * yahan rokta hai — aapka seedha bolna ("Amazon kholo") allow/confirm
 * wali site ke liye usi baar ki haan hai, par band list wali site
 * bolne par bhi kabhi nahi khulegi. Wajah ledger me jati hai.
 */
export function siteBlockForUrl(
  rules: SitePermissionRule[],
  rawUrl: string,
): { blocked: boolean; host: string | null; reason: string } {
  let host: string | null = null
  try {
    host = normalizeSiteHost(new URL(rawUrl).hostname)
  } catch {
    host = null
  }
  if (!host) return { blocked: false, host, reason: '' }
  const decision = decideSiteAccess(rules, host)
  return decision.outcome === 'block'
    ? { blocked: true, host, reason: decision.reason }
    : { blocked: false, host, reason: '' }
}

/**
 * Native hisse (Electron/extension worker) ke liye wahi band-list
 * check: destination URL aur band host list do, faisla lo.
 * open_result/back/forward ka destination wahi jaanta hai, isliye
 * check bhi wahi hota hai — kholne se pehle.
 */
export function blockedDestination(
  blockedHosts: readonly string[] | undefined,
  rawUrl: string,
): { blocked: boolean; host: string | null; reason: string } {
  const rules = (blockedHosts || []).slice(0, 100)
    .map((host) => ({ host, mode: 'block' as const }))
  if (!rules.length) return { blocked: false, host: null, reason: '' }
  return siteBlockForUrl(rules, rawUrl)
}
