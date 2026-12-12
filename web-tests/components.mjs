// Run from the repository root with node web-tests/components.mjs. The browser
// never contacts a real server, reads a workspace or writes any study material.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { basename } from 'node:path'
import { build } from 'esbuild'
import { chromium } from 'playwright'

const {outputFiles} = await build({
    bundle:true, format:'esm', outdir:'virtual', write:false,
    loader:{'.woff2':'file','.woff':'file','.ttf':'file'},
    stdin:{resolveDir:process.cwd(), contents:`
        import 'katex/dist/katex.min.css'
        import 'highlight.js/styles/github-dark.css'
        import './dogear/web/style.css'
        import './dogear/web/editor.css'
        import './dogear/web/pdf.css'
        import {mountEditor} from './dogear/web/editor.js'
        import {mountPDF} from './dogear/web/pdf.js'
        Object.assign(window,{mountEditor,mountPDF})`},
})
const routes = new Map(outputFiles.map(file => ['/' + basename(file.path), Buffer.from(file.contents)]))
routes.set('/pdf.worker.mjs', readFileSync('node_modules/pdfjs-dist/build/pdf.worker.min.mjs'))
// Make a real, multi-range PDF with widely separated page streams. Padding
// with comments keeps the fixture entirely in memory without adding assets.
function textbook(pages) {
    const kids = Array.from({length:pages}, (_,i)=>(4+i*2)+' 0 R').join(' ')
    const objects = ['<< /Type /Catalog /Pages 2 0 R >>',
        `<< /Type /Pages /Count ${pages} /Kids [${kids}] >>`,
        '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
    for (let i=0; i<pages; i++) {
        const stream = `BT /F1 14 Tf 60 720 Td (Reading number ${i+1}) Tj ET\n%${' '.repeat(32000)}\n`
        objects.push(`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792]
            /Resources << /Font << /F1 3 0 R >> >> /Contents ${5+i*2} 0 R >>`,
            `<< /Length ${stream.length} >>\nstream\n${stream}endstream`)
    }
    let body = '%PDF-1.4\n'
    const offsets = ['0000000000 65535 f ']
    for (const object of objects) {
        offsets.push(String(body.length).padStart(10,'0')+' 00000 n ')
        body += offsets.length - 1 + ' 0 obj\n' + object + '\nendobj\n'
    }
    return Buffer.from(body+`xref\n0 ${offsets.length}\n${offsets.join('\n')}\ntrailer\n`+
        `<< /Size ${offsets.length} /Root 1 0 R >>\nstartxref\n${body.length}\n%%EOF\n`)
}
routes.set('/book.pdf',textbook(96))
let ranges = 0
routes.set('/', `<!doctype html><meta charset="utf-8"><link rel="stylesheet" href="/stdin.css">
    <div id="popup" hidden></div><section class="file-content" id="test"></section>
    <script type="module" src="/stdin.js"></script>`)
const pageType = {js:'text/javascript',mjs:'text/javascript',css:'text/css',pdf:'application/pdf',woff2:'font/woff2'}
const errors = []
const browser = await chromium.launch()
try {
    const page = await browser.newPage({viewport:{width:1024,height:680}})
    page.on('pageerror', error => errors.push(String(error)))
    page.setDefaultTimeout(5000)
    await page.route('**/*', route => {
        const {origin, pathname} = new URL(route.request().url())
        if (origin !== 'http://dogear.test' || !routes.has(pathname)) {
            errors.push('Unexpected request for ' + pathname)
            return route.abort()
        }
        if (pathname==='/book.pdf') {
            const bytes = routes.get(pathname)
            const headers = {'Accept-Ranges':'bytes'}
            const range = route.request().headers().range
            if (!range) return route.fulfill({contentType:'application/pdf',body:bytes,headers})
            ranges++
            const [first, last] = range.slice(6).split('-').map(Number)
            headers['Content-Range'] = `bytes ${first}-${last}/${bytes.length}`
            return route.fulfill({status:206,headers,body:bytes.subarray(first,last+1),contentType:'application/pdf'})
        }
        return route.fulfill({
            contentType:pathname==='/' ? 'text/html' : pageType[pathname.split('.').pop()] || 'application/octet-stream',
            body:routes.get(pathname),
        })
    })
    await page.goto('http://dogear.test/')
    await page.evaluate(() => {
        window.log = []
        window.writes = []
        window.opened = []
        window.example = '# Timing\n\n| Mass | Period |\n| --- | --- |\n| Small | 2.1 |\n\n$$ T = 2 \\pi $$\n\n\`\`\`js\nconst angle = 0.2\n\`\`\`\n'
        window.start = opts => {
            window.editor?.destroy()
            window.editor = mountEditor(document.querySelector('#test'), {
                path:'Demo/Notes/Report.md', text:example, version:1, writable:true,
                onStatus:message=>log.push(message), notify:message=>log.push(message),
                save:async(value,version)=>{
                    writes.push({value,version})
                    if (window.conflict) throw Error('File changed on disk')
                    if (window.pause) await new Promise(resolve=>window.resume=resolve)
                    return {version:version+1}
                },
                reload:async()=>({text:'External revision',version:15}),
                upload:async file=>'figures/'+file.name,
                asset:path=>path==='figures/angle (1).png' ? 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==' : null,
                citations:async()=>[{id:'lec7',title:'Lecture seven',location:'18:43',path:'Notes/a&b.md'}],
                openCitation:target=>opened.push(target),
                ...opts,
            })
        }
        start()
    })
    const click = title => page.getByTitle(title, {exact:true}).filter({visible:true}).click()
    const input = page.locator('.de-input')
    await click('Split view')
    for (const selector of ['h1','table','.katex','.hljs-keyword']) {
        assert.equal(await page.locator('.de-article ' + selector).count(),1,selector)
    }
    await input.press('Control+End')
    await input.press('Control+b')
    assert.ok((await input.inputValue()).endsWith('**bold text**'))
    await input.press('Control+z')
    assert.equal(await input.inputValue(), await page.evaluate(()=>example))
    await click('Preview')
    await click('Cite a source ([[)')
    await page.keyboard.type('lecture')
    await page.getByRole('option', {name:/Lecture seven/}).waitFor()
    assert.equal(await input.getAttribute('aria-activedescendant'),await page.locator('.de-picker button').getAttribute('id'))
    await input.press('Enter')
    await click('Preview')
    await page.locator('.de-citation').click()
    assert.deepEqual(await page.evaluate(()=>opened[0]),{id:'lec7',location:'18:43',path:'Notes/a&b.md'})

    // Client-side edits preserve line endings, literal tabs and trailing whitespace.
    await page.evaluate(async()=>{
        await editor.flush()
        start({text:'\ufeffTitle\r\n\tIndented  \r\n'})
        writes.length=0
        window.pause=true
    })
    await input.press('Control+End')
    await page.keyboard.insertText('First\n')
    await page.evaluate(()=>{void editor.flush()})
    await page.keyboard.insertText('Second\n')
    await page.evaluate(async()=>{window.pause=false; resume(); await editor.flush()})
    assert.deepEqual(await page.evaluate(()=>writes),[
        {value:'\ufeffTitle\r\n\tIndented  \r\nFirst\r\n',version:1},
        {value:'\ufeffTitle\r\n\tIndented  \r\nFirst\r\nSecond\r\n',version:2},
    ])
    await page.evaluate(()=>window.conflict=true)
    await input.fill('Keep this draft')
    await input.press('Control+s')
    await page.locator('.de-error').waitFor()
    assert.equal(await page.evaluate(()=>editor.dirty()),true)
    assert.equal(await input.inputValue(),'Keep this draft')
    page.once('dialog',dialog=>dialog.dismiss())
    await click('Load from disk')
    assert.equal(await input.inputValue(),'Keep this draft')
    page.once('dialog',dialog=>dialog.accept())
    await click('Load from disk')
    await page.locator('.de-error').waitFor({state:'hidden'})
    assert.equal(await input.inputValue(),'External revision')
    assert.equal(await page.evaluate(()=>editor.dirty()),false)
    await page.evaluate(()=>window.conflict=false)
    await input.fill('Save this before leaving.')
    assert.equal(await page.evaluate(()=>editor.dirty()),true)
    await page.evaluate(()=>{
        Object.defineProperty(document,'hidden',{value:true,configurable:true})
        document.dispatchEvent(new Event('visibilitychange'))
        delete document.hidden
    })
    assert.equal(await page.evaluate(()=>writes.at(-1).value),'Save this before leaving.')

    await page.evaluate(()=>{
        start({text:'',upload:()=>new Promise(resolve=>window.finishImage=resolve)})
        const pasted = new DataTransfer()
        pasted.items.add(new File(['synthetic'],'angle (1).png',{type:'image/png'}))
        document.querySelector('textarea').dispatchEvent(new ClipboardEvent('paste',{clipboardData:pasted}))
        const draft = document.querySelector('textarea')
        draft.value = 'Do not overwrite my selection.'
        draft.dispatchEvent(new Event('input'))
        draft.select()
        const other = document.createElement('textarea')
        other.id='second-tab'
        document.body.append(other)
        other.focus()
        finishImage('figures/angle (1).png')
    })
    assert.equal(await page.inputValue('#second-tab'),'')
    await page.evaluate(async()=>{await editor.flush(); document.querySelector('#second-tab').remove()})
    await click('Preview')
    await page.locator('.de-article img').waitFor()
    assert.match(await input.inputValue(),/^Do not overwrite my selection\./)
    assert.match(await input.inputValue(),/figures\/angle%20%281%29.png/)
    await click('Write')
    await input.fill('![bad](https://invalid.test/a.png) <script>bad()</script>\n\n[bad](javascript:bad())')
    await click('Preview')
    assert.equal(await page.locator('.de-article img,.de-article script,.de-article a[href]').count(),0)

    await page.setViewportSize({width:375,height:660})
    await click('Split view')
    assert.ok(await page.locator('.de-buttons').evaluate(row=>row.scrollWidth<=row.clientWidth))
    const sourceBox = await input.boundingBox()
    const previewBox = await page.locator('.de-article').boundingBox()
    assert.ok(sourceBox.height>140 && previewBox.y>=sourceBox.y+sourceBox.height-1)
    await page.evaluate(async()=>{
        await editor.flush()
        start({text:'[07:02](#audio-time=07:02) A short aside.',writable:false})
    })
    await page.locator('.de-time').click()
    assert.equal(await input.isEditable(),false)
    assert.ok((await input.evaluate(el=>el.value.slice(el.selectionStart,el.selectionEnd))).includes('aside'))
    await page.evaluate(()=>start({text:'WEBVTT\n\n00:07:02.150 --> 00:07:03.000\nListen.',
        writable:false,path:'notes.vtt',playAt:time=>opened.push(time)}))
    await page.locator('.de-time').click()
    assert.equal(await page.evaluate(()=>opened.at(-1)),'00:07:02.150')

    // Load the actual multi-page print output back into the PDF reader.
    await page.evaluate(async()=>{
        start({text:'# Pendulum\n\n' + 'Estimate the period.\n\n'.repeat(58) + 'Oscillation uncertainty.'})
        window.print=()=>{}
        await editor.exportPdf()
    })
    routes.set('/report.pdf',await page.pdf({format:'Letter'}))
    await page.evaluate(async()=>{
        window.dispatchEvent(new Event('afterprint'))
        editor.destroy()
        window.turns=[]
        window.reader=await mountPDF(document.querySelector('#test'),{
            url:'/report.pdf',page:1,onPage:n=>turns.push(n),notify:error=>log.push(error),
        })
    })
    const paper = page.locator('.pdf-text')
    assert.match(await paper.textContent(),/Pendulum/)
    assert.doesNotMatch(await paper.textContent(),/Write|Preview|Saved/)
    await click('Find in document (Ctrl+F)')
    await page.locator('.pdf-find input').fill('uncertainty')
    await page.locator('.pdf-text mark').first().waitFor()
    assert.ok(await page.evaluate(()=>turns.at(-1)>1))
    await page.locator('.pdf-find input').press('Escape')
    await click('Zoom in')
    await click('Fit page')
    await page.evaluate(()=>reader.goTo('slide 1'))
    assert.match(await paper.textContent(),/Pendulum/)
    await page.locator('.pdf-tools input').fill('2')
    await page.locator('.pdf-tools input').press('Enter')
    assert.equal(await page.evaluate(()=>turns.at(-1)),2)
    await page.evaluate(()=>reader.destroy())
    await page.evaluate(async()=>{
        window.reader=await mountPDF(document.querySelector('#test'),{
            url:'/book.pdf',page:1,onPage:n=>turns.push(n),notify:error=>log.push(error),
        })
        await Promise.all([reader.goTo(5),reader.goTo(10),reader.goTo(90)])
    })
    assert.ok(ranges>0,'Large PDF should request byte ranges')
    assert.match(await paper.textContent(),/Reading number 90/)
    await page.locator('.pdf-scroll').press('PageDown')
    await page.getByText('Reading number 91').waitFor()
    await page.locator('.pdf-scroll').press('Control+f')
    await page.locator('.pdf-find input').fill('number 72')
    await page.locator('.pdf-text mark').first().waitFor()
    assert.equal(await page.evaluate(()=>turns.at(-1)),72)
    await page.evaluate(()=>reader.destroy())
    assert.deepEqual(errors,[])
    console.log('Editor and PDF browser checks passed.')
} finally {
    await browser.close()
}
