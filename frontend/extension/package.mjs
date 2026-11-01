import { writeFileSync } from 'node:fs'
const manifest = {
  manifest_version: 3, name: 'Saarthi Shopping Copilot', version: '0.1.1', minimum_chrome_version: '116',
  description: 'Consent-based shopping conversation and guarded browser navigation.',
  permissions: ['sidePanel', 'activeTab', 'tabs', 'scripting', 'storage', 'webNavigation'],
  host_permissions: ['http://127.0.0.1:8000/*', 'https://www.amazon.in/*', 'https://amazon.in/*', 'https://www.flipkart.com/*', 'https://flipkart.com/*'],
  background: { service_worker: 'worker.js', type: 'module' },
  side_panel: { default_path: 'extension/sidepanel.html' }, action: { default_title: 'Open Saarthi' },
  content_security_policy: { extension_pages: "script-src 'self'; object-src 'none'; base-uri 'none'" },
}
writeFileSync('dist-extension/manifest.json', JSON.stringify(manifest, null, 2))
