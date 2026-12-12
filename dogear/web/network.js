import { $,S,api,el,button,courseTitle,periods,persist,notify } from './ui.js'
import { openContext,passage } from './study-ui.js'
import './network.css'

// Keep graph filtering independent of the Explorer's folder expansion state.
let result,loading,queued=false,error='',progress='',revision=0
let returning
const source=id=>S.items.get(id)
const inView=id=>{
    const row=source(id)
    return row&&(!S.pref.period||S.courses.get(row.course)?.period===S.pref.period)
}
const bothVisible=link=>inView(link.source)&&inView(link.target)
const cross=link=>source(link.source)?.course!==source(link.target)?.course
const name=item=>item.display||item.title
const contains=(link,id)=>!id||[link.source,link.target].some(key=>id===key||id===source(key)?.course)
const title=link=>link.reason||link.evidence?.reason||link.locator||'Saved reference'

function terms(text){
    return text.normalize('NFKC').toLowerCase().match(/[\p{L}\p{M}]+|\p{N}+/gu)||[]
}

function connectionFilter(query){
    if(!query)return ()=>true
    // Match "Lab4" and "Lab_4" alike without pulling in "syllabus" or "Lab 40".
    const needles=terms(query)
    return link=>{
        const text=[title(link),...[link.source,link.target].map(key=>{
            const item=source(key), course=S.courses.get(item.course)
            return [name(item),courseTitle(course),course.code,course.name].join(' ')
        })].join(' ')
        if(!needles.length)return text.includes(query)
        const words=terms(text)
        return needles.every(t=>/^\p{N}/u.test(t)?words.includes(t):words.some(w=>w.startsWith(t)))
    }
}

export function graphLinks(){
    const saved=[...S.data.links,...(result?.inline||[])].filter(bothVisible)
    if(S.pref.savedOnly)return saved
    const known=new Set(saved.map(l=>[l.source,l.target].sort().join()))
    const candidates=(result?.edges||[]).filter(l=>bothVisible(l)&&(S.pref.across||!l.cross)&&
        !known.has([l.source,l.target].sort().join()))
    return [...saved,...candidates]
}

export function graphData(){
    const courses=S.data.courses.filter(c=>!S.pref.period||c.period===S.pref.period)
    const items=S.data.items.filter(i=>inView(i.id))
    return {courses,items,links:graphLinks(),membership:!!S.pref.membership}
}

function paint(){
    const count=$('.map-connections span')
    const links=graphLinks()
    if(count){
        const n=links.length
        count.textContent=error?'Retry scan':loading?(progress||'Finding links…'):n.toLocaleString()+(n===1?' connection':' connections')
        count.parentElement.title=error||'Browse the connections shown on the map'
        count.parentElement.classList.toggle('scanning',!!loading)
    }
    for(const box of document.querySelectorAll('.network-results'))box.update()
    for(const key of ['across','savedOnly','membership']){
        for(const control of document.querySelectorAll('[data-layer="'+key+'"]')){
            control.setAttribute('aria-pressed',!!S.pref[key])
            control.classList.toggle('chosen',!!S.pref[key])
            control.disabled=key==='across'&&!!S.pref.savedOnly
        }
    }
}

export function scanGraph(){
    revision++
    if(loading){queued=true;return loading}
    if(!S.data.items.length){result=null;paint();return}
    const ticket=revision
    error=progress=''
    const timer=setInterval(async()=>{
        if(revision!==ticket||!loading)return
        try{
            const {processed,total}=await api('network-progress')
            if(!total||revision!==ticket||!loading)return
            progress=processed===total?'Matching topics…':processed.toLocaleString()+' / '+total.toLocaleString()
            paint()
        }catch{/* The main request reports errors. */}
    },1300)
    loading=api('network').then(data=>{
        if(ticket===revision)result=data
    }).catch(e=>{
        result=null
        error=e.message
    }).finally(()=>{
        clearInterval(timer)
        loading=null
        if(queued){queued=false;scanGraph();return}
        S.mapLinks(graphLinks())
        paint()
    })
    paint()
    return loading
}

