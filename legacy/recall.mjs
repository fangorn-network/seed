#!/usr/bin/env node
import fs from 'node:fs'
import {join, resolve, relative, isAbsolute, dirname, basename} from 'node:path'
import {homedir} from 'node:os'
import {randomUUID, createHash} from 'node:crypto'
import {fileURLToPath} from 'node:url'
import {createInterface} from 'node:readline/promises'
import {createInterface as lines} from 'node:readline'

const home=homedir(), here=fileURLToPath(import.meta.url)
const state=join(home,'.fangorn-recall')
const name='seed'
const locations={
  codex:[join(home,'.agents','skills',name), resolve(process.env.CODEX_HOME || join(home,'.codex')), 'hooks.json'],
  claude:[join(home,'.claude','skills',name),resolve(process.env.CLAUDE_CONFIG_DIR || join(home,'.claude')),'settings.json']
}
const hash=s=>createHash('sha256').update(s).digest('hex').slice(0,32)
const read=p=>fs.readFileSync(p,'utf8')
const json=p=>fs.existsSync(p)?JSON.parse(read(p)):{}
const quote=s=>"'"+s.replaceAll("'","'\\''")+"'"
const dir=p=>fs.mkdirSync(p,{recursive:true,mode:0o700})
function write(path,text){
  dir(dirname(path))
  const tmp=path+'.'+randomUUID()
  fs.writeFileSync(tmp,text,{flag:'wx',mode:0o600})
  fs.renameSync(tmp,path)
}
const save=(p,x)=>write(p,JSON.stringify(x,null,2)+'\n')
const config=client=>join(state,client+'.json')
function install(client,action,project,minutes){
  if(!Object.hasOwn(locations,client))throw Error('Choose codex or claude.')
  const [skill,root,file]=locations[client]
  const target=join(skill,'SKILL.md'), marker=join(skill,'.recall-installed')
  const src=join(dirname(here),'skills',name,'SKILL.md')
  if(action==='install'){
    if(fs.existsSync(target)&&(!fs.existsSync(marker)||read(marker)!==hash(read(target))))throw Error('Existing skill differs. Preserve it or move it before installing.')
    write(target,read(src));write(marker,hash(read(src)))
    console.log('Installed '+target+'. Restart your client. No new capture hooks enabled.')
    return
  }
  if(action==='uninstall'){
    if(fs.existsSync(config(client)))install(client,'disable')
    if(fs.existsSync(marker)&&fs.existsSync(target)&&read(marker)===hash(read(target))){
      fs.unlinkSync(target);fs.unlinkSync(marker)
      if(!fs.readdirSync(skill).length)fs.rmdirSync(skill)
    }
    console.log('Removed managed installation. Existing notes and edited skills are preserved.')
    return
  }
  if(!['enable','disable'].includes(action))throw Error('Unknown command.')
  const path=join(root,file)
  if(fs.lstatSync(path,{throwIfNoEntry:false})?.isSymbolicLink())throw Error('Refusing to replace symlinked settings.')
  const settings=json(path), cfg=json(config(client)), script=join(state,'recall.mjs')
  if(!settings || Array.isArray(settings)||typeof settings!=='object')throw Error('Invalid settings')
  const command=quote(process.execPath)+' '+quote(script)+' hook '+client
  if(action==='enable'){
    if(process.platform==='win32')throw Error('Capture requires a POSIX shell.')
    if(!project || !fs.statSync(project).isDirectory())throw Error('Specify a project directory.')
    if(!Number.isInteger(minutes)||minutes<1)throw Error('Interval must be whole minutes, at least 1.')
    cfg.cwd=fs.realpathSync(project)
    cfg.minutes=minutes
    write(script,read(here))
  }
  settings.hooks??={}
  if(typeof settings.hooks!=='object'||Array.isArray(settings.hooks))throw Error('Invalid hooks settings.')
  for(const event of ['Stop','SessionEnd']){
    const existing=settings.hooks[event]??[]
    const rest=existing.filter(g=>!(g.hooks?.length===1 && g.hooks[0].type==='command' && [cfg.command,command].filter(Boolean).includes(g.hooks[0].command)))
    if(action==='enable')rest.push({hooks:[{type:'command',command,timeout:event==='SessionEnd'?3:10}]})
    if(rest.length)settings.hooks[event]=rest
    else delete settings.hooks[event]
  }
  if(!Object.keys(settings.hooks).length)delete settings.hooks
  if(action==='enable'||fs.existsSync(path))save(path,settings)
  if(action==='enable')save(config(client),{...cfg,command})
  else if(fs.existsSync(config(client)))fs.unlinkSync(config(client))
  console.log(action==='enable'?'Local drafts enabled for '+cfg.cwd+' only. Restart and review /hooks.':'Capture disabled. Local drafts retained.')
}

