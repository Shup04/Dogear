import './asides.css'
import {$,S,el,button,icon,api,dialog,notify,coursePicker,nowCourse,stamp} from './ui.js'
import {recorder,checkRecorder,launchButton} from './recorder.js'

const request=(op,params={})=>api('asides',{op,...params})
const hint=text=>el('p','hint',text)
const seconds=t=>t.replace(',','.').split(':').reduce((value,n)=>value*60+Number(n),0)

export function lectureButton(courseId){
    return button('FileAudio','Record or link lectures from Lecture Asides',()=>linkLectures(courseId),'Lecture Asides','soft')
}

export function linkLectures(courseId=nowCourse()){
    if(!S.courses.size)return S.create('course')
    const d=dialog('Lecture Asides','la-picker')
    const body=el('div','dialog-body')
    const tools=el('div','la-selector')
    const course=coursePicker(S.courses.has(courseId)?courseId:nowCourse(),()=>render())
    course.setAttribute('aria-label','Dogear course')
    const input=el('input')
    input.type='search'
    input.placeholder='Filter lectures by title, date or course'
    input.setAttribute('aria-label','Filter lectures')
    const refresh=button('RefreshCw','Refresh lecture list',()=>{checkRecorder();load()})
    const open=launchButton()
    tools.append(course,refresh,open)
    const list=el('div','la-list')
    const message=el('div','error')
    message.role='alert'
    const foot=hint('Dogear reads linked notes, transcripts and audio in place. Saving a connection keeps its quoted evidence. Dismissing a suggestion stores only its ID.')
    const intro=hint('')
    body.append(intro,tools,recorder(course,load,intro,open),input,message,list,foot)
    d.append(body)
    let sources=[], failure='', sequence=0, busy=false, loading=false
    const active=()=>d.open&&body.isConnected
    async function load(){
        if(busy)return
        const ticket=++sequence
        loading=true
        message.textContent=''
        list.replaceChildren(hint('Reading lecture titles…'))
        try{
            const {lectures}=await request('list')
            if(ticket!==sequence||!active())return
            const versions=new Map(lectures.map(l=>[l.lecture,l.lecture_version]))
            if(S.data.items.some(i=>i.asides&&i.lecture_version!==(versions.get(i.asides)||'missing'))){
                await S.refresh(false)
                if(ticket!==sequence||!active())return
            }
            sources=lectures
            failure=''
        }catch(e){
            if(ticket!==sequence||!active())return
            sources=[]
            failure=e.message
        }
        loading=false
        render()
    }
    async function change(op,params){
        if(busy)return
        busy=true
        list.inert=course.disabled=input.disabled=refresh.disabled=true
        message.textContent=''
        const scroll=list.scrollTop
        try{
            await request(op,params)
            if(op==='unlink'){
                const tab=S.tabs.find(t=>t.item===params.item)
                if(tab)await S.close(tab)
                if(S.current?.key==='graph'&&S.selected===params.item)S.focusGraph(course.value)
            }
            await S.refresh()
            if(!active())return
            if(!$('#context').hidden&&S.current.key==='graph'&&S.selected===course.value)S.inspect(course.value,true)
            render()
            list.scrollTop=scroll
            list.inert=false
            const changed=list.querySelector('[data-lecture="'+params.lecture+'"]')
            changed?.scrollIntoView({block:'nearest'})
            changed?.querySelector('button')?.focus({preventScroll:true})
        }catch(e){message.textContent=e.message}
        finally{list.inert=course.disabled=input.disabled=refresh.disabled=busy=false}
    }
    function render(){
        if(loading)return
        list.replaceChildren()
        message.textContent=failure
        const links=new Map(S.data.items.filter(i=>i.course===course.value&&i.asides).map(i=>[i.asides,i]))
        const available=new Set(sources.map(s=>s.lecture))
        const missing=[...links].filter(([key])=>!available.has(key))
            .map(([lecture,item])=>({lecture,title:item.title,missing:true}))
        const phrase=input.value.toLowerCase().trim()
        const rows=[...missing,...sources].filter(l=>[l.title,l.day,l.course].join(' ').toLowerCase().includes(phrase))
        rows.sort((a,b)=>Number(links.has(b.lecture))-Number(links.has(a.lecture)))
        for(const l of rows){
            const item=links.get(l.lecture)
            const row=el('div','la-choice')
            row.dataset.lecture=l.lecture
            const name=el('div','la-summary')
            const info=l.missing?(failure?'Could not check the current vault':'Missing from the current vault'):
                [l.day,l.course,l.audio?'Audio':'',...l.pages].filter(Boolean).join(' · ')||'No pages yet'
            name.append(el('strong','',l.title),el('small','',info))
            row.append(icon(item?'Link2':'FileAudio'),name)
            if(!item){
                row.append(button('Plus','Link '+l.title,()=>change('link',{lecture:l.lecture,course:course.value}),'Link','soft'))
            }else{
                const actions=el('div','la-actions')
                if(!l.missing)actions.append(button(null,'Open '+l.title,()=>{
                    d.close()
                    openLecture(item)
                },'Open','soft'))
                if(!l.missing&&S.files.get(S.current?.path)?.writable){
                    actions.append(button('Columns2','Open '+l.title+' beside draft',()=>{
                        d.close()
                        S.besideLecture(item.id)
                    },'Beside draft','soft'))
                }
                const unlink=button('Unlink','Unlink '+l.title,()=>{
                    const controls=[...actions.children]
                    const submit=button(null,'Confirm unlink',()=>change('unlink',{item:item.id,lecture:l.lecture}),'Unlink','soft')
                    const cancel=button('X','Cancel unlink',()=>{
                        actions.replaceChildren(...controls)
                        name.lastChild.textContent=info
                        message.textContent=failure
                        unlink.focus()
                    })
                    actions.replaceChildren(submit,cancel)
                    name.lastChild.textContent='Keep the original in Lecture Asides. Citations will be unavailable until re-linked.'
                    cancel.focus()
                })
                actions.append(unlink)
                row.append(actions)
            }
            list.append(row)
        }
        if(!list.childElementCount&&!failure)list.append(el('p','empty',phrase?'No matching lectures.':
            'Create a lecture in Lecture Asides, then refresh this list.'))
    }
    input.oninput=render
    input.focus()
    load()
}

