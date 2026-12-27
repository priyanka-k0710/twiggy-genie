import React, {useEffect, useRef, useState} from 'react';
import {createRoot} from 'react-dom/client';
import {Sparkles, Send, ShoppingBag, MapPin, ShieldCheck, ChevronDown, ChefHat, Clock, Radio, CircleCheck, UserRound, LogOut, Utensils, X, Truck, Zap, Settings, ArrowUpRight, Mic, Volume2} from 'lucide-react';
import './style.css';

const cities=['Bengaluru','Mumbai','Delhi','Hyderabad','Chennai','Pune'];
const allergies=['peanut','tree_nut','dairy','egg','gluten','soy','shellfish'];
const defaultProfile={city:'Bengaluru',diet:'veg',allergens:['peanut'],budget:300,address:''};
const starters=[
  {icon:'🌶️',title:'Spicy & affordable',text:'Something spicy under ₹300 in 30 minutes, no peanuts, vegetarian'},
  {icon:'🥗',title:'Light Jain lunch',text:'Get me a light Jain lunch'},
  {icon:'🍱',title:'Browse the menu',text:'Show vegetarian options under ₹300'},
  {icon:'🍨',title:'A sweet treat',text:'A dessert under ₹150'},
  {icon:'🕒',title:'What’s good now?',text:'Suggest food for right now under ₹300'},
  {icon:'💬',title:'Try Hinglish',text:'Mujhe teekha shakahari kuch 300 se kam, bina moongfali'}
];
const money=n=>'₹'+Number(n||0).toLocaleString('en-IN');
async function request(path,method='GET',body,token){
  const r=await fetch(path,{method,headers:{...(body?{'Content-Type':'application/json'}:{}),...(token?{Authorization:'Bearer '+token}:{})},body:body?JSON.stringify(body):undefined});
  const data=await r.json();
  if(!r.ok) throw new Error(typeof data.detail==='string'?data.detail:'Please check the form and try again.');
  return data;
}
function ProfileFields({profile,setProfile}){
  const edit=(k,v)=>setProfile(p=>k==='city'?{...p,city:v,lat:null,lng:null}:{...p,[k]:v});
  return <div className="profile-fields">
    <label>Delivery city<select value={profile.city} onChange={e=>edit('city',e.target.value)}>{cities.map(c=><option key={c}>{c}</option>)}</select></label>
    <label>Delivery address <small>(optional · simulated)</small><input placeholder="e.g. Indiranagar, near metro" value={profile.address||''} onChange={e=>edit('address',e.target.value)} maxLength={300}/></label>
    <label>Dietary preference<select value={profile.diet} onChange={e=>edit('diet',e.target.value)}><option value="veg">Vegetarian</option><option value="jain">Jain</option><option value="eggetarian">Eggetarian</option><option value="nonveg">Non-vegetarian / all foods</option></select></label>
    <label>Default budget (₹)<input type="number" min="1" max="100000" value={profile.budget} onChange={e=>edit('budget',Number(e.target.value))}/></label>
    <label>Allergens to avoid</label><div className="pills">{allergies.map(a=><button className={'pill '+(profile.allergens.includes(a)?'selected':'')} type="button" key={a} onClick={()=>edit('allergens',profile.allergens.includes(a)?profile.allergens.filter(x=>x!==a):[...profile.allergens,a])}>{a.replace('_',' ')}</button>)}</div>
    <details className="location-details"><summary>Optional delivery coordinates</summary><div className="coordinate-fields"><label>Latitude<input type="number" step="any" min="-90" max="90" placeholder="12.9716" value={profile.lat??''} onChange={e=>edit('lat',e.target.value===''?null:Number(e.target.value))}/></label><label>Longitude<input type="number" step="any" min="-180" max="180" placeholder="77.5946" value={profile.lng??''} onChange={e=>edit('lng',e.target.value===''?null:Number(e.target.value))}/></label></div></details>
    <p className="subtle">ETA uses your supplied coordinates or a city-centre estimate. Use fictional details for this demo.</p>
  </div>
}
function App(){
  const [provider,setProvider]=useState(false);
  useEffect(()=>{request('/api/capabilities').then(r=>setProvider(r.provider_configured)).catch(()=>{})},[]);
  const [token,setToken]=useState(()=>sessionStorage.getItem('twiggy-token')||'');
  const [profile,setProfile]=useState(defaultProfile);
  const [draftProfile,setDraftProfile]=useState(defaultProfile);
  const [authMode,setAuthMode]=useState('demo');
  const [authModal,setAuthModal]=useState(!token);
  const [profileModal,setProfileModal]=useState(false);
  const [email,setEmail]=useState(''),[password,setPassword]=useState('');
  const [formError,setFormError]=useState(''),[busy,setBusy]=useState(false);
  const [messages,setMessages]=useState([]),[cart,setCart]=useState({items:[],total:0,budget:300});
  const [input,setInput]=useState(''),[sending,setSending]=useState(false);
  const [order,setOrder]=useState(null),[orderStatus,setOrderStatus]=useState('');
  const [awaiting,setAwaiting]=useState(false);
  const [drawer,setDrawer]=useState(false),[voice,setVoice]=useState(false);
  const end=useRef(null),latestStatus=useRef('');
  const reset=()=>{setMessages([]);setCart({items:[],total:0,budget:profile.budget});setOrder(null);setAwaiting(false);latestStatus.current='';};
  useEffect(()=>{if(!token)return;Promise.all([request('/api/profile','GET',null,token),request('/api/cart','GET',null,token)]).then(([p,c])=>{setProfile(p);setDraftProfile(p);setCart(c);}).catch(()=>{sessionStorage.removeItem('twiggy-token');setToken('');setAuthModal(true)})},[token]);
  useEffect(()=>{end.current?.scrollIntoView({behavior:sending?'auto':'smooth'})},[messages,sending]);
  useEffect(()=>{
    if(!token||!order)return;
    const ctl=new AbortController();
    async function track(){
      try{
        const response=await fetch('/api/orders/'+order+'/events',{headers:{Authorization:'Bearer '+token},signal:ctl.signal});
        if(!response.ok)throw new Error('Tracking unavailable');
        const reader=response.body.getReader(), decoder=new TextDecoder();
        let buffer='';
        while(true){
          const {value,done}=await reader.read();
          buffer+=decoder.decode(value||new Uint8Array(),{stream:!done});
          const events=buffer.split('\n\n');buffer=events.pop()||'';
          for(const line of events){
            if(!line.startsWith('data: '))continue;
            const current=JSON.parse(line.slice(6));setOrderStatus(current.status);
            if(latestStatus.current&&latestStatus.current!==current.status) setMessages(m=>[...m,{role:'system',text:'Order update · '+current.status.replaceAll('_',' ')}]);
            latestStatus.current=current.status;
          }
          if(done)break;
        }
      }catch(e){if(e.name!=='AbortError')setOrderStatus(s=>s||'TRACKING UNAVAILABLE')}
    }
    track();return()=>ctl.abort();
  },[token,order]);
  function logout(){sessionStorage.removeItem('twiggy-token');setToken('');setAuthModal(true);setAuthMode('demo');reset()}
  async function authenticate(e){
    e.preventDefault();setBusy(true);setFormError('');
    try{
      const url=authMode==='demo'?'/api/eval/token':'/api/auth/'+authMode;
      const body=authMode==='demo'?draftProfile:authMode==='signup'?{email,password,profile:draftProfile}:{email,password};
      const result=await request(url,'POST',body);
      reset();sessionStorage.setItem('twiggy-token',result.token);setToken(result.token);setProfile(result.profile);setDraftProfile(result.profile);
      setCart({items:[],total:0,budget:result.profile.budget});setAuthModal(false);setPassword('');
    }catch(e){setFormError(e.message)}finally{setBusy(false)}
  }
  async function saveProfile(e){
    e.preventDefault();setBusy(true);setFormError('');
    try{const p=await request('/api/profile','PUT',draftProfile,token);setProfile(p);setCart(await request('/api/cart','GET',null,token));setAwaiting(false);setProfileModal(false)}
    catch(e){setFormError(e.message)}finally{setBusy(false)}
  }
  async function send(text=input){
    text=text.trim();if(!text||sending)return;
    if(!token){setAuthModal(true);return}
    setInput('');setSending(true);setAwaiting(false);
    const id=Date.now();
    setMessages(m=>[...m,{role:'user',text},{id,role:'assistant',text:'',trace:[],loading:true}]);
    const patch=fn=>setMessages(m=>m.map(x=>x.id===id?fn(x):x));
    try{
      const response=await fetch('/api/chat',{method:'POST',headers:{'Content-Type':'application/json',Authorization:'Bearer '+token},body:JSON.stringify({message:text})});
      if(!response.ok)throw new Error('Could not connect to Genie.');
      const reader=response.body.getReader();const decoder=new TextDecoder();let buffer='';
      function consume(line){
        if(!line.startsWith('data: '))return;
        const e=JSON.parse(line.slice(6));
        if(e.type==='tool'){
          patch(m=>{const trace=[...m.trace];if(e.status==='running')trace.push(e);else{const n=trace.findLastIndex(t=>t.name===e.name&&t.status==='running');if(n>=0)trace[n]=e;else trace.push(e);}return {...m,trace}});
        }else if(e.type==='delta'){patch(m=>({...m,text:m.text+e.text}))}
        else if(e.type==='done'){
          patch(m=>({...m,text:e.reply,loading:false,mode:e.metrics?.mode,suggestions:e.suggestions||[]}));
          setCart(e.cart);setAwaiting(e.awaiting_confirmation);
          if(e.last_order&&e.last_order!==order){setOrder(e.last_order);latestStatus.current='PLACED';setOrderStatus('PLACED')}
        }else if(e.type==='error'){patch(m=>({...m,text:e.message,loading:false}))}
      }
      while(true){const {done,value}=await reader.read();buffer+=decoder.decode(value||new Uint8Array(),{stream:!done});const lines=buffer.split('\n\n');buffer=lines.pop()||'';for(const line of lines)consume(line.trim());if(done)break}
      if(buffer.trim())consume(buffer.trim());
      patch(m=>({...m,loading:false}));
    }catch(e){patch(m=>({...m,text:e.message,loading:false}))}finally{setSending(false)}
  }
  function dictate(){
    const SR=window.SpeechRecognition||window.webkitSpeechRecognition;
    if(!SR){setInput('Voice is not supported in this browser.');return}
    const recognition=new SR();recognition.lang='en-IN';recognition.interimResults=false;recognition.onstart=()=>setVoice(true);recognition.onend=()=>setVoice(false);
    recognition.onerror=()=>setVoice(false);recognition.onresult=e=>setInput(e.results[0][0].transcript);recognition.start();
  }
  function speak(text){if(window.speechSynthesis){speechSynthesis.cancel();let u=new SpeechSynthesisUtterance(text);u.lang='en-IN';speechSynthesis.speak(u)}}
  const showProfile=()=>{setDraftProfile(profile);setFormError('');setProfileModal(true)};
  return <div className="app">
    <header className="topbar">
      <div className="brand"><span className="logo"><Utensils size={22}/><Sparkles size={13} className="logo-spark"/></span><div><strong>Twiggy<span> Genie</span></strong><small>YOUR AI FOOD CONCIERGE</small></div></div>
      <div className="header-actions"><span className="location"><MapPin size={16}/>{profile.city}</span><span className="connected"><span/> MCP connected</span><button className="icon-button" title="Profile" onClick={showProfile} disabled={!token}><UserRound size={20}/></button><button className="icon-button mobile-cart" title="Open cart" onClick={()=>setDrawer(!drawer)}><ShoppingBag size={20}/>{cart.items.length>0&&<i>{cart.items.length}</i>}</button>{token&&<button className="icon-button" title="Log out" onClick={logout}><LogOut size={19}/></button>}</div>
    </header>
    <main className="workspace">
      <aside className="sidebar"><div className="eyebrow">YOUR ASSISTANT</div><div className="side-card"><span className="side-icon"><Sparkles size={20}/></span><div><b>Genie chat</b><small>Food discovery & ordering</small></div></div>
        <div className="eyebrow spaced">YOUR PREFERENCES</div><div className="preference"><span>Diet</span><b>{profile.diet}</b></div><div className="preference"><span>Budget</span><b>{money(profile.budget)}</b></div><div className="preference"><span>Avoid</span><b>{profile.allergens.map(a=>a.replace('_',' ')).join(', ')||'None'}</b></div>
        <button className="outline full" disabled={!token} onClick={showProfile}><Settings size={15}/> Edit profile</button>
        <div className="safety"><ShieldCheck size={21}/><div><b>Safety built in</b><p>Diet & allergens checked by the backend. You always confirm before ordering.</p></div></div>
        <div className="side-footer"><span className="dot"/> 120 restaurants · 6 cities<br/><span className="muted">India AI Open · Build demo</span></div>
      </aside>
      <section className="chat-panel">
        <div className="chat-header"><div className="assistant-avatar"><Sparkles size={24}/></div><div><h2>Genie</h2><p><span className="dot"/> Ready to help you order</p></div><span className="tag"><Zap size={13}/> {provider?'Gemini + MCP':'Rules + MCP'}</span></div>
        <div className="chat-scroll">
          {messages.length===0&&<div className="welcome"><span className="welcome-icon"><ChefHat size={37}/><Sparkles size={20}/></span><div className="eyebrow warm">HELLO, HUNGRY HUMAN!</div><h1>What are you <em>craving?</em></h1><p>Tell me what you feel like eating. I’ll find safe dishes, match your budget, and prepare your order for your approval.</p><div className="starters">{starters.map(s=><button key={s.title} onClick={()=>send(s.text)}><span>{s.icon}</span><div><b>{s.title}</b><small>{s.text}</small></div><ArrowUpRight size={16}/></button>)}</div><p className="welcome-note"><ShieldCheck size={15}/> Simulated orders only · no payment or real delivery</p></div>}
          {messages.map((m,i)=>m.role==='system'?<div className="system-message" key={i}><Truck size={15}/>{m.text}</div>:<div key={m.id||i} className={'message '+m.role}>
            {m.role==='assistant'&&<span className="message-avatar"><Sparkles size={18}/></span>}
            <div className="message-body">{m.role==='assistant'&&<div className="message-name">Genie {m.mode&&<span className="mode">{m.mode}</span>}</div>}
              {m.trace?.length>0&&<details className="trace" open={m.loading||undefined}><summary><Radio size={15}/> Agent trace <span>{m.trace.length} calls</span><ChevronDown size={14}/></summary><div>{m.trace.map((t,n)=><div key={n} className="trace-line"><span className={'trace-dot '+t.status}/><code>{t.name}</code><span>{t.status}</span>{Object.entries(t.args||{}).filter(([k,v])=>v!==null&&v!==''&&(!Array.isArray(v)||v.length)).length>0&&<small>{JSON.stringify(t.args)}</small>}</div>)}</div></details>}
              {(m.text||m.loading)&&<div className="bubble">{m.text||<span className="typing"><i/><i/><i/></span>}{m.role==='assistant'&&m.text&&!m.loading&&<button className="speak" title="Read reply aloud" onClick={()=>speak(m.text)}><Volume2 size={15}/></button>}</div>}
              {!!m.suggestions?.length&&<div className="food-options">{m.suggestions.map((item,n)=><button key={item.id} type="button" className="food-option" disabled={sending||messages.slice(i+1).some(x=>x.role==='user')} onClick={()=>send('choose '+(n+1))}>
                <span className="food-option-emoji">{item.veg_type==='veg'?'🥗':item.veg_type==='egg'?'🍳':'🍗'}</span>
                <span className="food-option-text"><b>{n+1}. {item.name}</b><small>{item.restaurant_name}</small><span className="option-tags"><span>⭐ {item.rating.toFixed(1)}</span><span><Clock size={12}/>{item.delivery_eta} min</span><span>{item.veg_type==='veg'?(item.jain_friendly?'Jain-friendly':'Veg'):item.veg_type==='egg'?'Egg':'Non-veg'}</span><span>Spice {item.spice_level}/5</span></span><small>Listed allergens: {item.allergens.map(a=>a.replace('_',' ')).join(', ')||'None listed'}</small></span>
                <span className="food-option-price"><b>{money(item.line_total)}</b><small>{item.quantity} × {money(item.price)}</small><span>Add to cart <ArrowUpRight size={12}/></span></span>
              </button>)}</div>}
            </div>
          </div>)}
          {awaiting&&!sending&&<div className="confirmation-actions"><button onClick={()=>send('yes')} className="primary small"><CircleCheck size={17}/> Yes, confirm</button><button onClick={()=>send('no')} className="outline">Not now</button></div>}
          <div ref={end}/>
        </div>
        <div className="composer"><form onSubmit={e=>{e.preventDefault();send()}}><button type="button" title="Voice input" aria-label="Voice input" className={'icon-button '+(voice?'recording':'')} onClick={dictate}><Mic size={20}/></button><input value={input} onChange={e=>setInput(e.target.value)} placeholder="Try: spicy vegetarian food under ₹300…" maxLength={1500} aria-label="Message Genie"/><button className="send" disabled={!input.trim()||sending} title="Send message"><Send size={19}/></button></form><small><ShieldCheck size={12}/> {provider?'Food request text may be sent to Gemini. Use fictional details.':'Tool actions are visible. Orders require your confirmation.'}</small></div>
      </section>
      <aside className={'cart-panel '+(drawer?'visible':'')}><div className="cart-head"><h2><ShoppingBag size={23}/> Your cart <span>{cart.items.reduce((n,i)=>n+i.quantity,0)}</span></h2><button className="icon-button drawer-close" onClick={()=>setDrawer(false)}><X size={20}/></button><p>Updates as Genie uses MCP tools.</p>{cart.items.length>0&&<button type="button" className="clear-cart" disabled={sending} onClick={()=>send('clear cart')}>Clear cart</button>}</div>
        {cart.items.length===0?<div className="empty"><span><ShoppingBag size={36}/></span><h3>Your cart is empty</h3><p>Ask Genie to find something delicious and it’ll appear here.</p></div>:<div className="cart-items">{cart.items.map(i=><div className="cart-item" key={i.id}><span className="food-image">{i.veg_type==='veg'?'🥗':i.veg_type==='egg'?'🍳':'🍗'}</span><div><b>{i.name}</b><small>{i.restaurant_name}</small><div className="item-meta"><span>{i.quantity} × {money(i.price)}</span><span><Clock size={12}/>{i.delivery_eta}m</span></div><div className="cart-allergens">Spice {i.spice_level}/5 · {i.jain_friendly?'Jain-friendly':i.veg_type==='veg'?'Veg':i.veg_type}</div><div className="cart-allergens">Listed allergens: {i.allergens.map(a=>a.replace('_',' ')).join(', ')||'None listed'}</div></div><strong>{money(i.line_total)}</strong></div>)}</div>}
        <div className="cart-summary"><div className="price-row"><span>Subtotal</span><b>{money(cart.total)}</b></div><div className="price-row"><span>Default budget</span><b>{money(profile.budget)}</b></div><div className="budget-meter"><div style={{width:Math.min(100,100*cart.total/Math.max(1,profile.budget))+'%',background:cart.over_budget?'#c34b31':undefined}}/></div>{cart.over_budget&&<p className="warning">Over your default budget. An extra confirmation is required.</p>}{cart.items.length>0&&<div className="eta"><Clock size={16}/> Estimated delivery: {cart.delivery_eta} min</div>}<div className="total"><span>Total</span><strong>{money(cart.total)}</strong></div><p className="subtle">No real payments or deliveries.</p>{awaiting&&<button className="primary full" disabled={sending} onClick={()=>send('yes')}>Confirm in chat <ArrowUpRight size={17}/></button>}</div>
        {order&&<div className="tracking"><div className="eyebrow">LIVE ORDER STATUS</div><h3><Truck size={18}/> {orderStatus.replaceAll('_',' ')}</h3><code>{order}</code><div className="trackbar">{['PLACED','ACCEPTED','PREPARING','OUT_FOR_DELIVERY','DELIVERED'].map((s,i)=><span key={s} className={i<=['PLACED','ACCEPTED','PREPARING','OUT_FOR_DELIVERY','DELIVERED'].indexOf(orderStatus)?'active':''}/>)}</div><small>Simulated timeline · live server events</small><div className="order-actions">{['PLACED','ACCEPTED'].includes(orderStatus)&&<button className="outline" disabled={sending} onClick={()=>send('cancel order')}>Cancel order</button>}{orderStatus!=='CANCELLED'&&<button className="outline" disabled={sending||cart.items.length>0} onClick={()=>send('my usual')}>Repeat usual</button>}</div></div>}
        <div className="cart-footer"><ShieldCheck size={16}/> Protected by deterministic guardrails · simulated data</div>
      </aside>
    </main>
    {(authModal||profileModal)&&<div className="overlay"><div className="modal" role="dialog" aria-modal="true" aria-label={profileModal?'Edit profile':'Start Twiggy Genie'}>
      <div className="modal-header"><span className="assistant-avatar"><Sparkles size={26}/></span><h2>{profileModal?'Your food preferences':'Meet your Genie'}</h2><p>{profileModal?'Diet and allergy preferences apply to every tool.':'Start an anonymous demo or create a personal account.'}</p>{profileModal&&<button className="icon-button modal-close" onClick={()=>setProfileModal(false)}><X/></button>}</div>
      {!profileModal&&<div className="segmented">{['demo','signup','login'].map(m=><button key={m} onClick={()=>{setAuthMode(m);setFormError('')}} className={authMode===m?'active':''}>{m==='demo'?'Quick demo':m==='signup'?'Sign up':'Log in'}</button>)}</div>}
      <form onSubmit={profileModal?saveProfile:authenticate}>
        {!profileModal&&authMode!=='demo'&&<><label>Email<input type="email" required value={email} onChange={e=>setEmail(e.target.value)} placeholder="name@example.com"/></label><label>Password<input type="password" minLength={8} required value={password} onChange={e=>setPassword(e.target.value)} placeholder="At least 8 characters"/></label></>}
        {(profileModal||authMode!=='login')&&<ProfileFields profile={draftProfile} setProfile={setDraftProfile}/>}
        {formError&&<p className="warning">{formError}</p>}
        <button className="primary full" disabled={busy}>{busy?'Working…':profileModal?'Save preferences':authMode==='demo'?'Start safe demo':authMode==='signup'?'Create account':'Log in'}<ArrowUpRight size={17}/></button>
      </form>
    </div></div>}
  </div>
}
createRoot(document.getElementById('root')).render(<App/>);