function visible(client,row){
  if(client==='codex'){
    if(row.type!=='event_msg')return
    const p=row.payload
    if(p?.type==='user_message')return ['You',p.message]
    if(p?.type==='agent_message' && (!p.phase||p.phase==='final_answer'))return ['Assistant',p.message]
    return
  }
  if(row.isSidechain||row.isMeta||row.isCompactSummary||row.toolUseResult||!['assistant','user'].includes(row.type))return
  const content=row.message?.content
  const text=typeof content==='string'?content:Array.isArray(content)?content.filter(b=>b.type==='text').map(b=>b.text).join('\n'):''
  if(/^\s*<(?:system-reminder|local-command|command-name|task-notification)/.test(text))return
  return [row.type==='assistant'?'Assistant':'You',text]
}
export function redact(text){
  return text.replace(/-----BEGIN [^-\n]*PRIVATE KEY-----[\s\S]*?(?:-----END [^-\n]*PRIVATE KEY-----|$)/gi,'[private key removed]')
    .replace(/\b(?:fgn_g_|sk-|ghp_|github_pat_|xox[baprs]-)[\w.-]+/gi,'[token removed]')
    .replace(/\bBearer\s+\S+/gi,'[authorization removed]')
    .replace(/\b[\w-]*(?:password|api[_-]?key|secret|token)\s*[:=]\s*[^\n]+/gi,'[credential removed]')
    .replace(/[\x00-\x08\x0b-\x1f\x7f-\x9f]/g,'')
}
async function hook(client,event){
  if(!Object.hasOwn(locations,client))return
  const cfg=json(config(client))
  if(!cfg.cwd||!['Stop','SessionEnd'].includes(event.hook_event_name)||event.agent_id||event.agent_type||
    !event.session_id||!event.transcript_path||!event.cwd||fs.realpathSync(event.cwd)!==cfg.cwd)return
  const root=fs.realpathSync(join(locations[client][1],client==='codex'?'sessions':'projects'))
  const path=fs.realpathSync(event.transcript_path), rel=relative(root,path)
  if(rel.startsWith('..')||isAbsolute(rel)||!path.endsWith('.jsonl')||!basename(path).includes(event.session_id)||!fs.statSync(path).isFile())return
  const draft=join(state,'drafts',client+'-'+hash(event.session_id)+'.md')
  if(event.hook_event_name==='Stop' && fs.existsSync(draft) && Date.now()-fs.statSync(draft).mtimeMs<cfg.minutes*60000)return
  const parts=[]
  let size=0,trimmed=false
  for await(const line of lines({input:fs.createReadStream(path),crlfDelay:Infinity})){
    let row
    try{row=JSON.parse(line)}catch{continue}
    if(row.sessionId && row.sessionId!==event.session_id)continue
    const pair=visible(client,row)
    if(!pair||typeof pair[1]!=='string'||!pair[1].trim())continue
    const block='## '+pair[0]+'\n\n'+redact(pair[1]).trim()+'\n'
    if(block.length>48000)trimmed=true
    parts.push(block.slice(-48000));size+=parts.at(-1).length
    while(size>48000){trimmed=true;size-=parts.shift().length}
  }
  if(!parts.length)return
  const text='# '+(client==='codex'?'Codex':'Claude Code')+' conversation\n\n'+(trimmed?'_Earlier text omitted._\n\n':'')+parts.join('\n')
  if(!fs.existsSync(draft)||read(draft)!==text)write(draft,text)
}

