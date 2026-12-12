// A disposable library and a fake Codex CLI. Never use the student's credentials.
import assert from 'node:assert/strict'
import {execFileSync,spawn} from 'node:child_process'
import {once} from 'node:events'
import {mkdir,mkdtemp,readFile,rm,writeFile} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {chromium} from 'playwright'

const temp=await mkdtemp(join(tmpdir(),'dogear-chat-'))
const root=join(temp,'Library')
const command=['-m','dogear','--workspace',root]
const python=execFileSync('python3',['-c','import sys; print(sys.executable)'],{encoding:'utf8'}).trim()
// Keep real executables, keys and sign-in data out of the server's environment.
const env={PATH:temp,HOME:temp,LANG:'C.UTF-8'}
const bin=join(temp,'.local','bin')
let server,browser
try {
    // A desktop service can start without ~/.local/bin on its PATH.
    await mkdir(bin,{recursive:true})
    await writeFile(join(bin,'codex'),`#!${python}
import json, sys
from pathlib import Path
if sys.argv[1:3] == ["login", "status"]:
    print("Logged in using ChatGPT", file=sys.stderr)
    sys.exit()
if "app-server" in sys.argv:
    import time
    fixture=Path(__file__).parent
    if not (fixture/"stream").exists():
        sys.exit(1) # exercise the compatible exec path too
    def emit(**message):
        print(json.dumps(message),flush=True)
    for line in sys.stdin:
        req=json.loads(line)
        if "id" not in req:
            continue
        result={"config/read":{"config":{}},"account/read":{"account":{"type":"chatgpt"}},
                "thread/start":{"thread":{"id":"test"}}}.get(req["method"],{})
        emit(id=req["id"],result=result)
        if req["method"]=="turn/start":
            data=json.loads(req["params"]["input"][0]["text"])
            emit(method="item/agentMessage/delta",params={"itemId":"reply","delta":"First part…"})
            if data["question"]=="Stop early":
                for i in range(250):
                    time.sleep(.05)
                    emit(method="item/agentMessage/delta",params={"itemId":"reply","delta":"."})
                break
            while not (fixture/"finish").exists():
                time.sleep(.05)
            emit(method="item/completed",params={"item":{"type":"agentMessage","id":"reply","text":"Complete answer."}})
            emit(method="turn/completed",params={"turn":{"status":"completed"}})
            break
    sys.exit()
assert "exec" in sys.argv
data = json.load(sys.stdin)
with Path(__file__).with_name("calls").open("a") as output:
    print(json.dumps(data), file=output)
if "Simulate an error" in data["question"]:
    sys.exit("private CLI diagnostic")
elif data["history"]:
    print("A familiar example is a camera flash.")
elif data["excerpts"]:
    print("A **capacitor** stores electric charge [1]. See also [99]. $Q=CV$ [link](https://example.invalid)")
else:
    print("Let's work through a practice problem.")
`,{mode:0o700})
    const calls=async()=>(await readFile(join(bin,'calls'),'utf8')).trim().split('\n').map(line=>JSON.parse(line))
    const note=join(temp,'Charge.md')
    const circuits=join(temp,'Circuits.md')
    await writeFile(note,'Capacitors store electric charge.')
    await writeFile(circuits,'Capacitors can be wired in parallel.')
    for(const args of [['init'],['course','Winter','PHYS'],['add','PHYS','note','Charge','--file',note],
        ['add','PHYS','note','Circuits','--file',circuits]])
        execFileSync(python,[...command,...args],{env})
    server=spawn(python,[...command,'web','--port','0','--no-open'],{env,stdio:['ignore','pipe','inherit']})
    const url=await new Promise((resolve,reject)=>{
        server.stdout.once('data',s=>resolve(String(s).match(/http:\/\/127\.0\.0\.1:\d+\//)[0]))
        server.once('exit',()=>reject(Error('Dogear did not start')))
    })
    browser=await chromium.launch()
    const page=await browser.newPage({viewport:{width:1440,height:900}})
    page.setDefaultTimeout(5500)
    const errors=[]
    page.on('pageerror',err=>errors.push(err.message))
    const shot=async name=>{
        if(process.env.DOGEAR_CAPTURE)await page.screenshot({path:join(process.env.DOGEAR_CAPTURE,'chat-'+name+'.png')})
    }
    const chat=page.locator('#context .study-chat')
    const input=chat.locator('textarea')
    const scope=chat.getByLabel('Study material',{exact:true})
    const button=name=>page.locator('#context').getByRole('button',{name,exact:true})
    const toggle=page.locator('#chat')
    await page.goto(url)
    await page.locator('#tree .course-row').first().waitFor()
    await page.locator('#find').click()
    const search=page.getByRole('searchbox')
    await search.fill('Charge.md')
    await search.press('Enter')
    const tab=page.getByRole('tab',{name:'Charge.md'})
    await tab.waitFor()
    await toggle.click()
    const fileLabel=await scope.locator('option:checked').textContent()
    assert.match(fileLabel,/Charge\.md.*PHYS/)
    await shot('open')

    const quote=page.getByRole('button',{name:'Chat about this file or selected text'})
    await scope.selectOption({label:'No materials'})
    await page.locator('.de-input').selectText()
    await quote.click()
    assert.equal(await scope.locator('option:checked').textContent(),fileLabel)
    assert.match(await input.inputValue(),/> Capacitors store electric charge\./)
    await input.fill('')
    await page.getByRole('button',{name:'Preview',exact:true}).click()
    await page.locator('.de-article p').selectText()
    await quote.click()
    assert.match(await input.inputValue(),/> Capacitors store electric charge\./)
    await page.getByRole('button',{name:'Write',exact:true}).click()
    assert.equal(await chat.locator('.chat-question').count(),0)

    const question='What are capacitors?'
    await input.fill(question)
    await input.press('Shift+Enter')
    assert.equal(await input.inputValue(),question+'\n')
    await input.press('Enter')
    const cite=chat.locator('.answer-cite')
    await cite.waitFor()
    assert.equal(await cite.textContent(),'[1]')
    assert.equal(await chat.locator('.katex').count(),1)
    assert.equal(await chat.locator('a[href]').count(),0)
    const [first]=await calls()
    assert.equal(first.question,question)
    assert.deepEqual(first.history,[])
    assert.deepEqual(first.excerpts.map(p=>p.text),['Capacitors store electric charge.'])
    await page.getByRole('tab',{name:'Graph',exact:true}).click()
    await cite.click()
    assert.equal(await tab.getAttribute('aria-selected'),'true')

    const courseLabel=await scope.locator('option').filter({hasText:/^Course · PHYS/}).textContent()
    await scope.selectOption({label:courseLabel})
    await button('Summarize key ideas').click()
    await input.press('Enter')
    await chat.locator('.chat-sources summary').click()
    await chat.getByText('Capacitors can be wired in parallel.',{exact:true}).waitFor()
    const [,course]=await calls()
    assert.equal(course.question,'Summarize the key ideas.')
    assert.deepEqual(course.history,[])
    assert.equal(course.excerpts.length,2)
    await scope.selectOption({label:fileLabel})
    await chat.getByText(question,{exact:true}).waitFor()

    // Save only the current answer and bind the citation to its actual catalog file.
    const material=JSON.parse(await scope.inputValue())
    await button('Save to notes').click()
    const dialog=page.locator('dialog.chat-note')
    await shot('note')
    assert.equal(await dialog.getByLabel('Course').inputValue(),material.course)
    await dialog.getByLabel('Name').fill('Charge review')
    const content=dialog.getByLabel('Note content')
    await content.fill(await content.inputValue()+'\nCheck my lab results.')
    await dialog.getByRole('button',{name:'Save note'}).click()
    await page.getByRole('tab',{name:'Charge review.md'}).waitFor()
    const saved=await readFile(join(root,'Winter','PHYS','Notes','Charge review.md'),'utf8')
    assert.ok(saved.includes(question)&&saved.includes('stores electric charge')&&saved.includes('Check my lab results.'))
    const sources=Array.from(saved.matchAll(/\]\(#(dogear=[^)]+)\)/g),m=>new URLSearchParams(m[1]))
    assert.equal(sources.length,1)
    const [source]=sources
    assert.equal(source.get('dogear'),material.item)
    assert.equal(source.get('path'),material.path)
    assert.equal(source.get('at'),first.excerpts[0].location)
    await tab.click()

    await input.fill('Give me an example.')
    await button('Send message').click()
    await chat.getByText(/camera flash/).waitFor()
    const [,,second]=await calls()
    assert.equal(second.history.length,1)
    assert.equal(second.history[0].question,question)
    assert.match(second.history[0].answer,/stores electric charge/)
    assert.deepEqual(second.excerpts,first.excerpts)
    await shot('answer')

    await page.setViewportSize({width:390,height:820})
    await toggle.click()
    await chat.waitFor({state:'hidden'})
    await toggle.click()
    await chat.getByText(/camera flash/).waitFor()
    await shot('mobile')
    assert.ok(await chat.evaluate(e=>e.scrollWidth<=e.clientWidth))
    await button('New chat').click()
    assert.ok(await chat.getByText(/camera flash/).isHidden())
    await button('Quiz me').click()
    assert.match(await input.inputValue(),/one question at a time/)
    await scope.selectOption({label:'No materials'})
    assert.equal(await input.inputValue(),'')
    await input.fill(question)
    await input.press('Enter')
    await chat.getByText(/practice problem/).waitFor()
    const requests=await calls()
    assert.equal(requests.length,4)
    assert.deepEqual(requests[3].history,[])
    assert.deepEqual(requests[3].excerpts,[])
    await scope.selectOption({label:fileLabel})
    assert.match(await input.inputValue(),/one question at a time/)
    await input.fill('Simulate an error')
    await input.press('Enter')
    await chat.getByText(/Codex couldn't answer/).waitFor()
    assert.equal(await input.inputValue(),'Simulate an error')
    assert.doesNotMatch(await chat.textContent(),/private CLI diagnostic/)
    assert.ok(await button('Send message').isEnabled())
    await page.locator('#inspector').click()
    assert.equal(await toggle.getAttribute('aria-expanded'),'false')
    assert.equal(await page.locator('#inspector').getAttribute('aria-expanded'),'true')

    await page.setViewportSize({width:1440,height:900})
    await toggle.click()
    await scope.selectOption({label:fileLabel})
    await input.fill('')
    const practice=chat.locator('.chat-practice')
    await practice.locator('summary').click()
    await practice.getByLabel('Practice topic').fill('Simulate an error')
    await button('Start quiz').click()
    await button('Start quiz').waitFor()
    await chat.getByText(/Codex couldn't answer/).waitFor()
    assert.equal(await input.inputValue(),'')
    assert.equal(await practice.getByLabel('Practice topic').inputValue(),'Simulate an error')
    await practice.getByLabel('Practice topic').fill('Capacitors')
    await button('Start quiz').click()
    const prompt=practice.getByText('Answer in chat to get feedback.')
    await prompt.waitFor()
    const quiz=(await calls()).at(-1)
    assert.match(quiz.question,/on Capacitors\./)
    assert.deepEqual(quiz.excerpts,first.excerpts)
    await input.fill('I am not sure.')
    await input.press('Enter')
    await button('Needs practice').waitFor()
    assert.deepEqual((await calls()).at(-1).excerpts,first.excerpts)
    await shot('practice')
    await button('Needs practice').click()
    await practice.getByText('Saved for review').waitFor()
    await page.reload()
    await page.locator('#tree .course-row').first().waitFor()
    await toggle.click()
    await scope.waitFor()
    await practice.getByText('Saved for review').waitFor()
    await shot('resumed')
    assert.equal(await scope.inputValue(),JSON.stringify(material))
    await button('End quiz').click()
    await button('Retry Capacitors').click()
    await prompt.waitFor()
    await input.fill('They store electric charge.')
    await input.press('Enter')
    await button('Got it').click()
    await button('Next question').waitFor()
    await button('End quiz').click()
    assert.equal(await button('Retry Capacitors').count(),0)

    // Starting over archives the thread. A reload must preserve the source and turns.
    await button('New chat').click()
    assert.equal(await chat.locator('.chat-question').count(),0)
    await input.fill('Another capacitor question')
    await input.press('Enter')
    await button('Save to notes').waitFor()
    assert.deepEqual((await calls()).at(-1).history,[])
    const beforeReload=(await calls()).length
    await page.reload()
    await page.locator('#tree .course-row').first().waitFor()
    await toggle.click()
    const historyButton=name=>page.locator('#dialog').getByRole('button',{name,exact:true})
    const archived=historyButton('Open chat · '+quiz.question)
    await button('Chat history').click()
    await shot('history')
    await page.getByLabel('Search chats').fill('They store electric charge.')
    assert.equal(await page.locator('.chat-record').count(),1)
    await archived.click()
    await chat.getByText('They store electric charge.',{exact:true}).waitFor()
    assert.deepEqual(JSON.parse(await scope.inputValue()),material)
    assert.equal((await calls()).length,beforeReload)
    await button('New chat').click()
    assert.equal(await chat.locator('.chat-question').count(),0)
    await button('Chat history').click()
    await historyButton('Delete chat · '+quiz.question).click()
    await historyButton('Delete chat').click()
    if(!await page.locator('#dialog').isVisible())await button('Chat history').click()
    await historyButton('Open chat · '+course.question).waitFor()
    assert.equal(await archived.count(),0)
    await page.reload()
    await page.locator('#tree .course-row').first().waitFor()
    await toggle.click()
    await button('Chat history').click()
    await historyButton('Open chat · '+course.question).waitFor()
    assert.equal(await archived.count(),0)
    await page.keyboard.press('Escape')
    await button('New chat').click()
    await writeFile(join(bin,'stream'),'')
    await input.fill('Test streaming')
    await input.press('Enter')
    await chat.locator('.chat-stream').filter({hasText:'First part…'}).waitFor()
    assert.ok(await button('Stop generating').isVisible())
    await writeFile(join(bin,'finish'),'')
    await chat.getByText('Complete answer.').waitFor()
    await input.fill('Stop early')
    await input.press('Enter')
    await chat.locator('.chat-stream:not(:empty)').waitFor()
    await button('Stop generating').click()
    await chat.getByText(/Stopped\. Edit/).waitFor()
    assert.equal(await input.inputValue(),'Stop early')
    assert.equal(await chat.locator('.chat-question').count(),1)
    assert.deepEqual(errors,[])
    console.log('Study chat, sources, saved notes, practice, mobile and chat history passed.')
} finally {
    await browser?.close()
    if(server&&server.exitCode===null) {
        const ended=once(server,'exit')
        server.kill('SIGINT')
        await ended
    }
    await rm(temp,{recursive:true,force:true})
}
