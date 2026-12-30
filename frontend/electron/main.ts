import { app, BrowserWindow, WebContentsView, ipcMain, session } from 'electron'
import * as path from 'path'
import * as fs from 'fs'
import { extractStructuredOffers, extractOfferCandidates, extractShoppingListings, captureStructuredProduct, captureShoppingBenefits, readProductPricing, highlightObservedLink, filterRenderedReviews, retailerProfile } from '../src/utils/offerExtractor.js'
import { readPageStateInPage, scrollToReviewsInPage, captureReviewsInPage, clickLoadMoreReviewsInPage, captureDoctorsInPage, readFormInPage, fillFormFieldInPage } from '../src/utils/pageActions.js'
import { captureTravelOptionsInPage } from '../src/services/travelCapture.js'
import { applyTabWorkOp, createTabWork, syncTabs, whiteBoxLines, type TabWorkOp, type TabWorkState } from '../src/utils/multiTab.js'
import { cursorPlanFor, hideAgentCursorInPage, showAgentCursorInPage } from '../src/utils/agentCursor.js'
import { blockedDestination } from '../src/utils/sitePermissions.js'
import { LIVE_BACKEND_URL, normalizeBackendUrl } from '../src/utils/backendConfig.js'

// Keep Electron's runtime profile in the writable project workspace. The host
// profile can be access-denied in managed environments, which breaks Chromium
// cache/GPU startup before the renderer can paint the overlay.
if (!app.isPackaged) app.setPath('userData', path.join(process.cwd(), '.electron-runtime'))
app.disableHardwareAcceleration()
app.name = 'Vaani'

let mainWindow: BrowserWindow | null = null
const views = new Map<string, WebContentsView>()
const documentVersions = new Map<string, number>()

function isTrustedUi(event: Electron.IpcMainInvokeEvent | Electron.IpcMainEvent) {
  return !!mainWindow && event.sender === mainWindow.webContents && event.senderFrame === mainWindow.webContents.mainFrame
}

function assertTrustedUi(event: Electron.IpcMainInvokeEvent) {
  if (!isTrustedUi(event)) {
    throw new Error('Ye baat bharosemand jagah se nahi aayi, isliye nahi maani.')
  }
}
let activeTabId: string = 'tab-1'
// Agent cursor: extension jaisa hi niyam desktop par bhi — har
// click/scroll/type page par label ke saath dikhe, band option user
// ke paas, password/OTP par kabhi nahi (in-page code khud rokta hai).
let agentCursorEnabled = true
async function showAgentCursor(wc: Electron.WebContents, kind: string, fieldKey?: string) {
  if (!agentCursorEnabled) return
  const plan = cursorPlanFor(kind, fieldKey)
  if (!plan) return
  try {
    await wc.executeJavaScript(
      `(${showAgentCursorInPage.toString()})(${JSON.stringify(plan.action)}, ${JSON.stringify(plan.label)}, ${JSON.stringify(plan.selector)})`, true)
  } catch { /* cursor na dikhe to asal kaam nahi rukta */ }
}
ipcMain.handle('browser:agent-cursor', async (event, enabled: unknown) => {
  assertTrustedUi(event)
  // Bina value ke sirf asal haalat poochhi gayi hai — kuch badlo mat,
  // taaki panel ka checkbox sach dikhaye.
  if (typeof enabled !== 'boolean') return agentCursorEnabled
  agentCursorEnabled = enabled
  if (!agentCursorEnabled) {
    const view = views.get(activeTabId)
    try { await view?.webContents.executeJavaScript(`(${hideAgentCursorInPage.toString()})()`, true) } catch { /* page na mile to bhi band haalat darj hai */ }
  }
  return agentCursorEnabled
})
let currentBounds = { x: 0, y: 0, width: 0, height: 0 }
let orbOverlayWindow: BrowserWindow | null = null
let orbOverlayReady = false
let orbOverlayVisible = false
let orbOverlayBounds: { x: number; y: number; width: number; height: number } | null = null
let orbOverlayState = 'idle'
let orbOverlayFocused = false
let orbOverlayAnimationTimer: NodeJS.Timeout | null = null
let orbOverlayReturnTimer: NodeJS.Timeout | null = null
let lastOrbOverlayScreenBounds: { x: number; y: number; width: number; height: number } | null = null

const ORB_OVERLAY_SIZE = 96
const ORB_FOCUSED_SIZE = 280
const ORB_OVERLAY_INSET = 0
const ORB_FOCUSED_TOP_MARGIN = 150
const DEV_RENDERER_URL = 'http://localhost:7319'

function loadRendererPage(window: BrowserWindow, devPath: string, productionFile: string, label: string) {
  let fallbackStarted = false
  const loadProductionFallback = () => {
    if (fallbackStarted || window.isDestroyed() || !fs.existsSync(productionFile)) return
    fallbackStarted = true
    console.warn(`[${label}] Dev server unavailable; loading ${productionFile}`)
    window.loadFile(productionFile).catch((error) => {
      console.error(`[${label}] Production renderer load failed: ${String(error)}`)
    })
  }

  window.webContents.on('did-fail-load', (_event, errorCode, errorDescription, validatedURL, isMainFrame) => {
    if (!isMainFrame || !validatedURL.startsWith(DEV_RENDERER_URL)) return
    console.error(`[${label}] Dev renderer load failed (${errorCode}): ${errorDescription} ${validatedURL}`)
    loadProductionFallback()
  })

  window.loadURL(`${DEV_RENDERER_URL}${devPath}`).catch(() => loadProductionFallback())
}

// Enable Chrome DevTools Protocol for later automation work. Keeping the
// default stable also allows a separate local test instance to avoid a port
// already used by another Electron session.
if (!app.isPackaged && process.env.SAARTHI_REMOTE_DEBUGGING_PORT) {
  const debugPort = Number(process.env.SAARTHI_REMOTE_DEBUGGING_PORT)
  if (Number.isInteger(debugPort) && debugPort >= 1024 && debugPort <= 65535) {
    app.commandLine.appendSwitch('remote-debugging-address', '127.0.0.1')
    app.commandLine.appendSwitch('remote-debugging-port', String(debugPort))
  }
}

// On Windows (Intel Iris Xe / certain AMD/NVIDIA configs) the Chromium GPU
// process sandbox fails to initialise and exits immediately with
// exit_code=-1073741515 (0xC0000135 – STATUS_DLL_NOT_FOUND).  Disabling the
// GPU sandbox fixes the crash while keeping hardware-accelerated rendering.
// This is NOT the same as `--disable-gpu`; full GPU acceleration is retained.
if (!app.isPackaged && process.env.SHOPPING_UNSAFE_DEV_SANDBOX === '1') {
  app.commandLine.appendSwitch('disable-gpu-sandbox')
  app.commandLine.appendSwitch('no-sandbox')
}
// The workaround above is opt-in for development only; packaged releases retain sandboxing.

const KNOWN_DOMAINS: Record<string, string> = {
  youtube: 'https://www.youtube.com',
  google: 'https://www.google.com',
  wikipedia: 'https://www.wikipedia.org',
  github: 'https://github.com',
  reddit: 'https://www.reddit.com',
  twitter: 'https://x.com',
  x: 'https://x.com',
  amazon: 'https://www.amazon.com',
  hackernews: 'https://news.ycombinator.com',
  'hacker news': 'https://news.ycombinator.com',
}

const COMMON_TLDS = [
  '.com',
  '.org',
  '.net',
  '.io',
  '.ai',
  '.in',
  '.co',
  '.co.in',
  '.co.uk',
  '.edu',
  '.gov',
  '.dev',
  '.app',
]

function normalizeUrl(raw: string): string {
  let text = (raw || '').trim()
  if (!text) return 'https://www.google.com'

  const lower = text.toLowerCase()
  const prefixes = [
    'open url ',
    'open link ',
    'open website ',
    'open site ',
    'open page ',
    'open ',
    'navigate to ',
    'go to ',
    'visit ',
    'browse to ',
    'browse ',
  ]

  for (const prefix of prefixes) {
    if (lower.startsWith(prefix)) {
      text = text.slice(prefix.length).trim().replace(/^["']|["']$/g, '')
      break
    }
  }

  if (text.startsWith('http://') || text.startsWith('https://')) {
    return text
  }

  const cleanLower = text.toLowerCase().trim()
  if (KNOWN_DOMAINS[cleanLower]) {
    return KNOWN_DOMAINS[cleanLower]
  }

  const hasTld = COMMON_TLDS.some((tld) => cleanLower.includes(tld))
  if (hasTld && !cleanLower.includes(' ')) {
    return `https://${text}`
  }

  if (/^[a-zA-Z0-9-]+\.[a-zA-Z]{2,}(\/.*)?$/.test(cleanLower)) {
    return `https://${text}`
  }

  return `https://www.google.com/search?q=${encodeURIComponent(text)}`
}

function createTabView(tabId: string, rawUrl: string): WebContentsView {
  const view = new WebContentsView({
    webPreferences: {
      contextIsolation: true,
      sandbox: true,
    },
  })

  view.setBounds(currentBounds)

  // Handle window.open & target="_blank" -> route into VAANI native browser tab
  view.webContents.setWindowOpenHandler(({ url }) => {
    console.log(`[WebContentsView:${tabId}] Intercepted new-tab request`)
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send('browser:new-tab-requested', { url })
    }
    return { action: 'deny' }
  })

  const sendNavState = () => {
    if (!mainWindow || mainWindow.isDestroyed() || view.webContents.isDestroyed()) return
    const url = view.webContents.getURL()
    const nav = view.webContents.navigationHistory
    const canGoBack = nav ? nav.canGoBack() : false
    const canGoForward = nav ? nav.canGoForward() : false

    mainWindow.webContents.send('browser:nav-state', { tabId, canGoBack, canGoForward })
    if (url && url !== 'about:blank') {
      mainWindow.webContents.send('browser:url-change', { tabId, url })
    }
  }

  view.webContents.on('did-start-loading', () => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send('browser:loading', { tabId, isLoading: true })
    }
  })

  view.webContents.on('did-stop-loading', () => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send('browser:loading', { tabId, isLoading: false })
      sendNavState()
    }
  })

  view.webContents.on('did-navigate', (_e, _navUrl) => {
    documentVersions.set(tabId, (documentVersions.get(tabId) || 0) + 1)
    console.log(`[WebContentsView:${tabId}] Page navigation completed`)
    sendNavState()
  })

  view.webContents.on('did-navigate-in-page', (_e, _navUrl) => {
    documentVersions.set(tabId, (documentVersions.get(tabId) || 0) + 1)
    console.log(`[WebContentsView:${tabId}] In-page navigation completed`)
    sendNavState()
  })

  view.webContents.on('page-title-updated', (_event, title) => {
    console.log(`[WebContentsView:${tabId}] Title updated: ${title}`)
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send('browser:title-change', { tabId, title })
    }
  })

  views.set(tabId, view)

  const finalUrl = normalizeUrl(rawUrl)
  console.log(`[WebContentsView:${tabId}] Loading initial page`)
  view.webContents.loadURL(finalUrl)

  return view
}