const draftDir=join(state,'drafts')
function list(){
  return (fs.existsSync(draftDir)?fs.readdirSync(draftDir):[])
    .filter(f=>/^(codex|claude)-[a-f0-9]{32}\.md$/.test(f))
    .map(f=>({file:join(draftDir,f),date:fs.statSync(join(draftDir,f)).mtime.toISOString()}))
    .sort((a,b)=>b.date.localeCompare(a.date))
}
async function rpc(name,args={}){
  const token=process.env.FANGORN_TOKEN
  if(!token)throw Error('Set FANGORN_TOKEN in this shell or use the skill to save through your authenticated MCP.')
  const r=await fetch('https://fangorn.network/mcp',{method:'POST',redirect:'error',signal:AbortSignal.timeout(90000),
    headers:{authorization:'Bearer '+token,'content-type':'application/json'},
    body:JSON.stringify({jsonrpc:'2.0',id:1,method:'tools/call',params:{name,arguments:args}})})
  if(!r.ok)throw Error('MCP HTTP '+r.status)
  const {result}=await r.json()
  if(!result||result.isError)throw Error('MCP did not confirm '+name+'. Check your token, usage and index.')
  return JSON.parse(result.content[0].text)
}
async function publish(file,title){
  if(!process.stdin.isTTY||!file||!title)throw Error('Supply a Markdown path and title in an interactive terminal.')
  const account=await rpc('whoami')
  if(!account.privateRepos.includes('me'))throw Error('Private destination unavailable.')
  const markdown=redact(read(file)).trim()
  if(!markdown||Buffer.byteLength(markdown)>64000)throw Error('Use a nonempty note under 64 KB.')
  const payload={title:redact(title),date:new Date().toISOString().slice(0,10),markdown}
  const key=join(state,'receipts',hash(JSON.stringify([account.address,payload.title,markdown]))+'.json')
  if(fs.existsSync(key))throw Error('Already attempted. Check my_get with ID '+json(key).id+' before resending.')
  const id=randomUUID()
  console.log('Private me repo on '+account.address+'\n'+JSON.stringify(payload,null,2))
  console.log('One publish. Encrypted history persists. ID, type and size are public. Check for sensitive text.')
  const rl=createInterface({input:process.stdin,output:process.stdout})
  let answer
  try{answer=await rl.question('Type save to publish the displayed note: ')}finally{rl.close()}
  if(answer!=='save')return
  dir(dirname(key))
  fs.writeFileSync(key,JSON.stringify({id,status:'pending'}),{flag:'wx',mode:0o600})
  console.log('Checkpoint ID '+id)
  const result=await rpc('publish',{repo:'me',record:{id,type:'checkpoint',payload}})
  if(!result.txHash)throw Error('Unconfirmed. Check my_get before retrying.')
  save(key,{id,tx:result.txHash})
  console.log('Confirmed '+result.txHash+'. Private search may take a moment.')
}
async function main([action,client,project,minutes='15']){
  if(action==='hook'){
    let input=''
    for await(const chunk of process.stdin)input+=chunk
    await hook(client,JSON.parse(input))
  }else if(action==='list'){
    for(const d of list())console.log(d.date,d.file)
  }else if(action==='publish')await publish(client,project)
  else if(['install','enable','disable','uninstall'].includes(action))install(client,action,project,Number(minutes))
  else console.log('Seed\n  install codex|claude\n  enable codex|claude PROJECT [MINUTES]\n  list\n  publish FILE "Title"\n  disable codex|claude\n  uninstall codex|claude')
}
if(process.argv[1] && fs.realpathSync(process.argv[1])===here){
  main(process.argv.slice(2)).catch(e=>{
    if(process.argv[2]==='hook'){console.error('Seed skipped local capture. Check settings and transcript path.');return}
    console.error(e.message);process.exitCode=1
  })
}
