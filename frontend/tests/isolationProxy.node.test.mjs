// A0 runs on two controlled HTTP targets before launching any browser research.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createServer, request } from 'node:http'
import { isolationProxy, sameFixture } from './isolationProxy.ts'

function http(url, { method = 'GET', body, headers = {} } = {}) {
  return new Promise((accept, reject) => {
    const call = request(url, { method, headers }, (reply) => {
      let text = ''
      reply.on('data', (chunk) => { text += chunk })
      reply.on('end', () => accept({ status: reply.statusCode, text, body: JSON.parse(text) }))
    })
    call.on('error', reject)
    call.end(body ? JSON.stringify(body) : undefined)
  })
}

async function listen(handler) {
  const server = createServer(handler)
  await new Promise((accept) => server.listen(0, '127.0.0.1', accept))
  return { server, url: `http://127.0.0.1:${server.address().port}`,
    close: () => new Promise((accept) => server.close(accept)) }
}

const identity = (instance = 'instance-1') => ({
  fixture_id: 'fixture-1', instance_id: instance, storage_id: 'isolated-storage-1',
  substitutes: true, submission_contract: true, storage_isolated: true,
  network_guard: true, tracing_disabled: true, real_external_requests: 0,
  blocked_connections: 0,
  blocked_storage_attempts: 0,
})

async function controlledEnvironment() {
  let current = identity()
  let writes = 0
  let identityStatus = 200
  let switchAfterIdentity = false
  const backend = await listen((req, res) => {
    res.setHeader('Content-Type', 'application/json')
    if (req.url === '/atlas-fixture/identity') {
      res.statusCode = identityStatus
      const observed = current
      if (switchAfterIdentity) { current = identity('instance-after-check'); switchAfterIdentity = false }
      return res.end(JSON.stringify(identityStatus === 200 ? observed : { error: 'missing' }))
    }
    if (req.method === 'POST') {
      if (req.headers['x-atlas-fixture-id'] !== current.fixture_id ||
          req.headers['x-atlas-instance-id'] !== current.instance_id ||
          req.headers['x-atlas-storage-id'] !== current.storage_id) {
        res.statusCode = 409
        return res.end(JSON.stringify({ error: 'offline_fixture_identity_mismatch' }))
      }
      writes++
    }
    res.end(JSON.stringify({ accepted: true }))
  })
  let middleware
  isolationProxy(backend.url, 'private-launch-token').configureServer({
    middlewares: { use: (handler) => { middleware = handler } },
  })
  const proxy = await listen((req, res) => {
    middleware(req, res, async () => {
      const result = await http(backend.url + req.url.replace(/^\/api/, ''), {
        method: req.method, headers: req.headers,
      })
      res.writeHead(result.status, { 'Content-Type': 'application/json' })
      res.end(result.text)
    }).catch((error) => { res.statusCode = 500; res.end(JSON.stringify({ error: error.message })) })
  })
  return { backend, proxy, get current() { return current }, get writes() { return writes },
    change: (value) => { current = value }, missing: () => { identityStatus = 404 },
    restore: () => { identityStatus = 200 },
    switchAfterIdentity: () => { switchAfterIdentity = true },
    activate: (body = current) => http(proxy.url + '/__atlas-test/activate', {
      method: 'POST', body, headers: { 'x-atlas-isolation-token': 'private-launch-token' },
    }),
    post: () => http(proxy.url + '/api/atlas/threads/t/submissions/turn', { method: 'POST' }),
    close: async () => { await proxy.close(); await backend.close() },
  }
}

test('C7 direct identity 200 and proxy 404 stops before first business write', async () => {
  const f = await controlledEnvironment()
  let wrongWrites = 0
  const wrong = await listen((req, res) => { if (req.method === 'POST') wrongWrites++; res.writeHead(404); res.end(JSON.stringify({ error: 'wrong-proxy' })) })
  try {
    const direct = await http(f.backend.url + '/atlas-fixture/identity')
    const proxy = await http(wrong.url + '/api/atlas-fixture/identity')
    assert.equal(direct.status, 200)
    assert.equal(proxy.status, 404)
    assert.equal(sameFixture(direct.body, proxy.body), false)
    assert.equal((await f.post()).status, 409)
    assert.equal(f.writes, 0)
    assert.equal(wrongWrites, 0)
  } finally { await wrong.close(); await f.close() }
})

