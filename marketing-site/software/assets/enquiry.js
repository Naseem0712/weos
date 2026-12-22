(() => {
  'use strict';
  const form=document.querySelector('[data-enquiry]');
  if(!form)return;
  const status=form.querySelector('[data-enquiry-status]');
  const button=form.querySelector('button[type="submit"]');
  const preview=form.querySelector('[data-enquiry-preview]');
  const LIVE='https://weos.allukraft.com';
  const setStatus=(text,type)=>{status.textContent=text;status.dataset.status=type;status.focus();};
  if(window.location.origin!==LIVE){
    preview.hidden=false;
    return; // No personal information is collected on a preview origin.
  }
  button.disabled=false;
  form.addEventListener('submit',async event=>{
    event.preventDefault();
    if(!form.reportValidity()||button.disabled)return;
    const d=new FormData(form);
    const payload={};
    for(const k of ['name','email','phone','city','country','purpose','message','website'])payload[k]=String(d.get(k)||'');
    payload.source=window.location.pathname.replace(/\/$/,'');
    payload.consent=d.get('consent')==='yes';
    button.disabled=true;
    status.textContent='Sending enquiry…';
    status.dataset.status='pending';
    try{
      const response=await fetch('/software/enquiry',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload),credentials:'omit',cache:'no-store'});
      let result;
      try{result=await response.json();}catch(_){result=null;}
      if(response.status===201&&result?.ok===true&&typeof result.reference==='string'){
        form.reset();
        setStatus(result.message,'success');
      }else{
        setStatus(typeof result?.message==='string'?result.message:'Could not confirm submission. Your details remain in the form; please try again later.','error');
      }
    }catch(_){
      setStatus('Could not confirm submission because the connection failed. Your details remain in this form; please try again later.','error');
    }finally{button.disabled=false;}
  });
})();
