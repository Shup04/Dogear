import {
    createElement, Search, FilePlus2, FolderPlus, Upload, ChevronsDownUp, PanelLeft, PanelRight,
    ChevronDown, ChevronRight, ChevronLeft, FileText, File, NotebookPen, Files, Paperclip,
    Folder, FolderOpen, FilePenLine, FileImage, Presentation, FileAudio, Mic, Square, Video, BookOpen,
    GraduationCap, X, Plus, Check, CheckCheck, AlertCircle, Pin, PinOff, MoreHorizontal, Ellipsis,
    Clock3, CalendarDays, Network, BookMarked, ArrowLeft, ArrowRight, RefreshCw, Pencil, Link2,
    Link2Off, Unlink, ArrowUpRight, ExternalLink, Settings2, Keyboard, ClipboardList, Bookmark,
    Library, Layers, Download, Minus, Maximize, Minimize, Rotate3D, Focus, Crosshair, Trash2,
    MessageSquareQuote, GitFork, Sparkles, Quote, ArrowUp, Eye, Columns2, Star, FileCode2,
    FolderInput, BookPlus, CircleHelp, Play, Pause, SlidersHorizontal, CornerDownLeft,
    HardDrive, LockKeyhole, Info, FileStack, CalendarClock, ChevronsUpDown, ListFilter
} from 'lucide'

const icons = {Search, FilePlus2, FolderPlus, Upload, ChevronsDownUp, PanelLeft, PanelRight,
    ChevronDown, ChevronRight, ChevronLeft, FileText, File, NotebookPen, Files, Paperclip,
    Folder, FolderOpen, FilePenLine, FileImage, Presentation, FileAudio, Mic, Square, Video, BookOpen,
    GraduationCap, X, Plus, Check, CheckCheck, AlertCircle, Pin, PinOff, MoreHorizontal, Ellipsis,
    Clock3, CalendarDays, Network, BookMarked, ArrowLeft, ArrowRight, RefreshCw, Pencil, Link2,
    Link2Off, Unlink, ArrowUpRight, ExternalLink, Settings2, Keyboard, ClipboardList, Bookmark,
    Library, Layers, Download, Minus, Maximize, Minimize, Rotate3D, Focus, Crosshair, Trash2,
    MessageSquareQuote, GitFork, Sparkles, Quote, ArrowUp, Eye, Columns2, Star, FileCode2,
    FolderInput, BookPlus, CircleHelp, Play, Pause, SlidersHorizontal, CornerDownLeft,
    HardDrive, LockKeyhole, Info, FileStack, CalendarClock, ChevronsUpDown, ListFilter}
export const $ = (q, root=document) => root.querySelector(q)
export const S = {tabs:[],current:null,second:null,selected:null,history:[],index:-1,scope:''}

export function el(tag, cls='', text='') {
    const n = document.createElement(tag)
    n.className = cls
    if (text !== '') n.textContent = text
    return n
}
export function icon(name, size=16) {
    return createElement(icons[name] || File, {width:size,height:size,'stroke-width':1.7,'aria-hidden':true})
}
export function button(name, label, run, text='', cls='') {
    const b = el('button', cls)
    b.type = 'button'
    b.title = label
    b.setAttribute('aria-label',label)
    if (name) b.append(icon(name))
    if (text) b.append(el('span','truncate',text))
    b.onclick = run
    return b
}
export const base = path => path.split('/').pop()
export const dir = path => path.slice(0,path.lastIndexOf('/'))
export const ext = path => path.split('.').pop().toLowerCase()
export const fileUrl = (path, option='') => '/file?'+new URLSearchParams({path})+(option?'&'+option+'=1':'')
export const shortCode = course => course?.code?.replace(/^([a-z]+)_(\d+)_(\w+)_(\d+)$/i,'$1 $2 · $3') || course?.code || ''
export const periods = {current:'Current',upcoming:'Upcoming',past:'Past',unknown:'Undated'}
const periodOrder = Object.keys(periods)
const names = new Intl.Collator(undefined,{numeric:true,sensitivity:'base'})
export function orderedCourses(courses=S.data.courses, order='period'){
    const byName=(a,b)=>names.compare(a.label||a.code,b.label||b.code)||names.compare(a.code,b.code)||names.compare(a.term,b.term)
    if(order==='name')return [...courses].sort(byName)
    if(order==='code')return [...courses].sort((a,b)=>names.compare(a.code,b.code)||byName(a,b))
    if(order==='term')return [...courses].sort((a,b)=>names.compare(a.term,b.term)||byName(a,b))
    return [...courses].sort((a,b)=>{
        const period=periodOrder.indexOf(a.period)-periodOrder.indexOf(b.period)
        const date=(a.start||'').localeCompare(b.start||'')
        return period||(a.period==='upcoming'?date:-date)||byName(a,b)
    })
}
export function courseSubtitle(c){
    let code=!c.label||c.label===c.code?'':shortCode(c)
    if(code.startsWith(c.label+' ')){
        code=code.slice(c.label.length+1).trim()
        if(c.semester&&/^[FWS]\d{2}$/i.test(code)&&c.semester.endsWith(code.slice(1)))code=''
    }
    return [code,c.semester].filter(Boolean).join(' · ')
}
export function courseTitle(c){
    return [c.label||shortCode(c), courseSubtitle(c)].filter(Boolean).join(' · ')
}

