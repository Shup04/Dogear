import { $, S, el, icon, button, field, submit, dialog, menu, api, base, dir, fileType, nowCourse,
    uploadFile, coursePicker, courseOf, shortCode, courseSubtitle, courseTitle, persist, toggle, notify } from './ui.js'
import { courseSort, courseSections, editCourse, expandPeriod } from './courses.js'

const zone = {Notes:'note', Resources:'resource', Work:'assignment'}
const locked = path => /^(Resources\/Moodle|Work\/Submitted)(\/|$)/.test(path.split('/').slice(2).join('/'))
const movable = path => S.files.get(path)?.movable ?? (path.split('/').length>3 && !locked(path))

function category(path){
    return zone[path.split('/')[2]]
}
function syncPrefs(from,to) {
    const translate = p=>p===from||p.startsWith(from+'/') ? to+p.slice(from.length) : p
    for (const k of ['expanded','pins','recent','exam']) S.pref[k]=S.pref[k].map(translate)
    for (const k of Object.keys(S.pref.positions)) {
        if (translate(k)!==k){
            S.pref.positions[translate(k)]=S.pref.positions[k]
            delete S.pref.positions[k]
        }
    }
    persist()
}
async function move(path,destination) {
    if (destination===path) return
    if (category(path)!==category(destination) || locked(destination)) {
        return notify('Move this to another user folder in '+path.split('/')[2]+'.')
    }
    const affected = S.tabs.filter(t=>t.path && (t.path===path || t.path.startsWith(path+'/')))
    if(S.moving)throw Error('Wait for the current move to finish.')
    S.moving=path
    try {
        // Keep the views intact until the move succeeds, but prevent a new
        // keystroke racing with the final save under the old name.
        for(const t of affected)t.node.inert=true
        for(const t of affected){
            await t.loading
            await t.controller?.flush?.()
            if(t.controller?.dirty?.())throw Error('Finish saving before moving this file.')
        }
        await api('move',{path,destination})
        syncPrefs(path,destination)
        await S.refresh()
        for(const t of affected)if(S.tabs.includes(t))S.relocate(t,destination+t.path.slice(path.length))
        reveal(destination)
    }finally{
        for(const t of affected)t.node.inert=false
        S.moving=null
    }
}
function rename(path,changingFolder=false) {
    const d=dialog(changingFolder?'Move to folder':'Rename')
    const form=el('form')
    d.append(form)
    const input=field(form,changingFolder?'Destination':'Name',el(changingFolder?'select':'input'))
    if(changingFolder){
        for(const p of S.data.folders.filter(p=>category(p)===category(path)&&!locked(p)&&p!==path&&!p.startsWith(path+'/')))
            input.add(new Option(p,p))
        input.value=dir(path)
    }else{
        input.value=base(path)
        const dot=input.value.lastIndexOf('.')
        input.setSelectionRange(0,S.files.has(path)&&dot>0?dot:input.value.length)
    }
    input.required=true
    submit(form,changingFolder?'Move':'Rename',async()=>{
        if(!changingFolder && input.value.includes('/')) throw Error('Enter a filename without a slash.')
        await move(path,changingFolder?input.value+'/'+base(path):dir(path)+'/'+input.value)
        d.close()
    })
    input.focus()
}
function createCourse() {
    const d=dialog('Add a course')
    const form=el('form')
    d.append(form)
    const term=field(form,'Term or group',el('input'))
    term.placeholder='Winter 2027 or Personal'
    const code=field(form,'Course or project name',el('input'))
    code.placeholder='PHYS 101'
    term.required=code.required=true
    submit(form,'Create course',async()=>{
        const course=await api('course',{term:term.value.trim(),code:code.value.trim()})
        d.close()
        await S.refresh()
        reveal(course.path+'/Notes')
        S.focusGraph(course.id)
    })
    term.focus()
}

