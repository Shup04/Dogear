import './chat-notes.css'
import { S,api,button,coursePicker,dialog,el,field,notify,nowCourse,submit } from './ui.js'
import { reveal } from './tree.js'

// Never take a Dogear link destination from the model or the pasted question.
function withoutLinks(text){
    return text.replace(/\]\(\s*#dogear=[^)]*\)/gi,']').replace(/#dogear=[^\s)]*/gi,'#')
}

function draft({question,answer,passages}){
    // Keep numbers in code and math literal. Bind citations to this reply's sources only.
    const tokens=/```[\s\S]*?```|~~~[\s\S]*?~~~|`[^`\n]*`|\$\$[\s\S]*?\$\$|\$[^$\n]+\$|\\.|!\[|\[([1-6])\](?!\()/g
    const body=withoutLinks(answer).replace(tokens,(text,n)=>{
        if(!n)return text
        const p=passages[n-1]
        const item=p&&S.items.get(p.item)
        if(!item)return text
        const params=new URLSearchParams({dogear:item.id})
        if(p.location)params.set('at',p.location)
        if(p.path&&item.files.includes(p.path))params.set('path',p.path)
        const label=[item.title,p.location].filter(Boolean).join(' · ').replace(/[\\[\]*_`~]/g,'\\$&').replace(/\s+/g,' ')
        return '['+label+'](#'+params+')'
    })
    return '# '+withoutLinks(question).replace(/\s+/g,' ')+'\n\n'+body+'\n'
}

export function saveNoteButton(reply,material){
    return button('NotebookPen','Save to notes',()=>{
        if(!S.courses.size){
            notify('Add a course first, then return to this chat to save your note.')
            return S.create('course')
        }
        const d=dialog('Save to notes','chat-note')
        const form=el('form')
        d.append(form)
        const initial=S.courses.has(material.course)?material.course:nowCourse()
        const course=field(form,'Course',coursePicker(initial,()=>{}))
        const name=field(form,'Name',el('input'))
        name.required=true
        name.value=reply.question.replace(/[\\/]/g,'-').replace(/\s+/g,' ').replace(/^[. ]+|[?!. ]+$/g,'').slice(0,54).trim()||'Study note'
        const content=field(form,'Note content',el('textarea'))
        content.required=true
        content.value=draft(reply)
        form.append(el('p','hint','Review the answer and its sources before saving a new Markdown file in Notes.'))
        submit(form,'Save note',async()=>{
            const file=name.value.trim()
            if(!file||!content.value.trim())throw Error('Enter a note name and content.')
            const folder=S.courses.get(course.value).path+'/Notes'
            const result=await api('create',{folder,kind:'note',body:content.value,
                name:/\.(md|markdown)$/i.test(file)?file:file+'.md'})
            if(form.isConnected)d.close()
            try{await S.refresh()}
            catch{return notify('Note saved. Refresh the workspace to see it.')}
            if(innerWidth<=1090)S.inspect(null,false)
            reveal(result.path)
            S.file(result.path)
        })
        name.select()
    },'Save to notes','soft save-chat-note')
}
