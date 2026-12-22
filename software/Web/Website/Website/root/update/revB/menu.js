(() => {
  'use strict';
  const link=document.getElementById('operator-link');
  const description=document.getElementById('operator-description');
  const automation=document.getElementById('automation-link');
  const automationDescription=document.getElementById('automation-description');
  function updateAutomation(available){
    if(available){automation.setAttribute('href','/automation/');automation.removeAttribute('aria-disabled');automation.classList.remove('disabled');}
    else{automation.removeAttribute('href');automation.setAttribute('aria-disabled','true');automation.classList.add('disabled');}
    automationDescription.textContent=available?'Develop and manage your automation system.':'TestCentrix Automation is unavailable.';
  }
  function update(available,message){
    if(available){link.setAttribute('href','/operator/');link.removeAttribute('aria-disabled');link.classList.remove('disabled');}
    else{link.removeAttribute('href');link.setAttribute('aria-disabled','true');link.classList.add('disabled');}
    description.textContent=message;
  }
  async function check(){
    const controller=new AbortController();
    const timeout=setTimeout(()=>controller.abort(),3000);
    try{
      const response=await fetch('/operator/status',{cache:'no-store',signal:controller.signal});
      if(!response.ok)throw Error('Unavailable');
      const status=await response.json();
      if(typeof status.hasScreens!=='boolean')throw Error('Invalid response');
      updateAutomation(true);
      update(status.hasScreens,status.hasScreens?'Monitor and operate your equipment.':'Screens are defined in TestCentrix Automation.');
    }catch{updateAutomation(false);update(false,'TestCentrix Automation is unavailable.');}
    finally{clearTimeout(timeout);setTimeout(check,5000);}
  }
  check();
})();
