// Optional same-origin Cloudflare Worker. Never cache the authorization
// result. A cache hit saves origin bytes, not the live permission check.
const asset = /^\/api\/(?:files\/preview\/[\w.-]+|public\/files\/[\w-]+\/preview)\/((?:[\w-]+\/){0,3}[\w-]+\.(?:webp|m4s|mp4|vtt|m3u8))$/
const versionHeader = 'X-Rendition-Version'
const namespace = '/api/files/preview/_edge/'

export default {
  async fetch(request, _env, ctx) {
    const url = new URL(request.url)
    if (url.pathname.startsWith(namespace)) return new Response(null, { status: 404 })
    const match = asset.exec(url.pathname)
    if (!match || request.method !== 'GET' || request.headers.has('Range') || url.search) return fetch(request)

    const access = await fetch(request.url, { method: 'HEAD', redirect: 'manual', cache: 'no-store' })
    const version = access.headers.get(versionHeader)
    if (access.status !== 200 || !/^[a-f0-9]{64}$/.test(version ?? '')) {
      return new Response(null, { status: access.status === 200 ? 502 : 404, headers: { 'Cache-Control': 'no-store' } })
    }
    // The cache namespace is not an origin route. Only this worker can
    // resolve it, after checking a current capability for the exact asset.
    const key = new Request(`${url.origin}${namespace}${version}/${match[1]}`)
    const cache = caches.default
    const cached = await cache.match(key)
    if (cached) {
      const headers = new Headers(cached.headers)
      headers.set('Cache-Control', 'private, no-store')
      return new Response(cached.body, { headers })
    }
    const response = await fetch(request.url, { redirect: 'manual', cache: 'no-store' })
    if (response.status === 200 && response.headers.get(versionHeader) === version &&
        !response.headers.has('Set-Cookie') && Number(response.headers.get('Content-Length')) <= 16 * 1024 ** 2) {
      const entry = new Response(response.clone().body, response)
      entry.headers.set('Cache-Control', 'public, max-age=3600')
      ctx.waitUntil(cache.put(key, entry))
    }
    return response
  },
}
