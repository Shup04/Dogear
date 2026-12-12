import {GlobalWorkerOptions, TextLayer, getDocument} from 'pdfjs-dist'
import {button, el} from './ui.js'

GlobalWorkerOptions.workerSrc = '/pdf.worker.mjs'

// Search only the extracted text. Keep the original text runs for selection
// and use their offsets to mark matches that span runs or line breaks.
const normalize = text => text.toLowerCase().trim().replace(/\s+/g, ' ')
const pageText = strings => strings.map(normalize).filter(Boolean).join(' ')
function markMatches(layer, needle) {
    const text = needle ? pageText(layer.textContentItemsStr) : ''
    let index = needle ? text.indexOf(needle) : -1
    let offset = 0
    for (const [i, span] of layer.textDivs.entries()) {
        const original = layer.textContentItemsStr[i]
        const run = normalize(original)
        if (!run) continue
        const end = offset + run.length
        if (index >= 0 && index < end && index + needle.length > offset) {
            const value = original.trim().replace(/\s+/g, ' ')
            span.replaceChildren()
            let last = 0
            while (index >= 0 && index < end) {
                const start = Math.max(0, index - offset)
                const stop = Math.min(value.length, index + needle.length - offset)
                span.append(value.slice(last, start), el('mark', '', value.slice(start, stop)))
                last = stop
                if (index + needle.length > end) break
                index = text.indexOf(needle, index + needle.length)
            }
            span.append(value.slice(last))
        } else if (span.firstElementChild) span.textContent = original
        offset = end + 1
    }
}

