import './chat.css'
import { $,S,api,el,button,icon,base,orderedCourses,courseTitle } from './ui.js'
import { openContext,showContext,citedAnswer,passage } from './study-ui.js'

// Each material has its own conversation. Keep drafts and answers only in this tab.
const conversations=new Map()
let panel,scope

function closeOverlay(){
    if(innerWidth<=1090)showContext(null,false)
}

async function appendAnswer(log,result,scoped){
    const reply=el('div','chat-reply')
    const label=el('strong','','Codex')
    label.prepend(icon('MessageSquareQuote',15))
    reply.append(label)
    const formatted=el('div','de-article')
    try{
        const {preview}=await import('./editor.js')
        const fragment=preview(result.answer,()=>null)
        // Only Dogear's own numbered sources should be navigable.
        for(const link of fragment.querySelectorAll('a'))link.replaceWith(...link.childNodes)
        formatted.append(fragment)
    }catch{
        formatted.className='prose'
        formatted.textContent=result.answer
    }
    citedAnswer(result,reply,closeOverlay,formatted)
    const count=result.passages.length
    if(count){
        const sources=el('details','chat-sources')
        const list=el('div')
        sources.append(el('summary','',count+(count===1?' source excerpt':' source excerpts')),list)
        sources.ontoggle=()=>{
            if(sources.open)list.replaceChildren(...result.passages.map((p,i)=>passage(p,i+1,closeOverlay)))
        }
        reply.append(sources)
    }else if(scoped)reply.append(el('p','hint','No matching excerpts. This reply uses the chat and general knowledge.'))
    log.append(reply)
    log.scrollTop=reply.offsetTop-12
}

function conversation(material){
    const thread=el('div','chat-thread')
    const log=el('div','chat-log')
    log.setAttribute('role','log')
    log.setAttribute('aria-label','Study conversation')
    const start=el('div','chat-start')
    const form=el('form','chat-form')
    const input=el('textarea')
    input.rows=2
    input.maxLength=4000
    input.placeholder='Ask a study question…'
    input.setAttribute('aria-label','Message Codex')
    const history=[]
    const scoped=!!material.course
    const send=button('ArrowUp','Send message',()=>form.requestSubmit(),'','primary')
    const status=el('p','chat-status')
    status.setAttribute('role','status')
    const target=material.path?'file':material.item?'item':'course'
    const notice=el('p','hint',scoped?
        'OpenAI receives your message, recent chat and up to 6 excerpts from this '+target+'.'+
            (material.path?'':' Excerpts may include submissions and feedback.'):
        'OpenAI receives your message and recent chat. No library excerpts are sent.')
    const composer=el('div','chat-composer')
    const actions=el('div','chat-actions')
    actions.append(el('small','','Shift + Enter for a new line'),send)
    composer.append(input,actions)
    form.append(status,composer,notice)
    thread.append(log,form)
    log.append(start)

    if(!S.data.codex){
        start.append(el('h2','','Connect Codex'),
            el('p','hint','Install the Codex CLI, run codex login in a terminal and sign in with ChatGPT. Restart Dogear so it can find codex on your PATH.'))
        form.hidden=true
        return {thread,input}
    }
    start.append(el('h2','',scoped?'How would you like to study?':'What are you studying?'),
        el('p','hint','Codex uses your ChatGPT sign-in. '+(scoped?'Follow the numbered sources to check an answer.':
            'Choose an open file or course to include your materials.')))
    const starters=scoped?[
        ['CircleHelp','Quiz me','Quiz me one question at a time.'],
        ['BookOpen','Explain with an example','Explain the main idea with an example.'],
        ['ClipboardList','Summarize key ideas','Summarize the key ideas.']
    ]:[
        ['CircleHelp','Quiz me on a topic','Quiz me one question at a time on '],
        ['BookOpen','Explain a concept','Give me a simple example of '],
        ['ClipboardList','Plan a study session','Help me make a study plan for ']
    ]
    for(const [symbol,name,prompt] of starters){
        const starter=button(symbol,name,()=>{
            input.value=prompt
            input.oninput()
            input.focus()
        },name,'list-row')
        starter.append(icon('ArrowUpRight',15))
        start.append(starter)
    }
    input.oninput=()=>{
        send.disabled=!input.value.trim()||input.readOnly
        for(const starter of start.querySelectorAll('button'))starter.disabled=!!input.value.trim()
        input.style.height='auto'
        input.style.height=input.scrollHeight+'px'
    }
    input.onkeydown=e=>{
        if(e.key!=='Enter'||e.shiftKey||e.isComposing)return
        e.preventDefault()
        form.requestSubmit()
    }
    send.disabled=true
    form.onsubmit=async e=>{
        e.preventDefault()
        const question=input.value.trim()
        if(!question||input.readOnly)return
        const message=el('p','chat-question',question)
        start.hidden=true
        log.append(message)
        log.scrollTop=log.scrollHeight
        input.readOnly=send.disabled=scope.disabled=reset.disabled=true
        input.value=''
        input.oninput()
        status.classList.remove('error')
        status.textContent='Waiting for Codex…'
        try{
            const tab=material.path&&S.tabs.find(t=>t.path===material.path)
            await tab?.controller?.flush?.()
            const result=await api('chat',{...material,question,history})
            await appendAnswer(log,result,scoped)
            history.push({question,answer:result.answer.slice(0,6000)})
            if(history.length>6)history.shift()
            input.placeholder='Ask a follow-up…'
            status.textContent=''
        }catch(error){
            message.remove()
            start.hidden=!!history.length
            input.value=question
            status.classList.add('error')
            status.textContent=error.message
        }finally{
            input.readOnly=scope.disabled=reset.disabled=false
            input.oninput()
            if(document.activeElement===document.body&&thread.isConnected)input.focus()
        }
    }
    return {thread,input}
}