export function create(kind='note',folder='',dropped=[],source=null) {
    if (kind==='course'||!S.data.courses.length) return createCourse()
    const importing=kind==='import'
    const isFolder=kind==='folder'
    const d=dialog(source?'Start a linked draft':importing?'Import files':isFolder?'New folder':'New Markdown file')
    const form=el('form')
    d.append(form)
    const target=folder || dir(S.current?.path||'')
    const course=field(form,'Course',coursePicker(courseOf(target)?.id||nowCourse(),()=>options('')))
    course.disabled=!!source
    const dest=field(form,'Folder',el('select'))
    const due=el('input')
    due.type='datetime-local'
    const showDue=()=>{if(due.parentElement)due.parentElement.hidden=category(dest.value)!=='assignment'}
    dest.onchange=showDue
    function options(preferred) {
        dest.replaceChildren()
        const root=S.courses.get(course.value).path+'/'
        for (const f of S.data.folders) {
            if (!f.startsWith(root)||locked(f)||(!importing&&!isFolder&&category(f)==='resource')) continue
            if (source&&category(f)!=='assignment')continue
            dest.add(new Option(f.slice(root.length),f))
        }
        const initial=root+(kind==='assignment'?'Work':importing?'Resources':'Notes')
        const choices=Array.from(dest.options,o=>o.value)
        dest.value=choices.includes(preferred)?preferred:choices.includes(initial)?initial:choices[0]
        showDue()
    }
    options(folder)
    const input=field(form,importing?'Files':'Name',el('input'))
    const summary=el('p','hint')
    form.append(summary)
    if(importing) {
        input.type='file'
        input.multiple=true
        input.onchange=()=>{dropped=[...input.files];describe()}
        function describe(){summary.textContent=dropped.length ? dropped.map(f=>f.name).join(', ') :
            'Use Resources for read-only originals, Work for assignments and Notes for your writing.'}
        describe()
    }else{
        input.required=true
        input.placeholder=isFolder?'Study group':'Untitled.md'
        if(source){
            input.value=source.title.replace(/[\\/]/g,'-').replace(/^\.+/,'').trim().slice(0,54)+' draft.md'
            summary.textContent='Save a link to “'+source.title+'”. The original and its deadline stay unchanged.'
        }else if(!isFolder){
            field(form,'Due (optional, local time)',due)
            showDue()
        }
    }
    submit(form,importing?'Import':'Create',async()=>{
        let result
        if(importing) {
            if(!dropped.length) throw Error('Choose a file to import.')
            while(dropped.length){
                const f=dropped[0]
                summary.textContent='Importing '+f.name
                try {result=await uploadFile(f,dest.value,category(dest.value))}
                catch(error){await S.refresh();throw error}
                dropped.shift()
            }
        }else{
            const name=input.value.trim()
            result=await api('create',{folder:dest.value,name:isFolder||/\.(md|markdown|txt)$/i.test(name)?name:name+'.md',
                kind:isFolder?'folder':category(dest.value),draft_for:source?.id,
                due:due.value&&category(dest.value)==='assignment'?new Date(due.value).toISOString():null})
        }
        d.close()
        await S.refresh()
        reveal(result.path)
        if(!isFolder) S.file(result.path)
    })
    if(!importing) input.focus()
}
export function newMenu(anchor) {
    menu(anchor,[
        ['FilePlus2','New note',()=>create()],
        ['ClipboardList','New assignment',()=>create('assignment')],
        ['FolderPlus','New folder',()=>create('folder')],
        ['Upload','Import files',()=>create('import')],
        ['BookPlus','Add course or project',createCourse],
    ])
}

function pin(path,list='pins') {
    toggle(S.pref[list],path)
    renderTree()
}
function context(anchor,path,folder) {
    const course=S.data.courses.find(c=>c.path===path)
    const file=S.files.get(path)
    const pinned=S.pref.pins.includes(path), prep=S.pref.exam.includes(path)
    menu(anchor,[
        course && ['Pencil','Edit course',()=>editCourse(course)],
        course && ['Library','Browse course materials',()=>S.search(false,course.id)],
        course && ['Network','Focus on graph',()=>S.focusGraph(course.id)],
        course && ['FileAudio','Lecture Asides',()=>S.asides(course)],
        file?.item && ['GitFork','View connections',()=>{S.file(path);S.inspect(file.item,true)}],
        file?.item && ['Network','Show on graph',()=>S.focusGraph(file.item)],
        !folder && ['Columns2','Open beside current tab',()=>S.beside(path)],
        folder && !locked(path) && category(path)!=='resource' && ['FilePlus2','New Markdown file',()=>create('note',path)],
        folder && !locked(path) && ['FolderPlus','New folder',()=>create('folder',path)],
        folder && !locked(path) && ['Upload','Import files',()=>create('import',path)],
        [pinned?'PinOff':'Pin',pinned?'Unpin':'Pin to favourites',()=>pin(path)],
        !folder && ['BookMarked',prep?'Remove from exam prep':'Add to exam prep',()=>pin(path,'exam')],
        movable(path) && ['Pencil','Rename',()=>rename(path)],
        movable(path) && ['FolderInput','Move to folder',()=>rename(path,true)],
        !folder && ['Download','Download',()=>S.download(path)],
    ])
}

