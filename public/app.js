const $ = id => document.getElementById(id);
const base = '/api/matches/demo/';
let token = sessionStorage.token || '', ball, recent = [], messages = [], signup = false;
async function api(url, data) {
  const response = await fetch(url, {method:data ? 'POST':'GET',headers:{'Content-Type':'application/json',Authorization:'Bearer '+token},body:data ? JSON.stringify(data):undefined});
  if (!response.ok) throw Error((await response.text()).slice(0,180));
  return response.json();
}
function item(text) { const li=document.createElement('li'); li.textContent=text; return li; }
function list(id, texts, empty) { $(id).replaceChildren(...(texts.length?texts:[empty]).map(item)); }
function leaderboard(entries) { list('leaders', entries.map((x,i)=>(i+1)+'. '+x.name+' · '+x.points+' pts'), 'First points appear after an over closes.'); }
function chatList() { list('messages',messages.map(x=>x.name+' · '+x.text),'Start the conversation.'); }
function outcomeBadge(outcome) {
  const badge=document.createElement('b');
  badge.textContent=outcome;
  badge.className='delivery';
  if(outcome==='W') badge.classList.add('wicket');
  if(outcome==='4'||outcome==='6') badge.classList.add('boundary');
  if(outcome==='Wd'||outcome==='Nb') badge.classList.add('extra');
  return badge;
}
function paint() {
  const lastSix=recent.filter(x=>x.innings===ball.innings).slice(0,6).reverse();
  $('recentBalls').replaceChildren(...lastSix.map(x=>outcomeBadge(x.outcome)));
  $('team').textContent=ball.team+' · Innings '+ball.innings;
  $('total').textContent=ball.runs+'/'+ball.wickets;
  $('details').textContent=ball.overs+' overs   ·   RR '+ball.runRate+(ball.target?'   ·   Target '+ball.target:'');
  $('window').textContent='Innings '+ball.nextInnings+' · Over '+ball.nextOver;
  $('feed').replaceChildren(...recent.map(x=>{
    const li=item(''), time=document.createElement('small'), badge=outcomeBadge(x.outcome), line=document.createElement('span');
    time.textContent=x.overs; badge.textContent=x.outcome; line.textContent=x.commentary; li.append(time,badge,line); return li;
  }));
}
function accept(x) {
  if (x.type==='ball' && (!ball || x.seq>ball.seq)) {
    ball=x; recent=[x,...recent].slice(0,18); paint(); localStorage.setItem("scorecard",JSON.stringify(recent));
  } else if(x.type==='summary') { showSummary(x);
  } else if(x.type==='commentary') {
    const event=recent.find(y=>y.seq===x.seq); if(event){event.commentary=x.commentary;paint();}
  } else if(x.type==='chat') {
    messages=[...messages.filter(m=>m.id!==x.id),x].slice(-50); chatList();
  } else if(x.type==='leaderboard') leaderboard(x.leaderboard);
}
async function connect() {
  try {
    if(!ball || !recent.length){
      const snapshot=(await api('/api/matches')).matches[0].latest;
      (await api(base+'balls?since='+Math.max(0,(snapshot.seq||0)-18))).balls.forEach(accept);
    }
    const socket=new WebSocket((location.protocol==='https:'?'wss://':'ws://')+location.host+'/ws?matchId=demo&since='+(ball?.seq||0));
    socket.onopen=async()=>{
      $('connection').textContent='● LIVE';
      try{
        const [history,board]=await Promise.all([api(base+'chat'),api(base+'leaderboard')]);
        messages=Array.from(new Map([...history.chat,...messages].map(m=>[m.id,m])).values()).sort((a,b)=>a.id-b.id).slice(-50);
        chatList();leaderboard(board.leaderboard);showSummary((await api(base+"summary")).summary);
      }catch(e){$('chatStatus').textContent=e.message;}
    };
    socket.onmessage=e=>accept(JSON.parse(e.data));
    socket.onclose=()=>{$('connection').textContent='Reconnecting…';setTimeout(connect,1000);};
  }catch(e){$('connection').textContent='Offline · retrying';setTimeout(connect,1500);}
}
let user=null;
function account() {
  $('account').textContent=user?'Sign out':'Sign in';
  $('identity').textContent=user?user.name+' · '+user.role:'';
  $('adminPanel').hidden=user?.role!=='admin';
}
function authMode(){
  const admin=$('portal').value==='admin';
  if(admin) signup=false;
  $('switchMode').hidden=admin;
  $('nameLabel').hidden=!signup;
  $('auth').elements.name.required=signup;
  $('authTitle').textContent=admin?'Admin sign in':signup?'Create fan account':'Fan sign in';
  $('submitAuth').textContent=signup?'Create account':'Sign in';
  $('switchMode').textContent=signup?'Use existing account':'Create fan account';
  $('authStatus').textContent='';
}
$('portal').onchange=authMode;
$('account').onclick=async()=>{
  if(!token) return $('dialog').showModal();
  try {await api('/api/auth/logout',{});}catch(e){$('adminStatus').textContent=e.message;}
  delete sessionStorage.token;token='';user=null;account();
};
$('close').onclick=()=>$('dialog').close();
$('switchMode').onclick=()=>{signup=!signup;authMode();};
$('auth').onsubmit=async e=>{
  e.preventDefault();
  try {
    const result=await api('/api/auth/'+(signup?'signup':'login'),Object.fromEntries(new FormData(e.target)));
    token=sessionStorage.token=result.token;user=result.user;account();
    e.target.reset();signup=false;authMode();$('dialog').close();
  } catch(err){$('authStatus').textContent=err.message;}
};
$('simulate').onclick=async()=>{
  $('simulate').disabled=true;
  try {const event=await api(base+'simulate',{});$('adminStatus').textContent='Delivery '+event.seq+' published.';}
  catch(e){$('adminStatus').textContent=e.message;}
  finally{$('simulate').disabled=false;}
};
function showSummary(summary){
  if(!summary)return;
  $('summaryTitle').textContent='Innings '+summary.innings;
  list('highlights',summary.highlights,'');
}
for(const bucket of ['0-5','6-10','11+']){
  const btn=document.createElement('button');btn.textContent=bucket; btn.setAttribute('aria-label','Predict '+bucket+' runs');
  btn.onclick=async()=>{if(!token)return $('dialog').showModal();if(!ball)return;
    try{const r=await api(base+'predictions',{innings:ball.nextInnings,over:ball.nextOver,bucket});
      $('pickStatus').textContent='Picked '+bucket+' for innings '+r.innings+', over '+r.over+'.';
    }catch(e){$('pickStatus').textContent=e.message;}
  };$('buckets').append(btn);
}
for(const [form,status] of [['chat','chatStatus'],['ask','answer']]){
  $(form).onsubmit=async e=>{e.preventDefault();if(form==='chat'&&!token)return $('dialog').showModal();
    $(status).textContent='Sending…';
    try{const r=await api(base+form,Object.fromEntries(new FormData(e.target)));$(status).textContent=r.answer||'Sent';if(form==='chat')e.target.reset();}
    catch(err){$(status).textContent=err.message;}
  };
}
async function boot(){
  try{const saved=JSON.parse(localStorage.getItem('scorecard')||'[]');
    if(saved.length){recent=saved;ball=saved[0];paint();$('connection').textContent='Saved score · connecting';}
  }catch{}
  // Re-bootstrap history after a restart or a change of database.
  if(ball){ball=null; recent=[];}
  authMode();account();connect();
  if(token){try{user=(await api('/api/auth/me')).user;account();}catch(e){delete sessionStorage.token;token='';account();}}
}
const Speech=window.SpeechRecognition||window.webkitSpeechRecognition;
if(Speech){
  $('voice').hidden=false;
  $('voice').onclick=()=>{
    const speech=new Speech();speech.lang='en-IN';
    speech.onresult=e=>{$('ask').elements.question.value=e.results[0][0].transcript;$('ask').requestSubmit();};
    speech.onerror=e=>{$('answer').textContent='Microphone: '+e.error;};speech.start();
  };
}
if('serviceWorker' in navigator)navigator.serviceWorker.register('/sw.js').catch(()=>{});
$('alerts').onclick=async()=>{
  try{
    if(!('PushManager' in window))throw Error('This browser does not support Web Push.');
    const cfg=await api('/api/push/key');
    if(!cfg.key)throw Error('The host has not enabled wicket alerts yet.');
    if(await Notification.requestPermission()!=='granted')throw Error('Notification permission is required.');
    const reg=await navigator.serviceWorker.ready;
    const key=Uint8Array.from(atob(cfg.key.replace(/-/g,'+').replace(/_/g,'/')),c=>c.charCodeAt(0));
    const sub=await reg.pushManager.getSubscription()||await reg.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:key});
    await api('/api/push/subscribe',sub.toJSON());$('alertStatus').textContent='Wicket alerts enabled.';
  }catch(e){$('alertStatus').textContent=e.message;}
};
boot();
