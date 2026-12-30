import test from 'node:test'
import assert from 'node:assert/strict'
import {spawnSync} from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import {join} from 'node:path'
import {redact} from './recall.mjs'

test('remove common secrets',()=>{
  for(const secret of ['fgn_g_test','Bearer demo','api_key=demo','-----BEGIN PRIVATE KEY-----\ndemo\n-----END PRIVATE KEY-----'])
    assert.doesNotMatch(redact(secret),/demo|fgn_g_/)
})
for(const client of ['codex','claude'])test(client+' install, scoped capture, interval, end, uninstall',t=>{
  const home=fs.mkdtempSync(join(os.tmpdir(),"recall 'test-"))
  t.after(()=>fs.rmSync(home,{recursive:true,force:true}))
  const env={HOME:home,PATH:process.env.PATH}
  const codex=client==='codex',root=join(home,'.'+client)
  const folder=join(root,codex?'sessions':'projects','session')
  fs.mkdirSync(folder,{recursive:true})
  const config=join(root,codex?'hooks.json':'settings.json')
  const initial={hooks:{Stop:[{hooks:[{type:'command',command:'echo existing'}]}]}}
  fs.writeFileSync(config,JSON.stringify(initial))
  const settings=()=>JSON.parse(fs.readFileSync(config))
  const ok=r=>{assert.equal(r.status,0,r.stderr);assert.equal(r.stderr,"");return r.stdout.trim()}
  const cli=(action,...more)=>ok(spawnSync(process.execPath,['recall.mjs',action,client,...more],{env,encoding:'utf8'}))
  cli('install');cli('install')
  const skill=join(home,codex?'.agents':'.claude','skills','seed','SKILL.md')
  assert.ok(fs.existsSync(skill));assert.deepEqual(settings(),initial)
  cli('enable',home,'15');cli('enable',home,'15')
  assert.equal(settings().hooks.Stop.length,2)
  const path=join(folder,'test-session-1.jsonl')
  const write=text=>{
    const rows=codex?[
      {type:'event_msg',payload:{type:'user_message',message:'Which color?'}},
      {type:'response_item',payload:{type:'reasoning',text:'hidden'}},
      {type:'event_msg',payload:{type:'agent_message',phase:'commentary',message:'hidden'}},
      {type:'event_msg',payload:{type:'agent_message',phase:'final_answer',message:text}}
    ]:[
      {type:'user',message:{content:'Which color?'}},
      {type:'user',message:{content:[{type:'tool_result',content:'hidden'}]}},
      {type:'assistant',message:{content:[{type:'thinking',thinking:'hidden'},{type:'text',text}]}}
    ]
    fs.writeFileSync(path,rows.map(x=>JSON.stringify(x)).join('\n'))
  }
  const fire=(event,opt={})=>ok(spawnSync('/bin/sh',['-c',settings().hooks[event].at(-1).hooks[0].command],{
    input:JSON.stringify({hook_event_name:event,cwd:home,session_id:'session-1',transcript_path:path,...opt}),env,encoding:'utf8'}))
  write('Blue fgn_g_never_save')
  fire('Stop',{cwd:folder});fire('SessionEnd',{agent_id:'child'});fire('Stop',{session_id:'other'})
  assert.equal(cli('list'),'')
  fire('Stop')
  const draft=cli('list').slice(25)
  const read=()=>fs.readFileSync(draft,'utf8')
  assert.match(read(),/Which color\?/);assert.match(read(),/Blue/);assert.doesNotMatch(read(),/hidden|never_save/)
  assert.equal(fs.statSync(draft).mode&0o777,0o600)
  write('Green');fire('Stop');assert.match(read(),/Blue/)
  fire('SessionEnd');assert.match(read(),/Green/)
  cli('uninstall');assert.ok(!fs.existsSync(skill));assert.deepEqual(settings(),initial)
  assert.match(read(),/Green/)
})
