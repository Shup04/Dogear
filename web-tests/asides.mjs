// Headless integration against two disposable libraries. Does not need Lecture Asides installed.
import { chromium } from 'playwright'
import { spawn,execFileSync } from 'node:child_process'
import { mkdtemp,mkdir,readFile,writeFile,rename,rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { once } from 'node:events'
import assert from 'node:assert/strict'

const temp=await mkdtemp(join(tmpdir(),'dogear-vault-'))
const root=join(temp,'Dogear'), vault=join(temp,'Lecture Asides')
const python=execFileSync('python3',['-c','import sys; print(sys.executable)'],{encoding:'utf8'}).trim()
const env={HOME:temp,PATH:temp,LANG:'C.UTF-8',LECTURE_ASIDES_VAULT:vault}
const command=['-m','dogear','--workspace',root]
const key='2027-01-14-audio-00000001'
const title='Orbital mechanics'
const header=page=>'# '+title+' — '+page+'\n\n2027-01-14 · Physics\n\n'
const locations=folder=>join(vault,folder,key+'.md')
const catalog=async()=>JSON.parse(await readFile(join(root,'.dogear.json'),'utf8'))
let browser,server,page
try {
    for(const p of ['.lecture-asides/'+key,'Recordings/'+key,'Notes','Keynotes','Remarks','Transcripts']){
        await mkdir(join(vault,p),{recursive:true})
    }
    const setTitle=title=>writeFile(join(vault,'.lecture-asides',key,'lecture.json'),JSON.stringify({
        title,created:'2027-01-14T09:00:00-08:00',course:'Physics',
    }))
    await setTitle(title)
    // Silent MPEG Layer III frames, 44.1 kHz, 128 kbps.
    const frame=Buffer.alloc(417)
    frame.writeUInt32BE(0xfffb9064)
    const sound=Buffer.concat(Array(480).fill(frame))
    const recording=join(vault,'Recordings',key,'audio.mp3')
    await writeFile(recording,sound)
    const link='[[Transcripts/'+key+'#^s01|00:03]]'
    await writeFile(locations('Transcripts'),header('Transcript')+'## Transcript\n\n'+
        '[00:00](#audio-time=00:00) **Student** — Which trials count for lab three? · '+
        '[00:03](#audio-time=00:03) **Instructor** — Omit the first trial. ^s01\n\n'+
        '[00:08](#audio-time=00:08) **Instructor** — Elliptical orbits and eccentricity. ^s02\n')
    await writeFile(locations('Remarks'),header('Remarks')+
        '- **grading** — Keep the second and third trials. '+link+'\n\n'+
        '  > Omit the first trial. — Instructor, 00:03\n\n'+
        '  **Study implication** — Recalculate the mean.\n')
    await writeFile(locations('Notes'),header('Notes')+'## Orbital paths\n- Inverse square law. '+link+'\n')
    await writeFile(locations('Keynotes'),header('Keynotes')+'- Read Kepler’s first law. '+link+'\n'+
        '- A stale time. [[Transcripts/'+key+'#^s03|20:00]]\n')
    const extra=join(vault,'Notes','extra.md')
    await writeFile(extra,'# Monday afternoon — Notes\n\n2027-01-15\n\nA second lecture.')
    for(const args of [['init'],['course','Winter','PHYS 101']]){
        execFileSync(python,[...command,...args],{env})
    }
    server=spawn(python,[...command,'web','--no-open','--port','0'],{env,stdio:['ignore','pipe','inherit']})
    const url=await new Promise((resolve,reject)=>{
        server.stdout.once('data',s=>resolve(String(s).match(/http:\/\/127\.0\.0\.1:\d+\//)[0]))
        server.once('exit',()=>reject(Error('Dogear did not start')))
    })
    browser=await chromium.launch()
    page=await browser.newPage({viewport:{width:1250,height:800}})
    page.setDefaultTimeout(5500)
    const errors=[]
    page.on('pageerror',err=>errors.push(err.message))
    page.on('console',m=>{if(m.type()==='error')errors.push(m.text())})
    const shot=async name=>{
        if(process.env.DOGEAR_CAPTURE)await page.screenshot({path:join(process.env.DOGEAR_CAPTURE,'asides-'+name+'.png')})
    }
    const btn=(name,where=page)=>where.getByRole('button',{name,exact:true}).first()
    const modal=page.locator('dialog[open]')
    const reader=page.locator('.la-reader')
    const audio=reader.locator('audio')
    await page.goto(url)
    await btn('Lecture Asides').click()
    await btn('Link '+title,modal).waitFor()
    assert.equal(await btn('Start recording',modal).count(),0)
    assert.equal((await catalog()).items.length,0)
    await shot('picker')
    await modal.getByRole('searchbox').fill('no results')
    await modal.getByText('No matching lectures.').waitFor()
    await modal.getByRole('searchbox').fill('physics')
    await btn('Link '+title,modal).click()
    await btn('Open '+title,modal).click()
    await reader.getByText(/Keep the second/).waitFor()
    await shot('reader')
    const item=(await catalog()).items[0]
    assert.equal(item.path,null)
    assert.equal(item.asides,key)
    assert.equal((await page.request.get(url+'file?asides='+item.id)).status(),403)
    const ranged=await page.evaluate(async id=>{
        const res=await fetch('/file?asides='+id,{headers:{Range:'bytes=0-3'}})
        return [res.status,...new Uint8Array(await res.arrayBuffer())]
    },item.id)
    assert.deepEqual(ranged,[206,...frame.subarray(0,4)])
    await btn('Replay at 00:03',reader).click()
    await page.waitForFunction(()=>{
        const a=document.querySelector('.la-reader audio')
        return !a.paused&&a.currentTime>=3&&a.currentTime<8
    })
    await reader.locator('.la-current').getByText(/Omit the first/).waitFor()
    await page.locator('#refresh').click()
    await page.getByText('Workspace refreshed').waitFor()
    assert.equal(await audio.evaluate(a=>a.paused),false)
    await audio.evaluate(a=>a.pause())
    await btn('Keynotes',reader).click()
    await btn('Replay at 20:00',reader).click()
    await page.getByText('This timestamp is past the end of the recording.').waitFor()
    assert.ok(await audio.evaluate(a=>a.paused))
    assert.equal(await reader.locator('.la-current').count(),0)
    await btn('Notes',reader).click()
    await reader.getByText(/Inverse square/).waitFor()
    await writeFile(locations('Notes'),header('Notes')+'## Corrected motion\nA new statement.')
    await btn('Reload lecture from vault').click()
    await reader.getByText('A new statement.').waitFor()
    await btn('Search materials').click()
    await btn('Passages',modal).click()
    await modal.getByRole('searchbox').fill('eccentricity')
    await modal.getByRole('searchbox').press('Enter')
    await btn('Replay at 00:08',modal).click()
    await page.waitForFunction(()=>document.querySelector('.la-reader audio').currentTime>=8)
    await audio.evaluate(a=>a.pause())
    assert.equal((await reader.locator('.la-current').textContent()).includes('eccentricity'),true)
    await page.locator('#newFile').click()
    await modal.getByLabel('Name').fill('Practice')
    await btn('Create',modal).click()
    const input=page.getByRole('textbox',{name:'Practice.md'})
    await input.fill('# Review\n\n')
    await btn('Lecture Asides').click()
    await btn('Open '+title+' beside draft',modal).click()
    await btn('Cite Transcript · 00:08',reader).click()
    assert.ok((await input.inputValue()).includes('#dogear='+item.id+'&at=Transcript+%C2%B7+00%3A08'))
    await input.press('Control+s')
    await shot('cite')
    // A workspace refresh updates the adjacent lecture, leaving the active editor intact.
    const draft=(await input.inputValue())+'\nDraft in progress'
    await input.fill(draft)
    const revised='Orbital motion'
    await setTitle(revised)
    await writeFile(locations('Transcripts'),header('Transcript')+
        '## Transcript\n\n[0:03.000](#audio-time=0:03.000) **Teacher** — Corrected explanation. ^s01\n'+
        '[00:08](#audio-time=00:08) **Teacher** — Revised eccentricity calculation. ^s02\n')
    await page.locator('#refresh').click()
    await reader.locator('.la-current').getByText(/Revised eccentricity/).waitFor()
    await page.getByRole('tab',{name:revised}).waitFor()
    await page.waitForFunction(()=>document.querySelector('.la-reader audio').currentTime>=8)
    assert.equal(await input.inputValue(),draft)
    // Refreshing the picker checks for changed exports too. Without audio, jump in the transcript.
    await rename(recording,recording+'.away')
    await btn('Lecture Asides').click()
    await btn('Open '+revised+' beside draft',modal).click()
    await btn('Remarks',reader).click()
    await btn('Show transcript at 00:03',reader).click()
    await reader.locator('.la-current').getByText(/Corrected explanation/).waitFor()
    assert.equal(await audio.count(),0)
    await btn('Keynotes',reader).click()
    await btn('Show transcript at 20:00',reader).click()
    await page.getByText(/This passage has changed/).waitFor()
    assert.equal(await reader.locator('.la-current').count(),0)
    await rename(recording+'.away',recording)
    await btn('Lecture Asides').click()
    await btn('Link Monday afternoon',modal).click()
    await btn('Open Monday afternoon beside draft',modal).click()
    const second=page.locator('.pane.beside .la-reader')
    await second.getByText('A second lecture.').waitFor()
    await rename(extra,extra+'.away')
    await page.locator('#refresh').click()
    await second.getByText(/missing from the current Lecture Asides vault/).waitFor()
    assert.equal(await second.locator('.la-line').count(),0)
    await btn('Lecture Asides').click()
    await modal.getByText('Missing from the current vault').waitFor()
    assert.equal(await btn('Open Monday afternoon',modal).count(),0)
    await rename(extra+'.away',extra)
    await btn('Refresh lecture list',modal).click()
    await btn('Open Monday afternoon',modal).waitFor()
    await second.getByText('A second lecture.').waitFor()
    await btn('Unlink Monday afternoon',modal).click()
    await btn('Cancel unlink',modal).click()
    assert.equal(await modal.locator(':focus').getAttribute('aria-label'),'Unlink Monday afternoon')
    await btn('Close',modal).click()
    // A different Dogear window can unlink a lecture while the draft remains open here.
    const other=await browser.newPage()
    other.setDefaultTimeout(5500)
    await other.goto(url)
    await btn('Lecture Asides',other).click()
    await btn('Unlink Monday afternoon',other).click()
    await btn('Confirm unlink',other).click()
    await btn('Link Monday afternoon',other).waitFor()
    await other.close()
    await page.locator('#refresh').click()
    await page.getByRole('tab',{name:'Monday afternoon'}).waitFor({state:'detached'})
    assert.equal(await input.inputValue(),draft)
    assert.equal(await second.count(),0)
    await page.getByRole('tab',{name:revised}).click()
    await page.setViewportSize({width:390,height:820})
    assert.equal(await page.evaluate(()=>document.body.scrollWidth),390)
    await shot('mobile')
    await btn('Linked lectures').click()
    await btn('Unlink '+revised,modal).waitFor()
    await shot('mobile-picker')
    await btn('Unlink '+revised,modal).click()
    await btn('Confirm unlink',modal).click()
    await btn('Link '+revised,modal).waitFor()
    assert.equal((await catalog()).items.filter(i=>i.asides).length,0)
    await btn('Link '+revised,modal).click()
    await btn('Open '+revised,modal).waitFor()
    assert.equal((await catalog()).items.find(i=>i.asides).id,item.id)
    assert.deepEqual(await readFile(recording),sound)
    assert.match(await readFile(locations('Notes'),'utf8'),/A new statement/)

    // Install a disposable controller. No browser or host microphone is opened.
    await btn('Close',modal).click()
    const bin=join(temp,'.local','bin')
    await mkdir(bin,{recursive:true})
    await writeFile(join(bin,'lecture-asides-control'),`#!${python}
import json, os, sys
from pathlib import Path
vault=Path(os.environ["LECTURE_ASIDES_VAULT"])
assert vault.parent == Path.home()
if sys.argv[1:] == ["web", "--no-open", "--ensure"]:
    print("http://127.0.0.1:7843/")
    sys.exit()
assert sys.argv[1]=="control"
op=sys.argv[2]
data=json.load(sys.stdin)
file=vault/"control.json"
state=dict(recording=False, interrupted=False, id=None, title="", course="", elapsed=0, marks=0)
if file.exists(): state=json.loads(file.read_text())
if op=="start":
    assert not state["recording"]
    state.update(data, recording=True, id="recorded", elapsed=65)
    folder=vault/".lecture-asides"/state["id"]
    folder.mkdir()
    (folder/"lecture.json").write_text(json.dumps(dict(data, created="2027-01-16")))
elif op in ("mark","stop"):
    assert state["id"] and data=={"id":state["id"]}
    if op=="mark": state["marks"]+=1
    else: state.update(recording=False, interrupted=False)
else: assert op=="status"
if op!="status":
    if op=="stop": file.unlink()
    else: file.write_text(json.dumps(state))
print(json.dumps(state))
`,{mode:0o700})
    execFileSync(python,[...command,'course','Winter','STAT 201'],{env})
    const course=(await catalog()).courses.find(c=>c.code==='STAT 201')
    await page.setViewportSize({width:1250,height:800})
    await page.locator('#refresh').click()
    await page.locator('#collections').getByText('Record',{exact:true}).waitFor()
    await btn('Lecture Asides').click()
    await modal.getByLabel('Dogear course').selectOption(course.id)
    await modal.getByLabel('Lecture title').fill('Nested samples')
    await shot('record')
    assert.equal((await catalog()).items.filter(i=>i.asides==='recorded').length,0)
    await btn('Start recording',modal).click()
    await btn('Add bookmark',modal).click()
    await modal.getByText(/1 bookmark$/).waitFor()
    const created=(await catalog()).items.filter(i=>i.asides==='recorded')
    assert.equal(created.length,1)
    assert.equal(created[0].course,course.id)
    await modal.getByText('Nested samples · STAT 201').waitFor()
    await shot('capturing')
    await btn('Close',modal).click()
    await page.setViewportSize({width:390,height:820})
    await btn('Recording controls').click()
    assert.equal(await modal.getByLabel('Dogear course').inputValue(),course.id)
    await modal.getByText(/1 bookmark$/).waitFor()
    await btn('Open Nested samples',modal).waitFor()
    await shot('record-mobile')
    await btn('Stop recording',modal).click()
    await modal.getByText('Saved · Nested samples').waitFor()
    await btn('Open Nested samples',modal).waitFor()
    await shot('saved-mobile')
    assert.equal(await modal.evaluate(d=>d.clientWidth>=d.scrollWidth),true)
    assert.ok(await modal.locator('[role=status] button span').evaluate(s=>s.scrollWidth<=s.clientWidth))
    await page.context().route('http://127.0.0.1:7843/**',route=>route.fulfill({body:'Local app'}))
    const opened=page.waitForEvent('popup')
    await btn('Open in Lecture Asides',modal.getByRole('status')).click()
    const app=await opened
    await app.waitForURL('http://127.0.0.1:7843/#lecture=recorded',{timeout:4000})
    assert.equal(await app.evaluate(()=>window.opener),null)
    await app.close()
    assert.equal(await btn('Recording controls').count(),0)
    // Another surface can start and stop a capture without changing course membership.
    const external={recording:true,interrupted:false,id:'external',course:'Physics',title:'External',elapsed:5,marks:2}
    await writeFile(join(vault,'control.json'),JSON.stringify(external))
    await btn('Refresh lecture list',modal).click()
    await modal.getByText('External · Physics').waitFor()
    await rename(join(vault,'control.json'),join(vault,'stopped.json'))
    await btn('Refresh lecture list',modal).click()
    await btn('Start recording',modal).waitFor()
    assert.equal((await catalog()).items.some(i=>i.asides==='external'),false)
    await writeFile(join(vault,'control.json'),JSON.stringify({...external,recording:false,interrupted:true,
        id:key,title:revised}))
    await btn('Refresh lecture list',modal).click()
    await btn('Recover recording',modal).click()
    await modal.getByText('Saved · '+revised).waitFor()
    assert.deepEqual(errors,[])
    console.log('Lecture Asides links, drafts, audio ranges, capture, bookmarking, recovery and web handoff passed.')
} catch(error){
    if(process.env.DOGEAR_CAPTURE&&page)await page.screenshot({path:join(process.env.DOGEAR_CAPTURE,'asides-failure.png')})
    throw error
} finally {
    await browser?.close()
    if(server&&server.exitCode===null){
        const exited=once(server,'exit')
        server.kill('SIGINT')
        await exited
    }
    await rm(temp,{recursive:true,force:true})
}
