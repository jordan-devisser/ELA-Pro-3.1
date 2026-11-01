import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'
import { fileURLToPath, URL } from 'node:url'

// In the container this file is mounted as:
// /workspace/apps/web/vite.local.config.ts
const webRoot = fileURLToPath(new URL('./', import.meta.url))
const localHarnessRoot = fileURLToPath(
  new URL('../../dev/local/', import.meta.url),
)

export default defineConfig({
  root: webRoot,

  plugins: [react()],

  resolve: {
    alias: [
      {
        find: /^@azure\/msal-browser$/,
        replacement: `${localHarnessRoot}/msal-browser.ts`
      },
      {
        find: /^@azure\/msal-react$/,
        replacement: `${localHarnessRoot}/msal-react.tsx`
      },
    ],
  },

  // Prevent Vite from pre-bundling the real MSAL packages before aliases apply.
  optimizeDeps: {
    exclude: ['@azure/msal-browser', '@azure/msal-react'],
  },

  server: {
    host: '0.0.0.0',
    port: 5173,
    strictPort: true,

    // Polling is more reliable for HMR through Docker Desktop bind mounts.
    watch: {
      usePolling: true,
      interval: 250,
    },

    // The mock modules are intentionally outside the Vite project root.
    fs: {
      allow: [webRoot, localHarnessRoot],
    },
  },
})