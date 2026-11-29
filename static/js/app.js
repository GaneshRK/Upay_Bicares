document.addEventListener('DOMContentLoaded',()=>{
  document.querySelectorAll('form').forEach(form=>form.addEventListener('submit',event=>{
    const submitter=event.submitter;
    // The clicked button may carry business-critical values (for example
    // decision=verify/reject). Disabled controls are omitted from form data,
    // so mirror the submitter into a hidden field before disabling it.
    if(submitter && submitter.name && !submitter.disabled){
      const hidden=document.createElement('input');
      hidden.type='hidden'; hidden.name=submitter.name; hidden.value=submitter.value;
      hidden.dataset.submitterMirror='true'; form.appendChild(hidden);
    }
    const btn=submitter || form.querySelector('button[type=submit],button:not([type])');
    if(btn && !btn.dataset.noBusy){
      btn.dataset.original=btn.innerHTML; btn.disabled=true; btn.innerHTML='Please wait…';
      window.setTimeout(()=>{btn.disabled=false;btn.innerHTML=btn.dataset.original||'Submit';},8000);
    }
  }));
});
