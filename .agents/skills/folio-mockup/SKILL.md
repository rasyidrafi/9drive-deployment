---
name: folio-mockup
description: Use for 9Drive UI mockups, design previews, or interactive prototypes in T3 Code. Renders any React component with the project's actual Folio tokens, fonts, Tailwind utilities and shared controls.
compatibility: Requires Bun 1.5, the 9drive submodule, and installed 9drive/frontend dependencies. Inline display uses T3 html_preview and html_render.
---

## Make a mockup, not an app change

1. Read `9drive/DESIGN.md` and the closest existing component. Match its layout and interaction patterns. Mock only the requested scope; a control or dialog needs no page shell.
2. From the deployment repo root, copy the starter to scratch space:

   ```sh
   skill=.agents/skills/folio-mockup
   work=$(mktemp -d)
   cp "$skill/assets/starter.tsx" "$work/mockup.tsx"
   echo "$work/mockup.tsx"
   ```

3. Edit the printed file. Default-export one React component with no required props. Use local state and fictional data; no backend, secrets, or network calls. Use `@/` for `9drive/frontend/src/` imports. Scratch-relative imports resolve from frontend `src`, so keep the proposal in one TSX file. Import feature CSS explicitly only when needed.
4. From the deployment repo root, run:

   ```sh
   (cd 9drive/frontend && ../scripts/safe-check.sh bun ../../.agents/skills/folio-mockup/scripts/build.mjs /absolute/path/to/mockup.tsx)
   ```

   It prints a fresh absolute HTML path. Omit the mockup path to build the starter. No server, app build, or new dependencies needed.
5. Discover `html_preview` and `html_render` via tool search. Preview using `path` at 728px and 360px, checking light and dark appearances. Inspect screenshots and console for clipping, missing styles and errors. Rebuild after edits. Preview once at default width/appearance, then call `html_render` with the same `path`, a short `title`, and `height` from that preview's `contentHeight` (80–2000). Do not paste the bundle into chat.

## Use the existing design

- The helper loads `src/style.css`, Geist and Source Serif 4, and follows the viewer's light/dark scheme. Don't write a theme or add an outer card. Use `text-ink`, `text-dim`, `bg-surface`, `bg-inset`, `border-line`, `text-accent`, `bg-selected`, `text-danger` and `gap-[var(--gap)]`.
- Reuse `@/components/ui/button`, `@/components/ui/input`, `lucide-react` and, for pages, `@/components/drive/PageHeader`. Prefer flat sections and one primary action. Label controls and make proposed interactions work locally.
- Use literal Tailwind classes, fluid widths, wrapping actions and content-based height. Avoid viewport heights, fixed overlays and layout depending on a full desktop viewport. T3's inline frame is narrower than the app.
