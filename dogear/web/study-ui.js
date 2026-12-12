import { $,S,el,button,icon,api,dialog,notify,base,dir,fileType,coursePicker,nowCourse,
    itemIcon,date,persist,courseTitle,courseSubtitle,field,submit,recording,stamp } from './ui.js'
import { editCourse } from './courses.js'
import { lectureButton,replayLectureButton } from './asides.js'

const paths=()=>[...S.files.values()]
const empty=(text)=>el('p','empty',text)
const hint=(text)=>el('p','hint',text)
const syms={connections:'GitFork',remarks:'MessageSquareQuote'}
const names={connections:'Review connections',remarks:'Lecture remarks'}

function browse(item) {
    const name=item.display||item.title
    const b=button(itemIcon(item),name,()=>S.openItem(item.id),name,'list-row')
    if(item.due)b.append(el('small','',date(item.due)))
    return b
}
function asCitation(p){
    return {id:p.item||p.id,location:p.location||'',path:p.path,title:p.title,text:p.text}
}
export function openSource({id,item,location,path}){
    const row=S.items.get(id||item)
    if (!row) return notify('This source is no longer in the workspace.')
    // Follow the catalog ID after a file move. Only accept paths on that item.
    S.openItem(row.id,location||'',path||'')
}
function fuzzy(title,query){
    const a=title.toLowerCase(), b=query.trim().toLowerCase()
    if(!b)return 1
    const start=a.indexOf(b)
    if(start>=0)return (start===0?400:300)-Math.min(start,90)
    let pos=0
    for(const c of b){
        pos=a.indexOf(c,pos)+1
        if(!pos)return 0
    }
    return 100/(1+pos-b.length)
}
function lookup(query,course='',onlyFiles=false){
    const related = new Set(S.pref.recent)
    const score = row=>Math.max(fuzzy(row.title,query),...(row.aliases||[]).map(v=>fuzzy(v,query))) +
        (row.path && related.has(row.path)?0.5:0)
    const hits = []
    if(onlyFiles){
        for(const i of S.data.items)if(i.asides&&i.id!==S.current?.item&&(!course||i.course===course))
            hits.push({title:i.title,detail:courseTitle(S.courses.get(i.course))+' · Lecture Asides',lecture:i.id,icon:'FileAudio'})
    }
    if(!onlyFiles) {
        for(const c of S.data.courses) if(!course||course===c.id)
            hits.push({title:c.label,detail:courseSubtitle(c)||c.name,aliases:[c.code,c.code.replaceAll('_',' '),c.name],course:c.id,icon:'GraduationCap'})
        for(const i of S.data.items) if(!course||course===i.course)
            hits.push({title:i.title,detail:courseTitle(S.courses.get(i.course))+' · '+(i.asides?'Lecture Asides':i.kind),item:i.id,icon:itemIcon(i)})
    }
    for(const file of paths()){
        if(course&&!file.path.startsWith(S.courses.get(course).path+'/'))continue
        const item=S.items.get(file.item)
        if(!onlyFiles&&item&&(item.title===base(file.path)||
            (item.path===file.path&&fuzzy(item.title,query))))continue
        hits.push({title:base(file.path),path:file.path,detail:dir(file.path),icon:fileType(file.path)})
    }
    return hits.map(row=>[score(row),row]).filter(([s])=>s>=1)
        .sort((a,b)=>b[0]-a[0]).map(([,row])=>row)
}