export function replayLectureButton(container,id,location,close){
    const item=S.items.get(id)
    if(!item?.asides)return false
    const time=stamp(location)
    if(time&&item.audio!==false)container.append(button('Play','Replay at '+time,()=>{
        close?.()
        openLecture(item,location,true)
    },'Replay '+time,'soft'))
    return true
}

export function openLecture(item,location='',play=false){
    const old=S.tabs.find(t=>t.item===item.id)
    if(old){
        S.activate(old)
        if(location)old.controller.goTo(location,play)
        return old
    }
    const tab=S.addTab({key:item.id,item:item.id,name:item.title,symbol:'FileAudio'})
    const title=el('div','file-heading')
    const label=el('span','truncate','Lecture Asides · '+item.title)
    label.title=item.title
    const open=launchButton(item.asides)
    open.hidden=!S.data.recorder
    title.append(button('FileAudio','Linked lectures',()=>linkLectures(item.course)),label,open,
        button('RefreshCw','Reload lecture from vault',async()=>{
            await load()
            await S.refresh(false)
            if(S.current===tab&&!$('#context').hidden)S.inspect(item.id,true)
        }),
        button('Network','Locate on graph',()=>S.focusGraph(item.id)),
        button('GitFork','View connections',()=>S.inspect(item.id,true)))
    const area=el('div','la-reader')
    tab.node.append(title,area)
    const audio=el('audio')
    audio.controls=true
    audio.preload='metadata'
    audio.setAttribute('aria-label','Lecture recording')
    audio.onerror=()=>notify('Could not play the recording. Check the original in Lecture Asides.')
    const modes=el('div','la-modes')
    const page=el('article','la-page')
    const info=el('div','la-notice')
    page.tabIndex=0
    let data, view='', rows=[], selected, timed=[], requestId=0, pending={location,play}
    let seek=0, offset=0, version=item.lecture_version
    const seekTo=()=>{
        if(!audio.readyState)return true
        if(seek>=audio.duration){
            notify('This timestamp is past the end of the recording.')
            audio.pause()
            return false
        }
        audio.currentTime=seek
        return true
    }
    audio.onloadedmetadata=seekTo
    function mark(row,scroll=true){
        if(row!==selected){
            selected?.classList.remove('la-current')
            selected=row
            selected?.classList.add('la-current')
        }
        if(row&&scroll)row.scrollIntoView({block:'center'})
    }
    function cite(row){
        const editor=[S.current,S.second].find(t=>t?.path&&S.files.get(t.path)?.writable)
        if(!editor?.controller?.insertCitation)return notify('Open an editable draft beside this lecture.')
        editor.controller.insertCitation({id:item.id,title:item.title,location:row.location})
    }
    audio.ontimeupdate=()=>{
        if(view!=='Transcript'||!timed.length||audio.paused)return
        const current=timed.findLast(r=>r.at<=audio.currentTime)
        mark(current?.node,false)
    }
    function display(name){
        if(!name)return
        view=name
        page.replaceChildren()
        modes.replaceChildren()
        selected=null
        for(const key of Object.keys(data.pages)){
            const b=button(null,key,e=>{
                display(key)
                if(!e.detail)$('button[aria-pressed=true]',modes)?.focus()
            },key,'soft'+(key===name?' chosen':''))
            b.setAttribute('aria-pressed',String(key===name))
            modes.append(b)
        }
        timed=[]
        rows=data.pages[name].map(r=>{
            const row=el(r.kind==='heading'?'h2':'p','la-line la-'+r.kind)
            if(r.kind==='study')row.append(el('strong','','Study implication · '))
            const text=el('span','',r.text)
            if(r.speaker)text.prepend(el('strong','',r.speaker+'  '))
            const links=el('span','la-times')
            for(const time of new Set(r.times)){
                const link=button(data.audio?'Play':'ArrowUpRight',(data.audio?'Replay at ':'Show transcript at ')+time,
                    ()=>goTo('Transcript · '+time,data.audio),time,'la-clock')
                link.disabled=!data.audio&&!data.pages.Transcript
                links.append(link)
            }
            if(r.kind==='turn'){
                row.append(links,text)
                timed.push({at:seconds(r.times[0]),node:row})
            }else row.append(text,links)
            row.append(button('Quote','Cite '+r.location,()=>cite(r),'','la-cite'))
            page.append(row)
            return {node:row,...r}
        })
        page.scrollTop=0
    }
    function goTo(at,playNow=false){
        if(!data){pending={location:at,play:playNow};return}
        const time=stamp(at)
        const when=time&&seconds(time)
        const requested=at.split(' · ')[0]
        const name=Object.hasOwn(data.pages,requested)?requested:time&&data.pages.Transcript?'Transcript':''
        if(name&&name!==view)display(name)
        const row=name&&(rows.find(r=>r.location===at)||time&&(
            timed.find(r=>r.at===when)||rows.find(r=>r.times.includes(time))))
        mark(row?.node)
        if(!row&&at&&at!=='title'&&(!time||!data.audio||name))notify('This passage has changed. Check the original in Lecture Asides.')
        if(!time||!data.audio)return
        seek=when
        if(seekTo()&&playNow&&!tab.node.hidden)audio.play().catch(error=>{
            if(error.name!=='AbortError')notify('Use the player to start this recording.')
        })
    }
    function stop(){
        audio.pause()
        audio.removeAttribute('src')
        audio.load()
    }
    async function load(){
        const ticket=++requestId
        const prior=selected&&rows.find(r=>r.node===selected)?.location
        if(data){
            if(data.audio&&audio.readyState)seek=audio.currentTime
            offset=page.scrollTop
        }
        data=null
        stop()
        area.replaceChildren(el('p','empty','Reading lecture…'))
        try{
            const result=await request('read',{item:item.id})
            if(ticket!==requestId)return
            data=result
            version=data.lecture_version
            area.replaceChildren()
            if(data.audio){
                audio.src='/file?'+new URLSearchParams({asides:item.id})
                area.append(audio)
            }
            info.replaceChildren(...data.warnings.map(hint))
            if(info.childElementCount&&version!=='missing')area.append(info)
            area.append(modes,page)
            if(data.pages[view]){
                display(view)
                page.scrollTop=offset
                if(prior)mark(rows.find(r=>r.location===prior)?.node,false)
            }else if(Object.keys(data.pages).length)display(Object.keys(data.pages)[0])
            else {
                rows=[]
                timed=[]
                selected=null
                modes.replaceChildren()
                page.replaceChildren(el('p','empty',version==='missing'?data.warnings[0]+' Restore it, then reload.':
                    data.audio?'Listen here or generate notes in Lecture Asides, then reload.':
                    'No lecture pages or recording found. Check the current vault in Lecture Asides.'))
            }
            if(pending?.location)goTo(pending.location,pending.play)
            pending=null
        }catch(e){
            if(ticket!==requestId)return
            version=null
            area.replaceChildren(el('p','empty',e.message))
        }
    }
    function refreshLecture(current){
        if(!current?.asides)return S.close(tab)
        item=current
        label.title=item.title
        label.textContent='Lecture Asides · '+item.title
        if(version===item.lecture_version)return
        version=item.lecture_version
        load()
    }
    tab.controller={goTo,refreshLecture,pause:()=>audio.pause(),destroy(){++requestId;stop()}}
    load()
    return tab
}