function toggle(key,name,label,symbol){
    const b=button(symbol,name,()=>{
        S.pref[key]=!S.pref[key]
        persist()
        S.mapLinks(graphLinks())
        S.mapMembership(!!S.pref.membership)
        paint()
    },label,'soft')
    b.dataset.layer=key
    b.setAttribute('aria-pressed',!!S.pref[key])
    return b
}

function periodPicker(inspector=false){
    const filter=el('select','map-period')
    filter.setAttribute('aria-label','Course period')
    filter.title='Filter the graph by course period'
    filter.add(new Option('All periods',''))
    for(const [key,name] of Object.entries(periods)){
        if(S.data.courses.some(c=>c.period===key))filter.add(new Option(name,key))
    }
    filter.value=S.pref.period||''
    filter.onchange=()=>{
        const browse=inspector||!!$('#context .layer-actions')
        const query=$('#context .network-results input')?.value||''
        S.pref.period=filter.value
        persist()
        S.resetPeriod()
        if(browse){
            returning={query,limit:25,hidden:25}
            browseNetwork()
        }
        $(inspector?'#context .map-period':'.map-scope .map-period').focus()
    }
    return filter
}

export function graphControls(scene,scope){
    const filter=periodPicker()
    if(S.pref.period)scope.querySelector('.map-course').options[0].textContent=periods[S.pref.period]+' courses'
    scope.append(filter)
    const tools=el('div','map-network')
    const count=button('GitFork','Browse graph connections',()=>error?scanGraph():browseNetwork(),'Finding links…','map-connections')
    tools.append(toggle('across','Include suggestions between courses','Across courses','Layers'),count)
    scene.append(tools)
    paint()
}

function renderRows(box,items,action,limit,more){
    for(const link of items.slice(0,limit)){
        const a=source(link.source),b=source(link.target)
        if(!a||!b)continue
        const label=title(link)
        const pair=name(a)+' → '+name(b)
        const row=button(null,label+' · '+pair,()=>action(link,row),'','network-row')
        const mark=el('i',link.suggested?'possible':'kept')
        const heading=el('strong','',label)
        heading.prepend(mark)
        const location=(cross(link)?[a,b]:[a]).map(i=>{
            const course=S.courses.get(i.course)
            return S.data.courses.some(c=>c.id!==i.course&&c.label===course.label)?courseTitle(course):course.label
        }).join(' / ')
        const at=link.inline?link.locator:link.evidence?.target?.location
        row.append(heading,el('span','',pair),el('small','',[location,at&&at!=='title'?at:''].filter(Boolean).join(' · ')))
        box.append(row)
    }
    if(items.length>limit){
        box.append(button('Plus','Show more graph connections',more,'Show more','soft'))
    }
}

function showCoverage(element){
    element.replaceChildren()
    if(!result||loading||error)return
    const rows=S.data.items.filter(i=>inView(i.id))
    const missing=new Set(result.gaps)
    const gaps=rows.filter(i=>missing.has(i.id))
    const partial=rows.filter(i=>!missing.has(i.id)&&result.warnings?.[i.id])
    const n=rows.length-gaps.length
    const details=el('details','coverage')
    details.append(el('summary','',n.toLocaleString()+' of '+rows.length.toLocaleString()+' materials have searchable text'))
    const issues=[...gaps,...partial]
    details.append(el('p','hint',issues.length?
        gaps.length+' without text · '+partial.length+' with warnings. Open a source to check it.':
        'Diagrams, scanned pages and raw recordings may still need a manual check.'))
    const list=el('div')
    details.append(list)
    let count=0
    function more(){
        for(const i of issues.slice(count,count+12)){
            const course=S.courses.get(i.course)
            const row=button('ArrowUpRight','Check '+name(i),()=>S.openItem(i.id),name(i),'source-link')
            list.append(row,el('small','',course.label+' · '+(result.warnings?.[i.id]||'Title only')))
        }
        count+=12
        if(count<issues.length)list.append(button('Plus','Show more coverage issues',e=>{
            e.currentTarget.remove()
            more()
        },'Show more','soft'))
    }
    details.ontoggle=()=>{if(details.open&&!count)more()}
    element.append(details)
}