function selectThread(){
    const key=scope.value
    if(!conversations.has(key))conversations.set(key,conversation(JSON.parse(key)))
    const active=conversations.get(key)
    scope.title=scope.selectedOptions[0].text
    panel.replaceChildren(scope,active.thread)
    active.input.focus()
}

const reset=button('Plus','New chat',()=>{
    conversations.delete(scope.value)
    selectThread()
},'New chat')

export function updateMaterials(){
    if(!panel)return
    const selected=scope.selectedOptions[0]
    const options=new Map([['{}','No materials']])
    let current
    for(const tab of S.tabs){
        const item=S.items.get(tab.item)
        const course=S.courses.get(item?.course)
        if(!course)continue
        const key=JSON.stringify({course:item.course,item:item.id,path:tab.path||undefined})
        if(tab===S.current&&tab.path)current=key
        const duplicate=tab.path&&S.tabs.some(t=>t!==tab&&t.path&&base(t.path)===base(tab.path))
        const name=tab.path?'File · '+(duplicate?tab.path:base(tab.path)):'Item · '+(item.display||item.title)
        options.set(key,name+' · '+courseTitle(course))
    }
    for(const course of orderedCourses())options.set(JSON.stringify({course:course.id}),'Course · '+courseTitle(course))
    // Following a citation or closing a tab must never broaden the next message's scope.
    if(selected&&!options.has(selected.value))options.set(selected.value,selected.text)
    scope.replaceChildren(...Array.from(options,([key,label])=>new Option(label,key)))
    scope.value=selected?.value||current||'{}'
    scope.title=scope.selectedOptions[0].text
}

export function toggleChat(){
    if($('#context.chat-open'))return showContext(null,false)
    S.clearEdge()
    const body=openContext('Study chat',true,true)
    if(!panel){
        panel=el('div','study-chat')
        scope=el('select')
        scope.setAttribute('aria-label','Study material')
        scope.onchange=selectThread
    }
    $('#context .side-heading button').before(reset)
    body.replaceWith(panel)
    updateMaterials()
    selectThread()
}