function switchActiveTab(tabId: string) {
  if (tabId !== activeTabId) conversationNavigationCancels.get(activeTabId)?.()
  if (!mainWindow || !views.has(tabId)) return

  // Detach previous active view if mounted
  if (activeTabId && views.has(activeTabId) && activeTabId !== tabId) {
    const oldView = views.get(activeTabId)!
    try {
      mainWindow.contentView.removeChildView(oldView)
    } catch {}
  }

  activeTabId = tabId
  const targetView = views.get(tabId)!
  targetView.setBounds(currentBounds)

  try {
    mainWindow.contentView.addChildView(targetView)
  } catch {}

  // Sync state with UI
  const url = targetView.webContents.getURL()
  const title = targetView.webContents.getTitle()
  const nav = targetView.webContents.navigationHistory

  mainWindow.webContents.send('browser:nav-state', {
    tabId,
    canGoBack: nav ? nav.canGoBack() : false,
    canGoForward: nav ? nav.canGoForward() : false,
  })
  if (url && url !== 'about:blank') {
    mainWindow.webContents.send('browser:url-change', { tabId, url })
  }
  if (title) {
    mainWindow.webContents.send('browser:title-change', { tabId, title })
  }
}

function closeTabView(tabId: string) {
  conversationNavigationCancels.get(tabId)?.()
  if (!views.has(tabId)) return
  const viewToClose = views.get(tabId)!

  if (activeTabId === tabId && mainWindow) {
    try {
      mainWindow.contentView.removeChildView(viewToClose)
    } catch {}
  }

  try {
    viewToClose.webContents.close()
  } catch {}

  views.delete(tabId)
  // Band tab ka bacha kaam imaandaar fail likho, "ho gaya" kabhi nahi.
  try { refreshTabWorkState() } catch {}
  console.log(`[WebContentsView:${tabId}] Safely closed and destroyed. Remaining tabs: ${views.size}`)
}

function getBrowserView(tabId?: string) {
  const targetId = tabId || activeTabId
  return views.get(targetId)
}

function waitForBrowserStop(view: WebContentsView, timeout = 15000) {
  return new Promise<void>((resolve, reject) => {
    let settled = false
    const finish = (error?: Error) => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      view.webContents.removeListener('did-stop-loading', onStop)
      view.webContents.removeListener('did-fail-load', onFail)
      if (error) reject(error)
      else resolve()
    }
    const onStop = () => finish()
    const onFail = (_event: Electron.Event, errorCode: number, description: string, _url: string, isMainFrame: boolean) => {
      if (isMainFrame && errorCode !== -3) finish(new Error(description))
    }
    const timer = setTimeout(() => finish(new Error('Browser kaam me samay khatm ho gaya; hua ya nahi, pakka nahi hai.')), timeout)
    view.webContents.once('did-stop-loading', onStop)
    view.webContents.on('did-fail-load', onFail)
  })
}

async function focusBrowserSearch(tabId?: string) {
  const view = getBrowserView(tabId)
  if (!view) throw new Error('Saamne wala tab abhi uplabdh nahi hai.')
  view.webContents.focus()
  for (let attempt = 0; attempt < 12; attempt += 1) {
    const focused = await view.webContents.executeJavaScript(`(() => {
      const field = document.querySelector('textarea[name="q"], input[name="q"], textarea[aria-label*="Search" i], input[aria-label*="Search" i]');
      if (!field) return false;
      field.focus();
      return true;
    })()`)
    if (focused) return
    await new Promise((resolve) => setTimeout(resolve, 500))
  }
  throw new Error('Google ka search wala dabba nahi mila.')
}

async function typeBrowserText(text: string, tabId?: string) {
  const view = getBrowserView(tabId)
  if (!view) throw new Error('Saamne wala tab abhi uplabdh nahi hai.')
  view.webContents.focus()
  for (const character of text) {
    try {
      view.webContents.sendInputEvent({ type: 'char', keyCode: character })
    } catch (error) {
      console.error('[DemoTyping] Failed to send character input', { character, error })
      throw error
    }
    await new Promise((resolve) => setTimeout(resolve, 65))
  }
}

async function submitBrowserSearch(tabId?: string) {
  const view = getBrowserView(tabId)
  if (!view) throw new Error('Saamne wala tab abhi uplabdh nahi hai.')
  view.webContents.sendInputEvent({ type: 'keyDown', keyCode: 'Enter' })
  view.webContents.sendInputEvent({ type: 'keyUp', keyCode: 'Enter' })
  await waitForBrowserStop(view)
}

async function collectBrowserResults(tabId?: string) {
  const view = getBrowserView(tabId)
  if (!view) throw new Error('Saamne wala tab abhi uplabdh nahi hai.')
  const payload = await view.webContents.executeJavaScript(`(async () => {
    const seen = new Set();
    const diagnostics = [];
    const results = [];
    const summary = { totalAnchors: 0, httpCandidates: 0, googleRejected: 0, adRejected: 0, hiddenRejected: 0, duplicateRejected: 0, textRejected: 0 };
    const resolveDestination = async (raw) => {
      if (!/((^|\\.)google\\.)|accounts\\.google\\./i.test(raw.hostname)) return raw;
      if (/^\\/(url|aclk)$/i.test(raw.pathname)) {
        const candidate = raw.searchParams.get('q') || raw.searchParams.get('url') || raw.searchParams.get('adurl');
        if (candidate) { try { return new URL(candidate, location.href); } catch {} }
      }
      if (/^\\/goto$/i.test(raw.pathname)) {
        try {
          const response = await fetch(raw.href, { credentials: 'include' });
          const doc = new DOMParser().parseFromString(await response.text(), 'text/html');
          const target = [...doc.querySelectorAll('a[href]')].map((link) => {
            try { return new URL(link.href, raw.href); } catch { return null; }
          }).find((url) => url && /^https?:$/.test(url.protocol) && !/((^|\\.)google\\.)|accounts\\.google\\./i.test(url.hostname));
          if (target) return target;
        } catch {}
      }
      return raw;
    };
    for (const anchor of [...document.querySelectorAll('a[href]')]) {
      summary.totalAnchors += 1;
      const raw = new URL(anchor.href, location.href);
      const destination = await resolveDestination(raw);
      const redirect = /((^|\\.)google\\.)|accounts\\.google\\./i.test(raw.hostname)
        && /^\\/(url|aclk|goto)$/i.test(raw.pathname);
      const text = (anchor.innerText || anchor.getAttribute('aria-label') || anchor.textContent || '').replace(/\\s+/g, ' ').trim();
      const rect = anchor.getBoundingClientRect();
      const style = getComputedStyle(anchor);
      const visible = rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden';
      const sponsored = !!anchor.closest('[data-text-ad], [aria-label*="sponsored" i], [aria-label*="advertisement" i]');
      const unresolvedGoto = /^\\/goto$/i.test(raw.pathname) && destination.href === raw.href;
      const internal = !/^https?:$/.test(destination.protocol)
        || (/((^|\\.)google\\.)|accounts\\.google\\./i.test(destination.hostname) && !unresolvedGoto)
        || /^(gstatic|googleusercontent)\\./i.test(destination.hostname);
      if (/^https?:$/.test(destination.protocol)) summary.httpCandidates += 1;
      let reason = '';
      if (internal) { reason = 'internal/non-http destination'; summary.googleRejected += 1; }
      else if (!visible) { reason = 'hidden'; summary.hiddenRejected += 1; }
      else if (text.length < 8) { reason = 'insufficient text'; summary.textRejected += 1; }
      else if (sponsored) { reason = 'sponsored/ad container'; summary.adRejected += 1; }
      else if (seen.has(destination.href)) { reason = 'duplicate'; summary.duplicateRejected += 1; }
      const item = {
        tag: anchor.tagName,
        text: text.slice(0, 140),
        href: anchor.getAttribute('href') || '',
        resolved: destination.href,
        redirect,
        visible,
        external: /^https?:$/.test(destination.protocol) && !internal,
        googleInternal: internal,
        sponsored,
        duplicate: seen.has(destination.href),
        accepted: !reason,
        reason: reason || 'accepted',
      };
      diagnostics.push(item);
      if (!reason) { seen.add(destination.href); results.push({ href: destination.href, text: item.text }); }
    }
    return { results: results.slice(0, 10), diagnostics: diagnostics.slice(0, 30), summary };
  })()`)
  console.warn('=== GOOGLE RESULT PARSER DIAGNOSTIC ===')
  console.warn('Total anchors:', payload.summary?.totalAnchors)
  console.warn('HTTP/HTTPS candidates:', payload.summary?.httpCandidates)
  console.warn('Google/internal rejected:', payload.summary?.googleRejected)
  console.warn('Ad/sponsored rejected:', payload.summary?.adRejected)
  console.warn('Hidden rejected:', payload.summary?.hiddenRejected)
  console.warn('Duplicate rejected:', payload.summary?.duplicateRejected)
  console.warn('Text/content rejected:', payload.summary?.textRejected)
  console.warn('Final usable results:', payload.results)
  payload.diagnostics?.forEach((candidate: unknown, index: number) => console.warn(`Candidate #${index + 1}`, candidate))
  return payload.results
}

