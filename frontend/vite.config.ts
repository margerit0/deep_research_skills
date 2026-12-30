import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import { resolve } from 'node:path'
import { isolationProxy } from './tests/isolationProxy'

export default defineConfig(({ mode }) => {
  const isolated = process.env.ATLAS_SUBMISSION_API === '1'
  const env = isolated ? process.env : { ...loadEnv(mode, process.cwd(), 'ATLAS_'), ...process.env }
  const target = env.ATLAS_BACKEND_URL || 'http://127.0.0.1:2024'
  if (isolated && (!env.ATLAS_BACKEND_URL || !env.ATLAS_ISOLATION_TOKEN)) {
    throw new Error('Native acceptance requires an explicit backend and isolation token')
  }
  const proxy = {
    '/api': {
      target,
      changeOrigin: true,
      rewrite: (path: string) => path.replace(/^\/api/, ''),
    },
  }
  return {
    envDir: isolated ? false : undefined,
    plugins: [react(), ...(isolated ? [isolationProxy(target, env.ATLAS_ISOLATION_TOKEN!)] : [])],
    build:
      mode === 'workflow-m0'
        ? {
            outDir: 'dist/workflow-m0',
            rollupOptions: { input: resolve(import.meta.dirname, 'm0/workflow.html') },
          }
        : undefined,
    server: { proxy, watch: { ignored: ['**/test-results/**', '**/playwright-report/**'] } },
    preview: { proxy },
  }
})
