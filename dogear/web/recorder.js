import {$,S,el,button,api,notify} from './ui.js'

const request=(op,fields={})=>api('asides',{op,...fields})

export function launchButton(lecture='',label=''){
    const open=button('ExternalLink',lecture?'Open in Lecture Asides':'Open Lecture Asides',async()=>{
        // Reserve the tab during the click. The local app may need time to start.
        const tab=window.open('about:blank','_blank')
        open.disabled=true
        try{
            if(!tab)throw new Error('Allow Dogear to open a new tab for Lecture Asides.')
            tab.opener=null
            const {url}=await request('web')
            tab.location.replace(url+(lecture?'#lecture='+encodeURIComponent(lecture):''))
        }catch(e){
            tab?.close()
            if(open.closest('dialog[open]'))error.textContent=e.message
            else notify(e.message)
        }finally{open.disabled=false}
    },label,label?'soft':'')
    return open
}

// One recorder belongs to Lecture Asides, even when a picker closes or changes course.
const panel=el('div','la-recorder')
const setup=el('div','la-capture')
const title=el('input')
title.maxLength=200
title.placeholder='Lecture title (optional)'
title.setAttribute('aria-label','Lecture title')
const start=button('Mic','Start recording',()=>change('start',{title:title.value,course:picker.course.value}),
    'Start recording','primary')
setup.append(title,start)
const active=el('div','la-capture')
const summary=el('div','la-summary')
const name=el('strong'), detail=el('small')
summary.append(name,detail)
const mark=button('Bookmark','Add bookmark',()=>change('mark',{id:state.id}),'Bookmark','soft')
const stop=button('Square','Stop recording',()=>change('stop',{id:state.id}),'Stop','primary')
const recover=button('RefreshCw','Recover recording',()=>change('stop',{id:state.id}),'Recover','soft')
active.append(summary,mark,stop,recover)
const saved=el('div','la-capture')
saved.role='status'
const error=el('p','error')
error.role='alert'
panel.append(setup,active,saved,error)
const indicator=button('Mic','Recording controls',()=>{
    const item=S.data.items.find(i=>i.asides===state.id)
    S.linkLectures(item?.course)
},'Recording','signal la-indicator')

let picker,state={},busy=false,sequence=0,checked=0,poll,clock,statusError=''
const visible=()=>!!panel.closest('dialog[open]')
function tick(){
    const seconds=Math.floor(state.elapsed+(performance.now()-checked)/1000)
    const time=[Math.floor(seconds/3600)||null,Math.floor(seconds/60)%60,seconds%60]
        .filter(n=>n!==null).map(n=>String(n).padStart(2,'0')).join(':')
    $('span',indicator).textContent='REC '+time
    detail.textContent='Recording '+time+' · '+state.marks+(state.marks===1?' bookmark':' bookmarks')
}
function display(){
    const live=state.recording, interrupted=state.interrupted
    panel.hidden=!state.available&&!error.textContent
    picker.open.hidden=!state.available&&!S.data.recorder
    picker.intro.textContent=live?'Recording continues when you close this window.':
        state.available?'New recordings link to the selected course. You can also link existing lectures below.':
        'Choose a Dogear course, then link the lectures that belong to it.'
    setup.hidden=!state.available||live||interrupted
    active.hidden=!live&&!interrupted
    mark.hidden=stop.hidden=!live
    recover.hidden=!interrupted||!state.id
    saved.hidden=live||interrupted||!saved.childElementCount
    name.textContent=[state.title,state.course].filter(Boolean).join(' · ')||'Interrupted recordings'
    clearInterval(clock)
    if(live){
        saved.replaceChildren()
        tick()
        clock=setInterval(tick,1000)
        if(!indicator.isConnected)$('#refresh').before(indicator)
    }else{
        indicator.remove()
        detail.textContent=state.id?'Recording interrupted. Recover the audio before continuing.':
            'Open Lecture Asides to recover these recordings.'
    }
}
function schedule(){
    clearTimeout(poll)
    if(state.available&&(visible()||state.recording))poll=setTimeout(()=>{
        if(visible()||state.recording)checkRecorder()
    },5000)
}
export async function checkRecorder(){
    if(busy)return
    const ticket=++sequence
    try{
        const result=await request('status')
        if(ticket!==sequence)return
        const changed=state.available&&state.recording!==result.recording
        if(error.textContent===statusError)error.textContent=''
        statusError=''
        state=result
        checked=performance.now()
        display()
        if(changed){
            await S.refresh()
            if(visible())picker.load()
        }
    }catch(e){
        if(ticket!==sequence)return
        error.textContent=statusError=e.message
        panel.hidden=false
    }finally{if(ticket===sequence)schedule()}
}
async function change(op,fields){
    if(busy)return
    const trigger=document.activeElement
    ++sequence
    busy=true
    error.textContent=''
    panel.inert=picker.course.disabled=true
    try{
        const result=await request(op,fields)
        state=result
        checked=performance.now()
        if(op==='stop'){
            saved.replaceChildren(el('span','truncate','Saved · '+result.title),launchButton(result.id,'Open in Lecture Asides'))
        }
        if(op==='start')title.value=''
        error.textContent=result.warning||''
        display()
        if(op!=='mark'){
            await S.refresh()
            if(visible())picker.load()
        }
    }catch(e){
        error.textContent=e.message
        if(!visible())notify(e.message)
        busy=false
        checkRecorder()
    }finally{
        panel.inert=picker.course.disabled=busy=false
        if(visible()&&[document.body,$('#dialog')].includes(document.activeElement)){
            if(state.recording)mark.focus()
            else if(!saved.hidden)$('button',saved).focus()
            else trigger.focus()
        }
        schedule()
    }
}

export function recorder(course,load,intro,open){
    picker={course,load,intro,open}
    course.disabled=busy
    if(!busy){
        error.textContent=''
        saved.replaceChildren()
    }
    display()
    checkRecorder()
    return panel
}
