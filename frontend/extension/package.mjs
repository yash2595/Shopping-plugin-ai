import { writeFileSync } from 'node:fs'
const manifest = {
  manifest_version: 3, name: 'Vaani — bolke kaam karne wali saathi', version: '0.3.1', minimum_chrome_version: '116',
  description: 'Izaazat ke saath bolke shopping, email, doctor, form, reminder, bill aur yatra me madad — har kadam screen par.',
  permissions: ['sidePanel', 'activeTab', 'tabs', 'tabGroups', 'scripting', 'storage', 'webNavigation'],
  host_permissions: ['http://127.0.0.1:8000/*', 'http://localhost:8000/*', 'https://vaani-ai-tddf.onrender.com/*', ...['www.amazon.in', 'amazon.in', 'www.flipkart.com', 'flipkart.com', 'www.myntra.com', 'www.ajio.com', 'www.nykaafashion.com', 'www.tatacliq.com', 'in.puma.com', 'www.nike.com', 'www.adidas.co.in', 'www.croma.com', 'www.reliancedigital.in', 'www.nykaa.com', 'www.ikea.com', 'www.bigbasket.com', 'www.crossword.in', 'www.pepperfry.com', 'www.urbanladder.com', 'hamleys.in', 'www.decathlon.in'].map((host) => `https://${host}/*`)],
  // User panel se backend pata badle to us https site ki izaazat
  // usi samay Chrome se mangi jati hai — pehle se sab khula nahi.
  optional_host_permissions: ['https://*/*'],
  background: { service_worker: 'worker.js', type: 'module' },
  side_panel: { default_path: 'extension/sidepanel.html' }, action: { default_title: 'Vaani kholo' },
  content_security_policy: { extension_pages: "script-src 'self'; object-src 'none'; base-uri 'none'" },
}
writeFileSync('dist-extension/manifest.json', JSON.stringify(manifest, null, 2))
