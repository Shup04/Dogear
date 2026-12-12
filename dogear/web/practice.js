import './practice.css'
import {el,button,notify} from './ui.js'

// Ratings stay with this conversation. Only a learner's explicit quiz request goes to Codex.
export function practice({key,input,send,save,state}){
    const material=JSON.parse(key)
    const label=topic=>topic||(material.path?'This file':material.item?'This item':'This course')
    const box=el('details','chat-practice')
    const title=el('summary')
    const body=el('div','practice-body')
    box.append(title,body)
    const saved=state.practice
    if(!Array.isArray(saved?.review)||!saved.review.every(t=>typeof t==='string')||
        typeof saved.topic!=='string'||!['','answer','rate','next'].includes(saved.stage)){
        state.practice={topic:'',stage:'',review:[]}
    }
    const quiz=state.practice
    box.open=!!quiz.stage
    let asking=false

    async function update(stage){
        quiz.stage=stage
        await save()
        render()
    }
    async function ask(topic){
        if(asking||input.readOnly||(!topic&&!material.course))return
        if(input.value.trim()){
            input.focus()
            return notify('Send or clear your draft before starting a question.')
        }
        asking=true
        const enabled=body.querySelectorAll(':enabled')
        for(const control of enabled)control.disabled=true
        try{
            const ok=await send('Quiz me one question at a time'+(topic?' on '+topic:'')+'.')
            if(ok){
                quiz.topic=topic
                await update('answer')
            }
            input.focus()
        }finally{
            asking=false
            for(const control of enabled)control.disabled=false
        }
    }
    input.addEventListener('answered',()=>{
        if(!asking&&quiz.stage==='answer')update('rate')
    })
    async function rate(repeat){
        quiz.review=quiz.review.filter(t=>t.toLowerCase()!==quiz.topic.toLowerCase())
        if(repeat)quiz.review.unshift(quiz.topic)
        await update('next')
        body.querySelector('.primary').focus()
    }
    function setup(){
        const row=el('div','practice-row')
        const topic=el('input')
        topic.maxLength=100
        topic.placeholder=material.course?'Topic (optional)':'Topic to practice'
        topic.setAttribute('aria-label','Practice topic')
        const start=button('ArrowUp','Start quiz',()=>ask(topic.value.trim()),'Start quiz','primary')
        topic.oninput=()=>{start.disabled=!material.course&&!topic.value.trim()}
        topic.oninput()
        topic.onkeydown=e=>{
            if(e.key==='Enter'&&!e.isComposing){
                e.preventDefault()
                start.click()
            }
        }
        row.append(topic,start)
        body.append(row,el('small','','Answer in chat, then rate your recall after feedback.'))
        for(const t of quiz.review){
            const name='Retry '+label(t)
            body.append(button('RefreshCw',name,()=>ask(t),name,'list-row'))
        }
    }
    function render(){
        const count=quiz.review.length
        title.textContent='Practice'+(count?' · '+count+' to review':'')
        body.replaceChildren()
        if(!quiz.stage)return setup()
        const heading=el('div','practice-row')
        const topic=el('strong','truncate',label(quiz.topic))
        topic.title=topic.textContent
        heading.append(topic,button(null,'End quiz',async()=>{
            await update('')
            body.querySelector('input').focus()
        },'End quiz'))
        body.append(heading)
        const row=el('div','practice-row')
        if(quiz.stage==='answer'){
            body.append(el('small','','Answer in chat to get feedback.'))
        }else if(quiz.stage==='rate'){
            title.textContent+=' · Rate your recall'
            row.append(button('RefreshCw','Needs practice',()=>rate(true),'Needs practice','soft'),
                button('Check','Got it',()=>rate(false),'Got it','soft'))
            body.append(row)
        }else{
            row.append(el('small','',quiz.review.includes(quiz.topic)?'Saved for review':'Got it'),
                button('ArrowUp','Next question',()=>ask(quiz.topic),'Next question','primary'))
            body.append(row)
        }
    }
    render()
    return box
}
