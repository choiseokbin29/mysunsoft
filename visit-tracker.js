/* 피프티·마이선스파 익명 방문 기록 — IP 원문·쿠키 없음, 화면 동작에 영향 없음, 같은 탭 같은 경로 30분 중복 방지 */
(function(){try{
var w=window,d=document,n=navigator;if(!w||!d||!n)return;
var ua=n.userAgent||'';if(/bot|crawl|spider|slurp|bingpreview|yandex|baidu|duckduck|facebookexternalhit|kakaotalk-scrap|whatsapp|telegrambot|headless|lighthouse|pagespeed|preview/i.test(ua)||n.webdriver)return;
var h=(location.hostname||'').toLowerCase();if(/^(localhost|127\.|0\.0\.0\.0)/.test(h))return;
var site=h.indexOf('fifty')>-1?'fifty':(h.indexOf('mysunspa')>-1||h.indexOf('mysunsoft')>-1?'mysunspa':'');if(!site)return;
var p=location.pathname||'/';if(/^\/(visits|admin)(\/|$)/.test(p))return;
try{var s=JSON.parse(sessionStorage.getItem('__vt_seen')||'{}');if(s.p===p&&Date.now()-(s.t||0)<18e5)return;sessionStorage.setItem('__vt_seen',JSON.stringify({p:p,t:Date.now()}));}catch(e){}
var ref='direct',rh='';try{var r=d.referrer||'';if(r)rh=new URL(r).hostname.toLowerCase().replace(/^www\./,'');}catch(e){}
if(rh){
  if(rh===h||rh===h.replace(/^www\./,'')||(site==='fifty'&&rh==='fifty-liard.vercel.app')||(site==='mysunspa'&&(rh==='mysunspa.vercel.app'||rh==='mysunsoft-q58z.vercel.app')))ref='internal';
  else{var m={youtube:1,youtu:1,tiktok:1,instagram:1,threads:1,x:1,twitter:1,t:1,facebook:1,fb:1,naver:1,google:1,daum:1,kakao:1,band:1,linkedin:1,pinterest:1,reddit:1,telegram:1},q=rh.split('.'),a=q[0],k=q.length>1?q[q.length-2]:q[0],hit=m[a]?a:(m[k]?k:'');ref=hit?((hit==='twitter'||hit==='t')?'x':(hit==='youtu'?'youtube':(hit==='fb'?'facebook':hit))):rh;}
}
var u='';try{var qs=new URLSearchParams(location.search);u=(qs.get('utm_source')||qs.get('utm_medium')||'').trim().toLowerCase().slice(0,60);}catch(e){}
if(ref==='direct'&&u)ref=u.replace(/[^a-z0-9._-]/g,'')||'direct';
var mob=/Mobi|Android|iPhone|iPad|iPod|Windows Phone|BlackBerry|Opera Mini/i.test(ua)||(w.innerWidth||0)<=760;
var b=JSON.stringify({site:site,path:p.slice(0,300),ref:ref.slice(0,80),device:mob?'mobile':'desktop',lang:(n.language||d.documentElement.getAttribute('lang')||'').slice(0,16),utm:u.replace(/[^a-z0-9._-]/g,'')});
var url='https://mysunspa.vercel.app/api/visit';
try{if(n.sendBeacon){var bl=new Blob([b],{type:'text/plain;charset=UTF-8'});if(n.sendBeacon(url,bl))return;}}catch(e){}
try{if(w.fetch)w.fetch(url,{method:'POST',mode:'cors',keepalive:true,headers:{'Content-Type':'text/plain;charset=UTF-8'},body:b}).catch(function(){});}catch(e){}
}catch(e){}})();