export async function suggest(tab,query,course) {
    const options = S.data.items.filter(item=>item.course===course && item.id!==tab.item)
        .map(i=>({id:i.id,title:i.title,score:fuzzy(i.title,query)}))
        .filter(i=>i.score).sort((a,b)=>b.score-a.score)
    const input=$('textarea',tab.node)
    const words=input?.value.slice(0,input.selectionStart).split('[[').at(-2)?.split('\n').pop()?.slice(-500)
    const text=query.trim()||words?.trim()
    if(!text||text.length<3) return options
    const result=await api('study',{course,query:text,exclude:tab.item})
    const citations=result.passages.map(asCitation)
    return [...options.filter(o=>o.score>=400).slice(0,2),...citations.slice(0,6),...options]
}
function insert(tab,p){
    if(!S.tabs.includes(tab)||!tab.controller?.insertCitation)return notify('Open an editable Markdown file first.')
    tab.controller.insertCitation(asCitation(p))
}
function replay(container,id,path,location,close){
    if(replayLectureButton(container,id,location,close))return
    const time=stamp(location)
    if(!time)return
    const audio=recording(id,path||S.items.get(id)?.path)
    if(audio)container.append(button('Play','Replay at '+time,()=>{close?.();S.play(audio,time)},'Replay '+time,'soft'))
}
export function passage(p,index,close){
    const div=el('div','passage')
    const b=button('ArrowUpRight',p.title,()=>{close?.();openSource(p)},(index?'['+index+'] ':'')+p.title,'source-link')
    const loc=el('div','location',[p.path&&base(p.path),p.location,p.signal,p.related&&'Related topic'].filter(Boolean).join(' · '))
    div.append(b,loc)
    if(p.text)div.append(el('blockquote','',p.text))
    replay(div,p.item,p.path,p.location,close)
    const editors=[S.current,S.second].filter(t=>t?.path&&S.files.get(t.path)?.writable)
    if(editors[1]===S.lastEditor)editors.reverse()
    for(const dest of editors){
        const name=editors.length===2&&editors[0].name===editors[1].name?dest.path:dest.name
        div.append(button('Quote','Insert citation in '+name,()=>{close?.();insert(dest,p)},'Cite in '+name,'soft'))
    }
    return div
}

export function citedAnswer(found,results,close,formatted){
    const answer=formatted||el('p','prose answer',found.answer)
    // Only link numbers from the current response, outside code and equations.
    const walker=document.createTreeWalker(answer,NodeFilter.SHOW_TEXT)
    const nodes=[]
    while(walker.nextNode())if(walker.currentNode.data.includes('['))nodes.push(walker.currentNode)
    let unmatched=false,linked=false
    for(const node of nodes){
        if(node.parentElement.closest('code,pre,.katex'))continue
        let offset=0
        const text=node.data
        for(const ref of text.matchAll(/\[(\d+)\]/g)){
            const n=Number(ref[1])
            const p=n>0&&n<=6&&found.passages[n-1]
            if(!p){unmatched=true;continue}
            const b=button(null,'Open source '+n+' · '+p.title,()=>{close();openSource(p)},ref[0],'answer-cite')
            node.before(text.slice(offset,ref.index),b)
            offset=ref.index+ref[0].length
            linked=true
        }
        node.data=text.slice(offset)
    }
    results.append(answer)
    if(found.passages.length&&(!linked||unmatched))results.append(hint(!linked?'The answer has no usable citations. Check the passages below.':
        'Some citations do not match the supplied passages. Check the sources below.'))
}

