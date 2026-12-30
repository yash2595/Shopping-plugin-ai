import React, { useLayoutEffect, useRef } from 'react'
import { Compass } from 'lucide-react'

interface BrowserViewportProps {
  currentUrl: string
  activeTabTitle: string
  layoutVersion: boolean
  searchQuery?: string
  onSearch?: (query: string) => void
}

/**
 * Beech wala hissa.
 * Desktop app me yahan asal website khulti hai (Electron WebContentsView).
 * Web preview me asal website nahi khul sakti, isliye yahan nakli Google
 * page ya nakli search result kabhi nahi dikhaya jata — saaf Hinglish me
 * bataya jata hai ki Vaani kya hai, kya kar sakti hai, aur asal kaam
 * kahan hoga.
 */
export const BrowserViewport: React.FC<BrowserViewportProps> = ({
  currentUrl,
  activeTabTitle,
  layoutVersion,
  searchQuery = '',
  onSearch: _onSearch,
}) => {
  const viewportRef = useRef<HTMLDivElement>(null)
  const isElectron = typeof window !== 'undefined' && Boolean(window.electronAPI)

  // Dynamically sync WebContentsView bounds with this React viewport area
  useLayoutEffect(() => {
    if (!isElectron || !viewportRef.current) return

    const updateBounds = () => {
      if (!viewportRef.current || !window.electronAPI) return
      const rect = viewportRef.current.getBoundingClientRect()
      if (rect.width > 0 && rect.height > 0) {
        window.electronAPI.updateViewportBounds({
          x: rect.x,
          y: rect.y,
          width: rect.width,
          height: rect.height,
        })
      }
    }

    updateBounds()
    const rafId = requestAnimationFrame(updateBounds)
    const timerId = window.setTimeout(updateBounds, 100)

    const observer = new ResizeObserver(() => {
      updateBounds()
    })
    observer.observe(viewportRef.current)
    // The side panel changes the width of this element's flex parent. Observe
    // both boxes so the native view follows that layout change immediately.
    if (viewportRef.current.parentElement) {
      observer.observe(viewportRef.current.parentElement)
    }
    window.addEventListener('resize', updateBounds)

    return () => {
      cancelAnimationFrame(rafId)
      window.clearTimeout(timerId)
      observer.disconnect()
      window.removeEventListener('resize', updateBounds)
    }
  }, [isElectron, layoutVersion])

  // Real Electron WebContentsView mount container
  if (isElectron) {
    return (
      <div
        ref={viewportRef}
        id="real-browser-viewport-mount"
        className="flex-1 h-full w-full bg-white relative overflow-hidden"
      />
    )
  }

  // Web preview: imaandaar khaali haalat, nakli page bilkul nahi.
  const features = [
    ['Shopping', 'Bolke product dhoondho, daam aur reviews ki salah lo — “10,000 ke andar ghadi dilwao”.'],
    ['Email draft', 'Bolke email likhwao, bhejne se pehle do baar pakki haan li jati hai.'],
    ['Doctor / hospital', 'Dikkat batao, sahi type ke doctor ke options screen par dikhenge.'],
    ['Form bharna', 'Form ke sawaal ek-ek karke poochhe jate hain, haan kahein tabhi page par bharti hai.'],
    ['Yaad aur bill', 'Reminder aur bill/recharge ki due tareekh yaad rakhti hai — paisa yahan se nahi jata.'],
    ['Yatra', 'Train/flight/hotel ke plan aur tulna — asli booking yahan nahi hoti.'],
  ] as const

  return (
    <div className="flex-1 h-full overflow-y-auto bg-neutral-950 text-neutral-200 flex flex-col select-text font-sans antialiased">
      <main className="mx-auto w-full max-w-2xl px-6 py-10 space-y-6">
        <div className="space-y-2">
          <div className="flex items-center gap-2 text-cyan-300">
            <Compass className="h-6 w-6" aria-hidden />
            <h1 className="text-2xl font-semibold text-white">Vaani, aapki dost jaisi saathi</h1>
          </div>
          <p className="text-sm leading-relaxed text-neutral-300">
            Bolke ya type karke kaam karwao. Vaani pehle sunti hai, phir jo samjha wo
            screen par dikhati hai, kaam karti hai, aur ho jaye to check karke batati hai.
            Kuch chhupa nahi rehta.
          </p>
          <p className="rounded-lg border border-amber-800 bg-amber-950/30 p-3 text-sm leading-relaxed text-amber-100">
            Ye web preview hai — yahan asal website nahi khulti, isliye nakli page ya
            nakli search result nahi dikhaya jayega. Asal website desktop app ya Chrome
            extension me khulti hai. Vaani se baat daayein wale panel se yahin ho sakti hai.
          </p>
          {searchQuery && (
            <p role="status" className="text-sm text-cyan-200">
              Aapne ye manga tha: “{searchQuery}” — asal results yahan nahi dikhenge,
              desktop app ya extension me khulenge.
            </p>
          )}
          {currentUrl && (
            <p className="break-all text-xs text-neutral-400">
              Abhi wala tab: {activeTabTitle || 'Bina naam ka tab'} · {currentUrl}
            </p>
          )}
        </div>

        <section aria-label="Vaani kya-kya kar sakti hai" className="space-y-2">
          <h2 className="text-sm font-semibold text-white">Vaani kya-kya kar sakti hai</h2>
          <ul className="grid gap-2 sm:grid-cols-2">
            {features.map(([title, detail]) => (
              <li key={title} className="rounded-xl border border-neutral-800 bg-neutral-900/70 p-3">
                <p className="text-sm font-semibold text-cyan-200">{title}</p>
                <p className="mt-1 text-xs leading-relaxed text-neutral-300">{detail}</p>
              </li>
            ))}
          </ul>
        </section>

        <p className="text-xs leading-relaxed text-neutral-400">
          Paise wala kaam — kharid, payment, asli booking — Vaani khud nahi karti.
          Jahan pakki haan chahiye, wahan pehle poochhti hai. Jo cheez pakki nahi,
          use pakka bolkar nahi dikhata.
        </p>
      </main>
    </div>
  )
}
