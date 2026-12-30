import { createRoot } from 'react-dom/client'
import App from '../src/App'
import type { ElectronAPI } from '../src/types/electron'
import '../src/index.css'

async function rpc<T>(action: string, payload?: unknown): Promise<T> {
  const response = await chrome.runtime.sendMessage({ action, payload })
  if (!response?.ok) throw new Error(response?.error || 'Extension ka worker abhi nahi mil raha hai.')
  return response.value as T
}
const noop = () => {}
const unsubscribe = () => noop
async function boot() {
  const tabs = await chrome.tabs.query({ currentWindow: true })
  const initialTabs = tabs.filter((tab) => tab.id !== undefined && !tab.url?.startsWith(chrome.runtime.getURL(''))).map((tab) => ({ id: String(tab.id), title: tab.title || 'Browser tab', url: tab.url || '', isActive: !!tab.active }))
  if (!initialTabs.length) throw new Error('Vaani shuru karne se pehle browser me ek tab kholo.')
  await rpc('consent', false)
  let expectedSwitch: number | null = null
  const native: ElectronAPI = {
    restoreBrowserTabs: async () => {
      const current = await chrome.tabs.query({ currentWindow: true })
      const tabs = current.filter((tab) => tab.id !== undefined && !tab.url?.startsWith(chrome.runtime.getURL('')))
        .map((tab) => ({ id: String(tab.id), title: tab.title || 'Browser tab', url: tab.url || '', isActive: !!tab.active, isLoading: tab.status === 'loading', canGoBack: false, canGoForward: false }))
      const active = tabs.find((tab) => tab.isActive)
      if (!active) throw new Error('Browser ka khula tab nahi mil raha hai.')
      return { tabs, activeTabId: active.id }
    },
    getNavigationContext: () => rpc('context'), conversationNavigation: (data) => { if (data.kind === 'switch') expectedSwitch = Number(data.targetTabId); return rpc('navigation', data) },
    getAuthToken: () => rpc('getToken'), setAuthToken: (token) => rpc('setToken', token), clearAuthToken: () => rpc('clearToken'),
    requestBackend: (data) => rpc('backend', data),
    setBackendUrl: async (url) => {
      const result = await rpc<{ url: string }>('setBackendUrl', url)
      return { ok: true, url: result.url }
    },
    extractPageSnapshot: (id) => rpc('capture', id), extractSearchOffers: (id) => rpc('offers', id),
    showAnalysisEvidence: (data) => rpc('highlight', data),
    pageAction: (data) => rpc('pageAction', data),
    setAgentCursorEnabled: async (enabled) => (await rpc<{ enabled: boolean }>('agentCursor', enabled)).enabled,
    getAgentCursorEnabled: async () => (await rpc<{ enabled: boolean }>('agentCursor')).enabled,
    tabWork: (data) => rpc('tabWork', data),
    navigate: noop, goBack: noop, goForward: noop, reload: noop, createTab: noop, switchTab: noop, closeTab: noop,
    updateViewportBounds: noop, updateOrbOverlay: noop, activateOrb: noop, setOrbPointerInside: noop, setOrbSpeaking: noop, updateOrbOverlayState: noop,
    onPageUrlChange: (callback) => { const listener = (id: number, change: chrome.tabs.OnUpdatedInfo) => { if (change.url) callback({ tabId: String(id), url: change.url }) }; chrome.tabs.onUpdated.addListener(listener); return () => chrome.tabs.onUpdated.removeListener(listener) },
    onPageTitleChange: (callback) => { const listener = (id: number, change: chrome.tabs.OnUpdatedInfo) => { if (change.title) callback({ tabId: String(id), title: change.title }) }; chrome.tabs.onUpdated.addListener(listener); return () => chrome.tabs.onUpdated.removeListener(listener) },
    onPageLoading: (callback) => { const listener = (id: number, change: chrome.tabs.OnUpdatedInfo) => { if (change.status) callback({ tabId: String(id), isLoading: change.status === 'loading' }) }; chrome.tabs.onUpdated.addListener(listener); return () => chrome.tabs.onUpdated.removeListener(listener) },
    onNavigationState: unsubscribe, onNewTabRequested: unsubscribe, onOrbActivated: unsubscribe, onOrbOverlayState: unsubscribe, onOrbOverlayMode: unsubscribe, onOrbOverlaySpeaking: unsubscribe,
    demoFocusSearch: async () => { throw new Error('Page kholna hai to seedha bolke bolo, jaise "Amazon kholo".') },
    demoType: async () => { throw new Error('Form me apne aap type karna band hai — ek-ek sawaal confirm karke bharungi.') }, demoSubmitSearch: async () => { throw new Error('Form submit main nahi karti — pakki haan ke baad bhi submit aapko khud dabana hoga.') },
    demoCollectResults: async () => [], demoOpenResult: async () => { throw new Error('Check kiye hue raaste se hi page khulega, seedha bolke bolo.') },
  }
  window.electronAPI = native
  const consent = async () => { await rpc('consent', !!document.querySelector<HTMLInputElement>('input[aria-label="Shopping analysis ki izaazat"]')?.checked) }
  const originalCapture = native.extractPageSnapshot, originalOffers = native.extractSearchOffers
  native.extractPageSnapshot = async (id) => { await consent(); return originalCapture(id) }
  native.extractSearchOffers = async (id) => { await consent(); return originalOffers(id) }
  const originalPageAction = native.pageAction!
  native.pageAction = async (data) => { await consent(); return originalPageAction(data) }
  document.addEventListener('change', (event) => { if ((event.target as HTMLElement)?.matches('input[aria-label="Shopping analysis ki izaazat"]')) void consent() })
  chrome.tabs.onActivated.addListener(({ tabId }) => { if (tabId === expectedSwitch) { expectedSwitch = null; return }; window.dispatchEvent(new Event('saarthi:browser-context-changed')) })
  chrome.tabs.onRemoved.addListener(() => window.dispatchEvent(new Event('saarthi:browser-context-changed')))
  chrome.tabs.onCreated.addListener(() => window.dispatchEvent(new Event('saarthi:browser-tabs-changed')))
  createRoot(document.getElementById('root')!).render(<App initialTabs={initialTabs} />)
  // Panel band karne par asal Chrome side panel band karo; Chrome
  // purana ho to panel ke andar "Vaani kholo" wala hissa dikhta hai.
  window.addEventListener('vaani:close-side-panel', () => {
    const sidePanel = (chrome as unknown as {
      sidePanel?: { close?: (options: { windowId: number }) => Promise<void> }
    }).sidePanel
    if (!sidePanel?.close) return
    void chrome.windows.getCurrent().then((win) => {
      if (win.id !== undefined) return sidePanel.close!({ windowId: win.id })
    }).catch(() => { /* band na ho to andar wala hissa sach dikhata hai */ })
  })
}
void boot().catch((error: Error) => { document.getElementById('root')!.textContent = 'Vaani khul nahi payi: ' + error.message })
