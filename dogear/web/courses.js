import { $, S, el, icon, button, field, submit, dialog, api, periods, orderedCourses, date, persist, notify } from './ui.js'
import './courses.css'

export function visibleCourses(){
    return orderedCourses(S.data.courses,S.pref.courseOrder)
}

export function expandPeriod(course){
    if(course&&S.pref.collapsedPeriods?.includes(course.period)){
        S.pref.collapsedPeriods=S.pref.collapsedPeriods.filter(p=>p!==course.period)
        persist()
    }
}

export function courseSort(render){
    const select=el('select','course-sort')
    select.setAttribute('aria-label','Sort courses')
    select.title='Sort courses in Explorer'
    for(const [value,label] of Object.entries({period:'By period',name:'By name',code:'By code',term:'By folder'})){
        select.add(new Option(label,value))
    }
    select.value=S.pref.courseOrder||'period'
    select.onchange=()=>{
        S.pref.courseOrder=select.value
        persist()
        render()
        $('#tree .course-sort')?.focus({preventScroll:true})
    }
    return select
}

export function courseSections(tree,row,render){
    const courses=visibleCourses()
    if(['name','code'].includes(S.pref.courseOrder)){
        for(const c of courses)row(c.path,0)
        return
    }
    for(const [key,title] of Object.entries(periods)){
        const entries=courses.filter(c=>(c.period||'unknown')===key)
        if(!entries.length)continue
        const folded=S.pref.collapsedPeriods||[]
        const open=!folded.includes(key)
        const toggle=button(null,title+' courses',()=>{
            S.pref.collapsedPeriods=open?[...folded,key]:folded.filter(p=>p!==key)
            persist()
            render()
            $('#tree [data-period="'+key+'"]')?.focus({preventScroll:true})
        },'','course-section')
        toggle.dataset.period=key
        toggle.setAttribute('aria-expanded',open)
        toggle.append(icon(open?'ChevronDown':'ChevronRight',13),el('span','',title),el('span','count',entries.length))
        tree.append(toggle)
        if(open)for(const c of entries)row(c.path,0)
    }
}

export function editCourse(course){
    const trigger=document.activeElement
    const inspector=trigger.closest('#context')
    const pin=trigger.closest('.pinned')?'.pinned':':not(.pinned)'
    const d=dialog('Edit course','course-dialog')
    const form=el('form')
    const descriptor=el('p','hint',course.name)
    form.append(descriptor)
    if(course.name!==course.code)form.append(el('p','course-code',course.code))
    const alias=field(form,'Display name',el('input'))
    alias.maxLength=120
    alias.placeholder=course.automatic_label||course.code
    alias.value=course.alias||''
    const period=field(form,'Period',el('select'))
    period.add(new Option('Automatic · '+periods[course.automatic_period],''))
    for(const [key,title] of Object.entries(periods))period.add(new Option(title,key))
    period.value=course.period_override||''
    if(course.start||course.end){
        const range=[course.start&&'Starts '+date(course.start),course.end&&'Ends '+date(course.end)]
        form.append(el('p','hint',range.filter(Boolean).join(' · ')))
    }
    form.append(el('p','hint','Personal settings stay in Dogear. Folders and Moodle records keep their original names.'))
    const reset=button('RefreshCw','Use automatic settings',()=>{
        alias.value=''
        period.value=''
        alias.focus()
    },'Use defaults','soft')
    submit(form,'Save changes',async()=>{
        const updated=await api('course-settings',{course:course.id,alias:alias.value.trim(),period:period.value})
        if(S.pref.period&&S.scope===course.id&&S.pref.period!==updated.period){
            S.pref.period=updated.period
            persist()
        }
        expandPeriod(updated)
        d.close()
        await S.refresh()
        const id=S.current?.key==='graph'?S.selected:S.current?.item
        if(!$('#context').hidden&&(id===course.id||S.items.get(id)?.course===course.id))S.inspect(id,true)
        const row=$('#tree .course-row'+pin+'[data-path="'+CSS.escape(course.path)+'"]')
        if(document.activeElement===document.body){
            const target=inspector?$('#context [aria-label="Edit course"]'):
                row?.querySelector(trigger.matches('.row-menu')?'.row-menu':'button')
            target?.focus({preventScroll:true})
        }
        row?.scrollIntoView({block:'nearest'})
        notify('Course settings saved')
    })
    const actions=el('div','course-actions')
    actions.append(reset,$('button.primary',form))
    form.append(actions)
    d.append(form)
    alias.focus()
    alias.select()
}
