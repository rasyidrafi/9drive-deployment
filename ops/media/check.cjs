#!/usr/bin/env node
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
  const env = { PATH: process.env.PATH, HOME: process.env.HOME, ...args.env }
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

function checkWorkerMounts(worker, family, label) {
  const mounts = worker.volumes ?? []
  const scratch = '/var/lib/9drive/scratch'
  const temporary = worker.environment?.TMPDIR === '/tmp' && worker.tmpfs?.some(item => item.startsWith('/tmp:'))
  if (mounts.length !== (temporary ? 1 : 2) || mounts.some(item => item.type !== 'volume')) {
    fail(`${label} unexpected ${family} worker mounts`)
  }
  checkVolume(worker, `${family}_secrets`, `/var/lib/9drive/${family}-secrets`, true, label)
  if (!temporary) checkVolume(worker, `${family}_scratch`, scratch, false, label)
}

function validateConfig(config, label, { expectMediaWorker = true, thumbnailSwitches } = {}) {
  const services = config.services ?? {}
  const backend = services.backend
  const worker = services['media-worker']
  if (!backend) fail(`${label} is missing backend`)
  if (expectMediaWorker) {
    if (!worker) fail(`${label} is missing default-on media-worker`)
    if (worker.profiles) fail(`${label} media-worker must not be profile-gated`)
    if (worker.build?.args?.AI_ENABLED !== 'false' && worker.build?.args?.AI_ENABLED !== false) {
      fail(`${label} media-worker must build independently of AI`)
    }
    if (worker.ports?.length) fail(`${label} media-worker must not publish ports`)
    if (!worker.depends_on?.backend) fail(`${label} media-worker must wait for backend`)
    const limits = worker.deploy?.resources?.limits ?? {}
    const cpus = Number(limits.cpus ?? worker.cpus ?? 0)
    const memory = limits.memory ?? worker.mem_limit
    const pids = limits.pids ?? worker.pids_limit
    if (!(cpus > 0) || !memory || !pids) fail(`${label} media-worker is missing resource limits`)
    if (worker.user !== '10001:10001') fail(`${label} media-worker must run unprivileged`)
    if (worker.read_only !== true) fail(`${label} media-worker must use a read-only rootfs`)
    if (!(worker.cap_drop ?? []).some(value => String(value).toUpperCase() === 'ALL')) {
      fail(`${label} media-worker must drop all capabilities`)
    }
    if (worker.environment?.MEDIA_API_URL !== 'http://backend:4000/worker/v2/media') fail(`${label} media-worker needs the v2 media URL`)
    if (worker.environment?.MEDIA_WORKER_TOKEN) fail(`${label} must not inline MEDIA_WORKER_TOKEN`)
    checkVolume(worker, 'media_secrets', '/var/lib/9drive/media-secrets', true, `${label} media-worker`)
    if ((worker.volumes ?? []).some(item => (item.source ?? '') === 'media_outputs')) {
      fail(`${label} media-worker must not mount media_outputs`)
    }
    if (worker.volumes?.some(item => typeof item === 'object' && String(item.target).startsWith('/app'))) {
      fail(`${label} media-worker must not mount app code`)
    }
  }
  if (backend.environment?.MEDIA_WORKER_TOKEN) fail(`${label} must not inline MEDIA_WORKER_TOKEN`)
  if (backend.environment?.THUMBNAIL_CACHE_DIR) fail(`${label} still sets THUMBNAIL_CACHE_DIR`)
  if (!backend.environment?.MEDIA_OUTPUT_DIR) fail(`${label} backend is missing MEDIA_OUTPUT_DIR`)
  if (expectMediaWorker) {
    const compressor = services['compression-worker']
    if (!compressor || compressor.profiles || compressor.ports?.length || compressor.user !== '10001:10001' ||
        !compressor.read_only || !compressor.cap_drop?.includes('ALL') || !compressor.deploy?.resources?.limits?.pids || !compressor.mem_limit ||
        !compressor.depends_on?.backend ||
        compressor.environment?.COMPRESSION_VIDEO_ENABLED !== 'false' || compressor.environment?.COMPRESSION_IMAGE_ENABLED !== 'true') {
      fail(`${label} needs an isolated, limited, image-only default compression worker`)
    }
    const coreImage = worker.image ?? `${config.name}-media-worker`
    if (compressor.build || compressor.image !== coreImage || compressor.pull_policy !== 'never') {
      fail(`${label} compression worker must use the local core image`)
    }
    if (compressor.environment?.COMPRESSION_WORKER_TOKEN || backend.environment?.COMPRESSION_WORKER_TOKEN) fail(`${label} exposes credentials to compression`)
    checkVolume(backend, 'compression_secrets', '/var/lib/9drive/compression-secrets', false, `${label} backend`)
    checkWorkerMounts(compressor, 'compression', label)
    if (compressor.environment?.COMPRESSION_API_URL !== 'http://backend:4000/worker/v2/compression') fail(`${label} compressor needs the v2 URL`)
    const processing = services['processing-worker']
    if (!processing || processing.profiles || processing.ports?.length || processing.user !== '10001:10001' ||
        !processing.read_only || !processing.cap_drop?.includes('ALL') || !processing.depends_on?.backend ||
        !processing.deploy?.resources?.limits?.pids || !processing.mem_limit ||
        processing.build?.target !== 'processing' ||
        processing.environment?.WORKER_URL !== 'http://backend:4000/worker/v2/processing' ||
        !processing.environment?.WORKER_TOKEN_FILE || !backend.environment?.PROCESSING_WORKER_TOKEN_FILE ||
        processing.environment?.WORKER_TOKEN || backend.environment?.PROCESSING_WORKER_TOKEN) {
      fail(`${label} needs an isolated managed v2 processing worker`)
    }
    checkVolume(backend, 'processing_secrets', '/var/lib/9drive/processing-secrets', false, `${label} backend`)
    checkWorkerMounts(processing, 'processing', label)
    if (services.frontend && !services.frontend.depends_on?.['processing-worker']) fail(`${label} frontend must start processing-worker`)
    if (!backend.environment?.MEDIA_WORKER_TOKEN_FILE) fail(`${label} backend is missing MEDIA_WORKER_TOKEN_FILE`)
    checkVolume(backend, 'media_secrets', '/var/lib/9drive/media-secrets', false, `${label} backend`)
    checkVolume(backend, 'media_outputs', '/var/lib/9drive/media', false, `${label} backend`)
    if ((config.volumes ?? {}).thumbnail_cache) fail(`${label} still defines thumbnail_cache`)
    if (!config.volumes?.media_secrets || !config.volumes?.media_outputs) {
      fail(`${label} is missing media volumes`)
    }
    if (services.frontend && !services.frontend.depends_on?.['media-worker']) {
      fail(`${label} frontend must start the default media-worker`)
    }
  }
  if (thumbnailSwitches) {
    if (!services.frontend) fail(`${label} is missing frontend`)
    const revalidation = backend.environment?.THUMBNAIL_REVALIDATION
    const reuse = services.frontend.build?.args?.VITE_THUMBNAIL_REUSE
    if (revalidation === undefined) fail(`${label} backend is missing THUMBNAIL_REVALIDATION`)
    if (reuse === undefined) fail(`${label} frontend build is missing VITE_THUMBNAIL_REUSE`)
    if (String(revalidation) !== String(thumbnailSwitches.revalidation)) {
      fail(`${label} THUMBNAIL_REVALIDATION does not match its independent switch`)
    }
    if (String(reuse) !== String(thumbnailSwitches.reuse)) {
      fail(`${label} VITE_THUMBNAIL_REUSE does not match its independent switch`)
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
    if (!/^VITE_THUMBNAIL_REUSE=true$/m.test(text) || !/^THUMBNAIL_REVALIDATION=true$/m.test(text)) {
      fail(`${rel} is missing default-on thumbnail switches`)
    }
  }

  for (const rel of ['9drive/frontend/nginx.conf', 'nginx/9drive.conf.example']) {
    const text = readFileSync(path.join(root, rel), 'utf8').replace(/#[^\n]*/g, '')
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
}

function runTokenChecks() {
  const helper = path.join(root, '9drive/backend/docker/worker-token.cjs')
  const dir = mkdtempSync(path.join(temp, 'token-'))
  const tokenFile = path.join(dir, 'nested', 'token')
  const run = (args, options = {}) => execFileSync(process.execPath, [helper, ...args], {
    encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'], ...options,
  })
  const first = run(['ensure', tokenFile]).trim()
  if (first) fail('token helper printed the credential')
  const token = readFileSync(tokenFile, 'utf8').trim()
  if (!/^[0-9a-f]{64}$/.test(token)) fail('generated media token is not 256-bit hex')
  const before = token
  run(['ensure', tokenFile])
  if (readFileSync(tokenFile, 'utf8').trim() !== before) fail('media token changed on repeat ensure')
  run(['check', tokenFile])
  const bad = path.join(dir, 'bad-token')
  writeFileSync(bad, 'too-short\n')
  let rejected = false
  try { run(['check', bad]) } catch { rejected = true }
  if (!rejected) fail('token helper accepted a weak credential')
  const entrypoint = path.join(root, '9drive/backend/docker/backend-entrypoint.sh')
  const env = { ...process.env, MEDIA_WORKER_TOKEN_FILE: tokenFile, COMPRESSION_WORKER_TOKEN_FILE: path.join(dir, 'compression','token'), WORKER_TOKEN_HELPER: helper }
  const seen = execFileSync('sh', [entrypoint, 'sh', '-c', 'printf %s "${MEDIA_WORKER_TOKEN:-}"'], {
    env, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'],
  })
  if (seen !== before) fail('backend wrapper did not load MEDIA_WORKER_TOKEN before exec')
  const workerEntrypoint = path.join(root, '9drive/backend/docker/media-worker-entrypoint.sh')
  const workerSeen = execFileSync('sh', [workerEntrypoint, 'sh', '-c', 'printf %s "${MEDIA_WORKER_TOKEN:-}"'], {
    env, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'],
  })
  const compressionEntry = path.join(root, '9drive/backend/docker/compression-worker-entrypoint.sh')
  const separate = execFileSync('sh', [compressionEntry, 'sh', '-c', 'printf %s "${COMPRESSION_WORKER_TOKEN:-}"'], { env, encoding: 'utf8' })
  if (!/^[0-9a-f]{64}$/.test(separate) || separate === workerSeen) fail('compressor must have a separate credential')
  if (workerSeen !== before) fail('media worker wrapper did not load MEDIA_WORKER_TOKEN before exec')
  return true
}

try {
  mkdirSync(temp, { recursive: true })
  const envFile = path.join(temp, 'fixture.env')
  writeFileSync(envFile, [
    `MYSQL_ROOT_PASSWORD=${randomBytes(16).toString('hex')}`,
    `MYSQL_PASSWORD=${randomBytes(16).toString('hex')}`,
    `JWT_ACCESS_SECRET=${randomBytes(32).toString('hex')}`,
    `TOKEN_ENCRYPTION_KEY=${randomBytes(32).toString('hex')}`,
  ].join('\n') + '\n', { mode: 0o600 })

  const appDir = path.join(root, '9drive')
  const switchCases = [
    { label: 'AI=false defaults', env: { AI_ENABLED: 'false' }, revalidation: 'true', reuse: 'true' },
    { label: 'AI=true defaults', env: { AI_ENABLED: 'true' }, revalidation: 'true', reuse: 'true' },
    { label: 'client reuse off', env: { AI_ENABLED: 'false', VITE_THUMBNAIL_REUSE: 'false' }, revalidation: 'true', reuse: 'false' },
    { label: 'server revalidation off', env: { AI_ENABLED: 'false', THUMBNAIL_REVALIDATION: 'false' }, revalidation: 'false', reuse: 'true' },
    { label: 'both off with AI', env: { AI_ENABLED: 'true', VITE_THUMBNAIL_REUSE: 'false', THUMBNAIL_REVALIDATION: 'false' }, revalidation: 'false', reuse: 'false' },
  ]
  const e2eDir = path.join(appDir, 'e2e')
  for (const [variant, projectDir, files] of [
    ['root', root, ['docker-compose.yml']],
    ['standalone', appDir, ['docker-compose.yml']],
    ['e2e core', e2eDir, ['compose.yaml']],
    ['e2e AI', e2eDir, ['compose.yaml', 'compose.ai.yaml']],
  ]) {
    for (const testCase of switchCases) {
      const label = `${variant} ${testCase.label}`
      const config = composeJson({ label, projectDir, files, env: testCase.env }, envFile)
      validateConfig(config, label, {
        thumbnailSwitches: { revalidation: testCase.revalidation, reuse: testCase.reuse },
      })
      if (projectDir === e2eDir) continue
      // An inherited relative build context must still resolve inside the pinned app.
      const { services } = config
      for (const name of ['frontend', 'backend', 'media-worker']) {
        const expected = path.join(appDir, name === 'frontend' ? 'frontend' : 'backend')
        if (services[name]?.build?.context !== expected) fail(`${label} wrong build context for ${name}`)
      }
      const sharedImage = `${config.name}-media-worker`
      for (const name of ['media-worker', 'compression-worker', 'rendition-image-worker', 'rendition-video-worker']) {
        const worker = services[name]
        if (worker?.image !== sharedImage || worker.pull_policy !== 'never' || (name !== 'media-worker' && worker.build)) {
          fail(`${label} ${name} must reuse the single local core worker build`)
        }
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
  runTokenChecks()
  process.stdout.write('OK: media packaging core/AI, worker limits, token bootstrap, thumbnail switches and private-media proxy/PWA checks\n')
} catch (error) {
  if (!process.exitCode) {
    process.stderr.write(`media packaging check error: ${error && error.message ? error.message : 'unknown'}\n`)
    process.exitCode = 1
  }
} finally {
  rmSync(temp, { recursive: true, force: true })
}
