/* Статистика владельца (приватная /stats): бикон визита лендинга в auth.
   Только на portal-хосте; шлётся sendBeacon (text/plain — без preflight), ответ не читается. */
(function(){
  try{
    var host=location.hostname;
    if(host.indexOf("portal.")!==0) return;
    var authHost="auth."+host.slice("portal.".length);
    var payload=JSON.stringify({path:"/",ref:document.referrer||""});
    if(navigator.sendBeacon) navigator.sendBeacon("https://"+authHost+"/track", new Blob([payload],{type:"text/plain"}));
  }catch(e){}
})();

/* Конфигуратор проектов, фильтры и плавный скролл — из макета G (терракот). */
var cards=document.querySelectorAll("#planCards .plan");
function selectCard(c){
  cards.forEach(function(x){x.classList.remove("sel")});
  c.classList.add("sel");
  document.getElementById("cfgName").textContent=c.dataset.name;
  document.getElementById("cfgHost").textContent=c.dataset.host;
  document.getElementById("cfgStack").textContent=c.dataset.stack;
  document.getElementById("cfgStatus").textContent=c.dataset.status;
  var gh=document.getElementById("cfgGh"); gh.innerHTML=c.dataset.gh ? '<a href="'+c.dataset.gh+'" target="_blank" rel="noopener">GitHub &#8599;</a>' : "закрытое демо";
  document.getElementById("cfgGo").href=c.dataset.url;
}
cards.forEach(function(c){
  c.addEventListener("click",function(e){if(e.target.closest("a"))return;selectCard(c)});
  c.addEventListener("keydown",function(e){if(e.key==="Enter"||e.key===" "){e.preventDefault();selectCard(c)}});
});
document.querySelectorAll(".filt button").forEach(function(b){
  b.addEventListener("click",function(){
    document.querySelectorAll(".filt button").forEach(function(x){x.setAttribute("aria-pressed","false")});
    b.setAttribute("aria-pressed","true");
    var f=b.dataset.f;
    cards.forEach(function(c){c.style.display=(f==="all"||c.dataset.type===f)?"":"none"});
  });
});
// Плавный скролл к якорю: разгон -> замедление (easeInOutCubic), быстро и заметно
(function(){
  function easeInOut(t){return t<0.5 ? 4*t*t*t : 1-Math.pow(-2*t+2,3)/2}
  document.addEventListener("click",function(e){
    var a=e.target.closest ? e.target.closest('a[href^="#"]') : null;
    if(!a) return;
    var id=a.getAttribute("href");
    if(!id || id.length<2) return;
    var target=document.querySelector(id);
    if(!target) return;
    e.preventDefault();
    var from=window.scrollY;
    var to=target.getBoundingClientRect().top+from-60;
    var dist=Math.abs(to-from);
    if(dist<4) return;
    var dur=Math.min(900,Math.max(420,320+dist*0.4));
    var t0=null;
    function step(ts){
      if(!t0) t0=ts;
      var pr=Math.min(1,(ts-t0)/dur);
      window.scrollTo({top:from+(to-from)*easeInOut(pr),behavior:"instant"});
      if(pr<1) requestAnimationFrame(step);
    }
    requestAnimationFrame(step);
    try{history.pushState(null,"",id)}catch(err){}
  });
})();