export function reveal(path) {
    expandPeriod(courseOf(path))
    const parts=path.split('/')
    for(let i=1;i<parts.length;i++) {
        const p=parts.slice(0,i).join('/')
        if(!S.pref.expanded.includes(p)) S.pref.expanded.push(p)
    }
    persist()
    renderTree()
    $('#tree .row:not(.pinned)[data-path="'+CSS.escape(path)+'"]')?.scrollIntoView({block:'nearest'})
}

// Linked lectures have catalog IDs only. Keep them out of the filesystem's
// path map so file moves, drops and renames cannot target the lecture vault.
function lectureRows(tree,course,lectures,depth){
    const folded=S.pref.collapsedLectures??=[]
    const open=!folded.includes(course.id)
    const group=el('div','row lecture-group')
    group.dataset.lectures=course.id
    group.style.setProperty('--depth',depth)
    const header=button(null,'Linked lectures in '+course.label,()=>{
        toggle(folded,course.id)
        renderTree()
        $('#tree [data-lectures="'+CSS.escape(course.id)+'"] button')?.focus({preventScroll:true})
    })
    header.setAttribute('aria-expanded',open)
    header.append(icon(open?'ChevronDown':'ChevronRight',13),icon('Link2'),
        el('span','truncate','Lecture Asides'),el('span','lecture-count',lectures.length))
    const manage=()=>S.asides(course)
    group.append(header,button('Settings2','Manage linked lectures',manage,'','row-menu'))
    tree.append(group)
    if(!open)return
    const titles=new Set(),duplicates=new Set()
    for(const item of lectures){
        if(titles.has(item.title))duplicates.add(item.title)
        titles.add(item.title)
    }
    for(const item of lectures.sort((a,b)=>b.asides.localeCompare(a.asides))){
        const row=el('div','row lecture-row'+(S.current?.item===item.id?' chosen':''))
        row.dataset.lectureItem=item.id
        row.style.setProperty('--depth',depth+1)
        const day=item.asides.match(/^\d{4}-\d{2}-\d{2}/)?.[0]
        const title=(duplicates.has(item.title)?(day||item.asides)+' · ':'')+item.title
        const launch=button('FileAudio',title,()=>S.openItem(item.id),title)
        launch.prepend(el('i','spacer'))
        const beside=()=>S.besideLecture(item.id)
        row.append(launch)
        if(S.current?.item!==item.id)row.append(button('Columns2','Open beside current tab',beside,'','row-menu'))
        row.oncontextmenu=e=>{
            e.preventDefault()
            menu(e,[
                S.current?.item!==item.id&&['Columns2','Open beside current tab',beside],
                ['Network','Show on graph',()=>S.focusGraph(item.id)],
                ['Settings2','Manage linked lectures',manage]
            ])
        }
        tree.append(row)
    }
}