// Moodle often gives several distinct handouts the same activity title.
// Keep the original searchable while making the map and inspector unambiguous.
export function labelMaterials(items){
    const groups=new Map()
    for(const item of items){
        if(/^[\s.…_-]*$/.test(item.title))item.display=base(item.files[0]||'')||'Untitled '+item.kind
        const key=item.course+'\n'+(item.display||item.title)
        if(!groups.has(key))groups.set(key,[])
        groups.get(key).push(item)
    }
    for(const group of groups.values()){
        if(group.length<2)continue
        const names=group.map(i=>base(i.files[0]||''))
        const useFile=names.every(Boolean)&&new Set(names).size===group.length
        group.forEach((item,i)=>{
            item.display=(item.display||item.title)+' · '+(useFile?names[i]:(i+1)+' of '+group.length)
        })
    }
}
export const fileType = path => {
    const extn = ext(path)
    if (['md','markdown'].includes(extn)) return 'NotebookPen'
    if (['png','jpg','jpeg','webp','gif'].includes(extn)) return 'FileImage'
    if (['mp3','wav','flac','ogg','m4a'].includes(extn)) return 'FileAudio'
    if (['mp4','webm','mov'].includes(extn)) return 'Video'
    if (['ppt','pptx','odp'].includes(extn)) return 'Presentation'
    if (extn === 'pdf') return 'BookOpen'
    if (['txt','doc','docx','odt','vtt','srt'].includes(extn)) return 'FileText'
    return 'File'
}
export const itemIcon = item => ({note:'NotebookPen',resource:'BookOpen',assignment:'ClipboardList'}[item.kind])
export const courseOf = path => S.data.courses.find(c=>path.startsWith(c.path+'/')||path===c.path)
export const stamp = location => location?.match(/\b(?:\d{1,2}:)?\d{1,2}:\d{2}(?:[.,]\d+)?\b/)?.[0]

// A link chosen by the student takes precedence over filename matching.
// Never guess among multiple possible lectures.
export function recording(id, path) {
    const item=S.items.get(id)
    const media=p=>['FileAudio','Video'].includes(fileType(p))
    if(path && media(path) && S.files.has(path)) return path
    const own=item?.files.filter(media)||[]
    if(own.length===1)return own[0]
    const linked=new Set()
    for(const {source,target} of S.data.links) {
        if(source!==id && target!==id)continue
        const other=S.items.get(source===id?target:source)
        for(const p of other?.files||[])if(media(p))linked.add(p)
    }
    if(linked.size)return linked.size===1?[...linked][0]:null
    if(!path)return null
    const stem=p=>base(p).replace(/\.[^.]+$/,'').toLowerCase()
    const course=courseOf(path)
    const matches=own.length?own:S.data.files.map(f=>f.path).filter(p=>p.startsWith(course?.path+'/')&&media(p))
    const exact=matches.filter(p=>stem(p)===stem(path))
    return exact.length===1?exact[0]:null
}
export const date = iso => iso ? new Date(iso).toLocaleDateString(undefined,{month:'short',day:'numeric',year:'numeric'}) : ''
export const nowCourse = () => S.items.get(S.current?.item)?.course || S.items.get(S.selected)?.course ||
    S.courses.get(S.selected)?.id || S.scope || orderedCourses()[0]?.id