export function search(beside=false,course='') {
    const d=dialog(beside?'Open beside current tab':'Search materials','search-dialog')
    const body=el('div','dialog-body')
    const tabs=el('div','modes')
    const form=el('form','search-form')
    const input=el('input')
    input.type='search'
    input.autocomplete='off'
    input.setAttribute('aria-label','Search materials')
    const scope=coursePicker(course,()=>update(),true)
    const results=el('div','search-results')
    const note=hint('')
    const go=button('ArrowRight','Search',()=>form.requestSubmit(),'Search','primary')
    let mode='Files', sequence=0
    const buttons=[]
    for(const name of beside?['Files']:['Files','Passages','Ask']){
        const b=button(null,name,()=>{
            mode=name
            if(mode!=='Files'&&!scope.value)scope.value=nowCourse()||''
            update()
            input.focus()
        },name,'soft')
        buttons.push(b)
        tabs.append(b)
    }
    form.append(input,go)
    tabs.append(scope)
    body.append(tabs,form,note,results)
    d.append(body)
    function update() {
        ++sequence
        results.replaceChildren()
        for(const b of buttons) b.classList.toggle('chosen',b.title===mode)
        go.hidden=mode==='Files'
        scope.options[0].disabled=mode!=='Files'
        input.placeholder=mode==='Files'?'Find a title, file or course…':mode==='Ask'?'Ask a question about this course…':'Search inside course materials…'
        note.hidden=mode==='Files'
        note.textContent=mode==='Passages'?'Search text, slide notes and transcripts. Put a phrase in double quotes to find every literal match.':
            S.data.ai?'Ask sends the question and up to six excerpts to your local model. Check citations against the sources.':
            'Find original passages that address your question. For generated answers, start Dogear with --local-ai PORT.'
        if(mode==='Files'){
            const hits=lookup(input.value,scope.value,beside)
            function more(){
              for(const hit of hits.splice(0,60)){
                const b=button(hit.icon,hit.title,()=>{
                    d.close()
                    if(hit.course)S.focusGraph(hit.course)
                    else if(hit.lecture)S.besideLecture(hit.lecture)
                    else if(hit.item)S.openItem(hit.item)
                    else if(beside)S.beside(hit.path)
                    else S.file(hit.path)
                },hit.title,'result')
                b.append(el('small','truncate',hit.detail))
                results.append(b)
              }
              if(hits.length)results.append(button('Plus','More results',e=>{e.currentTarget.remove();more()},'More results','soft'))
            }
            more()
            if (!results.childElementCount)results.append(empty('No materials found.'))
        }
    }
    form.onsubmit = e=>{e.preventDefault();run()}
    async function run(offset=0){
        if(mode==='Files')return $('button',results)?.click()
        if(!input.value.trim()||!scope.value)return
        const ticket=++sequence
        results.replaceChildren(empty('Searching the course…'))
        try{
            const phrase=mode==='Passages'&&input.value.trim().match(/^"(.+)"$/)?.[1]
            const found=phrase?await api('connections',{course:scope.value,search:phrase,all:true,offset}):
                await api('study',{course:scope.value,query:input.value,ask:mode==='Ask'})
            if(ticket!==sequence)return
            results.replaceChildren()
            if(found.warning)results.append(hint(found.warning))
            if(found.answer)citedAnswer(found,results,()=>d.close())
            found.passages.forEach((p,i)=>results.append(passage(p,offset+i+1,()=>d.close())))
            if(phrase&&offset)results.prepend(button('ChevronLeft','Previous matches',()=>run(offset-200),'Previous matches','soft'))
            if(found.more)results.append(button('ChevronRight','Next matches',()=>run(offset+200),'Next matches','soft'))
            results.scrollTop=0
            if(!found.passages.length)results.append(empty('No matching passages found. Try another term or course.'))
            coverage(results,found.coverage)
        }catch(error){if(ticket===sequence)results.replaceChildren(empty(error.message))}
    }
    input.oninput=update
    d.onkeydown=e=>{
        if(e.key==='Escape') {
            e.preventDefault()
            d.close()
            return
        }
        if(!['ArrowDown','ArrowUp'].includes(e.key))return
        if(e.target===scope) return
        const options=[input,...results.querySelectorAll('button')]
        const index=options.indexOf(document.activeElement)
        options[(index+(e.key==='ArrowDown'?1:-1)+options.length)%options.length]?.focus()
        e.preventDefault()
    }
    d.onclose=()=>{sequence++;d.onkeydown=null;d.onclose=null}
    update()
    input.focus()
}

