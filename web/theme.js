(function(){
  var K='saig-theme', root=document.documentElement;
  var mq=window.matchMedia?window.matchMedia('(prefers-color-scheme: dark)'):null;
  function stored(){try{var v=localStorage.getItem(K);return v==='light'||v==='dark'?v:null}catch(e){return null}}
  function label(){var m=root.dataset.theme==='dark'?'dark':'light',b=document.getElementById('themeToggle');if(!b)return;b.textContent=m==='dark'?'浅色':'深色';b.setAttribute('aria-label',m==='dark'?'切换到浅色主题':'切换到深色主题');b.title=b.getAttribute('aria-label')}
  function set(m,save){root.dataset.theme=m;if(save){try{localStorage.setItem(K,m)}catch(e){}}label()}
  set(stored()||root.dataset.theme||(mq&&mq.matches?'dark':'light'),false);
  if(mq&&mq.addEventListener)mq.addEventListener('change',function(e){if(!stored())set(e.matches?'dark':'light',false)});
  document.addEventListener('click',function(e){var t=e.target&&e.target.closest?e.target.closest('#themeToggle'):null;if(t)set(root.dataset.theme==='dark'?'light':'dark',true)});
  document.addEventListener('DOMContentLoaded',label);
})();