test('C8 backend barrier refuses an instance change between proxy check and actual write', async () => {
  const f = await controlledEnvironment()
  try {
    assert.equal((await f.activate()).status, 200)
    f.switchAfterIdentity()
    assert.equal((await f.post()).status, 409)
    assert.equal(f.writes, 0)
  } finally { await f.close() }
})

test('C7 wrong identity, storage, substitutes and unknown launch token all refuse writes', async () => {
  const f = await controlledEnvironment()
  try {
    for (const change of [
      { fixture_id: 'other-fixture' }, { instance_id: 'other-instance' },
      { storage_id: 'other-storage' }, { storage_isolated: false },
      { substitutes: false }, { network_guard: false }, { tracing_disabled: false },
      { real_external_requests: 1 },
      { blocked_connections: 1 },
      { blocked_storage_attempts: 1 },
    ]) {
      assert.equal((await f.activate({ ...identity(), ...change })).status, 409)
      assert.equal((await f.post()).status, 409)
    }
    assert.equal((await http(f.proxy.url + '/__atlas-test/activate', { method: 'POST', body: identity() })).status, 409)
    assert.equal(f.writes, 0)
  } finally { await f.close() }
})

test('C8 route/instance switch after activation closes the path until explicit takeover', async () => {
  const f = await controlledEnvironment()
  try {
    assert.equal((await f.activate()).status, 200)
    f.change(identity('restarted-instance'))
    assert.equal((await f.post()).status, 409)
    assert.equal(f.writes, 0)
    assert.equal((await f.activate()).status, 200)
    assert.equal((await f.post()).status, 200)
    assert.equal(f.writes, 1)
    f.change({ ...identity('restarted-instance'), fixture_id: 'other-case' })
    assert.equal((await f.post()).status, 409)
    assert.equal(f.writes, 1)
  } finally { await f.close() }
})

test('C7 missing identity after a successful handshake never falls back to normal target', async () => {
  const f = await controlledEnvironment()
  try {
    assert.equal((await f.activate()).status, 200)
    f.missing()
    assert.equal((await f.post()).status, 409)
    assert.equal(f.writes, 0)
  } finally { await f.close() }
})

test('C10 temporary identity failure refuses the request then rechecks the same instance', async () => {
  const f = await controlledEnvironment()
  try {
    assert.equal((await f.activate()).status, 200)
    f.missing()
    assert.equal((await f.post()).status, 409)
    assert.equal(f.writes, 0)
    f.restore()
    assert.equal((await f.post()).status, 200)
    assert.equal(f.writes, 1)
    f.missing()
    assert.equal((await f.post()).status, 409)
    f.change(identity('different-instance'))
    f.restore()
    assert.equal((await f.post()).status, 409)
    assert.equal(f.writes, 1)
    f.change(identity())
    assert.equal((await f.post()).status, 409)
    assert.equal((await f.activate()).status, 200)
    assert.equal((await f.post()).status, 200)
    assert.equal(f.writes, 2)
  } finally { await f.close() }
})

test('C10 one explicit isolated instance receives expected writes', async () => {
  const f = await controlledEnvironment()
  try {
    assert.equal((await f.activate()).status, 200)
    const direct = await http(f.backend.url + '/atlas-fixture/identity')
    const proxy = await http(f.proxy.url + '/api/atlas-fixture/identity')
    assert.equal(sameFixture(direct.body, proxy.body), true)
    assert.equal((await f.post()).status, 200)
    assert.equal(f.writes, 1)
  } finally { await f.close() }
})

test('C9 browser proxy requests cannot turn the controlled Vite service into an outbound proxy', async () => {
  const f = await controlledEnvironment()
  try {
    const result = await http(f.proxy.url + '/unused', { headers: { host: 'external.invalid' } })
    assert.equal(result.status, 200)
    // A full absolute URL is how an HTTP proxy is asked to reach another host.
    const refused = await new Promise((accept, reject) => {
      const call = request(f.proxy.url, { method: 'GET', path: 'http://external.invalid/business' }, (reply) => {
        reply.resume(); reply.on('end', () => accept(reply.statusCode))
      })
      call.on('error', reject); call.end()
    })
    assert.equal(refused, 409)
    assert.equal(f.writes, 0)
  } finally { await f.close() }
})