export function networkList(container,id){
    const box=el('div','network-results')
    const view=el('div','network-rows')
    const scoped=!!id
    const state=returning&&returning.id===id?returning:{id,query:'',limit:scoped?5:25,hidden:25}
    returning=null
    const body=container.closest('.context-body')
    const focusAt=index=>{
        const rows=box.querySelectorAll('.network-row')
        const target=rows[Math.min(index,rows.length-1)]
        if(target)target.focus({preventScroll:true})
        else if(!scoped)input.focus({preventScroll:true})
    }
    function review(link,row){
        state.index=[...box.querySelectorAll('.network-row')].indexOf(row)
        state.top=body.scrollTop
        state.expanded=!!$('details',view)?.open
        inspectEdge(link,id,state)
    }
    const coverage=el('div','map-coverage')
    const summary=el('p','filter-count hint')
    summary.setAttribute('aria-live','polite')
    const input=el('input')
    input.type='search'
    input.value=state.query
    input.placeholder='Filter by topic, title or course…'
    input.setAttribute('aria-label','Filter connections')
    if(!scoped)box.append(coverage,input,summary)
    box.append(view)
    container.append(box)
    input.oninput=()=>{
        state.query=input.value
        state.limit=25
        box.update()
    }
    box.onkeydown=e=>{
        if(e.ctrlKey||e.metaKey||e.altKey||e.shiftKey)return
        if(e.target===input&&e.key==='Escape'&&input.value){
            input.value=''
            input.oninput()
        }else if(e.target===input&&e.key==='Enter'){
            view.querySelector(':scope > .network-row')?.click()
        }else if(['ArrowDown','ArrowUp'].includes(e.key)&&(e.target===input||e.target.matches('.network-row'))){
            const targets=[...box.querySelectorAll('input,.network-row')].filter(r=>r.getClientRects().length)
            const next=targets.indexOf(e.target)+(e.key==='ArrowDown'?1:-1)
            if(next<0||next>=targets.length)return
            targets[next].focus()
        }else return
        e.preventDefault()
    }
    let report
    box.update=()=>{
        if(!scoped&&report!==result&&!loading){
            report=result
            showCoverage(coverage)
        }
        const focus=[...view.querySelectorAll('.network-row')].indexOf(document.activeElement)
        const top=body.scrollTop
        state.expanded=$('details',view)?.open??state.expanded
        view.replaceChildren()
        const query=input.value.toLowerCase().trim()
        const links=graphLinks().filter(l=>contains(l,id)&&(!scoped||l.inline||l.suggested))
        const matches=connectionFilter(query)
        const filtered=links.filter(matches)
        box.fromMap=link=>{
            const index=filtered.findIndex(l=>l.source===link.source&&l.target===link.target||
                l.source===link.target&&l.target===link.source)
            if(index<0)return inspectEdge(link,id)
            state.limit=Math.max(state.limit,index+1)
            state.index=index
            state.top=body.scrollTop
            state.reveal=true
            inspectEdge(filtered[index],id,state)
        }
        if(!scoped){
            S.mapFilter(query?filtered:null)
            summary.textContent=query&&filtered.length?filtered.length.toLocaleString()+
                (filtered.length===1?' connection highlighted':' connections highlighted'):''
        }
        if(error)view.append(el('p','hint',error),button('RefreshCw','Retry scan',scanGraph,'Retry','soft'))
        else if(!filtered.length)view.append(el('p','hint',loading?'Looking for connections…':query?'No matching connections.':
            S.pref.savedOnly?'Showing saved links and citations only.':'No strong matches here yet.'))
        renderRows(view,filtered,review,state.limit,()=>{
            const next=state.limit
            state.limit+=25
            box.update()
            focusAt(next)
            document.activeElement.scrollIntoView({block:'nearest'})
        })
        if(!scoped&&result){
            const hidden=result.dismissed.filter(l=>bothVisible(l)&&(S.pref.across||!cross(l))&&matches(l))
            if(hidden.length){
                const d=el('details','coverage')
                d.append(el('summary','','Dismissed · '+hidden.length))
                d.open=state.expanded||false
                renderRows(d,hidden,(link,row)=>review({...link,suggested:true,dismissed:true},row),state.hidden,()=>{
                    const next=Math.min(state.limit,filtered.length)+state.hidden
                    state.hidden+=25
                    box.update()
                    focusAt(next)
                    document.activeElement.scrollIntoView({block:'nearest'})
                })
                view.append(d)
            }
        }
        if(focus>=0)focusAt(focus)
        body.scrollTop=top
    }
    box.update()
    if(state.index!=null) {
        focusAt(state.index)
        body.scrollTop=state.top
        if(state.reveal){
            document.activeElement.scrollIntoView({block:'nearest'})
            state.reveal=false
        }
    }
}

