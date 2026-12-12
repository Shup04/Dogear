import './chat.css'
import { $,S,el,button,icon,base,orderedCourses,courseTitle,notify } from './ui.js'
import { openContext,showContext,citedAnswer,passage } from './study-ui.js'
import { loadChats,lastChat,storeChat,chatHistory } from './chat-history.js'
import { practice } from './practice.js'
import { saveNoteButton } from './chat-notes.js'

// Each material has a separate active conversation. Unsent drafts stay in memory.
const conversations=new Map()
const tabKey=tab=>JSON.stringify({course:S.items.get(tab.item).course,item:tab.item,path:tab.path||undefined})
let panel,scope

function closeOverlay(){
    if(innerWidth<=1090)showContext(null,false)
}

async function receive(payload,signal,delta){
    const res=await fetch('/api/chat',{method:'POST',signal,headers:{
        'Content-Type':'application/json','X-Dogear':$('meta[name=dogear]').content,
        Accept:'application/x-ndjson'
    },body:JSON.stringify(payload)})
    if(!res.headers.get('content-type')?.includes('ndjson')){
        const data=await res.json()
        if(data.error)throw Error(data.error)
        return data
    }
    const reader=res.body.getReader()
    const decoder=new TextDecoder()
    let pending=''
    for(;;){
        const {value,done}=await reader.read()
        if(done)throw Error('Connection interrupted. Try again.')
        pending+=decoder.decode(value,{stream:true})
        const lines=pending.split('\n')
        pending=lines.pop()
        for(const line of lines){
            const event=JSON.parse(line)
            if(event.error)throw Error(event.error)
            if(event.answer)return event
            if(event.delta)delta(event.delta)
        }
    }
}

async function appendAnswer(log,result,material){
    const reply=el('div','chat-reply')
    log.append(reply)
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
    }else if(material.course)reply.append(el('p','hint','No matching excerpts. This reply uses the chat and general knowledge.'))
    reply.append(saveNoteButton(result,material))
    return reply
}

function conversation(state){
    const {key,turns}=state
    const material=JSON.parse(key)
    const save=()=>storeChat(state)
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
    const scoped=!!material.course
    const send=button('ArrowUp','Send message',()=>form.requestSubmit(),'','primary')
    let controller
    const stop=button('X','Stop generating',()=>controller?.abort(),'Stop','soft')
    stop.hidden=true
    const status=el('p','chat-status')
    status.setAttribute('role','status')
    const target=material.path?'file':material.item?'item':'course'
    const notice=el('p','hint',scoped?
        'OpenAI receives your message, recent chat and up to 6 excerpts from this '+target+'.'+
            (material.path?'':' Excerpts may include submissions and feedback.'):
        'OpenAI receives your message and recent chat. No library excerpts are sent.')
    const composer=el('div','chat-composer')
    const actions=el('div','chat-actions')
    actions.append(el('small','','Shift + Enter for a new line'),send,stop)
    composer.append(input,actions)
    form.append(status,composer,notice)
    thread.append(log,form)
    log.append(start)

    if(turns.length){
        start.hidden=true
        input.placeholder='Ask a follow-up…'
        const answers=turns.map(turn=>{
            log.append(el('p','chat-question',turn.question))
            return appendAnswer(log,turn,material)
        })
        Promise.all(answers).then(()=>log.scrollTop=log.scrollHeight)
    }
    if(!S.data.codex){
        const outdated=S.data.codex===undefined
        start.append(el('h2','',outdated?'Restart Dogear':'Connect Codex'),
            el('p','hint',outdated?'The running server doesn’t support study chat. Restart Dogear and reload this page.':
                'Dogear couldn’t find codex on its PATH or in ~/.local/bin. Install the Codex CLI, run codex login to sign in with ChatGPT, then reload this page.'))
        start.hidden=false
        form.hidden=true
        return {thread,input,state}
    }
    thread.prepend(practice({key,input,send:sendQuestion,save,state}))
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
    form.onsubmit=e=>{
        e.preventDefault()
        sendQuestion(input.value.trim())
    }
    async function sendQuestion(question){
        if(!question||input.readOnly)return false
        const draft=input.value
        controller=new AbortController()
        const message=el('p','chat-question',question)
        const partial=el('div','prose chat-stream')
        start.hidden=true
        log.append(message,partial)
        log.scrollTop=log.scrollHeight
        input.readOnly=send.hidden=scope.disabled=reset.disabled=historyButton.disabled=true
        stop.hidden=false
        input.value=''
        input.oninput()
        status.classList.remove('error')
        status.textContent='Waiting for Codex…'
        try{
            const tab=material.path&&S.tabs.find(t=>t.path===material.path)
            await tab?.controller?.flush?.()
            const history=turns.slice(-6).map(t=>({question:t.question,answer:t.answer.slice(0,6000)}))
            const atEnd=()=>log.scrollTop+log.clientHeight>=log.scrollHeight-50
            const practiceAnswer=state.practice.stage==='answer'
            const result=await receive({...material,question,history,practiceAnswer},controller.signal,text=>{
                const follow=atEnd()
                status.textContent='Codex is answering…'
                partial.append(text)
                if(follow)log.scrollTop=log.scrollHeight
            })
            const follow=atEnd()
            const position=log.scrollTop
            const turn={question,...result}
            partial.remove()
            const reply=await appendAnswer(log,turn,material)
            log.scrollTop=follow?reply.offsetTop-12:position
            turns.push(turn)
            input.dispatchEvent(new Event('answered'))
            save()
            input.placeholder='Ask a follow-up…'
            status.textContent=''
            return true
        }catch(error){
            partial.remove()
            message.remove()
            start.hidden=!!turns.length
            input.value=draft
            status.classList.toggle('error',!controller.signal.aborted)
            status.textContent=controller.signal.aborted?'Stopped. Edit your question or try again.':error.message
            return false
        }finally{
            stop.hidden=true
            input.readOnly=send.hidden=scope.disabled=reset.disabled=historyButton.disabled=false
            input.oninput()
            if(document.activeElement===document.body&&thread.isConnected)input.focus()
        }
    }
    return {thread,input,state}
}

