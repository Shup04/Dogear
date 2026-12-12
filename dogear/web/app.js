import 'katex/dist/katex.min.css'
import 'highlight.js/styles/github-dark.css'
import './style.css'
import './editor.css'
import './pdf.css'
import { $,S,el,button,icon,api,menu,dialog,persist,notify,base,dir,ext,fileType,fileUrl,uploadFile,
    courseOf,itemIcon,coursePicker,date,stamp,recording,courseTitle,orderedCourses,labelMaterials } from './ui.js'
import { graphData,graphControls,inspectMapEdge,scanGraph,browseNetwork,networkList } from './network.js'
import { linkLectures,openLecture } from './asides.js'
import { expandPeriod } from './courses.js'
import { initTree,renderTree,create,reveal } from './tree.js'
import { mountGraph } from './graph.js'
import { showContext,collection,search,openSource,suggest,preferences,shortcuts,assignmentTools } from './study-ui.js'
import { toggleChat,updateMaterials,fileChatButton } from './chat.js'

for (const b of document.querySelectorAll('[data-icon]')){
    b.prepend(icon(b.dataset.icon,17))
    if(b.title) b.setAttribute('aria-label',b.title)
}
const mobile = matchMedia('(max-width:760px)')
const graph = {key:'graph',name:'Graph',symbol:'Network',node:el('div','pane graph')}
let graphApi,refreshing
function guideToGraph(){
    const d=dialog('Reading the graph')
    const body=el('div','dialog-body graph-guide')
    body.append(el('p','','Select a course to spread out its materials. Select a document to inspect it, or double-click to open it.'))
    for(const [kind,name,detail] of [
        ['member','Course material','Toggle Course spokes under graph connections to see course membership.'],
        ['saved','Saved link','Solid lines show links you saved and citations in your drafts.'],
        ['hinted','Suggestion','Select a dashed line to check its evidence. Choose Across courses to look beyond course boundaries.'],
        ['location','Saved location','Select a diamond to jump to a passage, page or timestamp.']
    ]){
        const row=el('div')
        row.append(el('i',kind),el('strong','',name),el('p','hint',detail))
        body.append(row)
    }
    body.append(el('p','hint','Drag to rotate and scroll to zoom. Page Up and Page Down browse points. Hold Shift to browse links. Press Enter to inspect and Home to reset.'))
    d.append(body)
}
function renderGraph() {
    graphApi?.destroy()
    const scene=graph.node
    if(!S.data.courses.some(c=>c.period===S.pref.period))S.pref.period=''
    const data=graphData()
    if(!data.courses.some(c=>c.id===S.scope)||(!S.items.has(S.selected)&&!S.courses.has(S.selected))){
        S.selected=null
        S.scope=''
    }
    const canvas=el('canvas')
    canvas.tabIndex=0
    canvas.setAttribute('aria-label','Knowledge graph. Drag to rotate, scroll to zoom. Choose a course to explore.')
    const controls=el('div','map-controls')
    const legend=el('div','legend')
    const zoom=el('span','zoom','100%')
    const spin=button('Rotate3D','Auto-rotate',()=>{
        S.pref.motion=!S.pref.motion
        motion()
        persist()
    })
    const scope=el('div','map-scope')
    const select=coursePicker(S.scope,id=>focusGraph(id),true,orderedCourses(data.courses))
    select.className='map-course'
    select.title='Focus on a course'
    scope.append(icon('Layers'),select)
    scene.replaceChildren(canvas,scope,legend,controls)
    controls.append(button('Minus','Zoom out',()=>graphApi.zoom(0.8)),zoom,
        button('Plus','Zoom in',()=>graphApi.zoom(1.25)),el('i','divider'),spin,
        button('Focus','Fit graph',()=>focusGraph('')),
        button('Maximize','Toggle fullscreen',async()=>{
            if(document.fullscreenElement) await document.exitFullscreen()
            else await document.documentElement.requestFullscreen()
        }))
    for (const [type,name] of [['course','Courses'],['resource','Resources'],['note','Notes'],['assignment','Assignments'],['suggested','Suggested'],['saved','Saved']]){
        const key=el('span','type '+type,name)
        key.prepend(el('i'))
        legend.append(key)
    }
    legend.append(button('CircleHelp','Reading the graph',guideToGraph))
    if(!S.data.courses.length){
        const empty=el('div','welcome')
        empty.append(icon('BookOpen',36),el('h1','','Start your library'),
            el('p','','Add a course to collect readings, write notes and connect your sources.'),
            button('Plus','Add a course',()=>create('course'),'Add a course','primary'))
        scene.append(empty)
        controls.hidden=legend.hidden=scope.hidden=true
    }else graphControls(scene,scope)
    graphApi=mountGraph(canvas,{...data,
        onOpen:id=>openItem(id),onSelect:id=>selectGraph(id),onEdge:inspectMapEdge,onLocation:openSource,onZoom:p=>zoom.textContent=p+'%'})
    if (S.selected) graphApi.focus(S.selected)
    function motion(){
        spin.classList.toggle('chosen',S.pref.motion)
        spin.setAttribute('aria-pressed',String(S.pref.motion))
        graphApi.setMotion(S.pref.motion)
    }
    motion()
}
function selectGraph(id) {
    S.selected=id
    S.scope=S.items.get(id)?.course || id || ''
    $('.map-scope select').value=S.scope
    if(id) {
        const c=S.courses.get(S.scope)
        expandPeriod(c)
        if(c&&!S.pref.expanded.includes(c.term)) S.pref.expanded.push(c.term)
    }
    showContext(id,!!id)
    renderTree()
    $('#tree .chosen')?.scrollIntoView({block:'nearest'})
}
function focusGraph(id) {
    const c=S.courses.get(S.items.get(id)?.course||id)
    if(c&&S.pref.period&&c.period!==S.pref.period){
        S.pref.period=''
        persist()
        renderGraph()
    }
    if(S.current!==graph)activate(graph)
    selectGraph(id)
    if(id)graphApi.focus(id)
    else graphApi.reset()
}
async function refresh(update=true){
    // A mutation may have completed after the in-flight index was captured.
    while(refreshing)await refreshing
    refreshing=(async()=>{
        const data=await api('index')
        labelMaterials(data.items)
        S.data=data
        S.items=new Map(data.items.map(i=>[i.id,i]))
        S.files=new Map(data.files.map(f=>[f.path,f]))
        S.courses=new Map(data.courses.map(c=>[c.id,c]))
        if(!S.key) {
            S.key='dogear-v1-'+data.key
            let prefs
            try {prefs=JSON.parse(localStorage.getItem(S.key)||'{}')} catch {}
            S.pref={expanded:[...new Set(data.courses.map(c=>c.term))],pins:[],exam:[],positions:{},recent:[],
                motion:false,width:269, ...prefs}
            document.documentElement.style.setProperty('--left',S.pref.width+'px')
            document.body.dataset.theme=S.pref.theme||'dusk'
            document.body.classList.toggle('compact',!!S.pref.compact)
        }
        const count=(rows,label)=>rows.length.toLocaleString()+' '+label+(rows.length===1?'':'s')
        $('#counts').textContent=[count(data.courses,'course'),count(data.files,'file'),count(data.links,'saved link')].join('   /   ')
        $('#sync').replaceChildren(icon(data.needs_login?'AlertCircle':'HardDrive',14),el('span','',data.needs_login?'Moodle sign-in needed':data.last_sync?'Moodle · '+date(data.last_sync):'Local workspace'))
        $('#sync').classList.toggle('warning',data.needs_login)
        let renamed=false
        for(const tab of [...S.tabs]){
            if(!tab.controller?.refreshLecture)continue
            const lecture=S.items.get(tab.item)
            if(lecture&&tab.name!==lecture.title){
                tab.name=lecture.title
                renamed=true
            }
            tab.controller.refreshLecture(lecture)
        }
        if(renamed)tabbar()
        renderTree()
        renderGraph()
        updateMaterials()
        scanGraph()
        if(update)S.current?.update?.()
    })().finally(()=>{refreshing=null})
    return refreshing
}

