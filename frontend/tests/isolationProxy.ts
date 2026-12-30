/** A fixed local proxy with an instance barrier for native offline acceptance. */
import { request as httpRequest } from 'node:http'
import type { IncomingMessage, ServerResponse } from 'node:http'
import type { Plugin } from 'vite'

export const offlineBrowserArgs = [
  '--disable-background-networking', '--disable-component-update',
  '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',
]

export const offlineBrowserLaunchArgs = (port: number) => [
  ...offlineBrowserArgs,
  // Our Vite service rejects CONNECT and absolute proxy requests. All normal
  // local page traffic bypasses it; background traffic has no outbound route.
  `--proxy-server=http://127.0.0.1:${port}`,
  '--proxy-bypass-list=127.0.0.1;localhost',
]

export interface FixtureIdentity {
  fixture_id: string
  instance_id: string
  storage_id: string
  substitutes: boolean
  submission_contract: boolean
  storage_isolated: boolean
  network_guard: boolean
  tracing_disabled: boolean
  real_external_requests: number
  blocked_connections: number
  blocked_storage_attempts: number
  calls?: Record<string, number>
}

export function validFixtureIdentity(value: unknown): value is FixtureIdentity {
  if (!value || typeof value !== 'object') return false
  const body = value as FixtureIdentity
  return ['fixture_id', 'instance_id', 'storage_id'].every((key) =>
    typeof (body as unknown as Record<string, unknown>)[key] === 'string' &&
    Boolean((body as unknown as Record<string, unknown>)[key]),
  ) && body.substitutes === true && body.submission_contract === true &&
    body.storage_isolated === true && body.network_guard === true &&
    body.tracing_disabled === true && body.real_external_requests === 0 && body.blocked_connections === 0 &&
    body.blocked_storage_attempts === 0
}

export function sameFixture(left: FixtureIdentity, right: FixtureIdentity) {
  return validFixtureIdentity(left) && validFixtureIdentity(right) &&
    left.fixture_id === right.fixture_id && left.instance_id === right.instance_id &&
    left.storage_id === right.storage_id
}

function localTarget(value: string) {
  const target = new URL(value)
  if (target.protocol !== 'http:' || target.hostname !== '127.0.0.1' ||
      target.username || target.password || target.pathname !== '/') {
    throw new Error('Native isolation requires one explicit 127.0.0.1 HTTP backend')
  }
  return target
}

export async function readFixtureIdentity(value: string): Promise<FixtureIdentity> {
  const target = localTarget(value)
  return new Promise((accept, reject) => {
    const call = httpRequest(new URL('/atlas-fixture/identity', target), { method: 'GET' }, (reply) => {
      let text = ''
      reply.setEncoding('utf8')
      reply.on('data', (chunk: string) => { text += chunk })
      reply.on('end', () => {
        try {
          const body: unknown = JSON.parse(text)
          if (reply.statusCode !== 200 || !validFixtureIdentity(body)) {
            reject(new Error('offline_fixture_identity_unavailable'))
          } else accept(body)
        } catch { reject(new Error('offline_fixture_identity_unavailable')) }
      })
    })
    call.setTimeout(2000, () => call.destroy(new Error('offline_fixture_identity_timeout')))
    call.on('error', reject)
    call.end()
  })
}

function fail(reply: ServerResponse, reason: string) {
  reply.writeHead(409, { 'Content-Type': 'application/json' })
  reply.end(JSON.stringify({ error: reason }))
}

export function isolationProxy(targetUrl: string, token: string): Plugin {
  localTarget(targetUrl)
  let active: FixtureIdentity | undefined
  return {
    name: 'atlas-offline-instance-barrier',
    configureServer(server) {
      server.httpServer?.on('connect', (_request, socket) => socket.destroy())
      server.middlewares.use(async (request: IncomingMessage, reply: ServerResponse, next) => {
        if (/^https?:\/\//.test(request.url ?? '')) return fail(reply, 'offline_proxy_target_blocked')
        if (request.url === '/__atlas-test/activate') {
          if (request.method !== 'POST' || request.headers['x-atlas-isolation-token'] !== token) {
            return fail(reply, 'offline_fixture_activation_rejected')
          }
          let text = ''
          for await (const chunk of request) text += chunk.toString()
          try {
            const expected: unknown = JSON.parse(text)
            const live = await readFixtureIdentity(targetUrl)
            if (!validFixtureIdentity(expected) || !sameFixture(live, expected)) {
              active = undefined
              return fail(reply, 'offline_fixture_identity_mismatch')
            }
            active = live
            reply.writeHead(200, { 'Content-Type': 'application/json' })
            reply.end(JSON.stringify({ activated: true, fixture_id: live.fixture_id, instance_id: live.instance_id }))
          } catch { active = undefined; fail(reply, 'offline_fixture_identity_unavailable') }
          return
        }
        if (!request.url?.startsWith('/api/')) return next()
        // Identity is intentionally readable before activation. Every other
        // API route requires a current handshake, including read-side refresh.
        if (request.url === '/api/atlas-fixture/identity' && request.method === 'GET') return next()
        try {
          const live = await readFixtureIdentity(targetUrl)
          if (!active || !sameFixture(live, active)) {
            active = undefined
            return fail(reply, 'offline_fixture_identity_mismatch')
          }
          request.headers['x-atlas-fixture-id'] = active.fixture_id
          request.headers['x-atlas-instance-id'] = active.instance_id
          request.headers['x-atlas-storage-id'] = active.storage_id
          next()
        } catch {
          // Refuse this request while identity cannot be checked. A temporary
          // busy/unreachable backend does not change the expected instance;
          // every later request must still verify that exact identity. Only a
          // confirmed mismatch above revokes the handshake.
          fail(reply, 'offline_fixture_identity_unavailable')
        }
      })
    },
  }
}
