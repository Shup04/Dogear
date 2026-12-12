import {S,el,button,dialog,notify} from './ui.js'

// Never put messages in the settings object, which changes on every file visit.
const records=new Map()
let db,loading

function transaction(mode,operation){
    return new Promise((resolve,reject)=>{
        const tx=db.transaction('chats',mode)
        const request=operation(tx.objectStore('chats'))
        tx.oncomplete=()=>resolve(request.result)
        tx.onabort=()=>reject(tx.error)
    })
}

async function load(){
    try{
        db=await new Promise((resolve,reject)=>{
            const request=indexedDB.open(S.key+'-chats',1)
            request.onupgradeneeded=()=>request.result.createObjectStore('chats',{keyPath:'id'})
            request.onsuccess=()=>resolve(request.result)
            request.onerror=()=>reject(request.error)
        })
        for(const entry of await transaction('readonly',store=>store.getAll())){
            if(entry.turns?.length)records.set(entry.id,entry)
        }
    }catch{
        db=null
        notify('Chat storage is unavailable. This session will stay in memory.')
    }
}

export const loadChats=()=>loading??=load()
const recent=()=>[...records.values()].sort((a,b)=>b.updated-a.updated)
export const lastChat=key=>recent().find(row=>!row.archived&&(!key||row.key===key))

function write(row,archived){
    row.archived=archived
    if(!archived)row.updated=Date.now()
    records.set(row.id,row)
    if(!db)return
    // A tab with an older copy must not overwrite a newer turn or revive a deletion.
    const previous=row.revision
    row.revision=crypto.randomUUID()
    const snapshot=structuredClone(row)
    return transaction('readwrite',store=>{
        const request=store.get(row.id)
        request.onsuccess=()=>{
            if(request.result?.revision===previous)store.put(snapshot)
            else notify('This chat changed in another tab. Reload before continuing. Your latest changes are in memory only.')
        }
        return request
    })
        .catch(()=>notify('This browser couldn’t save your latest chat changes.'))
}

export function storeChat(row,archived=false){
    if(!row.turns.length)return
    for(const other of records.values()){
        if(other.key===row.key&&other.id!==row.id&&!other.archived)write(other,true)
    }
    return write(row,archived)
}

export function chatHistory(open,removed){
    const d=dialog('Chat history','chat-history')
    const body=el('div','dialog-body')
    const search=el('input')
    search.type='search'
    search.placeholder='Search questions, answers and materials…'
    search.setAttribute('aria-label','Search chats')
    const list=el('div','chat-records')
    const privacy=el('p','hint',db?'Saved in this browser for this workspace, including source excerpts.':
        'These chats are only available until you reload the page.')
    body.append(privacy,search,list)
    d.append(body)
    function confirm(row,title){
        const ask=dialog('Delete chat?')
        const content=el('div','dialog-body')
        const actions=el('div','row-actions')
        const cancel=button(null,'Cancel',()=>chatHistory(open,removed),'Cancel','soft')
        actions.append(cancel,button('Trash2','Delete chat',async e=>{
            e.currentTarget.disabled=true
            try{
                if(db)await transaction('readwrite',store=>store.delete(row.id))
                records.delete(row.id)
                removed(row)
                chatHistory(open,removed)
            }catch{
                notify('The chat could not be deleted. Try again.')
                chatHistory(open,removed)
            }
        },'Delete chat','soft error'))
        content.append(el('p','',title),el('p','hint','This removes the conversation, excerpts and practice progress from this browser. Saved notes stay in your course.'),actions)
        ask.append(content)
        cancel.focus()
    }
    function filter(){
        list.replaceChildren()
        const q=search.value.trim().toLowerCase()
        for(const row of recent()){
            if(q&&!row.label.toLowerCase().includes(q)&&!row.turns.some(t=>
                t.question.toLowerCase().includes(q)||t.answer.toLowerCase().includes(q)))continue
            const title=row.turns[0].question.replace(/\s+/g,' ').slice(0,80)
            const line=el('div','chat-record')
            const select=button(null,'Open chat · '+title,()=>{d.close();open(row)},title)
            const date=new Date(row.updated).toLocaleDateString(undefined,{month:'short',day:'numeric'})
            select.append(el('small','truncate',date+' · '+row.label))
            line.append(select,button('Trash2','Delete chat · '+title,()=>confirm(row,title)))
            list.append(line)
        }
        if(!list.childElementCount)list.append(el('p','empty',q?'No matching chats.':'Your first conversation will appear here.'))
    }
    search.oninput=filter
    filter()
    search.focus()
}