function tabbar(){
    const tabs=$('#tabs')
    tabs.replaceChildren()
    for(const t of S.tabs){
        const row=el('div','tab'+(t===S.current?' active':'')+(t===S.second?' secondary':''))
        const b=button(t.symbol,t.path||t.name,()=>activate(t),t.name)
        b.role='tab'
        b.setAttribute('aria-label',t.name)
        b.setAttribute('aria-selected',t===S.current)
        row.append(b)
        if(t!==graph){
            row.append(button('X','Close '+t.name,()=>close(t),'','tab-close'))
            row.onauxclick=e=>{if(e.button===1)close(t)}
        }
        row.oncontextmenu=e=>{
            e.preventDefault()
            menu(e,[
                t.path&&['Folder','Reveal in explorer',()=>{setExplorer(true);reveal(t.path)}],
                t!==S.current&&['Columns2','Open beside current tab',()=>split(t)],
                t!==graph&&['X','Close tab',()=>close(t)]
            ])
        }
        tabs.append(row)
    }
    $('.active',tabs)?.scrollIntoView({block:'nearest',inline:'nearest'})
    $('#back').disabled=S.index<=0
    $('#forward').disabled=S.index>=S.history.length-1
    $('#split').classList.toggle('chosen',!!S.second)
    $('#message').textContent=S.current?.status||''
    document.title=S.current?.name+' · Dogear'
}
function arrange() {
    $('#panes').classList.toggle('split',!!S.second)
    for (const t of S.tabs) {
        t.node.hidden=t!==S.current&&t!==S.second
        if(t.node.hidden)t.controller?.pause?.()
        t.node.classList.toggle('beside',t===S.second)
    }
    tabbar()
}
function activate(tab,record=true) {
    if(tab===graph&&S.staleNetwork){
        S.staleNetwork=false
        scanGraph()
    }
    if(tab===S.second) S.second=S.current
    S.current=tab
    if(record&&S.history[S.index]!==tab) {
        S.history.splice(S.index+1)
        S.index=S.history.push(tab)-1
    }
    if (tab.path) {
        S.pref.recent=[tab.path,...S.pref.recent.filter(p=>p!==tab.path)].slice(0,50)
        persist()
    }
    if(mobile.matches) setExplorer(false)
    arrange()
    renderTree()
    if($('#context.chat-open')&&!mobile.matches)updateMaterials()
    else if(!$('#context').hidden)showContext(tab===graph?S.selected:tab.item,!mobile.matches)
    if(tab.update)tab.update()
    return tab
}
function addTab(opts) {
    const t=opts
    t.node??=el('section','pane')
    S.tabs.push(t)
    $('#panes').append(t.node)
    return activate(t)
}
async function close(tab){
    if(!tab||tab===graph||!S.tabs.includes(tab))return
    try {await tab.controller?.flush?.()}
    catch(error){activate(tab);notify(error.message);return}
    if(tab.controller?.dirty?.())return
    const index=S.tabs.indexOf(tab)
    if(index<0)return
    tab.controller?.destroy?.()
    tab.node.remove()
    S.tabs.splice(index,1)
    S.index-=S.history.slice(0,S.index+1).filter(t=>t===tab).length
    S.history=S.history.filter(t=>t!==tab)
    if(S.second===tab) S.second=null
    if(S.current===tab){
        const next=S.second||S.history[S.index]||S.tabs[index-1]||graph
        S.second=null
        activate(next)
    }else arrange()
}
function split(tab){
    if(tab && tab!==S.current) S.second=tab
    else if(S.second) S.second=null
    else {
        const other=S.tabs.findLast(t=>t!==S.current&&t!==graph)
        if(other)S.second=other
        else {search(true);return}
    }
    if(S.second && innerWidth<1180) showContext(null,false)
    arrange()
}
function beside(path){
    const prior=S.current
    if(prior.path===path) return
    const other=file(path)
    if(!other)return
    S.second=null
    activate(prior)
    split(other)
}
function besideLecture(id){
    const prior=S.current
    if(!S.items.get(id)?.asides||prior.item===id)return
    const lecture=openItem(id)
    S.second=null
    activate(prior)
    split(lecture)
}
function download(path) {
    const a=el('a')
    a.href=fileUrl(path,'download')
    a.download=base(path)
    a.click()
}
function play(path,at) {
    const tab=file(path,at)
    tab?.controller?.play?.()
}
function openItem(id,location='',specific='') {
    const item=S.items.get(id)
    if(!item) return notify('This item is no longer available.')
    if(item.asides)return openLecture(item,location)
    let path=item.files.includes(specific)?specific:item.path
    if(!path&&item.files.length===1&&!item.details&&item.kind!=='assignment')path=item.files[0]
    if(path)return file(path,location)
    const existing=S.tabs.find(t=>t.key===id)
    if(existing)return activate(existing)
    const tab=addTab({key:id,item:id,name:item.title,symbol:itemIcon(item)})
    tab.update=()=>{
        const info=S.items.get(id)||item
        const page=el('article','document')
        page.append(el('div','crumb',courseTitle(S.courses.get(info.course))),el('h1','',info.title))
        if(info.due)page.append(el('p','hint','Due '+new Date(info.due).toLocaleString()))
        const tools=el('div','row-actions')
        if(info.url){
            const a=el('a','soft','Moodle')
            a.href=info.url
            a.target='_blank'
            a.rel='noreferrer'
            a.prepend(icon('ExternalLink'))
            tools.append(a)
        }
        tools.append(button('GitFork','View connections',()=>showContext(id,true),'Connections','soft'))
        assignmentTools(tools,info)
        page.append(tools)
        if(info.details)page.append(el('p','prose',info.details))
        if(info.files.length)page.append(el('h2','','Materials'))
        for(const path of info.files)page.append(button(fileType(path),path,()=>file(path),base(path),'list-row'))
        if(!info.files.length&&!info.details)page.append(el('p','hint','No local files or instructions for this item.'))
        tab.node.replaceChildren(page)
    }
    tab.update()
    return tab
}
function file(path,location='') {
    if(S.moving&&(path===S.moving||path.startsWith(S.moving+'/')))return notify('This file is being moved.')
    if(!S.files.has(path))return notify('That file is missing. Refresh the workspace.')
    const existing=S.tabs.find(t=>t.path===path)
    if(existing){
        activate(existing)
        if(location) {
            existing.target=location
            existing.controller?.goTo?.(location)
        }
        return existing
    }
    const tab=addTab({key:path,path,item:S.files.get(path).item,name:base(path),target:location,symbol:fileType(path)})
    loadFile(tab)
    return tab
}
function relocate(tab,path){
    tab.controller?.destroy?.()
    Object.assign(tab,{key:path,path,item:S.files.get(path)?.item,name:base(path),target:'',
        symbol:fileType(path),controller:null,status:''})
    tab.node.replaceChildren()
    loadFile(tab)
    tabbar()
}
function loadFile(tab){
    tab.loading=mountFile(tab).catch(error=>{
        tab.content.replaceChildren(el('p','empty',error.message))
    })
}