function selectThread(stored,blank=false){
    const key=scope.value
    scope.title=scope.selectedOptions[0].text
    if(blank||stored||!conversations.has(key)){
        const state=stored||(!blank&&lastChat(key))||{id:crypto.randomUUID(),key,label:scope.title,turns:[]}
        conversations.set(key,conversation(state))
    }
    const active=conversations.get(key)
    panel.replaceChildren(scope,active.thread)
    active.input.focus()
    return active.input
}

const reset=button('Plus','New chat',()=>{
    storeChat(conversations.get(scope.value).state,true)
    selectThread(null,true)
},'New chat')
const historyButton=button('Clock3','Chat history',()=>chatHistory(row=>{
    if(!Array.from(scope.options).some(o=>o.value===row.key))scope.add(new Option(row.label,row.key))
    scope.value=row.key
    selectThread(conversations.get(row.key)?.state.id===row.id?null:row)
},row=>{
    if(conversations.get(row.key)?.state.id!==row.id)return
    conversations.delete(row.key)
    if(scope.value===row.key)selectThread()
}))

export function updateMaterials(){
    if(!panel)return
    const selected=scope.selectedOptions[0]
    const options=new Map([['{}','No materials']])
    let current
    for(const tab of S.tabs){
        const item=S.items.get(tab.item)
        const course=S.courses.get(item?.course)
        if(!course)continue
        const key=tabKey(tab)
        if(tab===S.current&&tab.path)current=key
        const duplicate=tab.path&&S.tabs.some(t=>t!==tab&&t.path&&base(t.path)===base(tab.path))
        const name=tab.path?'File · '+(duplicate?tab.path:base(tab.path)):'Item · '+(item.display||item.title)
        options.set(key,name+' · '+courseTitle(course))
    }
    for(const course of orderedCourses())options.set(JSON.stringify({course:course.id}),'Course · '+courseTitle(course))
    // Following a citation or closing a tab must never broaden the next message's scope.
    if(selected&&!options.has(selected.value))options.set(selected.value,selected.text)
    scope.replaceChildren(...Array.from(options,([key,label])=>new Option(label,key)))
    const last=lastChat()
    if(!selected&&!current&&last&&!options.has(last.key))scope.add(new Option(last.label,last.key))
    scope.value=selected?.value||current||last?.key||'{}'
    scope.title=scope.selectedOptions[0].text
}

export function toggleChat(){
    if($('#context.chat-open'))return showContext(null,false)
    showChat()
}

async function showChat(key){
    await loadChats()
    S.clearEdge()
    const body=openContext('Study chat',true,true)
    if(!panel){
        panel=el('div','study-chat')
        scope=el('select')
        scope.setAttribute('aria-label','Study material')
        scope.onchange=()=>selectThread()
    }
    $('#context .side-heading button').before(historyButton,reset)
    body.replaceWith(panel)
    updateMaterials()
    if(key&&!scope.disabled)scope.value=key
    return selectThread()
}

export function fileChatButton(tab){
    const ask=button('MessageSquareQuote','Chat about this file or selected text',async()=>{
        if(!S.items.has(tab.item))return notify('This file is no longer in the catalog.')
        const selection=window.getSelection()
        const editor=$('.de-input',tab.content)
        let text=''
        if(editor&&editor===document.activeElement){
            text=editor.value.slice(editor.selectionStart,editor.selectionEnd)
        }else if(selection&&tab.content.contains(selection.anchorNode)&&tab.content.contains(selection.focusNode)){
            text=selection.toString()
        }
        const input=await showChat(tabKey(tab))
        if(input.readOnly)return notify('Wait for the current answer before switching files.')
        if(!text.trim()||!S.data.codex)return
        // Show the quote as an editable draft. Never send on selection or include internal citation URLs.
        const quote=text.trim().replace(/\]\(#dogear=[^\s)]*\)/gi,']').replace(/^/gm,'> ')
        const existing=input.value.trim()
        const prompt=existing||'Explain this passage in simpler terms.'
        const draft=prompt+'\n\n'+quote
        if(draft.length>input.maxLength)return notify('Select a shorter passage to fit the 4,000-character limit.')
        input.value=draft
        input.setSelectionRange(existing.length,prompt.length)
        input.oninput()
    })
    // Preserve the selection until the click handler has read it.
    ask.onmousedown=e=>e.preventDefault()
    return ask
}