function coverage(container,c) {
    const box=el('details','coverage')
    const summary=el('summary','',`${c.with_text} of ${c.items} items with text · ${c.issues.length} issues`)
    box.append(summary)
    for(const issue of c.issues)box.append(hint((issue.path||issue.title||S.items.get(issue.item)?.title||'Source')+' · '+issue.reason))
    if(!c.issues.length) box.append(hint('Some diagrams, scanned pages or remarks may still need manual review.'))
    container.append(box)
}
function linksFor(id) {
    return S.data.links.filter(l=>l.source===id||l.target===id)
}
function saved(container,id){
    const links=linksFor(id)
    const header=el('div','section-title','Saved links · '+links.length)
    header.append(button('Plus','Link a source',()=>manual(id)))
    container.append(header)
    for(const link of links){
        const reverse=link.target===id
        const item=S.items.get(reverse?link.source:link.target)
        if(!item) continue
        const reference=link.evidence?.[reverse?'source':'target']
        const row=el('div','saved-row')
        const open=button('Link2',item.title,()=>S.openItem(item.id,reference?.location||(!reverse&&link.locator)||'',reference?.path),item.title,'source-link')
        row.append(open,button('Unlink','Remove saved link',()=>{
            const d=dialog('Remove this link?')
            const form=el('form')
            form.append(hint('Keep both documents and remove the saved reference to '+item.title+'.'))
            submit(form,'Remove link',async()=>{
                await api('unlink',link)
                d.close()
                await S.refresh()
                showContext(id,true)
            })
            d.append(form)
        }))
        container.append(row)
        if(link.locator)container.append(el('div','location',link.locator))
        if(reference?.text)container.append(el('blockquote','',reference.text))
        replay(container,item.id,reference?.path,reference?.location||(!reverse?link.locator:''))
    }
}
function manual(id) {
    const d=dialog('Link a source')
    const form=el('form')
    const scope=field(form,'Course',coursePicker(S.items.get(id).course,()=>options()))
    const input=field(form,'Filter materials',el('input'))
    const list=field(form,'Material',el('select'))
    function options(){
        list.replaceChildren()
        for(const item of S.data.items.filter(i=>i.id!==id&&i.course===scope.value&&fuzzy(i.title,input.value)))
            list.add(new Option(item.title+' · '+item.kind,item.id))
    }
    input.oninput=options
    options()
    const at=field(form,'Location (optional)',el('input'))
    at.placeholder='Page 27, slide 8 or 13:20'
    submit(form,'Save link',async()=>{
        if(!list.value)throw Error('Choose a source.')
        await api('link',{source:id,target:list.value,locator:at.value.trim()})
        d.close()
        await S.refresh()
        showContext(id,true)
    })
    d.append(form)
}
function related(container,scope,context=false){
    let limit=5, all=false, sequence=0, offset=0
    const args={...scope}
    const group=el('div','suggestions')
    const target=el('div')
    group.append(target)
    container.append(group)
    async function load(){
        const query={...args,limit,all,offset}
        const ticket=++sequence
        target.replaceChildren(empty('Checking local materials…'))
        try {
            const data=await api('connections',query)
            if(!group.isConnected||ticket!==sequence)return
            target.replaceChildren()
            const list=data.connections||[]
            for(const p of data.passages||[])target.append(passage(p))
            for(const m of list) {
                const section=el('section','match')
                const title=el('div','match-title',m.reason)
                section.append(title)
                if(m.remark||m.remarks>0)section.append(el('span','signal',m.remarks>1?m.remarks+' possible remarks':'Possible lecture remark'))
                if(m.possible)section.append(hint('Weaker evidence'))
                for(const p of [m.source,m.target]){
                    if(context&&p.item===query.item) {
                        const details=el('details','source-excerpt')
                        details.append(el('summary','','From this item · '+p.location),el('blockquote','',p.text))
                        section.append(details)
                    }else section.append(passage(p))
                }
                const actions=el('div','row-actions')
                const act=async action=>{
                    for(const b of actions.children)b.disabled=true
                    try{
                        await api('connections',{...query,action,code:m.code})
                        if(action==='save')await S.refresh(false)
                        else S.scanGraph()
                        if(!group.isConnected||ticket!==sequence)return
                        if(context&&query.item&&action==='save'){
                            const prior=$('.saved-links',container)
                            prior.replaceChildren()
                            saved(prior,query.item)
                        }
                        load()
                        notify(({save:'Link saved',dismiss:'Suggestion dismissed',restore:'Suggestion restored'})[action])
                    }finally{for(const b of actions.children)b.disabled=false}
                }
                if(m.dismissed)actions.append(button('RefreshCw','Restore suggestion',()=>act('restore'),'Restore','soft'))
                else actions.append(button('Link2','Save link',()=>act('save'),'Save link','soft'),
                    button('X','Dismiss',()=>act('dismiss'),'Dismiss','soft'))
                section.append(actions)
                target.append(section)
            }
            if(!list.length&&!data.passages?.length) target.append(hint(query.remarks?'No lecture cues found.':'No new close matches.'))
            const tools=el('div','row-actions')
            const page=delta=>{
                all=true
                offset+=delta
                load()
                group.scrollIntoView({block:'start'})
            }
            if(!all&&limit<200&&data.more>(data.possible||0))tools.append(button('Plus','Show more',()=>{limit=Math.min(200,limit+10);load()},'More','soft'))
            if(!query.remarks)tools.append(button('Eye',all?'Return to shortlist':'Include weaker and dismissed suggestions',()=>{
                all=!all;offset=0;load()
            },all?'Shortlist':'More evidence','soft'))
            if(offset)tools.append(button('ChevronLeft','Previous results',()=>page(-200),'Previous','soft'))
            if(data.more&&(all||query.remarks&&limit>=200))tools.append(button('ChevronRight','Next results',()=>page(200),'Next','soft'))
            target.append(tools)
            coverage(target,data.coverage)
        }catch(error){if(sequence===ticket)target.replaceChildren(empty(error.message))}
    }
    if(!scope.remarks&&S.courses.size>1) {
        const extra=coursePicker('',value=>{args.include=value?[value]:[];offset=0;load()},true)
        extra.options[0].textContent='Only this course'
        const current=scope.course||S.items.get(scope.item)?.course
        for(const o of extra.options) if(o.value) {
            o.disabled=o.value===current
            o.textContent='+ '+o.textContent
        }
        extra.setAttribute('aria-label','Include another course')
        group.prepend(extra)
    }
    load()
}
export function assignmentTools(actions,item){
    if(item.kind!=='assignment')return
    if(!S.files.get(item.path)?.writable) {
        const dir=S.courses.get(item.course).path+'/Work'
        actions.append(button('FilePenLine','Start a linked draft',()=>S.create('assignment',dir,[],item),'Start draft','soft'))
    }
    if(item.submitted)return
    const done=item.status==='done'
    actions.append(button('Check',done?'Reopen':'Mark done',async()=>{
        await api('status',{item:item.id,status:done?'open':'done'})
        await S.refresh()
        if(actions.isConnected&&$('#context').contains(actions))showContext(item.id,true)
        notify(done?'Reopened in Dogear':'Marked done in Dogear')
    },done?'Reopen':'Mark done','soft'))
}

