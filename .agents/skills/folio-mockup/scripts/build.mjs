import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { tmpdir } from 'node:os'
import { join, relative, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('../../../../9drive/frontend/', import.meta.url))
const src = join(root, 'src')
const input = resolve(process.argv[2] ?? fileURLToPath(new URL('../assets/starter.tsx', import.meta.url)))
const require = createRequire(join(root, 'package.json'))
const { build } = await import(require.resolve('vite'))
const entry = join(src, 'folio-preview-entry.tsx')
const screen = join(src, 'folio-preview-screen.tsx')
const style = join(src, 'style.css')
const read = path => readFileSync(path, 'utf8')

// Resolve the scratch screen as frontend code without writing into the submodule.
const preview = {
  name: 'folio-preview', enforce: 'pre',
  resolveId(id) {
    if (id === entry || id === screen) return id
  },
  load(id) {
    if (id === entry) return `
      import '@/style.css'
      import { createRoot } from 'react-dom/client'
      import Screen from ${JSON.stringify(screen)}
      createRoot(document.getElementById('folio')).render(<Screen />)
    `
    if (id === screen) return read(input)
    if (id === style) {
      // Keep Folio's --primary, --accent and paper local to the product, not T3.
      return read(style)
        .replace("@import 'tailwindcss';", "@import 'tailwindcss' source('./');")
        .replaceAll(':root', '#folio')
        .replace('html { background:', '#folio { background:')
        .replace('body { min-width: 320px;', '#folio {')
        + `\n@source ${JSON.stringify(relative(src, input))};`
    }
  },
}

const { output } = await build({
  root, configFile: false, publicDir: false, envFile: false, logLevel: 'warn',
  plugins: [preview], resolve: { alias: { '@': src } },
  build: {
    write: false, cssCodeSplit: false, assetsInlineLimit: Number.MAX_SAFE_INTEGER,
    rolldownOptions: { input: entry, output: { format: 'iife', codeSplitting: false } },
  },
})
const js = output.find(item => item.type === 'chunk').code
// T3 auto-sizes the frame. Freeze viewport-relative heights against an 800px
// reference, even for inactive utilities, without rewriting selectors or data URLs.
const sheet = require('postcss').parse(output.find(item => item.fileName.endsWith('.css')).source)
sheet.walkDecls(decl => {
  if (!decl.value.includes('url(')) {
    decl.value = decl.value.replace(/(\d*\.?\d+)[dls]?vh\b/g, (_, n) => `${Number(n) * 8}px`)
  }
})
const css = sheet.toString()
function font(name, family) {
  const path = join(root, `node_modules/@fontsource-variable/${name}/files/${name}-latin-wght-normal.woff2`)
  const data = readFileSync(path).toString('base64')
  return `@font-face{font-family:'${family} Variable';font-weight:100 900;src:url(data:font/woff2;base64,${data}) format('woff2')}`
}
const html = `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>9Drive preview</title><style>
${font('geist', 'Geist')}${font('source-serif-4', 'Source Serif 4')}
${css}
html,body{background:transparent;margin:0}
#folio{padding:16px;border-radius:var(--radius,14px);overflow-wrap:anywhere}
#folio .folio-hero:first-child{margin-top:0}
</style></head><body><main><div id="folio"></div></main><script>
const theme = matchMedia('(prefers-color-scheme: dark)');
function sync(){document.getElementById('folio').classList.toggle('dark',theme.matches)}
sync();theme.addEventListener('change',sync);
${js.replace(/<\/script/gi, '<\\/script')}
</script></body></html>`
const path = join(mkdtempSync(join(tmpdir(), 'folio-')), 'preview.html')
writeFileSync(path, html)
console.log(path)
