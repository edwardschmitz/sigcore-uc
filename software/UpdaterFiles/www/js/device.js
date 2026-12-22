/* Device settings: supported SigCoreCommon operations through PHP/WebBridge. */
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const norm = s => String(s).replace(/[^a-z0-9]/gi,'').toLowerCase();
  const findItem = (status, labels) => {
    for (const section of status.sections || []) for (const item of section.items || []) {
      if (labels.some(label=>norm(label)===norm(item.label))) return item.data;
    }
    return undefined;
  };
  const statusText=(id, v) => { if ($(id)) $(id).textContent = v == null || v === '' ? 'Unavailable' : String(v); };
  const settingsUrl=kind=>`/configuration/api/device-settings.php?kind=${kind}`;
  const fetchJson=async (url, opts={})=>{
    const r=await fetch(url,{cache:'no-store',...opts});
    const text=await r.text(); let data;
    try {data=JSON.parse(text);} catch {throw Error(`Unexpected response (HTTP ${r.status})`);}
    if (!r.ok) throw Error(data.error || `HTTP ${r.status}`);
    return data;
  };
  const val = id => $(id).value.trim();
  const bool = id => $(id).checked;
  const fill=(id,value)=>{if($(id)&&value!==undefined&&value!==null)$(id).value=String(value);};
  const check=(id,value)=>{if($(id))$(id).checked=value===true;};
  const message=(id,text,error=false)=>{const el=$(id);el.textContent=text;el.style.color=error?'#992020':'#21783e';};
  const num = (id,min,max,integer=false) => {
    const text=val(id),number=Number(text);
    if (text==='' || !Number.isFinite(number) || number<min || number>max ||
        (integer && (!Number.isInteger(number) || !Number.isSafeInteger(number))) || !$(id).checkValidity()) {
      $(id).focus(); $(id).select();
      throw Error(`${$(id).previousElementSibling?.textContent || id} must be ${integer?'a whole number':'a number'} from ${min} to ${max}.`);
    }
    return number;
  };
  function ipv4(text){
    const parts=text.split('.');
    if(parts.length!==4 || !parts.every(s=>/^(0|[1-9]\d{0,2})$/.test(s)&&Number(s)<=255))return null;
    return parts.map(Number);
  }
  function subnetMask(parts){
    if(!parts)return false;
    const bits=parts.map(x=>x.toString(2).padStart(8,'0')).join('');
    return /^1+0*$/.test(bits);
  }
  function validateNetwork(prefix){
    if(bool(prefix+'-dhcp'))return;
    // An unused Wi-Fi interface may have no SSID or static settings.
    if(prefix==='wifi' && !val('wifi-ssid') &&
       ['ip','mask','gateway','dns'].every(key=>!val('wifi-'+key)))return;
    const labels={ip:'IP address',mask:'subnet mask',gateway:'gateway',dns:'DNS server'};
    for(const part of ['ip','mask','gateway','dns']){
      const el=$(prefix+'-'+part),value=val(prefix+'-'+part);
      if((part==='gateway'||part==='dns') && !value)continue;
      const parsed=ipv4(value);
      if(!parsed || (part==='mask'&&!subnetMask(parsed))){
        el.focus();el.select();
        throw Error(`${prefix==='eth'?'Ethernet':'Wi-Fi'} ${labels[part]} must be ${part==='mask'?'a contiguous IPv4 subnet mask':'a valid IPv4 address'}.`);
      }
    }
  }
  const original={};
  function applyStatus(status){
    statusText('update-version',findItem(status,['Version','Software Version']));
    statusText('update-revision',findItem(status,['Revision','Hardware Revision']));
    statusText('update-status',findItem(status,['Update Status']));
    statusText('update-available',findItem(status,['Available Version']));
    $('device-error').hidden=true;
    statusText('device-last-updated','Updated '+new Date().toLocaleTimeString());
  }
  async function refreshStatus(){
    const button=$('refresh-status'); button.disabled=true;
    try {
      applyStatus(await fetchJson('/configuration/api/status.php'));
    } catch(e){$('device-error').textContent='Device status unavailable: '+e.message;$('device-error').hidden=false;}
    finally{button.disabled=false;}
  }
  const loadSettings=async kind=>{
    try {
      const d=await fetchJson(settingsUrl(kind));original[kind]=d;
      if(kind==='system'){
        fill('system-name',d.systemName);fill('system-sampling',d.analogSamplingRate);fill('system-pwm',d.pwm_frequency);
      } else if(kind==='network'){
        fill('eth-ip',d.ethernet?.ipAddress);fill('eth-mask',d.ethernet?.subnetMask);
        fill('eth-gateway',d.ethernet?.gateway);fill('eth-dns',d.ethernet?.dns);
        check('eth-dhcp',d.ethernet?.dhcpEnabled);
        fill('wifi-ssid',d.wifi?.ssid);fill('wifi-ip',d.wifi?.ipAddress);
        fill('wifi-mask',d.wifi?.subnetMask);fill('wifi-gateway',d.wifi?.gateway);
        fill('wifi-dns',d.wifi?.dns);check('wifi-dhcp',d.wifi?.dhcpEnabled);
        // Never fill a secret from the API. Blank means preserve existing PSK.
        fill('wifi-password', d.wifi?.psk ?? ''); networkEditable();
      } else if(kind==='logger'){
        check('logger-enabled',d.enabled);fill('logger-interval',d.intervalSec);
        fill('logger-server',d.server);fill('logger-port',d.port);
        fill('logger-db',d.database);fill('logger-user',d.user);
        fill('logger-table',d.tableName);fill('logger-conn',d.connectionTimeoutSec);
        fill('logger-command',d.commandTimeoutSec);fill('logger-password',d.password ?? '');
      }
      message(kind+'-result','');
    } catch(e){message(kind+'-result','Unable to load settings: '+e.message,true);}
  };
  function networkEditable(){
    for(const prefix of ['eth','wifi']) {
      const dhcp=bool(prefix+'-dhcp');
      const fields=$(prefix+'-static-fields');
      fields.hidden=dhcp;
      fields.style.display=dhcp?'none':'';
      for(const item of ['ip','mask','gateway','dns']) {
        $(prefix+'-'+item).disabled=dhcp;
      }
    }
  }
  async function save(kind,changes){
    const form=$(kind+'-form'),button=form.querySelector('button[type="submit"]');
    button.disabled=true;message(kind+'-result','Sending settings…');
    try {
      const response=await fetchJson(settingsUrl(kind),{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(changes)});
      if(!response.accepted)throw Error('Command was not accepted.');
      message(kind+'-result','Command transmitted (not yet verified by Core).');
    }catch(e){message(kind+'-result',e.message,true);}
    finally{button.disabled=false;}
  }
  $('system-form').addEventListener('submit',e=>{
    e.preventDefault();
    try{save('system',{systemName:val('system-name'),analogSamplingRate:num('system-sampling',0,2,true),pwm_frequency:num('system-pwm',1,2147483647,true)});}
    catch(err){message('system-result',err.message,true);}
  });
  for(const id of ['eth-dhcp','wifi-dhcp'])$(id).addEventListener('change',networkEditable);
  $('wifi-password-toggle').addEventListener('click',()=>{
    const password=$('wifi-password'), button=$('wifi-password-toggle');
    const showing=password.type==='text';
    password.type=showing?'password':'text';
    button.textContent=showing?'Show':'Hide';
  });
  $('network-form').addEventListener('submit',e=>{
    e.preventDefault();
    try{validateNetwork('eth');validateNetwork('wifi');}
    catch(err){message('network-result',err.message,true);return;}
    if(!confirm('Applying network settings may disconnect this website. Continue?'))return;
    const eth={dhcpEnabled:bool('eth-dhcp'),ipAddress:val('eth-ip'),subnetMask:val('eth-mask'),gateway:val('eth-gateway'),dns:val('eth-dns')};
    const wifi={ssid:val('wifi-ssid'),dhcpEnabled:bool('wifi-dhcp'),ipAddress:val('wifi-ip'),subnetMask:val('wifi-mask'),gateway:val('wifi-gateway'),dns:val('wifi-dns')};
    if(val('wifi-password'))wifi.psk=val('wifi-password');
    // Preserve hostname, which is a distinct identity managed by the existing system.
    save('network',{ethernet:eth,wifi});
  });
  $('logger-password-toggle').addEventListener('click',()=>{
    const password=$('logger-password'), button=$('logger-password-toggle');
    const showing=password.type==='text';
    password.type=showing?'password':'text';
    button.textContent=showing?'Show':'Hide';
  });
  $('logger-form').addEventListener('submit',e=>{
    e.preventDefault();
    try {
      const changes={enabled:bool('logger-enabled'),intervalSec:num('logger-interval',0.001,2147483),server:val('logger-server'),port:num('logger-port',1,65535,true),database:val('logger-db'),user:val('logger-user'),tableName:val('logger-table'),connectionTimeoutSec:num('logger-conn',1,2147483647,true),commandTimeoutSec:num('logger-command',1,2147483647,true)};
      if(val('logger-password'))changes.password=val('logger-password');
      save('logger',changes);
    }catch(err){message('logger-result',err.message,true);}
  });
  $('backup-config').addEventListener('click', () => {
    // Let the browser manage file destination and filename.
    window.location.href = '/configuration/api/config-backup.php';
  });
  $('restore-config').addEventListener('click', () => $('restore-file').click());
  $('restore-file').addEventListener('change', async () => {
    const file = $('restore-file').files?.[0];
    if (!file) return;
    $('restore-file').value = '';
    if (!confirm(`Restore settings from ${file.name}? Global and network settings will stay unchanged. The controller will restart.`)) return;
    const button = $('restore-config'); button.disabled = true;
    try {
      if (file.size > 1048576) throw Error('Backup exceeds 1 MB.');
      const data = await fetchJson('/configuration/api/config-restore.php', {method:'POST', headers:{'Content-Type':'application/json'},body:await file.text()});
      if (!data.accepted) throw Error('Restore not accepted.');
      message('backup-result', 'Restore accepted. Device restarting; refresh this page after reconnecting.');
    } catch(e) { message('backup-result', 'Restore failed: '+e.message, true); }
    finally { button.disabled=false; }
  });
  // A disconnected HTTP request is not proof of a failed restart.
  // Establish the OS boot ID before the POST, then wait for a new boot ID.
  const restartRequest = async (url, options={}) => {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 8000);
    try {
      const response = await fetch(url, {cache:'no-store', ...options, signal:controller.signal});
      return {ok:response.ok, data:await response.json()};
    } finally { clearTimeout(timer); }
  };
  const statusUrl = '/configuration/api/status.php';
  const delay = ms => new Promise(resolve => setTimeout(resolve,ms));
  $('restart-device').addEventListener('click', async () => {
    if (!confirm('Restart this SigCore UC device? All device connections will be interrupted.')) return;
    const button = $('restart-device');
    if (button.disabled) return;
    button.disabled = true;
    try {
      let before;
      try {
        const response = await restartRequest(statusUrl);
        if (response.ok) before = response.data.bootId;
      } catch {}
      if (typeof before !== 'string' || !before) {
        message('restart-result','Cannot verify the current boot ID. Restart not requested.',true);
        return;
      }
      message('restart-result','Requesting restart…');
      let result;
      try {
        result = await restartRequest('/configuration/api/restart.php', {method:'POST'});
      } catch {}
      if (result?.data?.accepted === false) {
        message('restart-result',result.data.error || 'Restart was rejected.',true);
        return;
      }
      message('restart-result',result?.ok && result.data?.accepted === true
        ? 'Restart scheduled. Waiting for the device…'
        : 'Restart response lost. Checking whether the device restarted…');
      const deadline = Date.now() + 180000;
      while (Date.now() < deadline) {
        await delay(2000);
        try {
          const response = await restartRequest(statusUrl);
          if (response.ok && typeof response.data.bootId === 'string' &&
              response.data.bootId && response.data.bootId !== before) {
            applyStatus(response.data);
            message('restart-result','Device restarted and reconnected.');
            return;
          }
        } catch {}
      }
      message('restart-result','Restart could not be confirmed. Check device connectivity before retrying.',true);
    } finally { button.disabled = false; }
  });
  $('refresh-status').addEventListener('click',refreshStatus);
  void refreshStatus();
  void loadSettings('system');void loadSettings('network');void loadSettings('logger');
})();
