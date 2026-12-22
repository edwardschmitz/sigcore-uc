const vm=require('node:vm'),fs=require('node:fs'),assert=require('node:assert/strict'),path=require('node:path');
let status={hasScreens:false}, next;
const elements=Object.fromEntries(['operator-link','operator-description','automation-link','automation-description'].map(id=>{
  let attrs=new Map(), classes=new Set(['disabled']);
  return [id,{attrs,classes,textContent:'',setAttribute:(k,v)=>attrs.set(k,v),removeAttribute:k=>attrs.delete(k),classList:{add:v=>classes.add(v),remove:v=>classes.delete(v)}}];
}));
const context={document:{getElementById:id=>elements[id]},AbortController,fetch:async(url,opts)=>{assert.equal(url,'/operator/status');assert.equal(opts.cache,'no-store'); if(status==='network')throw Error('unavailable');return {ok:status!==null,json:async()=>status};},setTimeout:(fn,ms)=>{if(ms===5000)next=fn;return 1;},clearTimeout:()=>{}};
const advance=()=>new Promise(resolve=>setImmediate(resolve));
const check=(auto,op)=>{
 const a=elements['automation-link'],o=elements['operator-link'];
 assert.equal(a.attrs.get('href'),auto?'/automation/':undefined);
 assert.equal(o.attrs.get('href'),op?'/operator/':undefined);
 assert.equal(a.attrs.get('aria-disabled'),auto?undefined:'true');
 assert.equal(o.attrs.get('aria-disabled'),op?undefined:'true');
 assert.equal(a.classes.has('disabled'),!auto);
 assert.equal(o.classes.has('disabled'),!op);
};
(async()=>{
vm.runInNewContext(fs.readFileSync(process.argv[2] || path.join(__dirname,'../UpdaterFiles/www/menu.js'),'utf8'),context);
await advance();check(true,false);
for(const [fixture,a,o] of [[{hasScreens:true},true,true],[null,false,false],['network',false,false],[{},false,false],[{hasScreens:true},true,true],[{hasScreens:false},true,false]]){
 status=fixture; next(); await advance(); check(a,o);
}
console.log('PASS: hosted menu availability, absence, network failure, invalid status, recovery, no screens.');
})().catch(e=>{console.error(e);process.exit(1)});
