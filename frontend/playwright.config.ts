import { defineConfig } from '@playwright/test'
import { randomUUID } from 'node:crypto'
import { offlineBrowserLaunchArgs } from './tests/isolationProxy'

const native = process.env.ATLAS_SUBMISSION_API === '1'
const port = Number(process.env.ATLAS_TEST_PORT ?? (native ? 5177 : 5173))
if (native) {
  const backendPort = Number(process.env.ATLAS_SUBMISSION_PORT ?? 2027)
  const backend = `http://127.0.0.1:${backendPort}`
  if (process.env.ATLAS_BACKEND_URL && process.env.ATLAS_BACKEND_URL !== backend) {
    throw new Error('ATLAS_BACKEND_URL must match ATLAS_SUBMISSION_PORT for isolated acceptance')
  }
  process.env.ATLAS_TEST_PORT = String(port)
  process.env.ATLAS_SUBMISSION_PORT = String(backendPort)
  process.env.ATLAS_BACKEND_URL = backend
  process.env.ATLAS_ISOLATION_TOKEN ||= randomUUID()
  for (const key of Object.keys(process.env)) {
    if (/^(HTTP_PROXY|HTTPS_PROXY|ALL_PROXY|NO_PROXY)$/i.test(key)) delete process.env[key]
  }
} else if (!process.env.ATLAS_BACKEND_URL) {
  // Mock-only browser tests never fall back to a developer's 2024 server.
  process.env.ATLAS_BACKEND_URL = 'http://127.0.0.1:1'
}

export default defineConfig({
  testDir: './tests',
  fullyParallel: !native,
  workers: native ? 1 : 2,
  reporter: [['list'], ['html', { open: 'never' }]],
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    viewport: { width: 1024, height: 962 },
    colorScheme: 'light',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    launchOptions: {
      channel: 'chrome',
      args: native ? offlineBrowserLaunchArgs(port) : [],
    },
  },
  // A TCP health check avoids HTTP proxy settings affecting the local server probe.
  webServer: {
    command: `npm run dev -- --port ${port} --strictPort`,
    port,
    reuseExistingServer: false,
  },
})