async function openBrowserResult(index: number, tabId?: string) {
  const view = getBrowserView(tabId)
  if (!view) throw new Error('Saamne wala tab abhi uplabdh nahi hai.')
  const opened = await view.webContents.executeJavaScript(`(async () => {
    const seen = new Set();
    const resolveDestination = async (raw) => {
      if (!/((^|\\.)google\\.)|accounts\\.google\\./i.test(raw.hostname)) return raw;
      if (/^\\/(url|aclk)$/i.test(raw.pathname)) {
        const candidate = raw.searchParams.get('q') || raw.searchParams.get('url') || raw.searchParams.get('adurl');
        if (candidate) { try { return new URL(candidate, location.href); } catch {} }
      }
      if (/^\\/goto$/i.test(raw.pathname)) {
        try {
          const response = await fetch(raw.href, { credentials: 'include' });
          const doc = new DOMParser().parseFromString(await response.text(), 'text/html');
          const target = [...doc.querySelectorAll('a[href]')].map((link) => {
            try { return new URL(link.href, raw.href); } catch { return null; }
          }).find((url) => url && /^https?:$/.test(url.protocol) && !/((^|\\.)google\\.)|accounts\\.google\\./i.test(url.hostname));
          if (target) return target;
        } catch {}
      }
      return raw;
    };
    const anchors = [...document.querySelectorAll('a[href]')].map((anchor) => {
      const raw = new URL(anchor.href, location.href);
      const text = (anchor.innerText || anchor.getAttribute('aria-label') || anchor.textContent || '').replace(/\\s+/g, ' ').trim();
      const rect = anchor.getBoundingClientRect();
      const style = getComputedStyle(anchor);
      const sponsored = !!anchor.closest('[data-text-ad], [aria-label*="sponsored" i], [aria-label*="advertisement" i]');
      return { anchor, raw, text, sponsored, visible: rect.width > 0 && rect.height > 0 && style.display !== 'none' && style.visibility !== 'hidden' };
    });
    const normalized = [];
    for (const item of anchors) normalized.push({ ...item, destination: await resolveDestination(item.raw) });
    const usable = normalized.filter((item) => item && /^https?:$/.test(item.destination.protocol)
      && (!/((^|\\.)google\\.)|accounts\\.google\\./i.test(item.destination.hostname)
        || (/^\\/goto$/i.test(item.raw.pathname) && item.destination.href === item.raw.href))
      && !/^(gstatic|googleusercontent)\\./i.test(item.destination.hostname)
      && !item.sponsored && item.visible && item.text.length >= 8
      && !seen.has(item.destination.href) && (seen.add(item.destination.href), true));
    const target = usable[${Math.max(0, index - 1)}];
    if (!target) return false;
    target.click();
    return true;
  })()`)
  if (!opened) throw new Error('Manga hua result abhi uplabdh nahi hai.')
  await waitForBrowserStop(view)
}

function hideOrbOverlay() {
  stopOrbOverlayAnimation()
  if (orbOverlayReturnTimer) {
    clearTimeout(orbOverlayReturnTimer)
    orbOverlayReturnTimer = null
  }
  orbOverlayVisible = false
  if (orbOverlayWindow && !orbOverlayWindow.isDestroyed()) {
    orbOverlayWindow.setIgnoreMouseEvents(true, { forward: true })
    orbOverlayWindow.hide()
  }
}

function stopOrbOverlayAnimation() {
  if (orbOverlayAnimationTimer) {
    clearTimeout(orbOverlayAnimationTimer)
    orbOverlayAnimationTimer = null
  }
}

function getOrbOverlayTargetBounds() {
  if (!mainWindow || mainWindow.isDestroyed() || !orbOverlayBounds) return null
  const contentBounds = mainWindow.getContentBounds()
  if (orbOverlayFocused) {
    return {
      x: contentBounds.x + Math.round((contentBounds.width - ORB_FOCUSED_SIZE) / 2),
      y: contentBounds.y + ORB_FOCUSED_TOP_MARGIN,
      width: ORB_FOCUSED_SIZE,
      height: ORB_FOCUSED_SIZE,
    }
  }
  return {
    x: contentBounds.x + Math.round(orbOverlayBounds.x) - ORB_OVERLAY_INSET,
    y: contentBounds.y + Math.round(orbOverlayBounds.y) - ORB_OVERLAY_INSET,
    width: ORB_OVERLAY_SIZE,
    height: ORB_OVERLAY_SIZE,
  }
}

function applyOrbOverlayBounds(bounds: { x: number; y: number; width: number; height: number }) {
  const overlay = ensureOrbOverlay()
  const previous = lastOrbOverlayScreenBounds
  const unchanged = previous
    && previous.x === bounds.x && previous.y === bounds.y
    && previous.width === bounds.width && previous.height === bounds.height
  if (!unchanged) {
    overlay.setBounds(bounds)
    lastOrbOverlayScreenBounds = bounds
  }
  if (orbOverlayReady && !overlay.isVisible()) overlay.showInactive()
}

function animateOrbOverlayToTarget(onComplete?: () => void) {
  if (!orbOverlayVisible) return
  const target = getOrbOverlayTargetBounds()
  if (!target) return
  const overlay = ensureOrbOverlay()
  const start = overlay.getBounds()
  stopOrbOverlayAnimation()
  const startedAt = Date.now()
  const duration = 750
  const tick = () => {
    if (!orbOverlayWindow || orbOverlayWindow.isDestroyed() || !orbOverlayVisible) return
    const nextTarget = getOrbOverlayTargetBounds()
    if (!nextTarget) return
    const progress = Math.min(1, (Date.now() - startedAt) / duration)
    const eased = progress * progress * (3 - 2 * progress)
    applyOrbOverlayBounds({
      x: Math.round(start.x + (nextTarget.x - start.x) * eased),
      y: Math.round(start.y + (nextTarget.y - start.y) * eased),
      width: Math.round(start.width + (nextTarget.width - start.width) * eased),
      height: Math.round(start.height + (nextTarget.height - start.height) * eased),
    })
    if (progress < 1) orbOverlayAnimationTimer = setTimeout(tick, 16)
    else {
      orbOverlayAnimationTimer = null
      onComplete?.()
    }
  }
  tick()
}

function syncOrbOverlayBounds() {
  if (!mainWindow || mainWindow.isDestroyed() || !orbOverlayBounds || !orbOverlayVisible) return
  if (orbOverlayFocused || orbOverlayAnimationTimer) {
    animateOrbOverlayToTarget()
    return
  }
  const target = getOrbOverlayTargetBounds()
  if (target) applyOrbOverlayBounds(target)
}

function syncOrbOverlayState() {
  if (orbOverlayWindow && !orbOverlayWindow.isDestroyed() && orbOverlayReady) {
    orbOverlayWindow.webContents.send('orb:overlay-state', orbOverlayState)
  }
}

function syncOrbOverlayMode() {
  if (orbOverlayWindow && !orbOverlayWindow.isDestroyed() && orbOverlayReady) {
    orbOverlayWindow.webContents.send('orb:overlay-mode', orbOverlayFocused ? 'focused' : 'corner')
  }
}

function ensureOrbOverlay(): BrowserWindow {
  if (orbOverlayWindow && !orbOverlayWindow.isDestroyed()) return orbOverlayWindow
  if (!mainWindow || mainWindow.isDestroyed()) {
    throw new Error('Main window ke bina Vaani ka gola nahi ban sakta.')
  }

  orbOverlayReady = false
  orbOverlayWindow = new BrowserWindow({
    parent: mainWindow,
    width: ORB_OVERLAY_SIZE,
    height: ORB_OVERLAY_SIZE,
    frame: false,
    transparent: true,
    backgroundColor: '#00000000',
    hasShadow: false,
    resizable: false,
    movable: false,
    minimizable: false,
    maximizable: false,
    fullscreenable: false,
    skipTaskbar: true,
    focusable: false,
    show: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  })

  const overlay = orbOverlayWindow
  // The overlay window is already tightly bounded to the avatar region, so
  // keep that region interactive instead of relying on a click-through
  // pointer handshake that can strand the avatar in ignore mode.
  overlay.setIgnoreMouseEvents(false)
  overlay.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
  overlay.webContents.on('will-navigate', (event) => event.preventDefault())
  const markReady = (source: string) => {
    if (overlay.isDestroyed() || orbOverlayWindow !== overlay) return
    orbOverlayReady = true
    console.log(`[OrbOverlay] Ready via ${source}`)
    syncOrbOverlayState()
    syncOrbOverlayMode()
    syncOrbOverlayBounds()
  }
  overlay.once('ready-to-show', () => markReady('ready-to-show'))
  overlay.webContents.on('did-finish-load', () => markReady('did-finish-load'))
  overlay.webContents.on('did-fail-load', (_event, errorCode, errorDescription, validatedURL, isMainFrame) => {
    if (isMainFrame) console.error(`[OrbOverlay] Load failed (${errorCode}): ${errorDescription} ${validatedURL}`)
  })
  overlay.webContents.on('render-process-gone', (_event, details) => {
    orbOverlayReady = false
    console.error(`[OrbOverlay] Renderer gone: ${details.reason} ${details.exitCode}`)
  })
  overlay.webContents.on('destroyed', () => {
    orbOverlayReady = false
    console.log('[OrbOverlay] WebContents destroyed')
  })
  overlay.on('closed', () => {
    console.log('[OrbOverlay] BrowserWindow closed')
    if (orbOverlayWindow === overlay) {
      orbOverlayWindow = null
      orbOverlayReady = false
    }
  })
  loadRendererPage(overlay, '/orb-overlay.html', path.join(__dirname, '..', 'dist', 'orb-overlay.html'), 'OrbOverlay')

  return overlay
}