export function openContext(title,show=true,chat=false){
    S.mapFilter(null)
    const side=$('#context')
    const inside=side.contains(document.activeElement)
    if(show&&(side.hidden||chat!==side.classList.contains('chat-open')))S.contextTrigger=document.activeElement
    if(show&&innerWidth<=760)S.setExplorer(false)
    side.hidden=!show
    side.replaceChildren()
    side.classList.toggle('chat-open',chat)
    side.setAttribute('aria-label',chat?'Study chat':'Connections')
    $('#chat').classList.toggle('chosen',chat)
    $('#inspector').classList.toggle('chosen',show&&!chat)
    S.syncPanels()
    if(!show){
        if(inside){
            const trigger=S.contextTrigger
            const visible=trigger?.getClientRects().length&&trigger!==document.body&&!trigger.disabled
            const destination=visible?trigger:$('#inspector')
            destination.focus({preventScroll:true})
        }
        S.contextTrigger=null
        return
    }
    const head=el('div','side-heading')
    head.append(icon(chat?'MessageSquareQuote':'GitFork'),el('strong','',title),
        button('X',chat?'Close study chat':'Close connections',()=>showContext(null,false)))
    const body=el('div','context-body')
    side.append(head,body)
    if(innerWidth<=760||inside)$('button',head).focus({preventScroll:true})
    return body
}
export function showContext(id,show){
    S.clearEdge()
    if(!show){openContext('',false);return}
    if(S.current?.key==='graph'&&!id)return S.browseNetwork()
    const body=openContext('Connections')
    if(!id || !S.items.has(id)&&!S.courses.has(id)){
        body.append(hint('Select a point on the graph or open a course material to inspect its sources.'))
        for (const c of S.data.courses)body.append(button('GraduationCap',courseTitle(c),()=>S.focusGraph(c.id),courseTitle(c),'list-row'))
        return
    }
    const item=S.items.get(id)
    const c=S.courses.get(item?.course||id)
    body.append(el('h2','',item?.display||item?.title||c.label))
    if(item||courseSubtitle(c))body.append(hint(item?courseTitle(c):courseSubtitle(c)))
    if(item?.due)body.append(hint('Due '+new Date(item.due).toLocaleString()))
    if(item){
        const actions=el('div','row-actions')
        if(S.current?.item!==id)actions.append(button('ArrowUpRight','Open material',()=>S.openItem(id),'Open','primary'))
        actions.append(button('Network','Show on graph',()=>S.focusGraph(id),'Graph','soft'))
        assignmentTools(actions,item)
        if(item.url){
            const link=el('a','soft','Moodle')
            link.href=item.url
            link.target='_blank'
            link.rel='noreferrer'
            link.prepend(icon('ExternalLink'))
            actions.append(link)
        }
        body.append(actions)
        const links=el('div','saved-links')
        saved(links,id)
        body.append(links)
    }else{
        const actions=el('div','row-actions')
        actions.append(button('Pencil','Edit course',()=>editCourse(c),'Edit course','soft'),lectureButton(c.id))
        body.append(actions)
        const materials=S.data.items.filter(i=>i.course===id)
        const details=el('details','course-list')
        details.append(el('summary','',materials.length+' materials'))
        for(const i of materials)details.append(browse(i))
        body.append(details)
        const links=S.data.links.filter(l=>[l.source,l.target].some(key=>S.items.get(key)?.course===id))
        if(links.length){
            const group=el('details','course-list')
            group.append(el('summary','',links.length+(links.length===1?' saved link':' saved links')))
            for(const l of links)group.append(button('Link2','Inspect saved link',()=>S.focusGraph(l.source),
                S.items.get(l.source).title+' → '+S.items.get(l.target).title,'list-row'))
            body.append(group)
        }
    }
    body.append(el('div','section-title',S.current?.key==='graph'?'Citations and suggestions':'Suggestions'))
    const scope=item?{item:id}:{course:id}
    if(S.current?.key==='graph'){
        S.networkList(body,id)
        body.append(button('Search','Find more evidence',e=>{
            e.currentTarget.remove()
            related(body,scope,true)
        },'Find more evidence','soft'))
    }else related(body,scope,true)
}
export function collection(key,name=names[key],symbol=syms[key]){
    const existing=S.tabs.find(t=>t.key===key)
    if(existing)return S.activate(existing)
    const course=nowCourse()
    const tab=S.addTab({key,name,symbol})
    const page=el('section','document collection')
    const head=el('div','collection-header')
    const list=el('div')
    head.append(el('h1','',name))
    const scoped=key==='connections'||key==='remarks'
    let picker=coursePicker(course,()=>tab.update())
    if(scoped)head.append(picker)
    page.append(head,list)
    tab.node.append(page)
    tab.update=()=>{
        list.replaceChildren()
        if(scoped) {
            const next=coursePicker(S.courses.has(picker.value)?picker.value:nowCourse(),()=>tab.update())
            picker.replaceWith(next)
            picker=next
            if(!picker.value){list.append(empty('Add a course to begin.'));return}
            if(key==='remarks')list.append(hint('Review possible exceptions, assessment hints and changes, including remarks without links.'))
            related(list,{course:picker.value,remarks:key==='remarks'})
        }else if(key==='due'){
            const due=S.data.items.filter(i=>i.kind==='assignment'&&i.due&&new Date(i.due)>=new Date()&&i.status==='open'&&!i.submitted)
            for(const item of due.sort((a,b)=>new Date(a.due)-new Date(b.due)))list.append(browse(item))
            if(!due.length)list.append(empty('No upcoming assignments.'))
        }else{
            for(const path of S.pref[key].filter(p=>S.files.has(p))){
                const row=button(fileType(path),path,()=>S.file(path),base(path),'result')
                row.append(el('small','truncate',dir(path)))
                list.append(row)
            }
            if(!list.childElementCount)list.append(empty(key==='exam'?'Right-click a file in Explorer and choose Add to exam prep.':'Open a file to see it here.'))
        }
    }
    tab.update()
}
export function shortcuts(){
    const d=dialog('Keyboard shortcuts')
    const list=el('div','dialog-body')
    for(const [title,chord] of [['Search materials','Ctrl K  /'],['Search while writing','Ctrl Shift F'],['Toggle explorer','Ctrl Shift E'],['Toggle connections','Ctrl Shift L'],
        ['Save draft','Ctrl S'],['Bold or italic','Ctrl B / I'],['Insert link in editor','Ctrl K'],['Suggest citations','[['],
        ['Find in PDF','Ctrl F'],['Rotate graph','Arrow keys'],['Fit graph','Home'],['Browse nodes or locations','Page Up / Down'],
        ['Browse graph links','Shift Page Up / Down'],['Open selected node or link','Enter'],['Shortcuts','?']]){
        const row=el('div','shortcut',title)
        row.append(el('kbd','',chord))
        list.append(row)
    }
    d.append(list)
}
export function preferences(){
    const d=dialog('Preferences')
    const body=el('div','dialog-body')
    const theme=el('select')
    theme.add(new Option('Dusk','dusk'))
    theme.add(new Option('Graphite','graphite'))
    theme.value=S.pref.theme||'dusk'
    theme.onchange=()=>{document.body.dataset.theme=S.pref.theme=theme.value;persist()}
    field(body,'Theme',theme)
    const compact=el('input')
    compact.type='checkbox'
    compact.checked=S.pref.compact
    compact.onchange=()=>{document.body.classList.toggle('compact',S.pref.compact=compact.checked);persist()}
    field(body,'Compact explorer',compact)
    body.append(hint('Files and drafts stay in your workspace. Pins, reading positions and view settings are stored in this browser.'),
        button('Keyboard','Keyboard shortcuts',shortcuts,'Keyboard shortcuts','soft'))
    d.append(body)
}
