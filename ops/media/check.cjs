#!/usr/bin/env bun
'use strict'

// Validate deployment packaging in both core and AI modes without starting
// containers. Never prints rendered Compose configs or fixture secret values.
const { execFileSync } = require('node:child_process')
const { mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { randomBytes } = require('node:crypto')

const root = path.resolve(__dirname, '..', '..')
const temp = mkdtempSync(path.join(os.tmpdir(), '9drive-media-check-'))

function fail(message) {
  process.stderr.write(`media packaging check failed: ${message}\n`)
  process.exitCode = 1
  throw new Error(message)
}

function composeJson(args, envFile) {
  let output
  // Exercise fixture defaults, not deployment overrides from the caller's shell.
  const env = { PATH: process.env.PATH, HOME: process.env.HOME, DOCKER_HOST: "unix:///nonexistent/9drive-check.sock", ...args.env }
  try {
    output = execFileSync('docker', [
      'compose', '--project-directory', args.projectDir, '--env-file', envFile,
      ...args.files.flatMap(file => ['-f', path.join(args.projectDir, file)]),
      'config', '--format', 'json',
    ], {
      env,
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'pipe'],
      maxBuffer: 16 * 1024 * 1024,
    })
  } catch {
    fail(`${args.label} compose config is invalid`)
  }
  try {
    return JSON.parse(output)
  } catch {
    fail(`${args.label} compose config was not JSON`)
  }
}

function checkVolume(service, source, target, readOnly, label) {
  const volumes = service.volumes ?? []
  const entry = volumes.find(item => typeof item === 'object' && item.source === source && item.target === target)
  if (!entry) fail(`${label} does not mount ${source} at ${target}`)
  if (readOnly !== undefined && Boolean(entry.read_only) !== readOnly) {
    fail(`${label} has wrong read-only mode for ${source}`)
  }
}

const coordinators = ['rendition-image-worker', 'rendition-video-worker', 'transfer-coordinator']
const executors = ['media-worker', 'compression-worker', 'processing-worker', 'transfer-worker']

function checkRenderer(worker, label) {
  if (!worker?.read_only || worker.user !== '10001:10001' || !worker.cap_drop?.includes('ALL') ||
      !worker.security_opt?.includes('no-new-privileges:true') || !worker.cpus || !worker.mem_limit ||
      !(worker.pids_limit || worker.deploy?.resources?.limits?.pids) || worker.ports?.length) {
    fail(`${label} needs a bounded, read-only, non-root worker`)
  }
  if (Object.keys(worker.environment ?? {}).some(key => /^(DATABASE_URL|MYSQL_|JWT_|TOKEN_ENCRYPTION_KEY|AWS_)/.test(key))) {
    fail(`${label} must not have database, application or storage credentials`)
  }
}