function disposeOrbOverlay() {
  stopOrbOverlayAnimation()
  if (orbOverlayReturnTimer) clearTimeout(orbOverlayReturnTimer)
  const overlay = orbOverlayWindow
  orbOverlayWindow = null
  orbOverlayReady = false
  orbOverlayVisible = false
  orbOverlayBounds = null
  orbOverlayFocused = false
  orbOverlayReturnTimer = null
  lastOrbOverlayScreenBounds = null
  if (overlay && !overlay.isDestroyed()) overlay.destroy()
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 1024,
    minHeight: 640,
    title: 'Vaani — bolke kaam karne wali saathi',
    backgroundColor: '#0a0a0a',
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  })

  mainWindow.webContents.on('will-navigate', (event) => event.preventDefault())
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    try {
      if (new URL(url).protocol === 'https:') mainWindow?.webContents.send('browser:new-tab-requested', { url })
    } catch { /* Invalid URLs are never opened. */ }
    return { action: 'deny' }
  })

  // Start the WebContentsView with zero bounds (hidden).  Once the React
  // renderer loads and BrowserViewport mounts, its useLayoutEffect will
  // measure its actual DOM rect and send it via the 'browser:update-bounds'
  // IPC, at which point the native view is positioned to match exactly.
  // This avoids covering the React browser chrome (tabs, toolbar, sidebar).
  currentBounds = { x: 0, y: 0, width: 0, height: 0 }

  // Create initial tab-1 WebContentsView
  const initialView = createTabView('tab-1', 'https://www.google.com')
  activeTabId = 'tab-1'
  mainWindow.contentView.addChildView(initialView)

  mainWindow.on('closed', () => {
    disposeOrbOverlay()
    mainWindow = null
    views.clear()
  })

  mainWindow.on('move', syncOrbOverlayBounds)
  mainWindow.on('resize', syncOrbOverlayBounds)
  mainWindow.on('minimize', hideOrbOverlay)
  mainWindow.on('restore', () => {
    if (orbOverlayBounds) {
      orbOverlayVisible = true
      syncOrbOverlayBounds()
    }
  })
  mainWindow.webContents.on('did-finish-load', () => console.log('[MainRenderer] did-finish-load'))
  mainWindow.webContents.on('render-process-gone', (_event, details) => {
    console.error(`[MainRenderer] Renderer gone: ${details.reason} ${details.exitCode}`)
  })

  loadRendererPage(mainWindow, '/', path.join(__dirname, '..', 'dist', 'index.html'), 'MainRenderer')

  // Create the overlay independently of the React bounds handshake so its
  // renderer/target exists even if the main renderer is still recovering.
  ensureOrbOverlay()
}

// IPC Handlers for React Frontend Multi-Tab & Browser Controls
ipcMain.on('browser:create-tab', (_event, payload: { tabId: string; url: string; activate?: boolean }) => {
  if (!isTrustedUi(_event)) return
  const { tabId, url, activate = true } = payload
  if (!views.has(tabId)) {
    createTabView(tabId, url || 'https://www.google.com')
  }
  if (activate) {
    switchActiveTab(tabId)
  }
})

ipcMain.on('browser:switch-tab', (_event, payload: { tabId: string }) => {
  if (!isTrustedUi(_event)) return
  switchActiveTab(payload.tabId)
})

ipcMain.on('browser:close-tab', (_event, payload: { tabId: string }) => {
  if (!isTrustedUi(_event)) return
  closeTabView(payload.tabId)
})

ipcMain.on('browser:update-bounds', (_event, bounds) => {
  if (!isTrustedUi(_event)) return
  if (!bounds) return
  currentBounds = {
    x: Math.round(bounds.x),
    y: Math.round(bounds.y),
    width: Math.max(10, Math.round(bounds.width)),
    height: Math.max(10, Math.round(bounds.height)),
  }

  if (views.has(activeTabId)) {
    views.get(activeTabId)!.setBounds(currentBounds)
  }
})

ipcMain.on('orb:update-overlay', (event, bounds: { x: number; y: number; width: number; height: number } | null) => {
  if (!mainWindow || event.sender !== mainWindow.webContents) return
  if (!bounds || !Number.isFinite(bounds.x) || !Number.isFinite(bounds.y) || !Number.isFinite(bounds.width) || !Number.isFinite(bounds.height)) {
    if (orbOverlayFocused) return
    orbOverlayBounds = null
    hideOrbOverlay()
    return
  }

  orbOverlayBounds = {
    x: bounds.x,
    y: bounds.y,
    width: bounds.width,
    height: bounds.height,
  }
  orbOverlayVisible = true
  syncOrbOverlayBounds()
})

ipcMain.on('orb:activate', (event) => {
  if (!mainWindow || !orbOverlayWindow || event.sender !== orbOverlayWindow.webContents) return
  orbOverlayFocused = true
  orbOverlayVisible = true
  syncOrbOverlayMode()
  animateOrbOverlayToTarget()
  mainWindow.webContents.send('orb:activated')
})

ipcMain.on('orb:pointer-inside', (event, isInside: boolean) => {
  if (!orbOverlayWindow || event.sender !== orbOverlayWindow.webContents) return
  // The native overlay is bounded to the avatar region; keep it interactive
  // so the avatar button can always receive the existing activation click.
  void isInside
})

ipcMain.on('orb:speaking', (event, speaking: boolean) => {
  if (!orbOverlayWindow || event.sender !== mainWindow?.webContents || orbOverlayWindow.isDestroyed()) return
  orbOverlayWindow.webContents.send('orb:overlay-speaking', Boolean(speaking))
})

ipcMain.on('orb:update-state', (event, payload: { state: string; isPanelOpen: boolean }) => {
  if (!mainWindow || event.sender !== mainWindow.webContents) return
  orbOverlayState = payload?.state || 'idle'
  const activeState = orbOverlayState === 'listening' || orbOverlayState === 'processing' || orbOverlayState === 'executing'
  if (activeState) {
    if (orbOverlayReturnTimer) {
      clearTimeout(orbOverlayReturnTimer)
      orbOverlayReturnTimer = null
    }
    orbOverlayFocused = true
    orbOverlayVisible = true
    syncOrbOverlayMode()
    syncOrbOverlayState()
    syncOrbOverlayBounds()
    return
  }
  if (orbOverlayState === 'completed' || orbOverlayState === 'failed') {
    orbOverlayFocused = true
    orbOverlayVisible = true
    syncOrbOverlayMode()
    syncOrbOverlayState()
    syncOrbOverlayBounds()
    if (orbOverlayReturnTimer) clearTimeout(orbOverlayReturnTimer)
    orbOverlayReturnTimer = setTimeout(() => {
      orbOverlayReturnTimer = null
      if (orbOverlayState !== 'completed' && orbOverlayState !== 'failed') return
      orbOverlayFocused = false
      syncOrbOverlayMode()
      animateOrbOverlayToTarget(() => {
        if (orbOverlayState === 'completed' || orbOverlayState === 'failed') {
          orbOverlayState = 'idle'
          syncOrbOverlayState()
        }
      })
    }, 1800)
    return
  }
  orbOverlayFocused = false
  syncOrbOverlayMode()
  if (payload?.isPanelOpen && orbOverlayState === 'idle') {
    hideOrbOverlay()
    return
  }
  if (orbOverlayBounds) {
    orbOverlayVisible = true
    syncOrbOverlayState()
    syncOrbOverlayBounds()
  }
})

ipcMain.handle('browser:restore-tabs', (event) => {
  assertTrustedUi(event)
  return { activeTabId, tabs: [...views.entries()].filter(([, view]) => !view.webContents.isDestroyed()).map(([id, view]) => ({
    id, title: view.webContents.getTitle(), url: view.webContents.getURL(), isActive: id === activeTabId,
    isLoading: view.webContents.isLoadingMainFrame(), canGoBack: view.webContents.navigationHistory.canGoBack(),
    canGoForward: view.webContents.navigationHistory.canGoForward(),
  })) }
})

const conversationNavigationCancels = new Map<string, () => void>()
// Conversation navigation accepts bounded commands from the trusted UI only.
function navigationContext() {
  const view = views.get(activeTabId)
  if (!view || view.webContents.isDestroyed()) throw new Error('Koi tab khula nahi hai.')
  return {
    tabId: activeTabId, url: view.webContents.getURL(),
    target: { tab_id: view.webContents.id, document_id: `document-${view.webContents.id}-${documentVersions.get(activeTabId) || 0}`,
      active: true, window_focused: !!mainWindow?.isFocused() },
  }
}
ipcMain.handle('browser:navigation-context', (event) => { assertTrustedUi(event); return navigationContext() })

