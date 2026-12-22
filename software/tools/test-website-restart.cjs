// No hardware access: exercise the real website scripts with mock responses.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const roots = [
  path.join(__dirname, '../UpdaterFiles/www'),
  path.join(__dirname, '../Web/Website/Website/root/update/revB')
];
function dom() {
  const nodes = new Map();
  const getElementById = id => {
    if (!nodes.has(id)) nodes.set(id, {
      textContent:'', value:'', style:{}, hidden:false, checked:false, disabled:false,
      classList:{toggle(){}, add(){}, remove(){}},
      addEventListener(name, fn){this[name]=fn;}
    });
    return nodes.get(id);
  };
  return {getElementById, hidden:false, addEventListener(){}};
}
const state = bootId => ({
  bootId,
  sections:[
    {section:'SigCore',items:[{label:'Version',data:'3.0.0'},{label:'Revision',data:'revB'}]},
    {section:'Software Updates',items:[{label:'Update Status',data:'No update; published release 2.0.29 is older'},{label:'Available Version',data:'None'}]},
    {section:'Network eth0',items:[{label:'Hostname',data:'scuc-000019'}]}
  ]
});
const reply = (data, ok=true) => ({
  ok, status:ok?200:500, text:async()=>JSON.stringify(data), json:async()=>data
});
async function restart(root, scenario) {
  let clock=0, polls=0, posts=0, started=false;
  const document=dom();
  class MockDate extends Date { static now(){return clock;} }
  const ctx = vm.createContext({
    document, Date:MockDate, AbortController, confirm:()=>true,
    setTimeout(cb,ms) {
      if(ms===2000) {clock+=ms;queueMicrotask(cb);}
      return 1;
    },
    clearTimeout(){},
    fetch:async(url,options={})=>{
      if(url.endsWith('/restart.php')) {
        posts++; started=true;
        assert.equal(options.method,'POST');
        if(scenario==='reject') return reply({accepted:false,error:'OS rejected request'},false);
        if(scenario==='lost') return {ok:false,json:async()=>{throw Error('HTTP 500');}};
        return reply({accepted:true});
      }
      if(url.endsWith('/status.php')) {
        if(!started) return reply(state(scenario==='no-baseline'?undefined:'boot-A'));
        polls++;
        if(polls===1) throw Error('Connection lost');
        return reply(state(scenario==='timeout'||polls===2?'boot-A':'boot-B'));
      }
      return reply({});
    }
  });
  vm.runInContext(fs.readFileSync(path.join(root,'js/device.js'),'utf8'),ctx);
  await document.getElementById('restart-device').click();
  const message=document.getElementById('restart-result').textContent;
  assert.equal(document.getElementById('restart-device').disabled,false);
  if(scenario==='no-baseline'){
    assert.equal(posts,0); assert.match(message,/Restart not requested/);
  } else {
    assert.equal(posts,1,'restart must never be automatically resent');
    if(scenario==='reject') assert.match(message,/OS rejected request/);
    else if(scenario==='timeout') assert.match(message,/could not be confirmed/);
    else {
      assert.match(message,/restarted and reconnected/);
      assert.equal(polls,3,'old boot ID must not be accepted');
      assert.equal(document.getElementById('update-available').textContent,'None');
    }
  }
  console.log('PASS: '+scenario);
}
async function dashboard(root) {
  const document=dom();
  vm.runInContext(fs.readFileSync(path.join(root,'js/dashboard.js'),'utf8'),vm.createContext({
    document, setTimeout(){return 1;},clearTimeout(){},
    fetch:async url=>reply(url.endsWith('/connection.php')?{connected:true}:state('boot-A'))
  }));
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(document.getElementById('device-hostname').textContent,'scuc-000019');
  assert.equal(document.getElementById('net-hostname').textContent,'scuc-000019');
  console.log('PASS: Dashboard hostname matches active network hostname');
}
(async()=>{
  for (const root of roots) {
    console.log(root);
    for(const scenario of ['accepted','lost','reject','timeout','no-baseline']) await restart(root,scenario);
    await dashboard(root);
  }
})().catch(e=>{console.error(e);process.exitCode=1;});
