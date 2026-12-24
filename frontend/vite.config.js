import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

// Where the backend listens, and whether it uses HTTPS, as set in backend/.env
const backend = loadEnv('', '../backend', ['PORT', 'SSL_CERTFILE'])

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: `${backend.SSL_CERTFILE ? 'https' : 'http'}://127.0.0.1:${backend.PORT || 8000}`,
        changeOrigin: true,
        secure: false,
      },
    },
  },
})