const navigationExecutions = new Map<string, { fingerprint: string; result: Promise<{ success: boolean; message: string }> }>()
async function executeConversationNavigation(event: Electron.IpcMainInvokeEvent, data: {
  kind: string; tabId: string; expectedUrl: string; url?: string; targetTabId?: string; index?: number; executionId?: string; expectedDocumentId?: string; blockedHosts?: string[];
}) {
  assertTrustedUi(event)
  const view = views.get(data?.tabId)
  if (!view || data.tabId !== activeTabId || (!mainWindow?.isFocused() && data.kind !== 'stop') ||
      (data.kind !== 'stop' && view.webContents.getURL() !== data.expectedUrl)) return { success: false, message: 'Saamne wala page badal gaya hai. Apni baat dobara bolo.' }
  const wc = view.webContents
  if (data.executionId && data.kind !== 'stop' && data.expectedDocumentId !== `document-${wc.id}-${documentVersions.get(data.tabId) || 0}`) return { success: false, message: 'Kaam shuru hone se pehle page badal gaya, isliye ruk gaya.' }
  if (data.kind === 'stop') {
    documentVersions.set(data.tabId, (documentVersions.get(data.tabId) || 0) + 1)
    conversationNavigationCancels.get(data.tabId)?.()
    wc.stop()
    return { success: true, message: 'Page kholna rok diya.' }
  }
  if (data.kind === 'open_result') {
    if (!Number.isInteger(data.index) || data.index! < 1 || data.index! > 5) return { success: false, message: 'Result ka number 1 se 5 ke beech chuno.' }
    const source = new URL(wc.getURL())
    const profile = retailerProfile(source.href)
    if (!profile?.search) return { success: false, message: 'Pehle dukaan ki khoj wala page kholo.' }
    const version = documentVersions.get(data.tabId) || 0
    try {
      const links = await wc.executeJavaScript(`(${extractOfferCandidates.toString()})(document, window.location.href, ${JSON.stringify(profile)})`)
      if (wc.getURL() !== source.href || activeTabId !== data.tabId || (documentVersions.get(data.tabId) || 0) !== version) return { success: false, message: 'Khoj ke results badal gaye hain. Apni baat dobara bolo.' }
      if (!Array.isArray(links) || typeof links[data.index! - 1] !== 'string') return { success: false, message: 'Wo product abhi uplabdh nahi hai. Khoj wala page dekho ya neeche ghumakar results load karo.' }
      // Reuse URL validation and actual-load receipt; never click page-provided controls.
      const chosen = new URL(links[data.index! - 1])
      if (chosen.origin !== source.origin || retailerProfile(chosen.href)?.search !== false) throw new Error()
      // Band list wala result khulega hi nahi — destination yahi
      // pata chalta hai, isliye check bhi yahi, kholne se pehle.
      const blockedResult = blockedDestination(data.blockedHosts, chosen.href)
      if (blockedResult.blocked) return { success: false, message: blockedResult.reason }
      data = { ...data, kind: 'navigate', url: chosen.href }
    } catch { return { success: false, message: 'Product kholna abhi uplabdh nahi hai.' } }
  }
  if (data.kind === 'scroll_down' || data.kind === 'scroll_up') {
    if (!/^https:\/\//i.test(wc.getURL())) return { success: false, message: 'Page ghumane ke liye website wala page chahiye.' }
    const originalUrl = wc.getURL()
    try {
      await showAgentCursor(wc, data.kind)
      // Fixed packaged code: no selectors, page text or model-authored JavaScript.
      const delta = data.kind === 'scroll_down' ? 600 : -600
      const moved = await wc.executeJavaScript(`(() => { const before = window.scrollY; window.scrollBy({ top: ${delta}, behavior: 'instant' }); return window.scrollY !== before })()`)
      if (activeTabId !== data.tabId || wc.getURL() !== originalUrl) return { success: false, message: 'Saamne wala page badal gaya hai.' }
      return { success: moved === true, message: moved === true ? 'Page ghuma diya.' : 'Page nahi ghuma; shayad pehle se kinare par hai.' }
    } catch { return { success: false, message: 'Is page ko ghumana uplabdh nahi hai.' } }
  }
  if (data.kind === 'switch') {
    if (!data.targetTabId || !views.has(data.targetTabId)) return { success: false, message: 'Wo tab ab khula nahi hai.' }
    const blockedTab = blockedDestination(
      data.blockedHosts, views.get(data.targetTabId)!.webContents.getURL())
    if (blockedTab.blocked) return { success: false, message: blockedTab.reason }
    switchActiveTab(data.targetTabId)
    return { success: activeTabId === data.targetTabId, message: 'Mange hue tab par aa gaya.' }
  }
  if (!['navigate', 'back', 'forward', 'reload'].includes(data.kind)) return { success: false, message: 'Ye browser wala kaam main nahi kar sakti.' }
  let destination: URL | undefined
  if (data.kind === 'navigate') {
    try {
      if (!data.url || data.url.length > 2000 || (/[\s\\]/u.test(data.url) || Array.from(data.url).some((char) => char.charCodeAt(0) < 32))) throw new Error()
      destination = new URL(data.url)
      if (destination.protocol !== 'https:' || destination.username || destination.password || destination.port ||
          !destination.hostname.includes('.') || /^(localhost|127\.|0\.|10\.|192\.168\.|169\.254\.|172\.(1[6-9]|2\d|3[01])\.)/i.test(destination.hostname) ||
          /\.(localhost|local|internal)$/i.test(destination.hostname) ||
          /\/(?:cart|checkout|payment|account|login|signin|order|logout|delete)(?:[/?-]|$)/i.test(decodeURIComponent(destination.pathname)) ||
          /\/buy(?:[/?-]|$)/i.test(destination.pathname) && !(destination.hostname === 'www.myntra.com' && retailerProfile(destination.href)?.search === false)) throw new Error()
    } catch { return { success: false, message: 'Ye jagah Vaani ko kholne ki izaazat nahi hai.' } }
  }
  const history = wc.navigationHistory
  if (destination && retailerProfile(destination.href)?.search === false) {
    const version = documentVersions.get(data.tabId) || 0
    const source = wc.getURL()
    try {
      await showAgentCursor(wc, 'open_result')
      const highlighted = await wc.executeJavaScript(`(${highlightObservedLink.toString()})(${JSON.stringify(destination.href)}, ${JSON.stringify(retailerProfile(destination.href))})`)
      if (highlighted === true) await new Promise((resolve) => setTimeout(resolve, 650))
    } catch { /* The guarded native load still verifies its result. */ }
    if (activeTabId !== data.tabId || !mainWindow?.isFocused() || wc.getURL() !== source || (documentVersions.get(data.tabId) || 0) !== version) return { success: false, message: 'Result kholne se pehle page badal gaya ya kaam ruk gaya.' }
  }
  if (data.kind === 'back' && !history.canGoBack() || data.kind === 'forward' && !history.canGoForward()) return { success: false, message: 'Us taraf koi page nahi hai.' }
  // Destination check kholne se pehle: navigate ka URL, aur
  // back/forward ka history wala agla/pichla page. Band list
  // wali site in raasto se bhi nahi khulegi.
  const historyDestination = data.kind === 'back' || data.kind === 'forward'
    ? history.getEntryAtIndex(
      history.getActiveIndex() + (data.kind === 'back' ? -1 : 1))?.url
    : undefined
  const blockedNav = blockedDestination(
    data.blockedHosts, destination?.href || historyDestination || '')
  if (blockedNav.blocked) return { success: false, message: blockedNav.reason }
  conversationNavigationCancels.get(data.tabId)?.()
  return await new Promise<{ success: boolean; message: string }>((resolve) => {
    let settled = false
    const finish = (success: boolean, message: string) => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      conversationNavigationCancels.delete(data.tabId)
      wc.removeListener('did-finish-load', loaded)
      wc.removeListener('did-fail-load', failed)
      wc.removeListener('did-navigate', navigated)
      resolve({ success, message })
    }
    const loaded = () => finish(true, 'Page loaded. What would you like to do here?')
    const navigated = (_event: unknown, _url: string, status: number) => {
      if (status >= 400) finish(false, `The website returned HTTP ${status}. Its content is unavailable; remaining navigation steps were stopped.`)
    }
    const failed = (_event: unknown, _code: number, _description: string, _url: string, isMainFrame: boolean) => { if (isMainFrame) finish(false, 'Page load nahi hua. Dobara try karo ya dusri website chuno.') }
    const timer = setTimeout(() => { finish(false, 'Page khulte samay khatm ho gaya. Dobara try karne se pehle screen dekh lo.'); wc.stop() }, 30000)
    conversationNavigationCancels.set(data.tabId, () => finish(false, 'Page kholna rok diya.'))
    wc.on('did-finish-load', loaded)
    wc.on('did-fail-load', failed)
    wc.on('did-navigate', navigated)
    if (destination) void wc.loadURL(destination.href).catch(() => finish(false, 'Page load nahi hua.'))
    else if (data.kind === 'back') history.goBack()
    else if (data.kind === 'forward') history.goForward()
    else wc.reload()
  })
}

ipcMain.handle('browser:conversation-navigation', async (event, data: Parameters<typeof executeConversationNavigation>[1]) => {
  assertTrustedUi(event)
  if (!data?.executionId) return executeConversationNavigation(event, data)
  if (!/^[a-zA-Z0-9_.:-]{1,100}$/.test(data.executionId)) return { success: false, message: 'Browser step ki pehchan sahi nahi hai.' }
  const fingerprint = JSON.stringify(data)
  const existing = navigationExecutions.get(data.executionId)
  if (existing) return existing.fingerprint === fingerprint ? existing.result : { success: false, message: 'Wahi step ki pehchan dusre kaam ke liye pehle use ho chuki hai, isliye kuch nahi kiya.' }
  if (navigationExecutions.size >= 500) return { success: false, message: 'Browser kaam ka record bhar gaya hai. Naya plan shuru karne se pehle app dobara kholo.' }
  const result = executeConversationNavigation(event, data)
  navigationExecutions.set(data.executionId, { fingerprint, result })
  return result
})

ipcMain.on('browser:navigate', (_event, payload: { url: string; tabId?: string } | string) => {
  if (!isTrustedUi(_event)) return
  const rawUrl = typeof payload === 'string' ? payload : payload.url
  const targetId = (typeof payload === 'object' && payload.tabId) || activeTabId
  const targetView = views.get(targetId)
  if (!targetView) return

  conversationNavigationCancels.get(targetId)?.()
  const finalUrl = normalizeUrl(rawUrl)
  console.log(`[WebContentsView:${targetId}] Navigating to requested page`)
  conversationNavigationCancels.get(targetId)?.()
  targetView.webContents.loadURL(finalUrl)
})

// Multi-tab kaam ki haalat (A3): extension worker wala hi dhaancha.
// Asal tab badalna switchActiveTab/guarded navigation se hota hai;
// ye sirf haalat rakhta hai — band tab ka kaam imaandaar fail,
// dusre tab ka data galat jagah kabhi nahi. Live Electron par
// NOT VERIFIED; fixture test proof frontend/tests/multiTab.test.ts me hai.
let tabWorkState: TabWorkState = createTabWork([])
function refreshTabWorkState() {
  const listed = [...views.entries()]
    .filter(([, view]) => !view.webContents.isDestroyed())
    .map(([id, view]) => ({
      id, title: view.webContents.getTitle(), url: view.webContents.getURL(),
      isActive: id === activeTabId,
    }))
  tabWorkState = syncTabs(tabWorkState, listed).state
  return tabWorkState
}
ipcMain.handle('browser:tab-work', (event, data: TabWorkOp) => {
  assertTrustedUi(event)
  refreshTabWorkState()
  if (data?.op === 'switch') {
    return {
      ok: false,
      message: 'Tab badalna guarded raaste se hoga; pehle tab badlo, phir kaam ki haalat yahan dikhegi.',
      tabs: tabWorkState.tabs, activeTabId: tabWorkState.activeTabId,
      steps: tabWorkState.steps, white_box: whiteBoxLines(tabWorkState),
    }
  }
  const result = applyTabWorkOp(tabWorkState, data)
  tabWorkState = result.state
  return {
    ok: result.ok, message: result.message, tabs: tabWorkState.tabs,
    activeTabId: tabWorkState.activeTabId, steps: tabWorkState.steps,
    white_box: result.white_box,
  }
})

