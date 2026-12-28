// 1920 × 1080 • deterministic film compositor, local assets only
const W=1920,H=1080,TAU=Math.PI*2,ink='#0a1e40',blue='#1259e4',teal='#008872',amber='#ac530a',white='#fff',gray='#4b607e'
const {cos,sin,pow,PI,sqrt,abs,max,min,floor}=Math
const canvas=document.querySelector('canvas'), c=canvas.getContext('2d',{alpha:false,willReadFrequently:true})
const A={},font='"Noto Sans SC","Microsoft YaHei",sans-serif',mono='"Consolas",monospace'
const clamp=x=>max(0,min(1,x)), lerp=(a,b,n)=>a+(b-a)*n, norm=(t,a,b)=>clamp((t-a)/(b-a))
const e=(t,a,b)=>{let x=norm(t,a,b);return x*x*(3-2*x)}
const out=(t,a,b)=>1-pow(1-norm(t,a,b),4)
const step=(t,a,b)=>{let x=norm(t,a,b);return x<.5?8*x**4:1-8*(1-x)**4}
const draw=(a,fn)=>{if(a<=0)return;c.save();c.globalAlpha*=clamp(a);fn();c.restore()}
function txt(s,x,y,size,color=ink,weight=600,align='left',family=font,spacing=0){
 c.font=weight+' '+size+'px '+family;c.fillStyle=color;c.textAlign=align;c.textBaseline='middle';c.letterSpacing=spacing+'px';c.fillText(s,x,y);return c.measureText(s).width
}
function path(points,fill,stroke,lw=1){
 c.beginPath();for(const p of points)c[p.length===6?'bezierCurveTo':p.length===4?'quadraticCurveTo':p===points[0]?'moveTo':'lineTo'](...p)
 if(fill){c.fillStyle=fill;c.fill()}if(stroke){c.lineWidth=lw;c.strokeStyle=stroke;c.stroke()}
}
function rect(x,y,w,h,r,fill,stroke,lw=1){
 if(w<=0||h<=0)return;c.beginPath();c.roundRect(x,y,w,h,r)
 if(fill){c.fillStyle=fill;c.fill()}if(stroke){c.strokeStyle=stroke;c.lineWidth=lw;c.stroke()}
}
function line(x,y,u,v,color,width=1){path([[x,y],[u,v]],null,color,width)}
function dot(x,y,r,col,stroke,lw=1){c.beginPath();c.arc(x,y,max(0,r),0,TAU);if(col){c.fillStyle=col;c.fill()}if(stroke){c.strokeStyle=stroke;c.lineWidth=lw;c.stroke()}}
function grad(g,colors){colors.forEach((v,i)=>g.addColorStop(i/(colors.length-1),v));return g}
const radial=(x,y,r,...colors)=>grad(c.createRadialGradient(x,y,0,x,y,r),colors)
const linear=(x,y,u,v,...colors)=>grad(c.createLinearGradient(x,y,u,v),colors)
function star(x,y,s,col,turn=0){
 draw(1,()=>{c.translate(x,y);c.rotate(turn);c.scale(s,s)
 path([[0,-1],[.105,-.17,.18,-.11,1,0],[.18,.11,.105,.17,0,1],[-.105,.17,-.18,.11,-1,0],[-.18,-.11,-.105,-.17,0,-1]],col)})
}
function panel(x,y,w,h,r=26,fill=white){
 c.save();c.shadowColor='rgba(25,63,131,.16)';c.shadowBlur=62;c.shadowOffsetY=25;rect(x,y,w,h,r,fill);c.restore()
 rect(x,y,w,h,r,null,'#ffffffc0',2)
}
function clip(x,y,w,h,r,f){c.save();rect(x,y,w,h,r);c.clip();f();c.restore()}
function img(k,x,y,w,h=null,round=24,sh=true,top=0,cropHeight=1){
 const pic=A[k];h=h||w*pic.height/pic.width*cropHeight
 if(sh)panel(x,y,w,h,round)
 clip(x,y,w,h,round,()=>c.drawImage(pic,0,pic.height*top,pic.width,pic.height*cropHeight,x,y,w,h));return h
}
function place(x,y,scale,fn){c.save();c.translate(x,y);c.scale(scale,scale);fn();c.restore()}
const stars=Array.from({length:210},(_,i)=>[W*((.61603398875*i)%1),H*((i*.23865136)%1),.35+(i*1.71)%1.64])
const cache=new Map()
function background(dark=false){
 if(!cache.has(dark)){
 const el=document.createElement('canvas');el.width=W;el.height=H;let b=el.getContext('2d')
 let g=b.createLinearGradient(100,0,1380,1290)
 if(dark){g.addColorStop(0,'#041025');g.addColorStop(.55,'#071c44');g.addColorStop(1,'#0c3074')}
 else {g.addColorStop(0,'#f9fcff');g.addColorStop(.52,'#ebf3ff');g.addColorStop(1,'#d2e3ff')}
 b.fillStyle=g;b.fillRect(0,0,W,H)
 for(let [x,y,r,col] of (dark?[[1660,750,920,'#1457ec69'],[400,1120,750,'#193eff45']]:[[1420,350,675,'#ffffffea'],[210,870,620,'#c1d7ff99']])){
 const halo=b.createRadialGradient(x,y,0,x,y,r);halo.addColorStop(0,col);halo.addColorStop(1,col.slice(0,7)+'00');b.fillStyle=halo;b.fillRect(0,0,W,H)}
 for(let x=0;x<W;x+=42)for(let y=0;y<H;y+=42){b.fillStyle=dark?'#c4dfff0e':'#02399412';b.fillRect(x,y,1.6,1.6)}
 cache.set(dark,el)
 }
 c.drawImage(cache.get(dark),0,0)
}
function sky(t,dark=false,x=1500,y=490,strength=1){
 background(dark)
 draw(strength,()=>{
 for(let i=0;i<6;i++){c.beginPath();c.ellipse(x,y,380+114*i,310+72*i,-.48+t*.015,0,TAU)
 c.strokeStyle=dark?'#a5c9ff1c':'#447be51a';c.lineWidth=1.35;c.stroke()
 let a=t*(.09+i*.012)+i*2.51,b=-.48+t*.015,X=(380+114*i)*cos(a),Y=(310+72*i)*sin(a)
 dot(x+X*cos(b)-Y*sin(b),y+Y*cos(b)+X*sin(b),i%2?3:6,dark?'#b8daff80':'#5b91eb60')}
 stars.forEach(([x,y,r],i)=>{if(dark||i%3===0){let u=(x+8*t*r)%W;let v=y+8*cos(t*.32+i);let size=(1+sin(i*41+t*.96)*.46)*r
 if(i%19===0)star(u,v,size*5,dark?'#b8dbff':'#86aff3')
 else dot(u,v,size,dark?'#d5ebff89':'#528bec42')}})
 })
}
// A rotating Fibonacci sphere with depth-sorted orbits and three satellites.
const globe=Array.from({length:1150},(_,i)=>{let z=1-2*(i+.5)/1150,a=i*2.399963,r=sqrt(1-z*z);return [r*cos(a),r*sin(a),z]})
function orb(x,y,r,h=216){
 const g=c.createRadialGradient(x-r*.38,y-r*.47,1,x+r*.08,y+r*.06,1.13*r)
 ;[[0,92],[.18,72],[.51,51],[.78,35],[.89,27],[1,66]].forEach(([p,l])=>g.addColorStop(p,'hsl('+h+' 90% '+l+'%)'))
 dot(x,y,r,g,'#d8f6ff99',1.5)
 c.beginPath();c.ellipse(x-r*.24,y-r*.55,r*.36,r*.16,-.42,0,TAU);c.fillStyle=linear(x,y-r,x,y-r*.27,'#ffffffba','#ffffff02');c.fill()
}
function planet(x,y,r,t,dark=true){
 place(x,y,r/225,()=>{
 const hue=dark?'#7db6ff':'#1b56dc'
 dot(0,0,430,radial(0,0,430,dark?'#1468ffb3':'#699fff91',dark?'#0b5dff4f':'#78acff52','#3c86ff00'))
 const sat=[]
 for(let i=0;i<3;i++){
 let a=i*PI/3+t*.098-.5,tilt=.25+.18*sin(i+t*.4),theta=t*(.52-.08*i)+i*2.45
 let m=342+30*i,n=m*tilt
 let X=m*cos(theta),Y=n*sin(theta)
 sat.push([X*cos(a)-Y*sin(a),Y*cos(a)+X*sin(a),sin(theta),i,a,m,n])}
 function pass(front){for(const [x,y,z,i,a,m,n] of sat){c.beginPath();c.ellipse(0,0,m,n,a,front?0:PI,front?PI:TAU);c.strokeStyle=front?(dark?'#99ccffb3':'#1e64ecaa'):hue+'5e';c.lineWidth=front?2.1:1.5;c.stroke()
 if((z>=0)===front){const size=(14+4*i)*(1+z*.39)
 dot(x,y,size*2.9,radial(x,y,size*2.9,'#9fd6ff99','#0066f000'));orb(x,y,size,[217,177,233][i]);star(x-size*.35,y-size*.65,size*.6,white)}}}
 pass(false)
 dot(0,0,225,radial(-50,-60,310,dark?'#183987':'#e7f4ff',dark?'#11295d':'#e7f4ff',dark?'#073aaa':'#8ebdff',dark?'#6abbff':'#fff'),dark?'#9dc6ff':'#83aefa',1.5)
 const a=t*.27,b=.41*sin(.32*t),p=sin(a),q=cos(a),u=cos(b),v=sin(b)
 for(const [x,y,z] of globe){let X=q*x+p*z,Z=q*z-p*x,Y=y*u+Z*v;Z=Z*u-y*v
 if(Z>0)dot(X*224,Y*224,.85+Z*1.2,dark?'#b9e6ffa3':'#155edd89')}
 for(let i=0;i<5;i++){c.beginPath();c.ellipse(0,0,225,225*abs(sin(i*.661+t*.2)),b+.4,0,TAU);c.strokeStyle=dark?'#b8dbff48':'#206ee936';c.lineWidth=1.1;c.stroke()}
 dot(0,0,119,radial(0,0,119,dark?'#062567':'#1c58da',dark?'#0b3ab8':'#2e7ef4','#4289ff00'))
 star(0,0,113,white,t*.12);star(0,0,66,'#defbff',t*.12+PI/4)
 pass(true)
 })
}
function brand(dark,label,foot='模拟案例  /  流程已压缩'){
 const col=dark?white:ink;star(93,68,25,dark?'#a1daff':blue);star(111,51,7,dark?white:blue)
 txt('星图工作台',138,68,29,col,700);line(319,55,319,82,dark?'#c3dbff66':'#7685a0a0',2)
 txt(label,350,69,24,dark?'#c0d9ff':gray,500)
 txt(foot,1840,69,22,dark?'#bfd4f2':gray,500,'right')
}
function over(s,x,y,dark=false){line(x,y,x+53,y,dark?'#7bd3ff':blue,4);txt(s,x+76,y,26,dark?'#a8deff':blue,600,'left',mono,2.8)}
function rise(s,t,x,y,sz,col=ink,weight=720,align='left',family=font){
 let f=out(t,0,.78);draw(e(t,0,.4),()=>txt(s,x,y+44*(1-f),sz,col,weight,align,family))
}
function cursor(x,y,t,col=blue){
 draw(e(t,-.68,-.38)*(1-e(t,.19,.56)),()=>{
 let p=e(t,0,.55)
 if(t>0)draw(1-p,()=>dot(x,y,18+49*p,null,col,5-3*p))
 place(x+100*(1-out(t,-.68,0)),y+65*(1-out(t,-.68,0)),1-.16*sin(norm(t,-.08,.17)*PI),()=>{
 c.shadowBlur=10;c.shadowColor='#112e6970';c.shadowOffsetY=4
 path([[0,0],[6,46],[17,34],[26,54],[36,49],[26,30],[43,28],[0,0]],'#071630',white,3.2)})})
}
function underline(x,y,w,t,col=blue){
 const k=out(t,0,.76);if(k>0)rect(x,y,w*k,5,2.5,col)
}
function revealInput(key,x,y,w,t,box,end){
 const [a,b,d,h]=box,z=w/A[key].width
 const f=norm(t,0,end),p=a+floor(d*f/22)*22
 draw(1-e(f,.96,1),()=>{
 rect(x+z*p,y+b*z,z*(a+d-p+8),h*z,2,'#fdfdfe')
 if(f>0&&f<.98)rect(x+p*z,y+b*z,3,h*z,1,blue)
 })
}
function caption(s,dark){
 c.font='500 35px '+font;c.letterSpacing='0.6px'
 let w=c.measureText(s).width+70
 rect((W-w)/2,958,w,78,21,dark?'#020b1acc':'#05152ee8',dark?'#a5ceff40':'#ffffff77',1.3)
 txt(s,960,995,35,white,500,'center',font,.6)
}
function claim(t,audit){
 sky(t,true,960,520,.9)
 brand(true,audit?'报告审核':'选型报告草稿','虚构产品  /  模拟案例')
 let open=audit?1:step(t,3.08,3.89),cue=audit?e(t,1.4,2.15):e(t,4.58,5.46)
 const z=(audit?1:1.09-.09*open)+.025*sin(t*.49)
 place(960,496+(1-open)*-17+(1-out(t,-.13,.65))*72,z,()=>{
 const height=340+open*285
 panel(-696,-height/2,1392,height,38,'#fbfdff')
 place(-618,-height/2,1,()=>{
 dot(11,81,10,audit?'#ffa537':blue)
 txt('云岚搜索接入评估',40,79,32,ink,650)
 txt('隐私条款    /    待核对',1230,80,27,gray,500,'right')
 line(0,135,1235,135,'#cad6e9',2)
 let p=audit?1:e(t,.87,1.77)
 rect(-6,190,286*p,108,12,'#ffe3bc')
 txt('团队版',5,239,85,'#9d4706',760)
 txt('支持零数据留存。',291,239,85,ink,690)
 const x=1018
 rect(x,187,110,72,16,open>.5?blue:'#def',blue,1.8)
 txt('[1]',x+55,222,39,open>.5?white:blue,660,'center',mono)
 draw(e(open,.63,1),()=>{
 line(0,344,1236,344,'#cbd8ed',2)
 rect(0,398,6,154,3,blue)
 txt('[1]   云岚搜索 · 数据政策',37,422,30,blue,600)
 rect(33,470,176*cue,72,9,'#d3e6ff')
 txt('企业版',42,502,52,blue,730)
 txt('接口可开启零数据留存。',220,502,52,ink,550)
 if(audit){draw(e(t,2.95,3.45),()=>{rect(927,455,305,86,17,'#ffecd3');txt('证据不足',1080,496,43,amber,680,'center')})}
 })
 if(!audit)cursor(x+75,238,t-3.17)
 })
 })
 if(audit){draw(e(t,3.38,3.9),()=>{star(774,886,15,'#ffcb86');txt('草稿已保留，暂不发布',970,885,33,'#ffdea7',600,'center')})}
}
function question(t){
 sky(t,true,1540,495)
 planet(1515+80*(1-out(t,0,1.1)),490,201,t+3)
 over('SOURCE CHECK',123,266,true)
 rise('这份报告，',t,113,421,117,white)
 rise('你敢用来选型吗？',t-.14,113,587,117,white)
 underline(120,700,460,t-.42,'#76d5ff')
}
function begin(t){
 sky(t,false,565,497)
 planet(481,495,204,t+3.02,false)
 over('DEEP RESEARCH AGENT',940,313)
 rise('星图工作台',t,928,476,133)
 rise('从一次团队选型开始',t-.32,942,640,49,gray,500)
}
function prompt(t){
 sky(t,false,1480,320,.7);brand(false,'新研究')
 over('RESEARCH BRIEF',179,240)
 rise('给团队选一款搜索服务',t,172,356,86)
 let w=1570+30*norm(t,0,5),x=(W-w)/2,y=500+45*(1-out(t,0,.7))
 img('input',x,y,w,null,35)
 revealInput('input',x,y,w,t-.45,[31,102,681,60],1.62)
 cursor(x+.97*w,y+w*.161,t-4.07)
}
function scope(t){
 sky(t,false,1570,250,.63);brand(false,'确认研究范围')
 let w=1310+54*norm(t,0,4.5),x=960-w/2,y=171+50*(1-out(t,0,.75))
 img(t<2.35?'scope2':'scope',x,y,w)
 let z=w/960
 ;[251,285,319].forEach((v,i)=>{let a=t-i*1.07-.4
 draw(e(a,-.13,.25)*(1-e(a,.65,1.35)),()=>rect(x+17*z,y+z*(v-17),247*z,33*z,8,'#1c70f317','#046bfa96',2.5))})
 cursor(x+34*z,y+319*z,t-2.35)
 cursor(x+w*.54,y+442*z,t-3.95)
}
function parallel(t){
 sky(t,true,474,514);brand(true,'并行研究')
 const w=out(t,0,1.2)
 planet(403,520,165*w,t+5)
 txt('研究协调器',408,867,38,white,630,'center')
 const rows=[['接入方式','开发者文档',248,212],['调用成本','接口计费规则',523,175],['数据留存','企业数据条款',798,241]]
 for(let i=0;i<3;i++){
 let [title,source,y,h]=rows[i],u=t-i*.37-.34,k=out(u,0,1.4),x=1168
 const px=a=>583+585*a,py=a=>520+(y-520)*a*a*(3-2*a)
 let points=Array.from({length:101},(_,j)=>[px(j*k/100),py(j*k/100)])
 path(points,null,'#91d8ff9c',2.4)
 for(let j=0;j<2;j++){
 let q=(max(0,u*.46-j*.49))%1
 if(!q||q>k)continue
 let a=px(q),b=py(q)
 dot(a,b,25,radial(a,b,25,'#6ddaffb8','#338aff00'));dot(a,b,5,white)
 }
 draw(e(u,.2,.66),()=>{
 const s=out(u,.25,1.26);orb(x,y,51*s,h)
 dot(x,y,65+10*s,null,'#aedcff77',1.6)
 txt('0'+(i+1),x,y,32,white,640,'center',mono)
 rise(title,u-.28,1302,y-24,56,white)
 rise(source,u-.55,1306,y+47,30,'#b6d4fc',450)
 })
 }
}
function graph(t){
 sky(t,false,1280,540,.63);brand(false,'运行图谱')
 let zoom=step(t,.88,2.24)
 let w=1510+zoom*1320,x=205-(zoom*1100),y=145-zoom*132
 draw(1-e(t,1,1.7),()=>img('graphFull',x,y,w,w*.487,23,true,0,.78))
 draw(e(t,1.04,1.72),()=>{
 let shift=step(t,4.07,4.98)
 let u=1-out(t,1,2.05),left=1055+u*312-55*shift,sy=139
 let bw=534+shift*91,top=shift*.546
 const height=758+18*shift
 img(shift>0?'inspect':'graph',left,sy,bw,height,25,true,top,height*350/(bw*960))
 draw(1-e(t,4,4.55),()=>{over('RUNTIME GRAPH',156,298);rise('谁在查什么？',t-1.48,149,449,97);rise('沿着节点看进度。',t-1.73,157,593,50,gray,480)
 cursor(left+bw*.79,sy+bw*.925,t-3.92)})
 draw(e(t,4.18,4.72),()=>{
 over('RESEARCHER   /   03',156,279)
 rise('数据留存',t-4.2,150,409,97)
 rise('加载产品对比方法',t-4.7,161,563,44,gray,510)
 rise('核对条款适用的版本',t-6,161,651,44,gray,510)
 const pos=594+111*e(t,6.57,7.16)
 draw(e(t,4.97,5.4)*(1-e(t,8.85,9.4)),()=>rect(left+28,pos,bw-56,103,17,'#0b72fa0b','#1972ed90',3))
 })
 })
}
function task(t,after=false){
 sky(t,false,1180,240,.66);brand(false,after?'任务续跑':'研究任务')
 const done=after&&t>=3.28
 over(after?'CHECKPOINT':'TASK STATUS',167,205)
 rise(after?'只继续成本测算':'只差一个数字。',t,159,321,88)
 const w=1578+35*norm(t,0,6),x=960-w/2,y=449+40*(1-out(t,0,.75))
 const h=img(after?done?'done':'resume':'wait',x,y,w)
 if(!after){
 draw(e(t,.5,1),()=>rect(x+12,y+h/3+1,w-24,h/3-5,16,'#ffac220d','#e59b3dd0',3))
 cursor(x+w*.925,y+h*.44,t-3.79)
 }else{
 let q=done?.333:.396
 ;[0,1].forEach(i=>draw(e(t,.55+i*.4,1.22+i*.4),()=>{
 const b=y+(i?1-q:0)*h
 rect(x+12,b+6,w-24,q*h-12,16,'#1ca86a0b','#0ba57d74',2.4)
 rect(952,b+q*h/2-30,182,60,30,'#d5f4ed');txt('已复用',1043,b+q*h/2-2,30,'#03795e',660,'center')}))
 if(!done)line(x+33,y+h*.58,x+33+380*e(t,0,3.25),y+h*.58,blue,5)
 }
}
function inbox(t){
 sky(t,false,1420,540,.9);brand(false,'任务收件箱')
 const w=963,x=812,y=233+64*(1-out(t,0,.72))
 over('TASK   /   02',124,275)
 rise('调用成本',t,119,394,90)
 draw(1-e(t,2.59,3.04),()=>rise('每月调用多少次？',t-.23,126,551,47,gray,500))
 draw(e(t,2.75,3.14),()=>{
 let n=floor(100*out(t,2.73,4.15));txt(n.toString(),115,568,132,blue,720,'left','Arial')
 if(n===100)rise('万次 / 月',t-3.7,378,579,46,blue,580)
 })
 img(t<2.69?'inbox':'answered',x,y,w)
 if(t>=2.69)revealInput('answered',x,y,w,t-2.7,[55,439,349,60],1.45)
 cursor(x+74,y+498,t-6.33)
}
function supplement(t){
 sky(t,false,492,350,.72);brand(false,'补证与重审')
 over('SOURCE REVIEW',152,239)
 rise('补上条款，从原稿再审。',t,142,360,86)
 const w=1620,x=150,y=501
 img('suppUrl',x,y,w)
 revealInput('suppUrl',x,y,w,t-.77,[46,130,376,54],1.27)
 cursor(1660,638,t-4.17)
}
function report(t){
 sky(t,false,610,550,.8);brand(false,'研究报告')
 const p=step(t,2.03,3.33),w=1330+272*p,x=960-w/2,y=153-(p*29)
 const h=w*536/960,off=86*p
 panel(x,y,w,h-off,26)
 clip(x,y,w,h-off,26,()=>{
 img('report',x,y-off,w,null,1,false)
 let z=w/880,top=y-off
 draw(e(t,2.95,3.35),()=>{
 rect(x+24*z,top+263*z,177*z*e(t,3.15,3.88),30*z,6,'#28c28a30')
 rect(x+227*z,top+263*z,191*z*e(t,4.65,5.48),30*z,6,'#efab3836')
 underline(x+25*z,top+296*z,178*z,t-3.23,teal)
 underline(x+228*z,top+296*z,190*z,t-4.74,amber)
 cursor(x+217*z,top+283*z,t-5.16)
 draw(e(t,5.12,5.39),()=>rect(x+21*z,top+443*z,838*z,38*z,12,'#1869fb10','#2a6effc4',2.5))
 })
 })
}
function workflow(t){
 sky(t,false,1400,366,.75);brand(false,'流程管理','项目界面  /  示例草稿')
 over('WORKFLOW',119,285)
 rise('按版本运行',t,111,414,84)
 rise('画布编排流程',t-.43,123,562,43,gray,520)
 rise('会话绑定发布版本',t-1.8,123,645,43,gray,520)
 let x=766+150*(1-out(t,0,1)),y=156,w=1050
 panel(x,y,w,740,23);clip(x,y,w,740,23,()=>{
 let z=e(t,.35,3.31)
 img('workflow',x-z*346,y-z*279,w+z*780,740+z*534,0,false)
 })
}
function improve(t){
 sky(t,true,1010,565)
 brand(true,'Skill 评估与优化','机制示意  /  不代表效果提升')
 over('SKILL EVALUATION',130,229,true)
 rise('研究方法如何迭代？',t,118,356,85,white)
 const labels=['定位失败','生成候选','独立验证','人工晋升']
 for(let i=0;i<4;i++){
 const x=278+i*455,y=611,u=t-i*.32
 if(i<3){let q=e(u,.21,.89);line(x+57,y,x+57+341*q,y,'#7bb8f1',3);dot(x+57+341*q,y,6,'#b4f8ff')}
 draw(e(u,0,.42),()=>{orb(x,y,57,i===3?170:215);txt('0'+(i+1),x,y,36,white,600,'center',mono);rise(labels[i],u,x,765,46,white,620,'center')})
 }
}
function data(t){
 sky(t,true,1490,555,.85);brand(true,'报告恢复','真实复验  /  2026.12.07  /  单次样本')
 over('RECOVERY TEST',136,235,true)
 rise('一份存档草稿，补证后发布。',t,128,337,72,white)
 ;[[1,'读取官方网页'],[5,'模型请求'],[0,'新增搜索调用'],[0,'新增研究员执行']].forEach(([n,label],i)=>{
 let a=t-.28-.24*i,x=147+i*422
 draw(e(a,0,.48),()=>{
 let offset=(1-out(a,0,.91))*72
 txt(n.toString(),x,570+offset,172,i<2?white:'#83f7dc',620,'left','Arial')
 txt('次',x+119,609+offset,38,i<2?'#a7caff':'#83f7dc',500)
 txt(label,x+4,730,36,'#e3eeff',540)
 if(i<3)line(x+342,495,x+342,755,'#bfd6ff46',2)
 })
 })
 txt('CPython 版本研究    /    仅测量报告恢复阶段',148,868,27,'#acc9f5',460)
}
function end(t){
 sky(t,false,960,338,.75)
 planet(960,341,152+10*out(t,0,2),t+6.5,false)
 rise('星图工作台',t-.06,960,651,92,ink,760,'center')
 draw(e(t,.32,.94),()=>txt('DEEP RESEARCH AGENT',960,755,27,blue,600,'center',mono,6))
 rise('让每一份研究，都经得起追问。',t-.89,960,870,44,gray,500,'center')
}
const sequence=[[0,t=>claim(t,false),true],[7.18,question,true],[10.12,begin],[14,prompt],[18.55,scope],[22.91,parallel,true],[27.85,graph],[37.5,t=>task(t)],[41.5,inbox],[48.23,t=>task(t,true)],[55,t=>claim(t,true),true],[62,supplement],[66.53,report],[73,workflow],[76.48,improve,true],[79.6,data,true],[84.98,end]]
let subs=[]
async function init(){
 await Promise.all(['graphFull','graph','inspect','input','answered','inbox','scope2','scope','wait','resume','done','suppUrl','report','workflow'].map(async key=>{
 const i=new Image();i.src=key==='workflow'?'../../../docs/images/frontend-workflow-canvas.png':'media/'+key+'.png';await i.decode();A[key]=i
 }))
 subs=(await (await fetch('cues.json')).json()).flatMap(([s,_,rows])=>rows.map(([a,b,line])=>[a+s,b+s,line]))
}
function paint(t,sub=true){
 c.resetTransform();c.globalAlpha=1;c.imageSmoothingQuality='medium';c.lineCap='round';c.lineJoin='round'
 let i=sequence.findLastIndex(([s])=>s<=t)
 let [s,f,dark]=sequence[i],u=t-s
 f(u)
 if(sub&&s!==84.98){
 const q=subs.find(([a,b])=>t>=a-.05&&t<b+.09)
 if(q)draw(min(e(t,q[0]-.05,q[0]+.055),1-e(t,q[1],q[1]+.09)),()=>caption(q[2],dark))
 }
 // Brief light sweep matches the music at the act changes.
 for(const a of [10.12,22.91,37.5,55,73,84.98]){
 if(abs(t-a)>.35)continue
 const u=norm(t,a-.29,a+.29)
 draw(sin(u*PI)**3*.88,()=>{rect(0,0,W,H,0,linear(u*2700-2050,0,u*2700+950,620,'#d4e8ff46','#fff','#a5caff96'))})
 }
 if(t>89.64)draw(e(t,89.64,90),()=>rect(0,0,W,H,0,'#f2f7ff'))
}
window.drawFrame=(t,sub=true)=>{paint(t,sub);return canvas.toDataURL('image/jpeg',.97).split(',')[1]}
window.ready=init()
