import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { defineConfig } from 'vite'
import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const projectRoot = fileURLToPath(new URL('.', import.meta.url))

// https://vite.dev/config/
export default defineConfig(({ mode }) => ({
  base: './',
  plugins: [
    react(),
    tailwindcss(),
  ],
  server: {
    port: 7319,
    strictPort: true,
    watch: {
      ignored: ['**/.electron-runtime/**'],
    },
  },
  build: {
    outDir: mode === 'extension' ? 'dist-extension' : 'dist',
    rollupOptions: {
      input: (mode === 'extension' ? { sidepanel: resolve(projectRoot, 'extension/sidepanel.html') } : {
        main: resolve(projectRoot, 'index.html'),
        orbOverlay: resolve(projectRoot, 'orb-overlay.html'),
      }) as Record<string, string>,
    },
  },
}))
