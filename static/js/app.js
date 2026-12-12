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

/* V12.9.2.1 – keep the navigation available and dismiss an open mobile menu
   whenever the user leaves the menu, navigates, or starts scrolling. */
document.addEventListener('DOMContentLoaded', () => {
  const nav = document.getElementById('nav');
  if (!nav || !window.bootstrap || !window.bootstrap.Collapse) return;

  const toggle = document.querySelector('[data-bs-target="#nav"]');
  const isMobile = () => window.matchMedia('(max-width: 991.98px)').matches;
  const closeMenu = () => {
    if (isMobile() && nav.classList.contains('show')) {
      window.bootstrap.Collapse.getOrCreateInstance(nav).hide();
    }
  };

  nav.querySelectorAll('a').forEach(link => {
    link.addEventListener('click', closeMenu);
  });

  // Any click outside the expanded menu closes it; clicking the toggle itself
  // is left to Bootstrap so the user can open/close it normally.
  document.addEventListener('click', event => {
    if (!isMobile() || !nav.classList.contains('show')) return;
    if (nav.contains(event.target) || (toggle && toggle.contains(event.target))) return;
    closeMenu();
  });

  // Close immediately when the user attempts to scroll, including touch and wheel.
  const closeOnScrollIntent = () => closeMenu();
  window.addEventListener('wheel', closeOnScrollIntent, { passive: true });
  window.addEventListener('touchmove', closeOnScrollIntent, { passive: true });
  window.addEventListener('scroll', closeOnScrollIntent, { passive: true });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape') closeMenu();
  });
});
