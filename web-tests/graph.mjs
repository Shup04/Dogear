// Run from the repository root with node web-tests/graph.mjs. Playwright
// serves the graph module locally with synthetic course data in memory.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { chromium } from 'playwright'

const source = readFileSync('dogear/web/graph.js','utf8')
const errors = []
const browser = await chromium.launch()
try {
    const page = await browser.newPage({viewport:{width:1024,height:720},reducedMotion:'reduce'})
    page.setDefaultTimeout(5000)
    page.on('pageerror',error=>errors.push(String(error)))
    await page.route('**/*',route=>{
        const url=route.request().url()
        if(url==='http://dogear.test/') return route.fulfill({contentType:'text/html',
            body:'<!doctype html><meta charset="utf-8"><body style="margin:0;background:#121016"><canvas style="display:block;width:100vw;height:100vh"></canvas>'})
        if(url==='http://dogear.test/graph.js') return route.fulfill({contentType:'text/javascript',body:source})
        errors.push('Unexpected request for '+url)
        return route.abort()
    })
    await page.goto('http://dogear.test/')
    await page.evaluate(async()=>{
        const {mountGraph}=await import('/graph.js')
        const canvas=document.querySelector('canvas')
        // Canvas labels aren't DOM elements. Record where the browser actually
        // paints them so pointer tests don't depend on fixed node coordinates.
        const ctx=canvas.getContext('2d')
        const clear=ctx.clearRect.bind(ctx), paint=ctx.fillText.bind(ctx)
        ctx.clearRect=(...args)=>{
            window.labels={}
            window.ink=[]
            window.segments=[]
            window.spokes=0
            clear(...args)
        }
        // Distinguish a connection line from a label leader or a course spoke.
        let path=[]
        for (const op of ['beginPath','moveTo','lineTo','quadraticCurveTo','stroke']){
            const draw=ctx[op].bind(ctx)
            ctx[op]=(...args)=>{
                if(op==='beginPath')path=[]
                else if(op==='quadraticCurveTo')spokes++
                else if(op==='stroke'){
                    if(path.length===2)segments.push({path,dashed:!!ctx.getLineDash().length})
                }else path.push(args)
                draw(...args)
            }
        }
        ctx.fillText=(text,x,y)=>{
            const width=ctx.measureText(text).width
            labels[text]??={x:x+width/2,y}
            ink.push({x,y,width})
            paint(text,x,y)
        }
        window.events={selections:[],opened:[],locations:[],edges:[],zoom:100}
        window.saved={
            source:'lab',target:'book',
            evidence:{
                source:{path:'Notes/Lab.md',location:'line 9'},
                target:{path:'Reading/Book.pdf',location:'page 12'},
            },
        }
        window.suggestion={source:'lab',target:'slides',locator:'slide 4',suggested:true,
            weight:0.85,reason:'Shared terms · angular momentum'}
        window.graph=mountGraph(canvas,{
            courses:[{id:'one',code:'SCI_101_A01_2040'},{id:'two',code:'SCI_101_A02_2040'}],
            items:[
                {id:'lab',course:'one',kind:'note',title:'Lab notes'},
                {id:'book',course:'one',kind:'resource',title:'Book'},
                {id:'slides',course:'one',kind:'resource',title:'Slides'},
                {id:'essay',course:'two',kind:'assignment',title:'Essay'},
            ],
            links:[suggestion,saved],
            onSelect:id=>events.selections.push(id),
            onOpen:id=>events.opened.push(id),
            onLocation:p=>events.locations.push(p),
            onEdge:edge=>events.edges.push(edge),
            onZoom:percent=>events.zoom=percent,
        })
    })
    // Let the resize observer and the next graph draw finish before inspecting.
    const frame=()=>page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>
        requestAnimationFrame(()=>resolve(labels)))))
    const state=()=>page.evaluate(()=>events)
    const checkLabels=async()=>{
        const {width,height}=page.viewportSize()
        const lines=await page.evaluate(()=>ink)
        for(const [i,line] of lines.entries()){
            assert.ok(line.x>=0 && line.x+line.width<=width,'Label horizontal bounds')
            assert.ok(line.y>=64 && line.y<=height-(width<=890?106:78),'Label clear of controls')
            const collides=other=>Math.abs(line.y-other.y)<13 &&
                line.x<other.x+other.width && other.x<line.x+line.width
            assert.ok(!lines.slice(i+1).some(collides),'Overlapping canvas labels')
        }
    }
    const capture=async name=>{
        if(process.env.DOGEAR_CAPTURE)
            await page.screenshot({path:join(process.env.DOGEAR_CAPTURE,'network-'+name+'.png')})
    }
    const point=async text=>{
        const labels=await frame()
        assert.ok(labels[text],'Missing canvas label '+text+' among '+Object.keys(labels).join(', '))
        return labels[text]
    }
    const first='SCI 101 · A01', second='SCI 101 · A02'
    const origin=await point(first)
    await point(second)
    const initial=await page.evaluate(()=>({segments,spokes}))
    assert.equal(initial.segments.length,2)
    assert.equal(initial.spokes,0)
    assert.ok(initial.segments.some(s=>!s.dashed))
    await page.evaluate(()=>graph.filterLinks([suggestion]))
    const filtered=await frame()
    assert.ok(filtered.Slides&&!filtered.Essay&&!filtered.Book)
    assert.deepEqual(await page.evaluate(()=>segments),initial.segments.filter(s=>s.dashed))
    await page.evaluate(()=>graph.filterLinks(null))
    await frame()
    assert.deepEqual(await page.evaluate(()=>segments),initial.segments)
    await page.evaluate(()=>graph.setMembership(true))
    await frame()
    assert.equal(await page.evaluate(()=>spokes),4)
    await page.evaluate(()=>graph.setMembership(false))
    await frame()
    const [[x1,y1],[x2,y2]]=initial.segments.find(s=>s.dashed).path
    await page.mouse.move((x1+x2)/2,(y1+y2)/2)
    await point('Shared terms · angular momentum')
    await capture('hover')
    await page.mouse.click((x1+x2)/2,(y1+y2)/2)
    const pair=await frame()
    assert.equal((await state()).edges.at(-1).target,'slides')
    assert.ok(pair.Slides && pair['Lab notes'] && !pair.Book)
    await capture('pair')
    await page.evaluate(()=>graph.focusEdge(null))
    await page.keyboard.press('Shift+PageDown')
    await page.keyboard.press('Enter')
    const cited=await frame()
    assert.ok(cited['page 12'] && cited['line 9'])
    assert.equal((await state()).edges.at(-1).target,'book')
    await page.keyboard.press('Shift+PageDown')
    await page.keyboard.press('Enter')
    await frame()
    assert.equal((await state()).edges.at(-1).target,'slides')
    await page.evaluate(()=>graph.reset())
    await frame()
    await page.mouse.click(origin.x,origin.y)
    const focused=await frame()
    assert.deepEqual((await state()).selections,['one'])
    assert.ok((await state()).zoom>100)
    assert.ok(focused['Lab notes'] && focused.Book && focused.Slides && !focused.Essay)

    const lab=await point('Lab notes')
    await page.mouse.dblclick(lab.x,lab.y)
    assert.deepEqual((await state()).opened,['lab'])
    assert.deepEqual((await state()).selections,['one','lab'])
    const detail=await frame()
    assert.ok(detail['line 9'] && detail['page 12'])
    assert.ok(!detail['slide 4'],'Suggestions must not create saved location markers')
    const page12=detail['page 12']
    await page.mouse.click(page12.x,page12.y)
    assert.deepEqual((await state()).locations,[{id:'book',path:'Reading/Book.pdf',location:'page 12'}])

    const key=name=>page.keyboard.press(name)
    await key('PageDown')
    await key('Enter')
    assert.deepEqual((await state()).locations.at(-1),{id:'lab',path:'Notes/Lab.md',location:'line 9'})
    await page.evaluate(()=>graph.setLinks([suggestion]))
    const removed=await frame()
    assert.ok(!removed['line 9'] && !removed['page 12'])
    await key('Enter')
    assert.deepEqual((await state()).opened,['lab','lab'],'Removed locations must lose keyboard focus')

    await key('Home')
    assert.equal((await state()).zoom,100)
    assert.equal((await state()).selections.at(-1),null)
    assert.deepEqual(await point(first),origin)
    await key('PageDown')
    await key('Enter')
    await frame()
    assert.equal((await state()).selections.at(-1),'one')
    await key('PageUp')
    await key('Enter')
    assert.equal((await state()).opened.at(-1),'slides','PageUp wraps to the final material by title')

    await page.evaluate(()=>{graph.reset(); graph.focus('two')})
    const other=await frame()
    assert.ok(other.Essay && !other.Book,'Programmatic focus should isolate the other course')
    await page.evaluate(()=>graph.reset())
    await key('ArrowRight')
    assert.notDeepEqual(await point(first),origin)
    await key('ArrowLeft')
    assert.deepEqual(await point(first),origin)
    await page.mouse.move(20,20)
    await page.mouse.down()
    await page.mouse.move(92,72,{steps:4})
    await page.mouse.up()
    assert.notDeepEqual(await point(first),origin)
    assert.equal((await state()).selections.at(-1),'one','Dragging must not select or clear a node')
    await page.mouse.wheel(0,-80)
    await page.waitForFunction(()=>events.zoom>100)
    await page.evaluate(()=>graph.zoom(0.5))
    assert.ok((await state()).zoom<100)
    await key('Home')
    assert.deepEqual(await point(first),origin)
    await page.evaluate(()=>graph.destroy())
    const final=await state()
    await key('Home')
    assert.deepEqual(await state(),final,'Destroyed graphs must detach input handlers')

    const counts=await page.evaluate(async()=>{
        const {mountGraph}=await import('/graph.js')
        const subjects=['Fluid Mechanics','Linear Algebra','Classical Mechanics','Algorithms',
            'Signals and Systems','Materials Science','Probability','Control Systems','Thermodynamics',
            'Engineering Economics','Software Design','Electrical Networks','Electromagnetism','Hydraulics',
            'Numerical Analysis','Algorithms','Data Structures','Environmental Studies','Technical Writing',
            'Project Management','Research Methods','Introduction to Design','Statistics','Studio Practice',
            'Field Workshop','Independent Research','Capstone']
        const courses=subjects.map((label,i)=>({id:'group-'+i,code:'SCI_'+(100+i)+'_A01_2040',label}))
        const items=[], links=[]
        for(const [i,course] of courses.entries()){
            const n=i===26?1133-items.length:Math.floor(110*Math.exp(-i*0.1))
            const id=j=>course.id+'-'+j
            for(let j=0;j<n;j++){
                const kind=j%6===0?'assignment':j%7===0?'note':'resource'
                const name=kind==='assignment'?'Problem set':kind==='note'?'Notes':'Lecture'
                const material=i===0 && j<2 ? {title:'...',display:'Exercises on fluid dynamics · Week 0'+(j+1)} :
                    {title:name+' '+j}
                items.push({course:course.id,id:id(j),kind,...material})
                if(j%9>0 && j%9<6)links.push({
                    source:id(j),target:id(j-1-j%3*(j%9>2?1:0)),suggested:j%11!==0,
                    weight:0.4+j%7/12,reason:'Related course material',
                })
            }
            if(i%3===1)links.push({source:id(3),target:courses[i-1].id+'-1',suggested:true,reason:'Related courses'})
        }
        window.catalogLinks=links
        window.graph=mountGraph(document.querySelector('canvas'),{courses,items,links,
            onEdge:edge=>events.edges.push(edge),onSelect:id=>events.selections.push(id)})
        return {items:items.length,edges:links.length}
    })
    assert.equal(counts.items,1133)
    assert.ok(counts.edges>500)
    await page.setViewportSize({width:1492,height:912})
    const overview=await frame()
    assert.ok(overview['Fluid Mechanics'])
    assert.equal(await page.evaluate(()=>spokes),0)
    assert.equal(await page.evaluate(()=>segments.length),counts.edges)
    await capture('across')
    await page.evaluate(()=>graph.setLinks(catalogLinks.filter(l=>l.reason!=='Related courses')))
    await frame()
    await capture('overview')
    await page.evaluate(()=>graph.focus('group-0'))
    const syllabus=await frame()
    assert.ok(Object.keys(syllabus).length>5)
    await capture('course')
    await page.setViewportSize({width:2544,height:1440})
    await frame()
    await checkLabels()
    await capture('wide')
    await page.evaluate(()=>graph.focusEdge(catalogLinks[0]))
    for(const width of [820,390]){
        await page.setViewportSize({width,height:730})
        const pair=Object.keys(await frame())
        assert.ok(pair.some(t=>/^Exercises.*….*01$/.test(t)))
        assert.ok(pair.some(t=>/^Exercises.*….*02$/.test(t)))
        assert.ok(!pair.includes('...'))
        await checkLabels()
    }
    await capture('mobile-pair')
    await page.evaluate(()=>graph.reset())
    await page.setViewportSize({width:390,height:730})
    const mobile=await frame()
    assert.ok(Object.keys(mobile).length>1)
    await checkLabels()
    await capture('mobile')
    await page.evaluate(()=>graph.destroy())
    assert.deepEqual(errors,[])
    console.log('Graph browser checks passed.')
} finally {
    await browser.close()
}