export function renderTree() {
    const tree=$('#tree'), lists=$('#collections'), top=tree.scrollTop
    tree.replaceChildren()
    lists.replaceChildren()
    const {folders,courses,files,items}=S.data
    const expanded=new Set(S.pref.expanded)
    const byPath=new Map(courses.map(c=>[c.path,c]))
    const lectures=new Map()
    for(const item of items)if(item.asides){
        if(!lectures.has(item.course))lectures.set(item.course,[])
        lectures.get(item.course).push(item)
    }
    const children=new Map()
    const directories=new Set([...folders,...courses.flatMap(c=>[c.term,c.path])])
    function add(parent,path){
        if (!children.has(parent)) children.set(parent,[])
        children.get(parent).push(path)
    }
    for(const p of [...directories].sort((a,b)=>a.localeCompare(b,undefined,{numeric:true}))) add(p.includes('/')?dir(p):'',p)
    for(const file of files) add(dir(file.path),file.path)

    function row(path,depth,pinned=false){
        const folder=directories.has(path), open=expanded.has(path)
        const file=S.files.get(path)
        const current=S.current?.path===path
        const course=byPath.get(path)
        const selected=course && S.current?.key==='graph' && (S.selected===course.id || S.items.get(S.selected)?.course===course.id)
        const r=el('div','row'+(current||selected?' chosen':''))
        r.dataset.path=path
        r.style.setProperty('--depth',depth)
        if(pinned)r.classList.add('pinned')
        const name=course?(course.label||shortCode(course)):base(path)
        const b=button(null,course?courseTitle(course):path,()=>{
            if(!folder) S.file(path)
            else if(pinned) reveal(path)
            else {
                toggle(S.pref.expanded,path)
                renderTree()
                $('#tree .row:not(.pinned)[data-path="'+CSS.escape(path)+'"] button')?.focus({preventScroll:true})
            }
        })
        if(folder&&!pinned) {
            b.append(icon(open?'ChevronDown':'ChevronRight',13))
            b.setAttribute('aria-expanded',open)
        }else b.append(el('i','spacer'))
        const mark=icon(folder?(open?'FolderOpen':'Folder'):fileType(path))
        mark.classList.add(folder?'folder':fileType(path))
        b.append(mark)
        if(course){
            r.classList.add('course-row')
            const label=el('span','course-label')
            label.append(el('span','course-name',name))
            const subtitle=courseSubtitle(course)
            if(subtitle)label.append(el('span','course-subtitle truncate',subtitle))
            b.append(label)
        }else b.append(el('span','truncate',name))
        r.append(b)
        const item=S.items.get(file?.item)
        if(item?.due&&item.status==='open'&&!item.submitted&&new Date(item.due)>new Date()){
            const due=el('i','due-dot')
            due.title='Due '+dateShort(item.due)
            r.append(due)
        }
        if(file&&S.pref.seen && file.modified>S.pref.seen && !S.pref.recent.includes(path)) r.append(el('i','new-dot'))
        const dots=button('Ellipsis','Options for '+name,e=>context(e.currentTarget,path,folder),'','row-menu')
        r.append(dots)
        r.oncontextmenu=e=>{e.preventDefault();context(e,path,folder)}
        if(!pinned&&movable(path)){
            r.draggable=true
            r.ondragstart=e=>e.dataTransfer.setData('application/x-dogear',path)
        }
        if(folder&&!locked(path)){
            r.ondragover=e=>{e.preventDefault();r.classList.add('drop')}
            r.ondragleave=()=>r.classList.remove('drop')
            r.ondrop=e=>{
                e.preventDefault()
                e.stopPropagation()
                r.classList.remove('drop')
                if(e.dataTransfer.files.length) return create('import',path,[...e.dataTransfer.files])
                const source=e.dataTransfer.getData('application/x-dogear')
                if(source && category(path)) move(source,path+'/'+base(source))
            }
        }
        tree.append(r)
        if(!pinned&&folder&&open) {
            const entries=children.get(path)||[]
            const linked=course&&lectures.get(course.id)
            if(linked)lectureRows(tree,course,linked,depth+1)
            for (const sub of entries) row(sub,depth+1)
            if (!entries.length&&!linked) {
                const empty=el('div','empty-dir','Empty folder')
                empty.style.setProperty('--depth',depth+1)
                tree.append(empty)
            }
        }
    }
    const favourites=S.pref.pins.filter(p=>S.files.has(p)||directories.has(p))
    if(favourites.length) {
        tree.append(el('h3','section-title','Favourites'))
        favourites.forEach(p=>row(p,0,true))
    }
    const heading=el('h3','section-title','Workspace')
    if(courses.length)heading.append(courseSort(renderTree))
    heading.append(button('Plus','Add course or project',createCourse))
    tree.append(heading)
    if(S.pref.courseOrder==='term'){
        for(const path of children.get('')||[])row(path,0)
    }else courseSections(tree,row,renderTree)
    if (!courses.length) tree.append(button('BookPlus','Add a course',createCourse,'Add a course','empty-add'))
    tree.scrollTop=top

    lists.append(el('h3','section-title','Collections'))
    const due=items.filter(t=>t.kind==='assignment'&&t.status==='open'&&!t.submitted&&t.due&&new Date(t.due)>new Date()).length
    for (const [key,name,symbol,count] of [
        ['due','Upcoming assignments','CalendarClock',due],['recent','Recently opened','Clock3'],
        ['exam','Exam prep','BookMarked',S.pref.exam.length],['asides','Lecture Asides','FileAudio'],
        ['remarks','Lecture remarks','MessageSquareQuote'],
        ['connections','Review connections','GitFork']]) {
        const open=key==='asides'?()=>S.linkLectures(nowCourse()):()=>S.collection(key,name,symbol)
        const b=button(symbol,name,open,name,S.current?.key===key?'chosen':'')
        if(key==='asides'&&S.data.recorder){
            b.title='Record or link a lecture'
            b.append(el('small','badge','Record'))
        }
        if (count) b.append(el('small','badge',String(count)))
        lists.append(b)
    }
}
const dateShort=iso=>new Date(iso).toLocaleString()
export function initTree(){
    $('#tree').onkeydown=e=>{
        if(e.defaultPrevented||e.isComposing||e.ctrlKey||e.metaKey||e.altKey)return
        const active=e.target.closest('.row,.course-section')
        if(!active||e.target.matches('.row-menu'))return
        const row=active.matches('.course-section')?active:active.firstChild
        const expanded=row.getAttribute('aria-expanded')
        const course=S.data.courses.find(c=>c.path===active.dataset.path)
        if(e.key==='ArrowUp'||e.key==='ArrowDown') {
            const buttons=[...document.querySelectorAll('#tree .course-section,#tree .row > button:first-child')]
            buttons[buttons.indexOf(row)+(e.key==='ArrowUp'?-1:1)]?.focus()
        }else if((e.key==='ArrowRight'&&expanded==='false')||(e.key==='ArrowLeft'&&expanded==='true'))row.click()
        else if(e.key==='ArrowLeft'&&course&&S.pref.courseOrder!=='term')$('#tree [data-period="'+course.period+'"]')?.focus()
        else if(e.key==='ArrowLeft'&&active.dataset.lectureItem){
            const id=S.items.get(active.dataset.lectureItem).course
            $('#tree [data-lectures="'+CSS.escape(id)+'"] button')?.focus()
        }
        else if(e.key==='ArrowLeft'&&active.dataset.lectures){
            const path=S.courses.get(active.dataset.lectures).path
            $('#tree .course-row:not(.pinned)[data-path="'+CSS.escape(path)+'"] button')?.focus()
        }
        else if(active===row&&e.key!=='ArrowRight')return
        else if(e.key==='ArrowLeft') $('#tree [data-path="'+CSS.escape(dir(active.dataset.path))+'"] button')?.focus()
        else if(e.key==='ArrowRight'&&expanded==='true') active.nextElementSibling?.querySelector('button')?.focus()
        else if(e.key==='F2'&&course) editCourse(course)
        else if(e.key==='F2'&&active.dataset.path&&movable(active.dataset.path)) rename(active.dataset.path)
        else return
        e.preventDefault()
    }
    $('#new').onclick=e=>newMenu(e.currentTarget)
    $('#newFile').onclick=()=>create('note')
    $('#newFolder').onclick=()=>create('folder')
    $('#upload').onclick=()=>create('import')
    $('#collapse').onclick=()=>{S.pref.expanded=[];persist();renderTree()}
    const resize=$('#resize')
    function resizeTo(width){
        S.pref.width=Math.min(490,Math.max(210,Math.round(width)))
        document.documentElement.style.setProperty('--left',S.pref.width+'px')
        resize.setAttribute('aria-valuenow',S.pref.width)
    }
    resize.onkeydown=e=>{
        if(!['ArrowLeft','ArrowRight','Home','End'].includes(e.key))return
        const next={ArrowLeft:S.pref.width-15,ArrowRight:S.pref.width+15,Home:210,End:490}
        resizeTo(next[e.key])
        persist()
        e.preventDefault()
    }
    resize.onpointerdown=e=>resize.setPointerCapture(e.pointerId)
    resize.onpointermove=e=>{
        if(!resize.hasPointerCapture(e.pointerId))return
        resizeTo(e.clientX)
    }
    resize.onpointerup=persist
    document.addEventListener('dragover',e=>{if(e.dataTransfer.types.includes('Files'))e.preventDefault()})
    document.addEventListener('drop',e=>{
        if(!e.dataTransfer.files.length)return
        e.preventDefault()
        if(!e.target.closest('.de'))create('import','',[...e.dataTransfer.files])
    })
}
