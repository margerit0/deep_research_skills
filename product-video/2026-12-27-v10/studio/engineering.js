// Ninety second insert. Measured test counters, redrawn for legibility.
let proof,tracks
window.ready=Promise.all([window.ready,fetch('evidence.json').then(r=>r.json()),fetch('engineering.json').then(r=>r.json())]).then(([_,p,rows])=>{
 proof=p;tracks=rows.flatMap(([s,b,cues])=>cues.map(([a,b,l])=>[s+a,s+b,l]))
})
function section(t,title,code,dark=false){
 sky(t,dark,1530,340,.78);brand(dark,'工程验证','隔离测试  /  模型和搜索使用固定响应')
 over(code,136,176,dark)
 rise(title,t-.02,128,281,73,dark?white:ink)
}
function field(col,s,x,y,w=280){
 rect(x,y-33,w,68,16,col+'18',col+'77',2)
 txt(s,x+w/2,y,31,col,650,'center',mono)
}
function chapter(t){
 sky(t,true,1460,450);brand(true,'工程验证','隔离测试  /  模型和搜索使用固定响应')
 planet(1491,500,192,t,true)
 over('FAULT INJECTION',141,251,true)
 rise('研究进行到一半，',t,133,403,91,white)
 rise('后端重启了。',t-.38,133,554,105,'#91d2ff')
 rise('两次中断，两种恢复方式',t-4.49,146,750,43,white,475)
}
function sample(t){
 section(t,'并行委派前，先记录任务身份。','SETUP   /   CPYTHON')
 const progress=out(t,.16,1.6)
 const root=345
 orb(root,626,97,216);txt('委派',root,620,47,white,630,'center')
 for(let i=0;i<2;i++){
 const v=i?763:502,k=out(t,.38+i*.32,1.78+i*.32)
 path(Array.from({length:76},(_,p)=>{let q=p/75*k;return [444+358*q,626+(v-626)*q*q*(3-2*q)]}),null,blue,3)
 dot(444+358*k,626+(v-626)*k*k*(3-2*k),7,blue)
 draw(e(t,.66+i*.32,1.22+i*.32),()=>{
 panel(800,v-97,930,198,25)
 orb(894,v,45,i?178:218);txt(i?'B':'A',894,v,38,white,640,'center',mono)
 txt(i?'确认内部试点版本':'查阅技术文档',982,v-32,43,ink,670)
 txt(i?'等待用户指定版本，再查官方说明。':'核对扩展模块触发 GIL 的条件。',982,v+40,29,gray,490)
 })
 }
 draw(e(t,3.75,4.32),()=>txt('task_id',345,795,32,blue,600,'center',mono))
 draw(e(t,4.3,5),()=>txt('任务身份随委派保存',345,858,28,gray,480,'center'))
}
function fault(t,second){
 const current=second?proof.answer:proof.crash
 let change=e(t,4.43,5.19)
 section(t,second?'等 B 提问后，再重启。':'在 B 执行时，重启后端。',second?'TEST   /   02':'TEST   /   01')
 const step=second?current.states[change>.5?1:0]:(change>.5?current.after:current.before)
 panel(121,386,1678,496)
 txt('任务记录',196,451,31,gray,560)
 txt(change>.5?'重启后':'重启前',789,451,31,gray,560)
 draw(1-e(t,3.16,3.57)+e(t,4.8,5.36),()=>{dot(1528,450,10,teal);txt('服务在线',1560,450,32,teal,640)})
 draw(e(t,3.16,3.57)*(1-e(t,4.8,5.36)),()=>{dot(1528,450,10,'#ed994a');txt('服务停止',1560,450,32,amber,640)})
 for(const i of [0,1]){
 const v=596+i*180,col=!i?teal:second||change>.5?amber:blue
 line(191,v-82,1730,v-82,'#cfddf1',1.6)
 txt(i?'B    试点版本':'A    技术文档',193,v,44,ink,650)
 draw(1-.92*sin(change*PI),()=>field(col,step[i],779,v,357))
 const msg=!i?'结论和原文已保存':second?'等待用户补答':change>.5?'回执未知，暂停派发':'已派发，等待回执'
 draw(e(t,.37+.35*i,1.26+.35*i),()=>txt(msg,1224,v,34,col,550))
 }
 const x=160+1600*norm(t,0,9)
 line(160,910,x,910,blue,3);dot(x,910,6,blue)
}
function policy(t){
 section(t,'已发出，不等于已失败。','RECOVERY POLICY',true)
 const rows=[['completed','已完成','复用结果','#83f7dc'],['pending','尚未派发','继续派发','#9fd8ff'],['receipt_unknown','已派发，回执未知','跳过这项任务','#ffd08d']]
 rows.forEach(([status,cn,action,col],i)=>{
 let u=t-i*1.45,v=476+i*160
 draw(e(u,0,.49),()=>{
 txt(status,146,v,42,col,610,'left',mono)
 txt(cn,654,v,39,white,510)
 const w=out(u,.43,1.45);line(1080,v,1080+w*218,v,col,2)
 dot(1080+w*218,v,7,col)
 rise(action,u-.86,1374,v,42,col)
 })
 })
}
function chart(t,second){
 let counts=(second?proof.answer:proof.crash).counts
 section(t,second?'回答只送回 B，A 沿用原结果。':'跳过 B，交付已有的研究结果。',second?'RESULT   /   02':'RESULT   /   01')
 panel(120,380,1680,501)
 const labels=second?['累计调用次数','重启前','重启后','补答后']:['累计调用次数','重启前','重启后','恢复后']
 const cols=[206,822,1193,1549]
 labels.forEach((l,i)=>txt(l,cols[i],453,33,gray,610,i?'center':'left'))
 const keys=second?['worker-B','search-B','worker-A','search-A']:['worker-A','worker-B','search-A','search-B']
 keys.forEach((id,i)=>{
 let v=555+i*92
 line(196,v-49,1724,v-49,'#ccdcef',1.5)
 txt(id,208,v,38,ink,600,'left',mono)
 counts.forEach((round,j)=>{
 let added=round[id]!==counts[0][id],x=cols[j+1],u=t-j*.74-i*.13
 draw(e(u,0,.47),()=>{
 if(added)rect(x-93,v-38,186,76,17,'#d2f2e9')
 txt(String(round[id]),x,v,50,added?teal:blue,650,'center','Arial')
 })
 })
 })
 draw(second?0:e(t,4.4,4.93),()=>{
 rect(114,930,1692,95,23,'#0d2655')
 const s=second?'B 的搜索从 0 次增至 1 次，A 的搜索仍为 1 次。':'research_status = '+proof.crash.result+'     /     A 的结论保留，B 的结论缺失。'
 txt(s,960,974,34,white,530,'center')
 })
}
function attribution(t){
 section(t,'同一个版本号，两种不同的来源。','PROVENANCE')
 ;[['01','内部试点选用 CPython 3.14','用户补答','task_id  +  turn_id'],['02','3.14 自由线程构建受支持，仍可选','网页原文','PEP 779  /  摘录位置']].forEach(([n,s,kind,ref],i)=>{
 const x=i?992:117,col=i?blue:teal,u=t-i*.57
 draw(e(u,0,.73),()=>{
 panel(x,422,808,408)
 txt(n,x+47,493,29,col,600,'left',mono)
 line(x+50,541,x+754,541,'#ccdcef',2)
 rise(s,u-.25,x+50,620,41,ink,650)
 draw(e(t,3.43+i*.46,4.18+i*.46),()=>{
 field(col,kind,x+49,742,201)
 txt(ref,x+285,744,30,gray,480)
 })
 })
 })
 draw(e(t,5.3,6),()=>txt('不能把团队内部选择归因给网页。',960,918,35,ink,620,'center'))
}
function reviews(t){
 section(t,'初稿被拒绝，修订后重新核验。','CLAIM REVIEW',true)
 ;['初稿','修订稿'].forEach((s,i)=>{
 const u=t-i*4.12,v=496+i*232
 draw(e(u,.08,.7),()=>{
 const ok=proof.answer.reviews[i],col=ok?'#80f6d4':'#ffd298'
 txt(s,148,v,49,white,670)
 txt('passed = '+String(ok),457,v,42,col,650,'left',mono)
 line(904,v-62,904,v+69,'#90bdfc66',2)
 txt(i?'公开事实关联原文':'混合归因，摘录缺少条件',993,v-31,42,col,580)
 txt(i?'用户补答单独标注':'保留审核意见，交回修订',995,v+45,32,'#cce0ff',490)
 })
 })
}
function recheck(t){
 section(t,'补充证据后，修订稿仍要过审。','TEST   /   03 + 04')
 const cases=proof.supplement
 ;[['after-write-restart','写完修订稿后重启','审核通过，发布成稿'],['rejected','修订稿未通过审核','保留草稿，不发布']].forEach(([id,what,then],i)=>{
 let x=124+i*867,u=t-i*1.43,col=i?amber:teal
 draw(e(u,0,.52),()=>{
 panel(x,411,795,441)
 txt(what,x+56,501,44,ink,660)
 txt('读取补充来源 '+cases[id]['supplement-read']+' 次，修订 '+cases[id]['supplement-revision']+' 次',x+56,601,34,gray,480)
 line(x+56,684,x+734,684,'#c1d5ed',2)
 rise(then,u-1.56,x+56,764,47,col)
 })
 })
}
const shots=[chapter,sample,t=>fault(t,false),policy,t=>chart(t,false),t=>fault(t,true),t=>chart(t,true),attribution,reviews,recheck]
window.drawFrame=t=>{
 let i=floor(t/9),u=t%9
 c.resetTransform();c.globalAlpha=1;c.lineCap='round'
 shots[i](u)
 const s=tracks.find(([a,b])=>t>=a&&t<b+.05)
 if(s)caption(s[2],[0,3,8].includes(i))
 return canvas.toDataURL('image/jpeg',.965).split(',')[1]
}