export async function mountPDF(container, {url, page, onPage, notify}) {
    const view = el('div', 'pdf-view')
    const tools = el('div', 'pdf-tools')
    const search = el('div', 'pdf-find')
    const scroller = el('div', 'pdf-scroll')
    const status = el('span', 'pdf-status', 'Opening document…')
    const pageField = el('input')
    const total = el('span')
    const prev = button('ChevronLeft', 'Previous page', () => goTo(number - 1))
    const next = button('ChevronRight', 'Next page', () => goTo(number + 1))
    const smaller = button('Minus', 'Zoom out', () => zoom(1 / 1.2))
    const larger = button('Plus', 'Zoom in', () => zoom(1.2))
    const percent = button(null, 'Actual size', () => setZoom(1))
    const fit = button('Maximize', 'Fit page', () => setZoom(fitMode === 'page' ? 'width' : 'page'))
    const query = el('input')
    const hits = el('span')
    const before = button('ChevronLeft', 'Previous matching page', () => step(-1))
    const after = button('ChevronRight', 'Next matching page', () => step(1))
    search.hidden = tools.hidden = true
    Object.assign(pageField, {type:'text', inputMode:'numeric', autocomplete:'off'})
    pageField.setAttribute('aria-label', 'Page number')
    Object.assign(query, {type:'search', placeholder:'Find in document', autocomplete:'off'})
    query.setAttribute('aria-label', query.placeholder)
    hits.setAttribute('aria-live','polite')
    tools.role = 'group'
    tools.setAttribute('aria-label','Document controls')
    search.role = 'search'
    status.role = 'status'
    scroller.tabIndex = 0
    scroller.setAttribute('aria-label', 'Document page')
    tools.append(prev, pageField, total, next, el('span','pdf-separator'), smaller, percent, larger,
        fit, button('Search', 'Find in document (Ctrl+F)', find))
    search.append(query, hits, before, after, button('X', 'Close document search', clearFind))
    scroller.append(status)
    view.append(tools, search, scroller)
    container.append(view)

    // Read large textbooks on demand. An Office preview is generated on each
    // request, so stream it once instead of converting the file per range.
    const converted = new URL(url, location.href).searchParams.has('preview')
    const loading = getDocument({
        url, cMapPacked:true, cMapUrl:'/cmaps/', standardFontDataUrl:'/standard_fonts/',
        iccUrl:'/iccs/', wasmUrl:'/wasm/', rangeChunkSize:512*1024,
        disableRange:converted, disableStream:!converted, disableAutoFetch:!converted,
    })
    let pdf
    try {
        pdf = await loading.promise
    } catch {
        await loading.destroy()
        status.textContent = converted
            ? 'Preview needs LibreOffice and Bubblewrap. Download the original or try a PDF copy.'
            : 'Could not open the document. Check for a password or a damaged file.'
        return {goTo() {}, find() {}, destroy() {view.remove()}}
    }
    tools.hidden = false
    total.textContent = '/ ' + pdf.numPages
    let number = 0, scale = 1, fitMode = 'width', destroyed = false
    let drawing, textLayer, displayed, cycle = 0, resizeTimer, lastWidth = 0, lastHeight = 0
    let queryTimer, needle = '', matches = [], scan = 0
    const searchIndex = new Map()
    let indexedChars = 0

    function highlight(scroll = false) {
        if (!textLayer) return
        markMatches(textLayer, needle)
        if (scroll) scroller.querySelector('mark')?.scrollIntoView({block:'center', inline:'nearest'})
    }

    async function draw(ticket, reset) {
        drawing?.cancel()
        textLayer?.cancel()
        drawing = textLayer = null
        lastWidth = scroller.clientWidth
        lastHeight = scroller.clientHeight
        if (!lastWidth || destroyed) return
        const y = scroller.scrollTop / scroller.scrollHeight
        const x = (scroller.scrollLeft + scroller.clientWidth / 2) / scroller.scrollWidth
        const current = await pdf.getPage(number)
        if (ticket !== cycle || destroyed) return
        if (displayed && displayed !== current) displayed.cleanup()
        displayed = current
        const original = current.getViewport({scale:1})
        const width = (scroller.clientWidth - 32) / original.width
        const height = (scroller.clientHeight - 32) / original.height
        if (fitMode) scale = Math.max(0.05, Math.min(4, width, fitMode === 'page' ? height : 4))
        const viewport = current.getViewport({scale})
        percent.textContent = Math.round(100 * scale) + '%'
        smaller.disabled = scale <= 0.1
        larger.disabled = scale >= 4
        fit.setAttribute('aria-pressed', String(fitMode === 'page'))
        fit.title = fitMode === 'page' ? 'Fit width' : 'Fit page'
        fit.setAttribute('aria-label', fit.title)
        const sheet = el('div','pdf-paper')
        const canvas = el('canvas')
        const layer = el('div','pdf-text')
        // Bound memory at high zoom and on large, high-density displays.
        const ratio = Math.min(devicePixelRatio, 16384 / Math.max(viewport.width, viewport.height),
            Math.sqrt(16000000 / (viewport.width * viewport.height)))
        canvas.width = Math.ceil(viewport.width * ratio)
        canvas.height = Math.ceil(viewport.height * ratio)
        sheet.style.width = viewport.width + 'px'
        sheet.style.height = viewport.height + 'px'
        sheet.style.setProperty('--total-scale-factor', scale * current.userUnit)
        sheet.append(canvas, layer)
        scroller.replaceChildren(sheet)
        scroller.scrollTo(x * scroller.scrollWidth - scroller.clientWidth / 2, reset ? 0 : y * scroller.scrollHeight)
        drawing = current.render({canvasContext:canvas.getContext('2d'), viewport, transform:[ratio,0,0,ratio,0,0]})
        textLayer = new TextLayer({container:layer, viewport, textContentSource:current.streamTextContent()})
        const [image, text] = await Promise.allSettled([drawing.promise, textLayer.render()])
        if (ticket !== cycle || destroyed) return
        if (image.status === 'rejected') throw image.reason
        if (text.status === 'rejected') notify('This page has no selectable text.')
        else highlight(reset && !!needle)
    }

    function redraw(reset = false) {
        const ticket = ++cycle
        return draw(ticket, reset).catch(() => {
            if (destroyed || ticket !== cycle) return
            status.textContent = 'Page unavailable. Try a different page or download the original.'
            scroller.replaceChildren(status)
        })
    }

    function goTo(location) {
        const match = String(location).match(/(?:^|\b(?:page|slide|p\.?)\s*)(\d+)/i)
        if (!match) return
        number = Math.min(pdf.numPages, Math.max(1, Number(match[1])))
        pageField.value = number
        scroller.setAttribute('aria-label', `Page ${number} of ${pdf.numPages}`)
        prev.disabled = number === 1
        next.disabled = number === pdf.numPages
        onPage(number)
        reportHits()
        return redraw(true)
    }
    function setZoom(value) {
        fitMode = typeof value === 'number' ? null : value
        if (!fitMode) scale = Math.max(0.1, Math.min(4, value))
        return redraw()
    }
    function zoom(by) { setZoom(scale * by) }
    pageField.onfocus = () => pageField.select()
    pageField.onchange = () => {
        if (/^\d+$/.test(pageField.value)) goTo(pageField.value)
        else pageField.value = number
    }
    pageField.onkeydown = event => {
        if (['Escape','Enter'].includes(event.key)) {
            event.preventDefault()
            if (event.key === 'Escape') pageField.value = number
            scroller.focus()
        }
    }

    function find() {
        search.hidden = false
        query.focus()
        query.select()
    }
    function clearFind() {
        search.hidden = true
        searchIndex.clear()
        indexedChars = 0
        query.value = ''
        scheduleSearch()
        scroller.focus()
    }
    function reportHits(scanning = false) {
        const index = matches.indexOf(number)
        hits.textContent = !needle ? '' : scanning ? 'Searching…' : !matches.length ? 'No matches' :
            (index === -1 ? '' : (index + 1) + ' / ') + matches.length + (matches.length === 1 ? ' page' : ' pages')
        before.disabled = after.disabled = !matches.length
    }
    function step(direction) {
        if (!matches.length) return
        const nextPage = direction > 0 ? matches.find(n => n > number) ?? matches[0] :
            matches.findLast(n => n < number) ?? matches.at(-1)
        goTo(nextPage)
    }
    function scheduleSearch() {
        const ticket = ++scan
        clearTimeout(queryTimer)
        needle = normalize(query.value)
        matches = []
        highlight()
        reportHits(!!needle)
        if (!needle) return
        queryTimer = setTimeout(async () => {
            let incomplete = false
            for (let n = 1; n <= pdf.numPages; n++) {
                try {
                    let value = searchIndex.get(n)
                    if (value === undefined) {
                        const current = await pdf.getPage(n)
                        if (ticket !== scan) return
                        const {items} = await current.getTextContent()
                        if (ticket !== scan) return
                        value = pageText(items.map(it => it.str))
                        // A very large book can still be searched in full.
                        if (indexedChars + value.length <= 4_000_000) {
                            searchIndex.set(n, value)
                            indexedChars += value.length
                        }
                    }
                    if (value.includes(needle)) {
                        matches.push(n)
                        if (matches.length === 1) {
                            if (n !== number) goTo(n)
                            else highlight(true)
                        }
                        reportHits(true)
                    }
                } catch { incomplete = true }
                if (ticket !== scan) return
            }
            reportHits()
            if (incomplete) notify('Some pages could not be searched.')
        }, 220)
    }
    query.oninput = scheduleSearch
    query.onkeydown = event => {
        if (event.key === 'Enter') step(event.shiftKey ? -1 : 1)
        if (event.key === 'Escape') {
            event.preventDefault()
            clearFind()
        }
    }
    view.onkeydown = event => {
        if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'f') {
            event.preventDefault()
            find()
            return
        }
        if (event.target.tagName === 'INPUT' || event.ctrlKey || event.metaKey || event.altKey) return
        if (['PageDown','ArrowRight'].includes(event.key)) goTo(number + 1)
        else if (['PageUp','ArrowLeft'].includes(event.key)) goTo(number - 1)
        else if (event.key === 'Home') goTo(1)
        else if (event.key === 'End') goTo(pdf.numPages)
        else return
        event.preventDefault()
    }
    const observer = new ResizeObserver(() => {
        clearTimeout(resizeTimer)
        if (!scroller.clientWidth) return
        if (!lastWidth || fitMode && (lastWidth !== scroller.clientWidth || lastHeight !== scroller.clientHeight))
            resizeTimer = setTimeout(() => redraw(), 100)
    })
    await goTo(page || 1)
    observer.observe(scroller)
    return {
        goTo, find,
        destroy() {
            destroyed = true
            ++scan
            observer.disconnect()
            clearTimeout(resizeTimer)
            clearTimeout(queryTimer)
            drawing?.cancel()
            textLayer?.cancel()
            loading.destroy()
            view.remove()
        },
    }
}
