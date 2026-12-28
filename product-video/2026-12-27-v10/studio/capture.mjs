import {createServer} from '../../../frontend/node_modules/vite/dist/node/index.js'
import {chromium} from '../../../frontend/node_modules/playwright/index.mjs'
import {fileURLToPath} from 'node:url'
import path from 'node:path'
import fs from 'node:fs'
const dir=path.dirname(fileURLToPath(import.meta.url))
process.chdir(dir)
const modules=path.resolve('../../../frontend/node_modules')
const server=await createServer({root:dir,configFile:false,envDir:false,cacheDir:'../cache/vite',
  resolve:{alias:[{find:/^(react|react-dom)(\/.*)?$/,replacement:modules.replaceAll('\\','/')+'/$1$2'}]},
  server:{host:'127.0.0.1',port:5288,fs:{allow:[dir,path.resolve('../../../frontend')]}}})
await server.listen()
const b=await chromium.launch({channel:'chrome',headless:true})
try{
 const p=await b.newPage({viewport:{width:1680,height:1050},deviceScaleFactor:2,reducedMotion:'reduce'})
 p.on('pageerror',e=>console.error(e.stack.slice(0,1200)))
 p.on('console',m=>{if(m.type()==='error')console.error(m.text().slice(0,350))})
 await p.goto(server.resolvedUrls.local[0]+'app.html',{waitUntil:'networkidle'})
 const shots={input:'.cw-composer',scope2:'.scope-card',scope:'.scope-card',graph:'.cw-graph-panel',inspect:'.cw-graph-panel',wait:'.cw-task-list',inbox:'dialog[open]',answered:'dialog[open]',resume:'.cw-task-list',done:'.cw-task-list',supp:'.cw-connection-alert',suppUrl:'.cw-connection-alert',report:'.cw-report-head'}
 for(const [s,sel] of Object.entries(shots)){
   if(process.argv[2]&&!process.argv.slice(2).includes(s))continue
   await p.evaluate(x=>window.showShot(x),s)
   const panel=p.locator(sel).first()
   await panel.waitFor({timeout:3200})
   if(s==='answered')await p.locator('dialog textarea').fill('按每月 100 万次调用测算。')
   if(s==='suppUrl')await p.locator('.cw-report-evidence-form input').fill('https://yunlan.example/enterprise')
   if(s==='graph')await p.screenshot({path:'media/graphFull.png'})
   if(s==='supp')continue
   const pick=s==='report'?p.locator('.cw-agent-content').first():panel
   await pick.scrollIntoViewIfNeeded()
   const box=await pick.boundingBox()
   console.log(s,[box.x,box.y,box.width,box.height].map(Math.round).join(' '))
   await pick.screenshot({path:'media/'+s+'.png',animations:'disabled'})
 }
}finally{await b.close();await server.close()}