ipcMain.on('browser:go-back', (_event, payload?: { tabId?: string }) => {
  if (!isTrustedUi(_event)) return
  const targetId = payload?.tabId || activeTabId
  const targetView = views.get(targetId)
  if (!targetView) return

  const nav = targetView.webContents.navigationHistory
  if (nav && nav.canGoBack()) {
    conversationNavigationCancels.get(targetId)?.()
    nav.goBack()
  }
})

ipcMain.on('browser:go-forward', (_event, payload?: { tabId?: string }) => {
  if (!isTrustedUi(_event)) return
  const targetId = payload?.tabId || activeTabId
  const targetView = views.get(targetId)
  if (!targetView) return

  const nav = targetView.webContents.navigationHistory
  if (nav && nav.canGoForward()) {
    conversationNavigationCancels.get(targetId)?.()
    nav.goForward()
  }
})

ipcMain.on('browser:reload', (_event, payload?: { tabId?: string }) => {
  if (!isTrustedUi(_event)) return
  const targetId = payload?.tabId || activeTabId
  const targetView = views.get(targetId)
  if (targetView) {
    conversationNavigationCancels.get(targetId)?.()
    targetView.webContents.reload()
  }
})

ipcMain.handle('browser:demo-focus-search', (_event, tabId?: string) => { assertTrustedUi(_event); return focusBrowserSearch(tabId) })
ipcMain.handle('browser:demo-type', async (_event, text: string, tabId?: string) => {
  assertTrustedUi(_event)
  try {
    return await typeBrowserText(text, tabId)
  } catch (error) {
    console.error('[IPC browser:demo-type] failed', error)
    throw error
  }
})
ipcMain.handle('browser:demo-submit-search', (_event, tabId?: string) => { assertTrustedUi(_event); return submitBrowserSearch(tabId) })
ipcMain.handle('browser:demo-collect-results', (_event, tabId?: string) => { assertTrustedUi(_event); return collectBrowserResults(tabId) })
ipcMain.handle('browser:demo-open-result', (_event, index: number, tabId?: string) => { assertTrustedUi(_event); return openBrowserResult(index, tabId) })

// Secure In-Memory Auth Vault (Keeps tokens safe in main process without leaking to disk/localStorage)
let secureAuthToken: string | null = null

ipcMain.handle('auth:get-token', (event) => { assertTrustedUi(event); return secureAuthToken })
ipcMain.handle('auth:set-token', (_event, token: string) => {
  assertTrustedUi(_event)
  secureAuthToken = typeof token === 'string' && token.trim().length > 0 && token.length <= 8192 && !/[\r\n]/.test(token) ? token.trim() : null
  return true
})
ipcMain.handle('auth:clear-token', (event) => {
  assertTrustedUi(event)
  secureAuthToken = null
  return true
})

// Panel se set kiya backend pata (default live). Bridge sirf isi,
// env wale, ya localhost origin se baat karta hai — anjaan https
// site kabhi nahi, chahe renderer hi kyun na bheje.
let configuredBackendOrigin = LIVE_BACKEND_URL
ipcMain.handle('backend:set-url', (event, raw: unknown) => {
  assertTrustedUi(event)
  const clean = normalizeBackendUrl(raw)
  if (!clean) return { ok: false, message: 'Backend ka pata sahi nahi laga.' }
  configuredBackendOrigin = clean
  return { ok: true, url: clean }
})

// Packaged file:// renderers use a trusted native HTTP bridge instead of widening
// CORS to null origins. Retailer cookies and arbitrary destinations are excluded.
ipcMain.handle('backend:request', async (event, data: {
  url: string; method: string; headers: Record<string, string>; body?: string;
}) => {
  assertTrustedUi(event)
  try {
    const envBase = new URL(process.env.SHOPPING_BACKEND_URL || 'http://localhost:8000')
    const requested = new URL(data.url)
    // Panel se set kiya backend (https, ya localhost http) bhi
    // chalega — pehle sirf env/localhost bandha tha. Bharosemand UI
    // se hi aata hai; raasta /v1/ bandha rehta hai.
    const requestedLoopback = ['localhost', '127.0.0.1', '[::1]'].includes(requested.hostname)
    const requestedOk = requested.origin === configuredBackendOrigin
      || requested.origin === envBase.origin
      || (requested.protocol === 'http:' && requestedLoopback)
    const base = requested.origin === configuredBackendOrigin
      && requested.origin !== 'http://localhost:8000'
      ? requested : envBase
    const target = new URL(requested.pathname + requested.search, base.origin)
    const loopback = ['localhost', '127.0.0.1', '[::1]'].includes(base.hostname)
    if (base.protocol !== 'https:' && !(base.protocol === 'http:' && loopback)
        || base.username || base.password || base.search || base.hash || requested.username || requested.password
        || !requestedOk
        || ![base.origin, configuredBackendOrigin, 'http://localhost:8000'].includes(requested.origin) || !target.pathname.startsWith('/v1/')
        || !['GET', 'POST', 'PATCH', 'DELETE'].includes(data.method)
        || data.body !== undefined && (typeof data.body !== 'string' || Buffer.byteLength(data.body) > 262144)) {
      throw new Error('Backend wali baat sahi nahi lagi.')
    }
    const headers: Record<string, string> = { Accept: 'application/json' }
    for (const [key, value] of Object.entries(data.headers || {})) {
      const name = key.toLowerCase()
      if (['content-type', 'x-event-id', 'x-expected-version'].includes(name) && typeof value === 'string') headers[name] = value
      if (name === 'x-shopping-cloud-opt-in' && value === 'true') headers[name] = value
      if (name === 'authorization' && secureAuthToken) headers.Authorization = `Bearer ${secureAuthToken}`
    }
    const response = await fetch(target, { method: data.method, headers, body: data.body,
      redirect: 'error', credentials: 'omit', signal: AbortSignal.timeout(120000) })
    const reader = response.body?.getReader()
    const chunks: Uint8Array[] = []
    const responseLimit = data.method === 'POST' && target.pathname === '/v1/ai/voice/synthesize' ? 1400000 : 1048576
    let size = 0
    if (reader) {
      try {
        while (true) {
          const part = await reader.read()
          if (part.done) break
          size += part.value.byteLength
          if (size > responseLimit) throw new Error('Backend ka jawab bahut bada hai.')
          chunks.push(part.value)
        }
      } finally { await reader.cancel().catch(() => undefined) }
    }
    const allowedHeaders: Record<string, string> = {}
    for (const name of ['content-type', 'idempotent-replay', 'x-conversation-version', 'x-request-id']) {
      const value = response.headers.get(name)
      if (value) allowedHeaders[name] = value
    }
    return { status: response.status, headers: allowedHeaders, body: Buffer.concat(chunks).toString('utf8') }
  } catch {
    return { status: 503, headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ error: { code: 'BACKEND_UNAVAILABLE', message: 'Shopping wali seva abhi nahi mil rahi. Backend chalu hai ya nahi dekh kar dobara try karo.' } }) }
  }
})

ipcMain.handle('browser:extract-offers', async (event, tabId: string) => {
  assertTrustedUi(event)
  const view = views.get(tabId)
  if (tabId !== activeTabId || !mainWindow?.isFocused() || !view || view.webContents.isDestroyed()) return { success: false }
  const wc = view.webContents, address = wc.getURL(), version = documentVersions.get(tabId) || 0
  try {
    const profile = retailerProfile(address)
    if (!profile) return { success: false }
    const offers = await wc.executeJavaScript(`(${extractStructuredOffers.toString()})(document, window.location.href, ${JSON.stringify(profile)})`)
    const candidates = await wc.executeJavaScript(`(${extractOfferCandidates.toString()})(document, window.location.href, ${JSON.stringify(profile)})`)
    const listings = await wc.executeJavaScript(`(${extractShoppingListings.toString()})(document, window.location.href, ${JSON.stringify(profile)})`)
    if (wc.isDestroyed() || wc.getURL() !== address || (documentVersions.get(tabId) || 0) !== version || activeTabId !== tabId || !mainWindow?.isFocused()) return { success: false }
    if (!Array.isArray(offers) || offers.length > 20 || JSON.stringify(offers).length > 100000 || !Array.isArray(candidates) || candidates.length > 3 || !Array.isArray(listings) || listings.length > 3) return { success: false }
    const observed_at = new Date().toISOString()
    return { success: true, document_id: `document-${wc.id}-${version}`, candidates, listings: listings.map((item) => ({ ...item, observed_at })).filter((item) => !offers.some((offer) => offer.url === item.url)), offers: offers.map((offer) => ({ ...offer,
      offer_id: crypto.randomUUID(), snapshot_id: crypto.randomUUID(), observed_at })) }
  } catch { return { success: false } }
})

