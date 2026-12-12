import { build } from 'esbuild'
import { cp, mkdir, readFile, readdir, unlink, writeFile } from 'node:fs/promises'
import { dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

process.chdir(dirname(fileURLToPath(import.meta.url)))
const outdir = 'dogear/web_assets'
await mkdir(outdir, {recursive:true})
const {metafile} = await build({
  entryPoints:['dogear/web/app.js'], outdir, bundle:true, minify:true, metafile:true,
  target:['es2022'], format:'esm', splitting:true, legalComments:'inline',
  loader:{'.woff2':'file','.woff':'file','.ttf':'file'},
})
await cp('dogear/web/index.html', outdir+'/index.html')
const pdf = 'node_modules/pdfjs-dist/'
await cp(pdf+'build/pdf.worker.min.mjs',outdir+'/pdf.worker.mjs')
for (const name of ['standard_fonts','cmaps','wasm','iccs']) {
  await cp(pdf+name, outdir+'/'+name, {recursive:true})
}
const notices = []
for (const pkg of new Set(Object.keys(metafile.inputs).map(path =>
  path.match(/^node_modules\/((?:@[^/]+\/)?[^/]+)/)?.[1]).filter(Boolean))) {
  for(const file of ['LICENSE','LICENSE.txt','LICENSE.md','LICENSE-MIT','LICENSE-MIT.txt','OFL.txt']) {
    try {
      notices.push(pkg+'\n'+await readFile('node_modules/'+pkg+'/'+file,'utf8'))
      break
    } catch(error) { if(error.code !== 'ENOENT') throw error }
  }
}
await writeFile(outdir+'/THIRD-PARTY.txt',notices.join('\n\n'))
// A wheel should only include the current dynamic imports.
for(const name of await readdir(outdir)){
  const path=outdir+'/'+name
  if(/^(chunk|editor|pdf)-[A-Z0-9]{8}\.js$/.test(name)&&!metafile.outputs[path])await unlink(path)
}