async function mountFile(t) {
    const path=t.path, meta=S.files.get(path)
    const writable=meta.writable
    const heading=el('div','file-heading')
    const course=courseOf(path)
    const label=el('span','truncate',path)
    label.title=path
    heading.append(button('Folder','Reveal in explorer',()=>{setExplorer(true);reveal(path)}),label)
    const addActions=()=>heading.append(fileChatButton(t),button('Network','Locate on graph',()=>focusGraph(t.item)),
        button('GitFork','View connections',()=>showContext(t.item,true)))
    if(t.item)addActions()
    else {
        const add=button('Network','Add this file to the graph and course search',async()=>{
            add.disabled=true
            try{
                const {item}=await api('register',{path})
                await refresh()
                t.item=item
                add.remove()
                addActions()
                if(t===S.current)showContext(item,true)
            }finally{add.disabled=false}
        },'Add to graph','soft')
        heading.append(add)
    }
    heading.append(button('Download','Download original',()=>download(path)))
    const view=t.content=el('div','file-content')
    t.node.append(heading,view)
    view.append(el('div','empty','Opening…'))
    const format=ext(path),url=fileUrl(path)
    const remember=value=>{S.pref.positions[path]=value;persist()}
    const previous=S.pref.positions[path]||0
    if(['pdf','ppt','pptx','odp','docx','doc','odt'].includes(format)){
        const {mountPDF}=await import('./pdf.js')
        view.replaceChildren()
        t.controller=await mountPDF(view,{url:format==='pdf'?url:fileUrl(path,'preview'),
            page:Number(t.target.match(/(?:page|slide) (\d+)/i)?.[1])||previous||1,onPage:remember,notify})
    }else if(['png','jpg','jpeg','webp','gif','mp3','m4a','wav','ogg','flac','mp4','webm','mov'].includes(format)){
        const type={Video:'video',FileAudio:'audio'}[t.symbol]||'img'
        const media=el(type)
        media.src=url
        media.controls=true
        const frame=el('div','media')
        frame.append(media)
        view.replaceChildren(frame)
        if(type!=='img'){
            let seek=previous
            const setTime=()=>{
                if(!media.readyState)return
                if(seek>media.duration){notify('This timestamp is past the end of the recording.');seek=0}
                media.currentTime=seek
            }
            t.controller={goTo(at){
                const time=stamp(at)
                if(time){seek=time.replace(',','.').split(':').reduce((sum,n)=>sum*60+Number(n),0);setTime()}
            },play:()=>media.play().catch(()=>notify('Use the player to start this recording.')),
            pause:()=>media.pause(),destroy(){media.pause();media.removeAttribute('src');media.load()}}
            media.onloadedmetadata=setTime
            media.onpause=()=>remember(media.currentTime)
            media.ontimeupdate=()=>{if(Math.abs(media.currentTime-(S.pref.positions[path]||0))>=5)remember(media.currentTime)}
        }
        media.onerror=()=>notify('This browser could not open the file. Download the original to use another viewer.')
    }else{
        const [{mountEditor},data]=await Promise.all([import('./editor.js'),api('read',{path})])
        view.replaceChildren()
        t.controller=mountEditor(view,{...data,path,writable,notify,
            reload:()=>api('read',{path}),
            save:async(text,version)=>{
                const saved=await api('save',{path,text,version})
                S.staleNetwork=true
                if(!graph.node.hidden)scanGraph()
                return saved
            },
            upload:async f=>{
                const suffix={'image/jpeg':'jpg','image/png':'png','image/webp':'webp','image/gif':'gif'}[f.type]
                if(!suffix) throw Error('Choose a PNG, JPEG, GIF or WebP image.')
                const name='image-'+crypto.randomUUID()+'.'+suffix
                await uploadFile(f,dir(path),'image',name)
                await refresh()
                return name
            },
            asset:relative=>{
                const parts=dir(path).split('/')
                for(const bit of relative.split('/')) {
                    if(bit==='..') parts.pop()
                    else if(bit&&bit!=='.')parts.push(bit)
                }
                const target=parts.join('/')
                return S.files.has(target)&&fileType(target)==='FileImage'?fileUrl(target):null
            },
            citations:q=>suggest(t,q,course.id),openCitation:openSource,
            playAt:at=>{
                const source=recording(t.item,path)
                if(source)play(source,at)
                else {
                    t.controller.goTo(at)
                    notify('Link a recording in Connections to replay this timestamp.')
                }
            },
            onStatus:value=>{
                t.status=value
                if(S.current===t)$('#message').textContent=value
            }})
        const input=$('.de-input',view),preview=$('.de-article',view)
        if(writable)input.addEventListener('focus',()=>{S.lastEditor=t})
        const scroller=writable?input:preview
        scroller.scrollTop=previous
        scroller.addEventListener('scroll',()=>{if(!t.node.hidden)remember(scroller.scrollTop)})
    }
    if(!S.tabs.includes(t))t.controller?.destroy?.()
    else if(t.target)t.controller?.goTo?.(t.target)
}
function syncPanels(){
    const explorer=!document.body.classList.contains('hide-explorer')
    const context=!$('#context').hidden
    $('#work').inert=mobile.matches&&(explorer||context)
    $('#explore').setAttribute('aria-expanded',explorer)
    const chat=!!$('#context.chat-open')
    $('#chat').setAttribute('aria-expanded',chat)
    $('#inspector').setAttribute('aria-expanded',context&&!chat)
}
function setExplorer(on) {
    if(on&&mobile.matches&&!$('#context').hidden)showContext(null,false)
    const inside=$('#explorer').contains(document.activeElement)
    document.body.classList.toggle('hide-explorer',!on)
    $('#explore').setAttribute('aria-pressed',String(on))
    syncPanels()
    if(inside&&!on)$('#explore').focus()
    if(on&&mobile.matches)$('#newFile').focus()
}