// Safe Snapshot Extraction from Active Chromium WebContentsView
ipcMain.handle('browser:extract-snapshot', async (_event, tabId?: string) => {
  assertTrustedUi(_event)
  const targetId = tabId || activeTabId
  const targetView = views.get(targetId)
  if (!targetView || targetView.webContents.isDestroyed()) {
    return { success: false, error: 'Saamne koi page khula nahi hai.' }
  }

  const sourceUrl = targetView.webContents.getURL()
  if (targetId !== activeTabId || !mainWindow?.isFocused()) return { success: false, error: 'Product wala tab saamne lao, phir try karo.' }
  const parsedSource = new URL(sourceUrl)
  const profile = retailerProfile(sourceUrl)
  if (profile?.search === false && !['www.amazon.in', 'amazon.in', 'www.flipkart.com', 'flipkart.com'].includes(parsedSource.hostname)) {
    const wc = targetView.webContents, version = documentVersions.get(targetId) || 0
    if (targetId !== activeTabId || !mainWindow?.isFocused()) return { success: false, error: 'Product wala tab saamne lao, phir try karo.' }
    try {
      const captured = await wc.executeJavaScript(`(${captureStructuredProduct.toString()})(document, window.location.href, ${JSON.stringify(profile)})`)
      const benefits = captured?.success ? await wc.executeJavaScript(`(${captureShoppingBenefits.toString()})(document, window.location.href, ${JSON.stringify(profile)})`) : {}
      if (wc.isDestroyed() || wc.getURL() !== sourceUrl || targetId !== activeTabId || !mainWindow?.isFocused() || (documentVersions.get(targetId) || 0) !== version) return { success: false, error: 'Product wala page badal gaya hai. Dobara padho.' }
      return captured?.success && captured.snapshot ? { ...captured, snapshot: { ...captured.snapshot, ...benefits, document_id: `document-${wc.id}-${version}` } } : { success: false, error: 'Product ki pakki jaankari abhi nahi mil rahi.' }
    } catch { return { success: false, error: 'Product ki pakki jaankari padhi nahi gayi.' } }
  }
  if (parsedSource.protocol !== 'https:' || parsedSource.username || parsedSource.password || !['www.amazon.in', 'amazon.in', 'www.flipkart.com', 'flipkart.com'].includes(parsedSource.hostname)) {
    return { success: false, error: 'Amazon.in ya Flipkart ka product page kholo.' }
  }
  if (!/\/(?:dp|gp\/product|ASIN)\/[a-z0-9]{10}(?:\/|$)/i.test(parsedSource.pathname)
      && !/\/p\/itm[a-z0-9]+(?:\/|$)/i.test(parsedSource.pathname)) {
    return { success: false, error: 'Product wala page kholo — cart, account ya checkout wala page nahi chalega.' }
  }
  const version = documentVersions.get(targetId) || 0
  const documentId = `document-${targetView.webContents.id}-${version}`
  try {
    const rawData = await targetView.webContents.executeJavaScript(`
      (() => {
        try {
          const clip = (text, limit) => Array.from(text).slice(0, limit).join('');
          const pageSource = new URL(window.location.href);
          const url = pageSource.origin + pageSource.pathname;
          const hostname = window.location.hostname || '';
          const title = (document.title || '').trim();
          
          let retailer = 'unknown';
          if (hostname.includes('amazon')) {
            retailer = 'amazon_in';
          } else if (hostname.includes('flipkart')) {
            retailer = 'flipkart';
          }

          let retailerProductId = '';
          const asinMatch = url.match(/(?:\\/dp\\/|\\/gp\\/product\\/|\\/ASIN\\/)([A-Z0-9]{10})/i);
          if (asinMatch) {
            retailerProductId = asinMatch[1];
          } else {
            const flipkartMatch = url.match(/\\/p\\/(itm[a-zA-Z0-9]+)/i);
            if (flipkartMatch) {
              retailerProductId = flipkartMatch[1];
            } else {
              retailerProductId = window.location.pathname.replace(/[^a-zA-Z0-9_-]/g, '_').slice(-30) || 'unknown_item';
            }
          }

          const pricing = (${readProductPricing.toString()})(document, window.location.href);
          const price = pricing.price;
          const currency = pricing.currency || '';
          const inStock = pricing.in_stock;
          if (!asinMatch && !url.match(/\\/p\\/(itm[a-zA-Z0-9]+)/i)) {
            return { success: false, error: 'Ye product wala page nahi laga.' };
          }
          const specs = {};
          for (const row of Array.from(document.querySelectorAll('#productDetails_techSpec_section_1 tr, #productDetails_detailBullets_sections1 tr, #technicalSpecifications_section_1 tr, ._14cfVK tr, ._3k-BhJ tr, table.specification tr')).slice(0, 100).sort((a, b) => Number(/camera|sensor|stabili|battery|processor|chipset|ram|memory|display|screen|refresh|storage|material|weight|warranty|size|brand|model/i.test(b.querySelector('th, td')?.textContent || '')) - Number(/camera|sensor|stabili|battery|processor|chipset|ram|memory|display|screen|refresh|storage|material|weight|warranty|size|brand|model/i.test(a.querySelector('th, td')?.textContent || '')))) {
            const cells = row.querySelectorAll('th, td');
            if (cells.length < 2) continue;
            const key = clip((cells[0].innerText || cells[0].textContent || '').trim(), 80);
            const value = clip((cells[1].innerText || cells[1].textContent || '').trim(), 500);
            if (key && value && Object.keys(specs).length < 30 && !['__proto__','constructor','prototype'].includes(key)) specs[key] = value;
          }
          const reviews = [];
          let reviewChars = 0;
          for (const node of Array.from(document.querySelectorAll('[data-hook="review"], ._27M-vq')).slice(0, 30)) {
            const body = node.querySelector('[data-hook="review-body"], .ZmyHeo');
            const stars = node.querySelector('[data-hook="review-star-rating"], [data-hook="cmps-review-star-rating"], .XQDdHH');
            const text = clip((body?.innerText || body?.textContent || '').trim(), 1000);
            const rating = Number((stars?.textContent || '').trim().match(/^[1-5](?:\\.0)?(?![0-9.])/)?.[0]);
            if (!text || !Number.isInteger(rating) || rating < 1 || rating > 5) continue;
            if (reviewChars + text.length > 15000) break;
            reviewChars += text.length;
            reviews.push({ review_id: 'review-' + reviews.length, rating, text,
              verified_purchase_observed: /verified purchase/i.test(node.querySelector('[data-hook="avp-badge"]')?.textContent || '') ? true : null });
          }
          return {
            success: true,
            snapshot: {
              retailer,
              retailer_product_id: retailerProductId,
              title: clip(title, 500),
              url,
              price: price || '0.00',
              currency,
              availability: inStock === true ? 'in_stock' : inStock === false ? 'out_of_stock' : 'unknown',
              specs, reviews,
              captured_at: new Date().toISOString()
            }
          };
        } catch (err) {
          return { success: false, error: String(err) };
        }
      })()
    `, true)

    if (targetView.webContents.isDestroyed() || targetView.webContents.getURL() !== sourceUrl || (documentVersions.get(targetId) || 0) !== version) {
      return { success: false, error: 'Padhte waqt page badal gaya; dobara padho.' }
    }
    if (rawData?.snapshot) {
      const benefits = await targetView.webContents.executeJavaScript(`(${captureShoppingBenefits.toString()})(document, window.location.href, ${JSON.stringify(profile)})`)
      if (targetView.webContents.isDestroyed() || targetView.webContents.getURL() !== sourceUrl || (documentVersions.get(targetId) || 0) !== version || targetId !== activeTabId || !mainWindow?.isFocused()) return { success: false, error: 'Product wala page badal gaya hai. Dobara padho.' }
      rawData.snapshot = { ...rawData.snapshot, ...benefits, document_id: documentId }
    }
    return rawData
  } catch (error) {
    return { success: false, error: String(error) }
  }
})