function validateConfig(config, label, { e2e, thumbnailSwitches }) {
  const { services } = config
  const { backend } = services
  const coordinator = services['transfer-coordinator']
  for (const svc of [backend, coordinator]) {
    if (!svc?.environment?.TRUSTED_COMPRESSION_WORKER_ID ||
        !svc.environment.TRANSFER_REMOTE_WORKER_ID ||
        svc.environment.TRANSFER_REMOTE_TASKS !== 'image.transfer,video.transfer') {
      fail(`${label} is missing the direct worker pins`)
    }
  }
  if (coordinator.ports?.length || !coordinator.entrypoint?.join(' ').includes('transfer-direct-coordinator.ts')) {
    fail(`${label} must keep the coordinator private`)
  }
  if (e2e) {
    if (!config.networks.default?.internal || !services['worker-seed']) fail(`${label} must be an isolated fixture`)
    for (const name of executors) checkRenderer(services[name], name)
    if (services['second-seed']) {
      for (const name of ['processing', 'thumbnail', 'transfer']) {
        const svc = services[`second-${name}`]
        checkRenderer(svc, name)
        checkVolume(svc, `second_${name}`, '/token', true, label)
      }
      if (!services['second-processing'].environment.WORKER_TASKS.includes('ai.preview') ||
          services['second-coordinator'].environment.TRANSFER_REMOTE_WORKER_ID === coordinator.environment.TRANSFER_REMOTE_WORKER_ID) {
        fail('second owner requires separate pins and AI preview dispatch')
      }
    }
  } else {
    if (backend.environment.WORKER_MODE !== 'external-only' || executors.some(name => name in services) ||
        Object.values(services).some(svc => svc.build?.dockerfile?.includes('workers/Dockerfile'))) {
      fail(`${label} must not run local media executors`)
    }
    if (!coordinator.read_only || coordinator.network_mode !== 'host' ||
        !coordinator.environment.DATABASE_URL.includes('?socket=/var/run/mysqld/mysqld.sock')) {
      fail(`${label} must use the loopback TLS coordinator and MySQL socket`)
    }
    checkVolume(services.mysql, 'mysql_socket', '/var/run/mysqld', false, label)
    checkVolume(coordinator, 'mysql_socket', '/var/run/mysqld', true, label)
    if (!coordinator.volumes.some(v => v.target === '/coordinator' && v.read_only && v.type === 'bind' && !v.bind?.create_host_path)) {
      fail(`${label} requires a protected TLS directory`)
    }
    for (const name of ['backend', ...coordinators]) {
      const svc = services[name]
      if (svc?.secrets?.length || Object.keys(svc?.environment ?? {}).some(key => /WORKER_TOKEN|SCRATCH_BYTES|RENDERER/.test(key))) {
        fail(`${label} cannot contain worker tokens or renderer settings`)
      }
    }
  }
  if (thumbnailSwitches) {
    const reuse = services.frontend.build?.args?.VITE_THUMBNAIL_REUSE
    if (reuse === undefined) fail(`${label} frontend build is missing VITE_THUMBNAIL_REUSE`)
    if (String(reuse) !== String(thumbnailSwitches.reuse)) {
      fail(`${label} VITE_THUMBNAIL_REUSE does not match the expected build option`)
    }
  }
}

