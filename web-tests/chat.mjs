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
assert "exec" in sys.argv
data = json.load(sys.stdin)
with Path(__file__).with_name("calls").open("a") as output:
    print(json.dumps(data), file=output)
if data["question"] == "Simulate an error":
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
    assert.deepEqual(errors,[])
    console.log('Study chat, source links, follow-ups, mobile and fresh conversations passed.')
} finally {
    await browser?.close()
    if(server&&server.exitCode===null) {
        const ended=once(server,'exit')
        server.kill('SIGINT')
        await ended
    }
    await rm(temp,{recursive:true,force:true})
}
