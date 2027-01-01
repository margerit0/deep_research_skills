import { defineConfig, loadEnv, type Plugin } from 'vite'
import { readFileSync } from 'node:fs'
import { createHash } from 'node:crypto'
import react from '@vitejs/plugin-react'
import { resolve } from 'node:path'
import { isolationProxy } from './tests/isolationProxy'

function comparisonBuild(): Plugin {
  const root = resolve(import.meta.dirname, '..')
  const manifest = readFileSync(resolve(root, 'src/deep_research/tool_calls_live_build.json'))
  const hash = createHash('sha256').update(manifest)
  for (const name of JSON.parse(manifest.toString()).files) {
    hash.update(name + '\0')
    hash.update(readFileSync(resolve(root, name)))
  }
  const value = { version: 1, build: hash.digest('hex'),
    root: createHash('sha256').update(root.replaceAll('\\', '/').toLowerCase()).digest('hex') }
  return { name: 'comparison-live-build', configureServer(server) {
    server.middlewares.use('/atlas-build', (_request, response) => {
      response.setHeader('Content-Type', 'application/json')
      response.setHeader('Cache-Control', 'no-store')
      response.end(JSON.stringify(value))
    })
  } }
}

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
    plugins: [react(), ...(isolated ? [isolationProxy(target, env.ATLAS_ISOLATION_TOKEN!)] : []),
      ...(env.ATLAS_DEEPSEEK_COMPARISON_LIVE === '1' ? [comparisonBuild()] : [])],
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
