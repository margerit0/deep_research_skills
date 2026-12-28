import React from 'react'
import {createRoot} from 'react-dom/client'
import {flushSync} from 'react-dom'
import {Sidebar} from '../../../frontend/src/components/Sidebar'
import {Icon} from '../../../frontend/src/components/Icon'
import {Graph} from '../../../frontend/src/components/Graph'
import {ResearchInbox} from '../../../frontend/src/components/ResearchInbox'
import {LiveConversation} from '../../../frontend/src/components/LiveConversation'
import ReportCard from '../../../frontend/src/components/ReportCard'
import {initialWorkspace} from '../../../frontend/src/data/mock'
import {demoWorkspace,demoNodes,demoScenes} from '../../../frontend/src/data/demo'
import '../../../frontend/src/apple.css'
import '../../../frontend/src/app.css'
import '../../../frontend/src/demo.css'

// Feed published components a fictional, local-only scenario. No backend connection.
const noop=()=>{}
const title='云岚搜索 · 团队接入评估'
const question='团队接入云岚搜索，怎么接、花多少、查询数据会保留吗？'
const topics=['接入方式','调用成本','数据留存']
const root=createRoot(document.querySelector('#root')!)
const url='https://yunlan.example/enterprise'
const css=document.createElement('style')
css.textContent='html,body,#root,#atlas-conversation-workspace{width:100%;height:100%;overflow:hidden} *{scroll-behavior:auto!important;transition:none!important;caret-color:transparent!important} .cw-date{visibility:hidden} body{background:white}'
document.head.append(css)
function shot(s) {
  const base=initialWorkspace();base.theme='light'
  const index=s==='inspect'?10:8
  const state=demoWorkspace(base,index,'dark')
  Object.assign(state,{graphOpen:true,inspectorOpen:s==='inspect',selectedNode:'c',inspectorTab:'events',theme:'light'})
  const thread=state.threads[0],run=thread.runs[0]
  run.prompt=question
  const active=['wait','inbox','answered'].includes(s), scope=s.startsWith('scope')
  const tasks=topics.map((topic,i)=>{
    const status=s==='graph'||s==='inspect'?'running':i===1&&active?'awaiting_input':i===1&&s==='resume'?'running':'completed'
    const done=status==='completed'
    const page=['api','pricing','privacy'][i]
    const u='https://yunlan.example/'+page
    return {id:'t'+i,topic,status,question:status==='awaiting_input'?'预计每月调用多少次搜索接口？':undefined,
    note:done?['通过搜索接口接入。','按每月一百万次测算。','企业版条款列出了零留存选项。'][i]:null,
    sources:done?[{title:'云岚搜索 · '+topic,url:u}]:[],
    source_evidence:done?[{url:u,text:['可通过 HTTPS 请求搜索接口。','按接口调用次数计费。','企业版接口可开启零数据留存。'][i]}]:[]}
  })
  const proposal={status:'ready',research_id:'r',proposal_turn_id:'turn',
    objects:[{name:'研究对象',slot:'main',status:'identified',selected:'y',candidates:[{id:'y',name:'云岚搜索',description:'对比团队版与企业版的接入条件。',source_ids:['doc']}]}],
    sources:[{id:'doc',title:'云岚搜索 · 开发者文档',url,via:'read'}],
    directions:topics.map((title,i)=>({title,id:'q'+i,checked:i!==2||s!=='scope2'}))}
  const supp=s.startsWith('supp')
  const research={id:'r',prompt:title,status:active||scope?'awaiting_input':supp?'partial':'succeeded',phase:scope?'clarify':'research',config:{models:[]},events:[],messages:[{type:'human',id:'msg',content:question}],sources:[],notes:[],errors:[],
    turns:[{id:'turn',proposal:scope?proposal:undefined}],
    execution:{status:'completed',tasks:scope||supp?[]:tasks,recovery:{allowed:supp,reason:supp?'add_report_evidence':undefined}}}
  Object.assign(thread,{title,source:'live',draft:s==='input'?question:'',live:{researches:s==='input'?[]:[research]}})
  if(s==='graph'||s==='inspect'||s==='resume') research.status='running'
  const nodes=demoNodes(run,index,.45)
  nodes.filter(n=>n.researcher).forEach((n,i)=>{
    n.title=topics[i]
    n.shortTitle=['接入','成本','隐私'][i]
    n.events=[['00:08','收到研究任务',topics[i]],['00:12','加载 Skills','product-comparison'],['00:21','检索原文','云岚搜索 · 数据留存条款'],['00:35','核对版本','企业版接口可开启零数据留存。']]
  })
  const controller={state,thread,run,nodes,dispatch:noop,inspectNode:noop,isLive:false,storageError:false,
    demo:{active:false,scene:demoScenes[index],index,progress:.45},live:{
      connection:{config:{scoping_proposal_version:1,submission_recovery_version:1}},refresh:noop,
      sync:{[thread.id]:{state:'ready'}},replayStates:{},reportReplayStates:{}}}
  const final='# 云岚搜索接入评估\n\n## 选型建议\n\n若零数据留存是硬性条件，建议先验证企业版接口。团队版暂缓接入，等待服务商书面确认。\n\n## 数据留存\n\n企业版接口可开启零数据留存。[1] 现有文档未说明团队版是否支持。\n\n## 测算条件\n\n按每月 100 万次调用估算，依据来自用户补答。\n\n## 来源\n\n[1] [云岚搜索 · 企业版数据条款]('+url+')'
  return <div id="atlas-conversation-workspace" data-palette="apple" data-graph="open">
    <Sidebar controller={controller} mobileOpen={false} onClose={noop} onWorkflows={noop} onEvolution={noop}/>
    <main className="cw-main">
      <header className="cw-header"><div className="cw-header-title"><h1>{title}</h1><div className="cw-header-caption">星图工作台 · 模拟数据</div></div><span className="cw-spacer"/><ResearchInbox controller={controller}/><button className="cw-graph-toggle"><Icon name="panel"/>流程图</button></header>
      <div className="cw-workarea">
       {s==='report'?<section className="cw-conversation"><div className="cw-messages"><div className="cw-message-pair"><div className="cw-agent-content"><ReportCard status="demo" lanes={3} retrievedCount={4} markdown={final}/></div></div></div></section>:<LiveConversation controller={controller}/>}
       <div className="cw-graph-slot"><Graph controller={controller}/></div>
      </div>
    </main>
  </div>
}
window.showShot=async s=>{
  history.replaceState(null,'',location.pathname+(s==='inbox'||s==='answered'?'#tasks/tour/r/t1':''))
  flushSync(()=>root.render(<React.Fragment key={s}>{shot(s)}</React.Fragment>))
  await document.fonts.ready
  await new Promise(r=>setTimeout(r,180))
  document.getAnimations().forEach(a=>{a.pause();a.currentTime=1100})
}
