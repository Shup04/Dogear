// Run against a temporary library with invented course records.
import assert from 'node:assert/strict'
import {spawn,execFileSync} from 'node:child_process'
import {once} from 'node:events'
import {mkdtemp,readFile,rm} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {chromium} from 'playwright'

const temp=await mkdtemp(join(tmpdir(),'dogear-courses-'))
const root=join(temp,'Library')
let server,browser
try {
    execFileSync('python3',['-c',`
from pathlib import Path
from sys import argv
from dogear.moodle_merge import merge_snapshot
from dogear.workspace import init_workspace, edit_catalog
root=Path(argv[1])
init_workspace(root)
def sample(i, subject, section, title, semester, start, end):
    return {"id": i, "shortname": f"{subject}_1100_{section}_{start or '2000'}30",
            "name": f"{subject}1100_{section} - {title} ({semester})" if start else title,
            "reports":{"enrollment":{"start":f"{start}-09-01T00:00:00Z" if start else None,
                                     "end":f"{end}-12-31T00:00:00Z" if end else None}},
            "warnings":[], "items":[]}
courses=[sample(1,"PHYS","01","Orbital Mechanics","Fall 2020",2020,2020),
         sample(2,"PHYS","L01","Orbital Mechanics","Fall 2020",2020,2020),
         sample(3,"CHEM","01","Materials and Industrial Applications","Fall 2099",2099,2099),
         sample(4,"CENG","01","Algorithms","Fall 2021",2021,2098),
         sample(5,"ARTH","01","Study club","",None,None)]
with edit_catalog(root) as (data,_):
    merge_snapshot(data,{"site":"https://moodle.example.edu","user_id":7,"courses":courses,"warnings":[]})
init_workspace(root)
`,root])
    server=spawn('python3',['-m','dogear','--workspace',root,'web','--port','0','--no-open'],
        {stdio:['ignore','pipe','inherit']})
    const url=await new Promise((resolve,reject)=>{
        server.stdout.once('data',data=>resolve(String(data).match(/http:\/\/127\.0\.0\.1:\d+\//)[0]))
        server.once('exit',()=>reject(Error('Test server stopped')))
    })
    browser=await chromium.launch()
    const page=await browser.newPage({viewport:{width:1360,height:850}})
    page.setDefaultTimeout(5500)
    const errors=[]
    page.on('pageerror',e=>errors.push(e.message))
    const sections=page.locator('#tree .course-section')
    const rows=page.locator('#tree .course-row')
    const labels=page.locator('#tree .course-name')
    const order=page.getByLabel('Sort courses',{exact:true})
    const dialog=page.locator('dialog[open]')
    const focused=target=>target.evaluate(el=>el===document.activeElement)
    const shot=async name=>{
        if(process.env.DOGEAR_CAPTURE)await page.screenshot({path:join(process.env.DOGEAR_CAPTURE,name+'.png')})
    }
    await page.goto(url)
    await rows.first().waitFor()
    assert.deepEqual(await sections.locator('span:first-of-type').allTextContents(),['Current','Upcoming','Past','Undated'])
    assert.equal(await labels.first().textContent(),'Algorithms')
    assert.equal(await labels.last().textContent(),'Study club')
    const past=page.getByRole('button',{name:'Past courses',exact:true})
    await past.press('ArrowLeft')
    assert.equal(await labels.count(),3)
    await past.press('ArrowRight')
    assert.equal(await labels.count(),5)
    await shot('courses')
    await order.selectOption('code')
    assert.equal(await labels.first().textContent(),'Study club')
    await order.selectOption('name')
    assert.equal(await labels.first().textContent(),'Algorithms')
    const menu=rows.first().locator('.row-menu')
    await menu.press('Enter')
    await page.keyboard.press('Tab')
    assert.ok(await page.locator('#popup').isHidden())
    assert.ok(await focused(rows.nth(1).locator('button').first()))
    await menu.press('Enter')
    await page.keyboard.press('Shift+Tab')
    assert.ok(await focused(rows.first().locator('button').first()))
    const lab=rows.filter({hasText:'L01'})
    await lab.locator('.row-menu').click()
    await page.getByRole('menuitem',{name:'Edit course',exact:true}).click()
    await dialog.getByLabel('Display name').fill('Weekly mechanics lab')
    await dialog.getByLabel('Period').selectOption('current')
    await shot('course-edit')
    await dialog.getByRole('button',{name:'Save changes'}).click()
    await lab.getByText('Weekly mechanics lab').waitFor()
    assert.ok(await focused(lab.locator('.row-menu')))
    await page.reload()
    await lab.getByText('Weekly mechanics lab').waitFor()
    assert.equal(await order.inputValue(),'name')
    await order.selectOption('period')
    assert.equal(await page.locator('#tree [data-period="current"] .count').textContent(),'2')
    const catalog=JSON.parse(await readFile(join(root,'.dogear.json'),'utf8'))
    assert.equal(catalog.courses[1].path,'Moodle/PHYS_1100_L01_202030')
    assert.equal(catalog.courses[1].alias,'Weekly mechanics lab')
    await lab.locator('button').first().press('F2')
    await dialog.getByRole('button',{name:'Use automatic settings'}).click()
    await dialog.getByRole('button',{name:'Save changes'}).click()
    await lab.getByText('Orbital Mechanics').waitFor()
    assert.ok(await focused(lab.locator('button').first()))
    await order.selectOption('term')
    await page.locator('#tree [data-path="Moodle"]').waitFor()
    await order.selectOption('period')
    await page.setViewportSize({width:390,height:820})
    await page.locator('#explore').click()
    await rows.first().waitFor()
    await menu.press('Enter')
    await page.keyboard.press('ArrowDown')
    await page.keyboard.press('Escape')
    assert.ok(await page.locator('#popup').isHidden())
    assert.ok(await page.locator('#explorer').isVisible())
    assert.ok(await focused(menu))
    await shot('mobile-courses')
    assert.ok(await page.locator('#tree').evaluate(e=>e.scrollWidth<=e.clientWidth))
    assert.equal(await rows.count(),5)
    assert.deepEqual(errors,[])
    console.log('Course names, schedules, sorting, keyboard controls, reset and mobile layout passed.')
} finally {
    await browser?.close()
    if(server&&server.exitCode===null) {
        const ended=once(server,'exit')
        server.kill('SIGINT')
        await ended
    }
    await rm(temp,{recursive:true,force:true})
}
