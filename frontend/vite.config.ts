import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// The dev proxy attaches no API key, exactly like the production nginx: the services decide who the
// caller is. Studio's origin (http://localhost:3000) is passed through so they can verify it.
export default defineConfig({
  plugins: [react()],
  appType: 'spa',
  server: {
    port: 3000,
    proxy: {
      '/api': { target: 'http://localhost:5085', changeOrigin: true, ws: true },
      '/hubs': { target: 'http://localhost:5085', changeOrigin: true, ws: true },
      '/context-api': {
        target: 'http://localhost:8090',
        changeOrigin: true,
        rewrite: (p) => p.replace(/^\/context-api/, ''),
      },
      '/health': { target: 'http://localhost:5085', changeOrigin: true },
    },
  },
});
