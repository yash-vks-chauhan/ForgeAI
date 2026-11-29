import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import tailwindcss from '@tailwindcss/vite'
import vue from '@vitejs/plugin-vue'

const proxy = { '/api': 'http://127.0.0.1:8000' }
const fromHere = (path) => fileURLToPath(new URL(path, import.meta.url))

export default defineConfig({
  plugins: [vue(), tailwindcss()],
  resolve: {
    alias: [
      { find: 'cn', replacement: fromHere('./src/lib/utils.ts') },
      { find: '@/registry/new-york-v4/ui', replacement: fromHere('./src/components/ui') },
      { find: '@/registry/new-york-v4/hooks', replacement: fromHere('./src/hooks') },
      { find: '@', replacement: fromHere('./src') },
    ],
  },
  esbuild: { jsx: 'automatic' },
  build: {
    rollupOptions: {
      output: { manualChunks: { react: ['react', 'react-dom/client'], vue: ['vue'] } },
    },
  },
  server: { proxy },
  preview: { proxy },
})
