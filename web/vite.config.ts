import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    proxy: {
      '/stream.mjpg': 'http://192.168.0.215:8088',
      '/status': 'http://192.168.0.215:8088',
      '/settings': 'http://192.168.0.215:8088',
      '/come': 'http://192.168.0.215:8088',
      '/cmd': 'http://192.168.0.215:8088',
      '/sound': 'http://192.168.0.215:8088',
      '/ws': {
        target: 'ws://192.168.0.215:8088',
        ws: true,
      },
    },
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    assetsDir: 'assets',
  },
})
