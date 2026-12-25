// Builds ../desktop/plugin.js. Run: npm ci --ignore-scripts && npm run build
// The output is committed, not minified (the catalog wants source a reviewer can read), and depends
// only on the files here, dashboard/dist/index.js and the locked packages.
import { existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'

const here = dirname(fileURLToPath(import.meta.url))
const out = join(here, '..', 'desktop', 'plugin.js')

const BANNER = `// GENERATED FILE, DO NOT EDIT. Agent Galaxy's tab for the Hermes Webapp and Desktop.
// Sources: desktop-src/ and dashboard/dist/index.js, with the libraries locked in desktop-src/package-lock.json.
// Rebuild: cd desktop-src && npm ci --ignore-scripts && npm run build
// The licenses of the bundled libraries are at the end of this file.`

// Cut what must change in a source file, and stop the build if it is no longer there.
function cut(path, pattern, replacement = '') {
  const source = readFileSync(path, 'utf8')
  if (!pattern.test(source)) throw new Error(`${path}: nothing matches ${pattern}`)
  return source.replace(pattern, replacement)
}

const libs = readFileSync(join(here, 'libs.js'), 'utf8')
for (const [, name] of readFileSync(join(here, '..', 'dashboard', 'dist', 'index.js'), 'utf8').matchAll(/\bTHREE\.(\w+)/g)) {
  if (!new RegExp(`^  ${name},?$`, 'm').test(libs)) throw new Error(`desktop-src/libs.js does not export THREE.${name}`)
}

const seams = {
  name: 'seams',
  setup(b) {
    // index.js: swap the block that reads page globals and loads from the CDN for imports.
    b.onLoad({ filter: /[\\/]dashboard[\\/]dist[\\/]index\.js$/ }, ({ path }) => ({
      contents: "import { SDK, register, loadLib } from '../../desktop-src/host.js'\n"
        + cut(path, /^ *\/\/ HOST:BEGIN\n[\s\S]*?^ *\/\/ HOST:END\n/m),
      resolveDir: dirname(path),
      loader: 'js'
    }))
    // A debugging leftover in the library that puts the scene on window.
    b.onLoad({ filter: /[\\/]three-render-objects\.mjs$/ }, ({ path }) => ({
      contents: cut(path, /^ *window\.scene = state\.scene;\n/m),
      loader: 'js'
    }))
  }
}

const result = await build({
  absWorkingDir: here, // keeps the file comments in the output relative
  entryPoints: ['entry.js'],
  outfile: out,
  bundle: true,
  format: 'esm',
  target: 'es2022',
  charset: 'utf8',
  legalComments: 'inline',
  external: ['@hermes/plugin-sdk', 'react', 'react/jsx-runtime'],
  alias: { 'ngraph.forcelayout': './ngraph-stub.js', 'ngraph.graph': './ngraph-stub.js' },
  banner: { js: BANNER },
  plugins: [seams],
  metafile: true,
  write: false
})

// The notice of every package with code in the output travels inside the file, because Hermes copies
// only desktop/ to the app.
function notices() {
  const used = Object.values(result.metafile.outputs)[0].inputs
  const names = new Set()
  for (const [path, { bytesInOutput }] of Object.entries(used)) {
    const match = path.match(/^node_modules\/((?:@[^/]+\/)?[^/]+)\//)
    if (match && bytesInOutput > 0) names.add(match[1])
  }
  return [...names].sort().map(name => {
    const dir = join(here, 'node_modules', name)
    const meta = JSON.parse(readFileSync(join(dir, 'package.json'), 'utf8'))
    const file = readdirSync(dir).sort().find(f => /^licen[cs]e/i.test(f))
    if (!file || !existsSync(join(dir, file))) throw new Error(`no license file in ${name}`)
    const text = readFileSync(join(dir, file), 'utf8').replace(/\r\n/g, '\n').replaceAll('*/', '* /').trim()
    return `---- ${name} ${meta.version} (${meta.license}) ----\n\n${text}`
  })
}

const footer = `\n/*!\nThird-party software bundled in this file.\n\n${notices().join('\n\n')}\n*/\n`
mkdirSync(dirname(out), { recursive: true })
writeFileSync(out, result.outputFiles[0].text + footer)
console.log(`wrote desktop/plugin.js (${readFileSync(out).length} bytes)`)