// Page actions: fixed packaged code only, document-bound, foreground tab only.
// Capture/load-more sirf Amazon/Flipkart product ya reviews page par; account,
// cart, checkout jaisi jagah par koi page action nahi chalta.
ipcMain.handle('browser:page-action', async (event, data: {
  kind: string; tabId: string; expectedUrl: string; expectedDocumentId: string;
  field_key?: string; expected_label?: string; value?: string;
  travel_mode?: string;
}) => {
  assertTrustedUi(event)
  const kinds = ['page_state', 'scroll_to_reviews', 'capture_reviews', 'load_more_reviews', 'capture_doctors', 'read_form', 'fill_form_field', 'capture_travel']
  if (!data || !kinds.includes(data.kind)) return { success: false, error: 'Ye page wala kaam main nahi kar sakti.' }
  // Form bharna: sirf read_form wala field_key, seemit jawab, label jaanch
  // in-page code khud karta hai. Password/OTP wahan bhi mana hai.
  if (data.kind === 'fill_form_field'
      && (!/^f\d{1,3}$/.test(data.field_key || '')
        || typeof data.value !== 'string' || !data.value || data.value.length > 2000
        || typeof data.expected_label !== 'string' || data.expected_label.length > 300)) {
    return { success: false, error: 'Ye page wala kaam main nahi kar sakti.' }
  }
  const view = views.get(data.tabId)
  if (!view || data.tabId !== activeTabId || view.webContents.isDestroyed() || !mainWindow?.isFocused()) {
    return { success: false, error: 'Browser wala tab saamne lao, phir try karo.' }
  }
  const wc = view.webContents
  const currentUrl = wc.getURL()
  const documentId = `document-${wc.id}-${documentVersions.get(data.tabId) || 0}`
  if (currentUrl !== data.expectedUrl || documentId !== data.expectedDocumentId) {
    return { success: false, error: 'Page badal gaya hai. Apni baat dobara bolo.' }
  }
  let source: URL
  try { source = new URL(currentUrl) } catch { return { success: false, error: 'Koi website wala page khula nahi hai.' } }
  if (source.protocol !== 'https:' || source.username || source.password
      || /\/(?:cart|checkout|payment|account|login|signin|logout|order|delete)(?:\/|$)/i.test(source.pathname)) {
    return { success: false, error: 'Account, cart ya checkout wale page par ye kaam nahi chalta.' }
  }
  if (data.kind === 'capture_doctors') {
    const mapsPage = /(^|\.)google\.[a-z.]+$/i.test(source.hostname) && source.pathname.startsWith('/maps')
    if (!mapsPage) return { success: false, error: 'Pehle Google Maps par doctor khojne wala page kholo.' }
  }
  if (data.kind === 'capture_reviews' || data.kind === 'load_more_reviews') {
    const productOrReviews = ['amazon.in', 'www.amazon.in', 'flipkart.com', 'www.flipkart.com'].includes(source.hostname)
      && (/\/(?:dp|gp\/product|ASIN)\/[a-z0-9]{10}(?:\/|$)|\/product-reviews\/[a-z0-9]{10}|\/p\/itm[a-z0-9]+/i.test(source.pathname)
        || /review/i.test(source.pathname))
    if (!productOrReviews) return { success: false, error: 'Pehle Amazon ya Flipkart ka product page kholo.' }
  }
  // Yatra options padhna: koi fixed site list nahi, anjaana dhancha bhi
  // chalega. Sirf padha jata hai, page par click/type kuch nahi hota.
  // Account/cart/checkout wali rok upar sab par lagi hai.
  const travelMode = ['train', 'flight', 'hotel'].includes(data.travel_mode || '')
    ? data.travel_mode : null
  const script = data.kind === 'capture_travel'
    ? `(${captureTravelOptionsInPage.toString()})(${JSON.stringify(travelMode)}, ${JSON.stringify(currentUrl)})`
    : data.kind === 'page_state' ? `(${readPageStateInPage.toString()})()`
    : data.kind === 'scroll_to_reviews' ? `(${scrollToReviewsInPage.toString()})()`
    : data.kind === 'capture_reviews' ? `(${captureReviewsInPage.toString()})(30)`
    : data.kind === 'capture_doctors' ? `(${captureDoctorsInPage.toString()})(20)`
    : data.kind === 'read_form' ? `(${readFormInPage.toString()})(40)`
    : data.kind === 'fill_form_field'
      ? `(${fillFormFieldInPage.toString()})(${JSON.stringify(data.field_key)}, ${JSON.stringify(data.expected_label)}, ${JSON.stringify(data.value)})`
      : `(${clickLoadMoreReviewsInPage.toString()})()`
  try {
    await showAgentCursor(wc, data.kind, data.field_key)
    const result = await wc.executeJavaScript(script, true)
    // Load-more click navigation shuru kar sakta hai; baaki actions me
    // document wahi rehna chahiye, warna outcome unconfirmed hai.
    if (data.kind !== 'load_more_reviews'
        && (wc.isDestroyed() || wc.getURL() !== currentUrl || data.tabId !== activeTabId
          || `document-${wc.id}-${documentVersions.get(data.tabId) || 0}` !== documentId)) {
      return { success: false, error: 'Kaam ke beech page badal gaya; ho gaya ya nahi, pakka nahi hai.' }
    }
    if (data.kind === 'capture_travel') {
      return { success: true, travel_options: Array.isArray(result) ? result.slice(0, 30) : [] }
    }
    if (data.kind === 'page_state') return { success: true, state: result }
    if (data.kind === 'scroll_to_reviews') {
      const state = await wc.executeJavaScript(`(${readPageStateInPage.toString()})()`, true).catch(() => undefined)
      return { success: true, found: result?.found === true, label: result?.label || '', state }
    }
    if (data.kind === 'capture_reviews') {
      return { success: true, reviews: Array.isArray(result?.reviews) ? result.reviews.slice(0, 30) : [], total_cards: result?.total_cards || 0 }
    }
    if (data.kind === 'capture_doctors') {
      return { success: true, doctors: Array.isArray(result?.doctors) ? result.doctors.slice(0, 20) : [], total_cards: result?.total_cards || 0 }
    }
    if (data.kind === 'read_form') {
      return { success: true, form: result && Array.isArray(result.fields)
        ? { url: String(result.url || ''), title: String(result.title || ''), fields: result.fields.slice(0, 40) }
        : { url: currentUrl, title: '', fields: [] } }
    }
    if (data.kind === 'fill_form_field') {
      return { success: result?.filled === true, filled: result?.filled === true,
        verified: result?.verified === true, message: String(result?.message || '') }
    }
    return { success: true, clicked: result?.clicked === true, label: result?.label || '', href: result?.href || '' }
  } catch { return { success: false, error: 'Is page par ye kaam nahi ho sakta.' } }
})

ipcMain.handle('browser:analysis-skill', async (event, data: {
  skill: string; document_id: string; source_url: string; spec_key?: string | null;
  review_id?: string | null; expected_text: string; rating?: number;
}) => {
  assertTrustedUi(event)
  const filtering = data?.skill === 'filter_reviews'
  if (!data || !['highlight_spec', 'scroll_to_reviews', 'filter_reviews'].includes(data.skill)
      || (filtering ? !Number.isInteger(data.rating) || data.rating! < 0 || data.rating! > 5 :
        typeof data.expected_text !== 'string' || !data.expected_text || Array.from(data.expected_text).length > 500)
      || typeof data.spec_key === 'string' && Array.from(data.spec_key).length > 80
      || typeof data.review_id === 'string' && !/^review-\d{1,2}$/.test(data.review_id)) {
    return { success: false, error: 'Ye page wala kaam main nahi kar sakti.' }
  }
  const view = views.get(activeTabId)
  if (!view || view.webContents.isDestroyed() || !mainWindow?.isFocused()) return { success: false, error: 'Product wala tab saamne lao, phir try karo.' }
  const expectedDocument = `document-${view.webContents.id}-${documentVersions.get(activeTabId) || 0}`
  const currentUrl = view.webContents.getURL()
  let source: URL
  try { source = new URL(currentUrl) } catch { return { success: false, error: 'Product wala page khula nahi hai.' } }
  if (expectedDocument !== data.document_id || source.origin + source.pathname !== data.source_url || source.protocol !== 'https:'
      || !['amazon.in', 'www.amazon.in', 'flipkart.com', 'www.flipkart.com'].includes(source.hostname)) {
    return { success: false, error: 'Page badal gaya hai. Aage badhne se pehle taaza jaankari padho.' }
  }
  if (filtering && !/\/(?:dp|gp\/product|ASIN)\/[a-z0-9]{10}(?:\/|$)|\/p\/itm[a-z0-9]+/i.test(source.pathname)) return { success: false, error: 'Reviews chhantne se pehle product wala page kholo.' }
  if (filtering) {
    try {
      const result = await view.webContents.executeJavaScript(`(${filterRenderedReviews.toString()})(${JSON.stringify(data.rating)})`)
      if (!mainWindow?.isFocused() || view !== views.get(activeTabId) || view.webContents.getURL() !== currentUrl || expectedDocument !== `document-${view.webContents.id}-${documentVersions.get(activeTabId) || 0}`) return { success: false, error: 'Product wala page badal gaya; reviews chhante ya nahi, pakka nahi hai.' }
      return result
    } catch { return { success: false, error: 'Load hue reviews chhante nahi gaye.' } }
  }
  const args = { skill: data.skill, spec_key: data.spec_key, review_id: data.review_id, expected_text: data.expected_text }
  try {
    return await view.webContents.executeJavaScript(`(() => {
      const args = ${JSON.stringify(args)};
      const clip = (text, limit) => Array.from(text).slice(0, limit).join('');
      let target = null;
      if (args.skill === 'highlight_spec') {
        for (const row of Array.from(document.querySelectorAll('#productDetails_techSpec_section_1 tr, #productDetails_detailBullets_sections1 tr, #technicalSpecifications_section_1 tr, ._14cfVK tr, ._3k-BhJ tr, table.specification tr')).slice(0, 100)) {
          const cells = row.querySelectorAll('th, td');
          if (cells.length < 2) continue;
          const key = clip((cells[0].innerText || cells[0].textContent || '').trim(), 80);
          const value = clip((cells[1].innerText || cells[1].textContent || '').trim(), 500);
          if (key === args.spec_key && value === args.expected_text) { target = row; break; }
        }
      } else {
        let index = 0;
        for (const node of Array.from(document.querySelectorAll('[data-hook="review"], ._27M-vq')).slice(0, 30)) {
          const body = node.querySelector('[data-hook="review-body"], .ZmyHeo');
          const stars = node.querySelector('[data-hook="review-star-rating"], [data-hook="cmps-review-star-rating"], .XQDdHH');
          const text = clip((body?.innerText || body?.textContent || '').trim(), 1000);
          const rating = Number((stars?.textContent || '').trim().match(/^[1-5](?:\\.0)?(?![0-9.])/)?.[0]);
          if (!text || !Number.isInteger(rating) || rating < 1 || rating > 5) continue;
          if ('review-' + index === args.review_id && text.includes(args.expected_text)) { target = node; break; }
          index++;
        }
      }
      if (!target || !target.getClientRects().length) return { success: false, error: 'Saboot ab saamne wale page se nahi mil raha.' };
      target.scrollIntoView({ block: 'center', behavior: 'smooth' });
      const previous = target.style.outline;
      target.style.outline = '3px solid #22d3ee';
      setTimeout(() => { target.style.outline = previous; }, 2500);
      return { success: true };
    })()`, true)
  } catch { return { success: false, error: 'Page par nishan nahi lag paya; likha hua saboot yahi dikh raha hai.' } }
})

app.whenReady().then(() => {
  // Speech needs audio only. Never grant camera access (including mixed or
  // unspecified media requests), retailer frames, or background documents.
  const permittedMedia = (contents: Electron.WebContents | null, permission: string, mediaTypes: readonly string[], isMainFrame: boolean, requestingUrl?: string) =>
    permission === 'media' && mediaTypes.length > 0 && mediaTypes.every((type) => type === 'audio') &&
    !!mainWindow && mainWindow.isFocused() && contents === mainWindow.webContents &&
    isMainFrame && requestingUrl === mainWindow.webContents.getURL()
  session.defaultSession.setPermissionCheckHandler((contents, permission, _origin, details) =>
    permittedMedia(contents, permission, details.mediaType ? [details.mediaType] : [], details.isMainFrame, details.requestingUrl))
  session.defaultSession.setPermissionRequestHandler((contents, permission, callback, details) =>
    callback(permittedMedia(contents, permission, 'mediaTypes' in details ? details.mediaTypes || [] : [], details.isMainFrame, details.requestingUrl)))
  createWindow()

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow()
    }
  })
})

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit()
  }
})