function runSourceChecks() {
  const dockerfile = readFileSync(path.join(root, '9drive/frontend/Dockerfile'), 'utf8')
  if (!/^\s*ARG\s+VITE_THUMBNAIL_REUSE=true\s*$/m.test(dockerfile) ||
      !/^\s*ENV\s+VITE_THUMBNAIL_REUSE=\$VITE_THUMBNAIL_REUSE\s*$/m.test(dockerfile)) {
    fail('frontend Dockerfile does not pass VITE_THUMBNAIL_REUSE to the build')
  }

  for (const rel of ['.env.example', '9drive/.env.docker.example']) {
    const text = readFileSync(path.join(root, rel), 'utf8')
    if (!/^VITE_THUMBNAIL_REUSE=true$/m.test(text)) {
      fail(`${rel} is missing default-on thumbnail reuse`)
    }
  }

  for (const rel of ['9drive/frontend/nginx.conf', 'nginx/9drive.conf.example', 'ops/colab/nginx-worker.conf.example']) {
    const text = readFileSync(path.join(root, rel), 'utf8').replace(/#[^\n]*/g, '')
    const limits = [...text.matchAll(/\bclient_max_body_size\s+([^;]+);/g)]
    if (limits.length !== 1 || limits[0][1] !== '1m') fail(`${rel} must use one metadata limit`)
    if (/\bproxy_store\b/.test(text) || /\bproxy_cache_path\b/.test(text)) {
      fail(`${rel} must not configure shared proxy caching`)
    }
    const cacheDirectives = [...text.matchAll(/\bproxy_cache(?:_[a-z_]+)?\s+([^;]+);/g)]
    if (!cacheDirectives.some(match => match[0].startsWith('proxy_cache ') && match[1].trim() === 'off')) {
      fail(`${rel} must explicitly disable proxy caching`)
    }
    if (cacheDirectives.some(match => !(match[0].startsWith('proxy_cache ') && match[1].trim() === 'off'))) {
      fail(`${rel} enables or configures proxy caching`)
    }
  }

  const pwa = readFileSync(path.join(root, '9drive/frontend/vite.config.ts'), 'utf8')
  if (!/\bruntimeCaching\s*:\s*\[\s*\]/.test(pwa)) {
    fail('PWA config must keep runtimeCaching empty')
  }
  if (/\bruntimeCaching\s*:\s*\[(?!\s*\])/.test(pwa)) {
    fail('PWA config must not add runtime caching')
  }
  const denylistStart = pwa.indexOf('navigateFallbackDenylist')
  const denylistEnd = denylistStart >= 0 ? pwa.indexOf(']', denylistStart) : -1
  if (denylistStart < 0 || denylistEnd < 0) fail('PWA config is missing navigateFallbackDenylist')
  const denylist = pwa.slice(denylistStart, denylistEnd)
  for (const prefix of ['api', 'files', 'public', 'worker']) {
    if (!denylist.includes(prefix)) fail(`PWA navigation fallback does not exclude ${prefix}`)
  }
  if (!/\binjectRegister\s*:\s*false\b/.test(pwa)) {
    fail('PWA must register manually so update checks bypass the HTTP cache')
  }
  const mainTsx = readFileSync(path.join(root, '9drive/frontend/src/main.tsx'), 'utf8')
  if (!mainTsx.includes('registerServiceWorker')) {
    fail('frontend must register the service worker with periodic update checks')
  }
  const frontNginx = readFileSync(path.join(root, '9drive/frontend/nginx.conf'), 'utf8')
  if (!/location\s*=\s*\/sw\.js\s*\{[^}]*add_header\s+Cache-Control\s+"no-cache"/.test(frontNginx)) {
    fail('frontend nginx must serve /sw.js with Cache-Control no-cache')
  }
  if (!/location\s*=\s*\/index\.html\s*\{[^}]*add_header\s+Cache-Control\s+"no-cache"/.test(frontNginx)) {
    fail('frontend nginx must serve index.html with Cache-Control no-cache')
  }
  if (!/location\s+\/assets\/\s*\{[^}]*add_header\s+Cache-Control[^;]*immutable/.test(frontNginx)) {
    fail('frontend nginx must cache hashed /assets/ as immutable')
  }
}

try {
  mkdirSync(temp, { recursive: true })
  const envFile = path.join(temp, 'fixture.env')
  writeFileSync(envFile, [
    'TRUSTED_COMPRESSION_WORKER_ID=fixture-compression',
    'TRANSFER_REMOTE_WORKER_ID=fixture-processing',
    ...['THUMBNAIL','PROCESSING','TRANSFER'].map(name => `SECOND_${name}_ID=${randomBytes(16).toString('hex')}`),
    ...['THUMBNAIL','COMPRESSION','PROCESSING','TRANSFER'].map(name => `FIXTURE_${name}_ID=${randomBytes(16).toString('hex')}`),
    `MYSQL_ROOT_PASSWORD=${randomBytes(16).toString('hex')}`,
    `MYSQL_PASSWORD=${randomBytes(16).toString('hex')}`,
    `JWT_ACCESS_SECRET=${randomBytes(32).toString('hex')}`,
    `TOKEN_ENCRYPTION_KEY=${randomBytes(32).toString('hex')}`,
  ].join('\n') + '\n', { mode: 0o600 })

  const appDir = path.join(root, '9drive')
  const switchCases = [
    { label: 'AI=false defaults', env: { AI_ENABLED: 'false' }, reuse: 'true' },
    { label: 'AI=true defaults', env: { AI_ENABLED: 'true' }, reuse: 'true' },
    { label: 'client reuse off', env: { AI_ENABLED: 'false', VITE_THUMBNAIL_REUSE: 'false' }, reuse: 'false' },
    { label: 'client reuse off with AI', env: { AI_ENABLED: 'true', VITE_THUMBNAIL_REUSE: 'false' }, reuse: 'false' },
  ]
  const e2eDir = path.join(appDir, 'e2e')
  for (const [variant, projectDir, files] of [
    ['root', root, ['docker-compose.yml']],
    ['standalone', appDir, ['docker-compose.yml']],
    ['e2e core', e2eDir, ['compose.yaml']],
    ['e2e AI', e2eDir, ['compose.yaml', 'compose.ai.yaml']],
    ['e2e media', e2eDir, ['compose.yaml', 'compose.media.yaml']],
    ['e2e vector', e2eDir, ['compose.yaml', 'compose.ai.yaml', 'compose.vector.yaml']],
    ['e2e people', e2eDir, ['compose.yaml', 'compose.ai.yaml', 'compose.vector.yaml', 'compose.people.yaml']],
  ]) {
    for (const testCase of switchCases) {
      const label = `${variant} ${testCase.label}`
      const config = composeJson({ label, projectDir, files, env: testCase.env }, envFile)
      validateConfig(config, label, {
        e2e: projectDir === e2eDir,
        thumbnailSwitches: { reuse: testCase.reuse },
      })
      if (projectDir === e2eDir) continue
      // An inherited relative build context must still resolve inside the pinned app.
      const { services } = config
      for (const name of ['frontend', 'backend', ...coordinators]) {
        const expected = path.join(appDir, name === 'frontend' ? 'frontend' : 'backend')
        if (services[name]?.build?.context !== expected) fail(`${label} wrong build context for ${name}`)
      }
      for (const name of ['backend', 'frontend']) {
        if (services[name].healthcheck.start_interval !== '1s' || !services[name].healthcheck.start_period) {
          fail(`${label} ${name} must check readiness quickly during startup`)
        }
      }
      for (const kind of ['image', 'video']) {
        const worker = services[`rendition-${kind}-worker`]
        checkVolume(worker, 'rendition_outputs', '/var/lib/9drive/renditions', false, label)
        if (!worker.read_only || worker.ports?.length) {
          fail(`${label} rendition ${kind} worker must be private, read-only and core-only`)
        }
      }
      if (projectDir === root && services.backend.environment.ALLOW_REGISTRATION !== 'false') {
        fail('deployment must default to closed registration')
      }
    }
  }

  const redis = composeJson({ label: 'root Redis', projectDir: root,
    files: ['docker-compose.yml', 'compose.ai-redis.yml'], env: { AI_ENABLED: 'true' } }, envFile)
  if (!redis.networks['ai-internal']?.internal || redis.services['ai-redis']?.ports?.length ||
      redis.services.backend.environment.AI_REDIS_HOST !== 'ai-redis') fail('invalid private Redis overlay')

  runSourceChecks()
  const external = composeJson({ label: 'external', projectDir: path.join(appDir, 'workers'),
    files: ['compose.example.yml', 'compose.budget.yml'] }, envFile)
  for (const name of ['thumbnail', 'processing', 'compression', 'transfer']) {
    const svc = external.services[`worker-${name}`]
    checkRenderer(svc, name)
    if (svc.build?.target !== (name === 'transfer' ? 'transfer-direct' : name) ||
        svc.secrets?.length !== 1) fail(`invalid external worker packaging for ${name}`)
  }
  process.stdout.write('OK: media packaging core/AI, direct worker isolation, ingress limits, thumbnail reuse and private-media proxy/PWA checks\n')
} catch (error) {
  if (!process.exitCode) {
    process.stderr.write(`media packaging check error: ${error && error.message ? error.message : 'unknown'}\n`)
    process.exitCode = 1
  }
} finally {
  rmSync(temp, { recursive: true, force: true })
}