export function coursePicker(value, change, all=false, courses=orderedCourses()) {
    const select = el('select')
    select.setAttribute('aria-label','Course')
    if (all) select.add(new Option('All courses',''))
    for(const c of courses){
        const option=new Option(courseTitle(c),c.id)
        option.title=c.name||c.code
        select.add(option)
    }
    select.value = value
    select.onchange = ()=>change(select.value)
    return select
}

export async function api(route, data={}) {
    const file = data instanceof Blob
    const res = await fetch('/api/'+route, {method:'POST',headers:{
        'Content-Type':file ? 'application/octet-stream' : 'application/json',
        'X-Dogear':$('meta[name=dogear]').content
    }, body:file ? data : JSON.stringify(data)})
    const body = await res.json()
    if (!res.ok) throw new Error(body.error || 'Request failed')
    return body
}
export const uploadFile = (file,folder,kind,name=file.name) =>
    api('upload?'+new URLSearchParams({folder,kind,name}),file)
let timer
export function notify(message) {
    const t = $('#toast')
    t.textContent = message
    t.hidden = false
    clearTimeout(timer)
    timer = setTimeout(()=>t.hidden=true,5500)
}
export function dialog(title, cls='') {
    const d = $('#dialog')
    if (d.open) d.close()
    d.className = cls
    const head = el('div','dialog-head')
    head.append(el('h2','',title),button('X','Close',()=>d.close()))
    d.replaceChildren(head)
    d.onclick=e=>{
        const box=d.getBoundingClientRect()
        if(e.target===d && (e.clientX<box.left||e.clientX>box.right||e.clientY<box.top||e.clientY>box.bottom))d.close()
    }
    d.showModal()
    return d
}

export function menu(anchor, rows) {
    const pop = $('#popup')
    const trigger = anchor instanceof Element ? anchor :
        anchor.target.closest('button') || anchor.currentTarget.querySelector('button')
    const box = anchor instanceof Element ? anchor.getBoundingClientRect() :
        {left:anchor.clientX,bottom:anchor.clientY}
    function dismiss(){
        pop.hidden=true
        trigger?.focus({preventScroll:true})
    }
    pop.replaceChildren()
    for (const row of rows) {
        if (!row) continue
        const [symbol,label,action] = row
        const b = button(symbol,label,()=>{dismiss();action()},label)
        b.role='menuitem'
        pop.append(b)
    }
    pop.hidden=false
    pop.style.left = Math.max(6,Math.min(box.left,innerWidth-pop.offsetWidth-8))+'px'
    pop.style.top = Math.max(6,Math.min(box.bottom+4,innerHeight-pop.offsetHeight-8))+'px'
    pop.onkeydown=e=>{
        if(e.key==='Escape'||e.key==='Tab'){
            // Let Tab continue from the trigger in the browser's normal order.
            if(e.key==='Escape')e.preventDefault()
            dismiss()
        }else if(e.key==='ArrowDown'||e.key==='ArrowUp'){
            e.preventDefault()
            const buttons=[...pop.children]
            buttons[(buttons.indexOf(document.activeElement)+(e.key==='ArrowDown'?1:-1)+buttons.length)%buttons.length].focus()
        }
    }
    pop.firstChild?.focus({preventScroll:true})
}
document.addEventListener('pointerdown',e=>{if (!$('#popup').contains(e.target)) $('#popup').hidden=true})
export function persist() {
    if (!S.key) return
    try { localStorage.setItem(S.key,JSON.stringify(S.pref)) }
    catch { if(!S.storageWarning)notify('This browser could not save your view settings.'); S.storageWarning=true }
}
export function toggle(list,key) {
    if (list.includes(key)) list.splice(list.indexOf(key),1)
    else list.unshift(key)
    persist()
}
export function field(form, name, input) {
    const label=el('label','field',name)
    label.append(input)
    form.append(label)
    return input
}
export function submit(form, label, action) {
    const error = el('p','error')
    const b = el('button','primary',label)
    form.append(error,b)
    form.onsubmit = async e=>{
        e.preventDefault()
        b.disabled=true
        try { await action() } catch(ex) { error.textContent=ex.message }
        finally { b.disabled=false }
    }
}
