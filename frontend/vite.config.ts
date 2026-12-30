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
      // Chunk split: vendor (react) alag, bhaari panel lazy —
      // pehle ek hi 559kB chunk par >500kB warning aati thi.
      output: {
        manualChunks: (id: string) => {
          if (/node_modules\/(react|react-dom|scheduler)\//.test(id)) return 'vendor-react'
          if (/node_modules\/lucide-react\//.test(id)) return 'vendor-icons'
          return undefined
        },
      },
      input: (mode === 'extension' ? { sidepanel: resolve(projectRoot, 'extension/sidepanel.html') } : {
        main: resolve(projectRoot, 'index.html'),
        orbOverlay: resolve(projectRoot, 'orb-overlay.html'),
      }) as Record<string, string>,
    },
  },
}))