export function inspectMapEdge(link){
    const box=$('#context .network-results')
    if(box?.fromMap)return box.fromMap(link)
    // A direct canvas click can open the inspector from scratch. Give
    // keyboard users a specific return point even before they browse a list.
    const id=S.selected||undefined
    const links=graphLinks().filter(l=>contains(l,id)&&(!id||l.inline||l.suggested))
    const index=Math.max(0,links.indexOf(link))
    return inspectEdge(link,id,{id,query:'',index,limit:Math.max(id?5:25,index+1),hidden:25,top:0,reveal:true})
}

export function browseNetwork(){
    const body=openContext('Graph connections')
    S.clearEdge()
    const actions=el('div','row-actions layer-actions')
    actions.append(periodPicker(true),toggle('savedOnly','Show saved links only','Saved only','Link2'),
        toggle('across','Include suggestions between courses','Across courses','Layers'),
        toggle('membership','Show course membership lines','Course spokes','Network'))
    body.append(actions,el('p','hint','Solid lines show saved links and citations. Select a connection to compare passages.'))
    paint()
    networkList(body)
}

async function inspectEdge(link,origin,state){
    const a=source(link.source),b=source(link.target)
    if(!a||!b)return
    if(!link.dismissed){
        S.edge=link
        S.mapFocus(link)
    }
    const body=openContext(link.dismissed?'Dismissed':link.suggested?'Suggested link':link.inline?'Inline citation':'Saved link')
    function back(){
        returning=state
        if(S.courses.has(origin)||S.items.has(origin))S.focusGraph(origin)
        else browseNetwork()
    }
    function unavailable(target,error){
        const message=el('p','hint',error.message)
        message.role='alert'
        target.replaceChildren(message,button('RefreshCw','Refresh connections',async()=>{
            await S.refresh(false)
            if(body.isConnected)back()
        },'Refresh connections','soft'))
    }
    body.append(button('ChevronLeft','Back to connections',back,'Connections','network-back'),
        el('h2','',title(link)))
    $('.network-back',body).focus({preventScroll:true})
    const detail=el('div','edge-detail')
    body.append(detail)
    let evidence=link.evidence
    if(link.suggested){
        detail.append(el('p','hint','Checking source passages…'))
        try{evidence=await api('network-match',{code:link.code})}
        catch(e){unavailable(detail,e);return}
        if(!body.isConnected)return
        detail.replaceChildren()
        if(evidence.remark)detail.append(el('span','signal','Possible lecture remark'))
    }
    for(const [key,item] of [['source',a],['target',b]]){
        const p=evidence?.[key]
        const section=el('section','edge-source')
        section.append(el('small','',courseTitle(S.courses.get(item.course))))
        section.append(passage({item:item.id,location:key==='target'?link.locator||'':'',...p,title:name(item)}))
        detail.append(section)
    }
    const actions=el('div','row-actions')
    body.append(actions)
    const decide=async action=>{
        for(const b of actions.children)b.disabled=true
        try{
            await api('network-match',{code:link.code,version:evidence.version,action})
            if(result)result.edges=result.edges.filter(e=>e.code!==link.code)
            await S.refresh(false)
            if(body.isConnected)back()
            notify(({save:'Link and source excerpts saved',dismiss:'Suggestion dismissed',restore:'Suggestion restored'})[action])
        }catch(e){unavailable(actions,e)}
    }
    if(link.dismissed)actions.append(button('RefreshCw','Restore suggestion',()=>decide('restore'),'Restore','soft'))
    else if(link.suggested)actions.append(button('Link2','Save link',()=>decide('save'),'Save link','primary'),
        button('X','Dismiss',()=>decide('dismiss'),'Dismiss','soft'))
    else if(link.inline)actions.append(button('FilePenLine','Edit the original citation',()=>S.openItem(a.id,evidence.source.location),'Open draft','soft'))
    else actions.append(button('GitFork','View saved links',()=>S.focusGraph(link.source),'Manage links','soft'))
}
