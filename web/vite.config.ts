import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Where the FastAPI backend listens in development (`uvicorn app.main:app`).
const API = process.env.PARTFLOW_API ?? 'http://127.0.0.1:8000'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      // The browser calls /api/orders, the dev server calls http://127.0.0.1:8000/orders.
      '/api': { target: API, rewrite: (path) => path.replace(/^\/api/, '') },
    },
  },
})
