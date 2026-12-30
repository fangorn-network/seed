// Exercise the skill example through the real MCP handler with in-memory storage.
import {mcp} from '../../../websites/fangorn/worker/mcp.js';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const skill=readFileSync(new URL('../skills/seed/SKILL.md',import.meta.url),'utf8');
const example=JSON.parse(skill.split('```json')[1].split('```')[0]);
const rows=[];
const ctx={
  json: Response.json,
  publish: async (token,{repo,record})=>{
    assert.equal(repo,'me');
    rows.push({repo,...record});
    return Response.json({txHash:'mock'});
  },
  personal: async (token,tool,args)=>{
    const result=tool==='get' ? rows.find(r=>r.repo===args.repo && r.id===args.id)
      : rows.filter(r=>r.type===args.type && r.payload.title.includes(args.query));
    return {content:[{type:'text',text:JSON.stringify(result)}]};
  }
};
async function call(name,args){
  const req=new Request('https://example.invalid/mcp',{method:'POST',headers:{authorization:'Bearer fgn_g_mock','content-type':'application/json'},body:JSON.stringify({jsonrpc:'2.0',id:1,method:'tools/call',params:{name,arguments:args}})});
  const {result}=await (await mcp(req,ctx)).json();
  assert.ok(!result.isError);
  return JSON.parse(result.content[0].text);
}
assert.equal((await call('publish',example)).txHash,'mock');
const [hit]=await call('my_search',{type:'checkpoint',query:'Atlas',k:10});
const saved=await call('my_get',{repo:'me',id:hit.id});
assert.deepEqual(saved.payload,example.record.payload);
assert.equal(rows.length,1);
console.log('Local MCP checkpoint round trip passed');
