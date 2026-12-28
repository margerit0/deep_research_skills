import {chromium} from '../../../frontend/node_modules/playwright/index.mjs'
import assert from 'node:assert/strict'
const b=await chromium.launch({channel:'chrome',headless:true})
try{
 const p=await b.newPage({viewport:{width:1420,height:932}})
 const errors=[]
 p.on('pageerror',e=>errors.push(e.message))
 await p.goto(new URL('../final/index.html',import.meta.url).href)
 for(const [i,d] of [[0,90],[1,180],[2,30]]){
  await p.locator('#versions button').nth(i).click()
  await p.waitForFunction(n=>{const v=document.querySelector('video');return Math.abs(v.duration-n)<.03&&v.currentTime>.08&&!v.paused&&v.videoWidth===1920},d,{timeout:12000})
  const chapters=p.locator('#chapters button')
  const n=await chapters.count()
  for(let j=0;j<n;j++){
    await chapters.nth(j).click()
    await p.waitForFunction(k=>{const v=document.querySelector('video')
      return !v.seeking&&v.readyState>=2&&document.querySelectorAll('#chapters button')[k].getAttribute('aria-pressed')==='true'
    },j,{timeout:3500})
  }
  console.log('OK',d+'s',n+' chapters')
 }
 await p.setViewportSize({width:390,height:845})
 assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
 assert.deepEqual(errors,[])
 console.log('OK narrow screen, no JS errors')
}finally{await b.close()}