function keyboard(e){
    if(e.defaultPrevented||e.isComposing||e.altKey||$('#dialog').open)return
    const mod=e.ctrlKey||e.metaKey, key=e.key.toLowerCase()
    const typing=e.target.matches('input,textarea,select')
    const current=S.tabs.find(t=>t.node.contains(e.target))||S.current
    if (mod&&((!e.shiftKey&&key==='k')||(e.shiftKey&&key==='f'))) search()
    else if(mod&&!e.shiftKey&&key==='s'&&current.controller?.flush)current.controller.flush()
    else if(mod&&key==='f'&&current.controller?.find) current.controller.find()
    else if(mod&&e.shiftKey&&key==='e')$('#explore').click()
    else if(mod&&e.shiftKey&&key==='l')$('#inspector').click()
    else if(!typing&&!mod&&key==='/')search()
    else if(!typing&&!mod&&key==='?')shortcuts()
    else if(key==='escape'){
        showContext(null,false)
        if(mobile.matches)setExplorer(false)
    }else return
    e.preventDefault()
}
async function start(){
    Object.assign(S,{activate,close,addTab,create,collection,file,openItem,refresh,download,beside,split,focusGraph,play,
        setExplorer,syncPanels,search,inspect:showContext,relocate,linkLectures,besideLecture,asides:course=>linkLectures(course.id),
        mapLinks:links=>graphApi?.setLinks(links),mapFocus:l=>graphApi?.focusEdge(l),
        mapFilter:matches=>{
            if(matches&&S.selected){
                S.selected=null
                S.scope=''
                $('.map-course').value=''
                graphApi.reset()
                renderTree()
            }
            graphApi?.filterLinks(matches)
        },
        mapMembership:on=>graphApi?.setMembership(on),browseNetwork,networkList,scanGraph,
        resetPeriod:()=>{selectGraph(null);renderGraph()},
        clearEdge:()=>{
            if(!S.edge)return
            S.edge=null
            graphApi.focusEdge(null)
            if(S.selected)graphApi.focus(S.selected)
        }})
    setExplorer(!mobile.matches)
    mobile.addEventListener('change',()=>{
        setExplorer(!mobile.matches)
        if(mobile.matches&&!$('#context').hidden&&!$('#context').contains(document.activeElement))
            $('#context .side-heading button')?.focus()
    })
    initTree()
    $('#explore').onclick=()=>setExplorer(document.body.classList.contains('hide-explorer'))
    $('#back').onclick=()=>activate(S.history[--S.index],false)
    $('#forward').onclick=()=>activate(S.history[++S.index],false)
    $('#split').onclick=()=>split()
    $('#find').onclick=$('#addTab').onclick=()=>search()
    $('#settings').onclick=preferences
    $('#keys').onclick=shortcuts
    $('#inspector').onclick=()=>{
        showContext(S.current===graph?S.selected:S.current.item,$('#context').hidden||!!$('#context.chat-open'))
        $('#context .side-heading button')?.focus()
    }
    $('#refresh').onclick=async()=>{await refresh();notify('Workspace refreshed')}
    $('#sync').onclick=()=>{
        const d=dialog('Workspace status')
        const body=el('div','dialog-body')
        body.append(el('p','',S.data.last_sync?'Last Moodle sync · '+new Date(S.data.last_sync).toLocaleString():'This workspace uses local files.'),
            el('p','hint',S.data.needs_login?'Sign in to Moodle from the terminal. Your archived materials are available offline.':'Run a Moodle sync in the terminal to update the archive.'),
            el('code','',S.data.needs_login?'dogear-desktop moodle login':'dogear-desktop moodle sync --archive --incremental'))
        d.append(body)
    }
    document.addEventListener('keydown',keyboard)
    window.addEventListener('beforeunload',e=>{
        if(S.tabs.some(t=>t.controller?.dirty?.())){e.preventDefault();e.returnValue=true}
    })
    await refresh()
    $('#chat').onclick=toggleChat
    addTab(graph)
    window.addEventListener('pagehide',()=>{S.pref.seen=Date.now()/1000;persist()})
}
window.addEventListener('unhandledrejection',e=>notify(e.reason?.message||'Could not complete this action.'))
start().catch(error=>$('#panes').append(el('div','empty',error.message)))
