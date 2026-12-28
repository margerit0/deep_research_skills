import {chromium} from '../../../frontend/node_modules/playwright/index.mjs'
import {fileURLToPath,pathToFileURL} from 'node:url'
import fs from 'node:fs'
import path from 'node:path'
import {spawn} from 'node:child_process'
import {once} from 'node:events'
process.chdir(path.dirname(fileURLToPath(import.meta.url)))
fs.mkdirSync('../cache',{recursive:true})
const sheet=[1.7,5.98,8.6,12.5,16.6,21.5,26.2,29.1,31.65,36.6,40,46.8,50.7,52.9,59.4,65.8,68,72.4,77,83.7,88.6]
const preview=!process.argv.includes('--render'),tech=process.env.TECH==='1'
const fps=Number(process.env.FPS||60),N=Number(process.env.JOBS||5),start=Date.now()
const b=await chromium.launch({channel:'chrome',headless:true,args:['--allow-file-access-from-files','--disable-gpu','--disable-background-timer-throttling','--disable-backgrounding-occluded-windows']})
async function run(i){
 const p=await b.newPage({viewport:{width:1920,height:1080}})
 p.on('pageerror',e=>console.log(e.stack));p.on('console',m=>{if(m.type()==='error')console.error(m.text())})
 await p.goto(pathToFileURL(path.resolve('index.html')).href)
 await p.evaluate(()=>window.ready)
 if(tech){await p.addScriptTag({path:'engineering.js'});await p.evaluate(()=>window.ready)}
 const data=async t=>Buffer.from(await p.evaluate(s=>window.drawFrame(s),t),'base64')
 if(preview){
 if(process.argv.includes('--cover')){
  const image=await p.evaluate(()=>{
   paint(8.83,false)
   brand(true,'Deep Research Agent','')
   return canvas.toDataURL('image/png').split(',')[1]
  })
  fs.writeFileSync('../final/cover.png',Buffer.from(image,'base64'))
  return
 }
 const list=process.argv.length>2?process.argv.slice(2).map(Number):sheet
 for(let j=0;j<list.length;j++)fs.writeFileSync('../cache/thumb-'+String(j).padStart(2,'0')+'.jpg',await data(list[j]))
 return
 }
 const file='../cache/'+(tech?'tech-':'')+'part'+i+'.mp4'
 const processVideo=spawn('ffmpeg',['-v','error','-y','-f','image2pipe','-framerate',String(fps),'-vcodec','mjpeg','-threads','2','-i','pipe:0','-an','-vf','scale=in_range=full:out_range=tv:in_color_matrix=bt601:out_color_matrix=bt709,format=yuv420p','-c:v','libx264','-threads','4','-crf','13','-preset','veryfast','-g',String(2*fps),'-color_primaries','bt709','-colorspace','bt709','-color_trc','bt709',file],{stdio:['pipe','ignore','inherit'],windowsHide:true})
 const end=once(processVideo,'close')
 const n=90*fps,lo=Math.floor(n*i/N),hi=Math.floor(n*(i+1)/N)
 for(let j=lo;j<hi;j++){
  if(!processVideo.stdin.write(await data(j/fps)))await once(processVideo.stdin,'drain')
  if((j-lo)%240===0)console.log('shot',i,'frame',j,'/',hi,Math.round((Date.now()-start)/1000)+'s')
 }
 processVideo.stdin.end()
 if((await end)[0]!==0)throw Error('encoding failed')
 await p.close()
}
try{
 if(preview)await run(0)
 else{
 await Promise.all(Array.from({length:N},(_,i)=>run(i)))
 const stem=tech?'tech-':''
 fs.writeFileSync('../cache/'+stem+'parts.txt',Array.from({length:N},(_,i)=>"file '"+stem+"part"+i+".mp4'").join('\n'))
 }
}finally{await b.close()}
console.log('seconds',(Date.now()-start)/1000)
