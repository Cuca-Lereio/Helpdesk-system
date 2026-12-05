"use strict";
const $ = id => document.getElementById(id);
const labels = {
  open:"Aberto", in_progress:"Em atendimento", resolved:"Resolvido", closed:"Encerrado",
  low:"Baixa", medium:"Média", high:"Alta", urgent:"Urgente",
  software:"Software", hardware:"Hardware", network:"Rede", access:"Acessos", other:"Outros",
  employee:"Funcionário", technician:"Técnico", admin:"Administrador"
};
let token = null, user = null, allTickets = [], allUsers = [], selected = null;
const SYNC_INTERVAL = 5000;
const TICKET_PAGE_SIZE = 50;
let ticketPage=0, ticketHasMore=false, ticketQueryTimer=null;
let historyHasMore=false;
const ticketHistoryCache=new Map();
const ticketScrollPositions = new Map();
const nearBottom = el => el.scrollHeight - el.clientHeight - el.scrollTop <= 48;
let editingUser = null;
let notificationsSnapshot = null;
let noticeTimer = null;
const readThroughByTicket = new Map();
let busy = 0, polling = false, refreshRevision = 0, detailRevision = 0, detailPending = 0;
let dashboardSnapshot = null, detailActionsSnapshot = null, historySnapshot = null;
const same = (a,b) => JSON.stringify(a) === JSON.stringify(b);
const node = (tag, text, className) => {
  const e = document.createElement(tag);
  if (text !== undefined) e.textContent = text;
  if (className) e.className = className;
  return e;
};
const pill = key => node("span", labels[key] || key, "pill " + key);
const button = (text, action, className="quiet") => {
  const b = node("button", text, className);
  b.type = "button";
  b.addEventListener("click", async () => {
    b.disabled = true;
    try { await action(); } catch(e) { notify(e.message, true); }
    finally { b.disabled = false; }
  });
  return b;
};
const values = form => Object.fromEntries(new FormData(form));
function notify(message, bad=false) {
  clearTimeout(noticeTimer);
  noticeTimer=null;
  $("notice").textContent = message;
  $("notice").classList.toggle("bad", bad);
  $("notice").hidden = !message;
  if(message) noticeTimer=setTimeout(()=>{
    $("notice").hidden=true;
    $("notice").textContent="";
    noticeTimer=null;
  },bad?10000:4000);
}
function resetSession() {
  ticketScrollPositions.clear();
  ticketHistoryCache.clear(); historyHasMore=false;
  clearTimeout(ticketQueryTimer); ticketQueryTimer=null; ticketPage=0; ticketHasMore=false;
  for(const id of ["search","filter-status","filter-priority"])$(id).value="";
  readThroughByTicket.clear();
  token = null; user = null; allTickets = []; allUsers = []; selected = null; editingUser = null;
  $("edit-user-form").reset();
  refreshRevision++; detailRevision++;
  dashboardSnapshot = null; detailActionsSnapshot = null; historySnapshot = null;
  notificationsSnapshot = null; $("notification-list").replaceChildren(); $("notification-count").hidden = true;
  document.querySelectorAll("dialog[open]").forEach(d => d.close());
  $("app").hidden = true; $("login-screen").hidden = false;
  $("login-form").reset(); $("user-form").reset(); $("ticket-form").reset(); $("comment-form").reset();
  for (const id of ["ticket-list","recent","user-list","history","detail-actions","category-chart"]) $(id).replaceChildren();
  $("detail-title").textContent = ""; $("detail-description").textContent = "";
  $("detail-assignment").replaceChildren(); $("detail-status").replaceChildren();
  notify("");
}
async function api(path, options={}) {
  const headers = new Headers(options.headers || {});
  const active = token;
  headers.set("X-HelpDesk-Request", "1");
  if (options.body) headers.set("Content-Type", "application/json");
  const r = await fetch("/api" + path, {...options, headers, credentials:"same-origin", cache:"no-store"});
  if (!r.ok) {
    if (r.status === 401 && active && token === active) { resetSession(); $("login-error").textContent = "Sessão encerrada. Entre novamente."; }
    let d;
    try { d = (await r.json()).detail; } catch { d = null; }
    const error = new Error(typeof d === "string" ? d : r.status === 422 ? "Verifique os campos informados." : "Não foi possível concluir a operação.");
    error.status = r.status;
    throw error;
  }
  if (r.status === 204) return null;
  return r.json();
}
const send = (path, data, method="POST") => api(path,{method,body:JSON.stringify(data)});
function showPage(page) {
  if (!user || (page === "users" && user.role !== "admin")) return;
  for (const id of ["dashboard","tickets","users"]) $(id).hidden = id !== page;
  document.querySelectorAll(".nav-button").forEach(b => b.classList.toggle("active", b.dataset.page === page));
  $("page-title").textContent = {dashboard:"Visão geral",tickets:"Chamados",users:"Usuários"}[page];
}
async function withForm(form, fn, errorId) {
  const b = form.querySelector('[type="submit"]');
  b.disabled = true;
  busy++;
  if (errorId) $(errorId).textContent = "";
  try { await fn(); }
  catch(e) { if(errorId) $(errorId).textContent = e.message; else notify(e.message,true); }
  finally { busy--; b.disabled = false; }
}
async function enterSession(account){
  token = Symbol("session"); user = account;
  $("login-form").reset(); $("login-error").textContent="";
  $("account-name").textContent = user.name;
  $("account-role").textContent = labels[user.role];
  $("greeting").textContent = "Olá, " + user.name + ".";
  $("users-nav").hidden = user.role !== "admin";
  $("login-screen").hidden = true; $("app").hidden = false;
  showPage("dashboard");
  try { await refresh(); } catch(err) { notify(err.message,true); }
}
$("login-form").addEventListener("submit", e => {
  e.preventDefault();
  withForm(e.currentTarget, async () => {
    const data = await send("/auth/login",values($("login-form")));
    await enterSession(data.user);
  },"login-error");
});
$("logout").addEventListener("click", async () => {
  try { await api("/auth/logout",{method:"POST"}); resetSession(); }
  catch(e) { if(e.status===401)resetSession(); else notify("Não foi possível encerrar a sessão. Tente novamente.",true); }
});
document.querySelectorAll("[data-page]").forEach(b => b.addEventListener("click", () => showPage(b.dataset.page)));
document.querySelectorAll(".new-ticket").forEach(b => b.addEventListener("click", () => {
  $("ticket-form").reset(); $("ticket-error").textContent = ""; $("new-dialog").showModal();
}));
document.querySelectorAll(".close-dialog").forEach(b => b.addEventListener("click", () => b.closest("dialog").close()));
function requestTicketPage(){
  clearTimeout(ticketQueryTimer);
  refreshRevision++;
  ticketQueryTimer=setTimeout(()=>{
    ticketQueryTimer=null;
    if(token)void refresh().catch(e=>{if(token)notify(e.message,true);});
  },250);
}
for(const id of ["search","filter-status","filter-priority"]) $(id).addEventListener("input",()=>{
  ticketPage=0;requestTicketPage();
});
$("ticket-prev").addEventListener("click",()=>{if(ticketPage>0){ticketPage--;requestTicketPage();}});
$("ticket-next").addEventListener("click",()=>{if(ticketHasMore){ticketPage++;requestTicketPage();}});
function renderTickets() {
  const list = allTickets;
  $("ticket-prev").disabled=ticketPage===0;
  $("ticket-next").disabled=!ticketHasMore;
  $("ticket-page-label").textContent="Página "+(ticketPage+1);
  const tbody = $("ticket-list"); tbody.replaceChildren();
  for(const t of list) {
    const tr = node("tr"), first = node("td");
    first.append(button("#"+t.id+" · "+t.title,()=>openDetail(t.id),"link-btn"));
    const category=node("td",labels[t.category]), priority=node("td"), status=node("td");
    priority.append(pill(t.priority)); status.append(pill(t.status));
    const action=node("td"), controls=node("div",undefined,"ticket-row-actions");
    controls.append(button("Abrir",()=>openDetail(t.id)));
    if(canCloseTicket(t))controls.append(button("Encerrar",()=>closeTicket(t),"quiet danger"));
    action.append(controls);
    tr.append(first,category,priority,status,node("td",t.assignee || "Não atribuído"),action);tbody.append(tr);
  }
  $("empty-tickets").hidden = list.length !== 0;
}
function renderDashboard(d) {
  for(const k of Object.keys(d.counts)) $("count-"+k).textContent=d.counts[k];
  const chart=$("category-chart");chart.replaceChildren();
  for(const [k,v] of Object.entries(d.categories)) {
    const line=node("div",undefined,"chart-row"), p=node("progress");
    p.max=Math.max(1,d.total);p.value=v;p.setAttribute("aria-label",labels[k]);
    line.append(node("span",labels[k]),p,node("strong",String(v)));chart.append(line);
  }
  const recent=$("recent");recent.replaceChildren();
  const recentTickets=d.recent||[];
  if(!recentTickets.length) recent.append(node("p","Nenhum chamado registrado.","empty"));
  for(const t of recentTickets) {
    const row=node("div",undefined,"recent-row"), copy=node("div");
    copy.append(button("#"+t.id+" · "+t.title,()=>openDetail(t.id),"link-btn"),node("small",t.requester));
    row.append(copy,pill(t.status));recent.append(row);
  }
}
function renderUsers(){
  const list=$("user-list");list.replaceChildren();
  for(const u of allUsers){
    const row=node("div",undefined,"user-row"),copy=node("div");
    copy.append(node("strong",u.name),node("small",u.username+" · "+u.department));
    const controls=node("div",undefined,"user-controls");
    controls.append(pill(u.role));
    if(u.active===false){
      controls.append(node("span","Desativado","pill closed"),button("Reativar",()=>changeAccountAccess(u.id,true)));
    }else{
      controls.append(button(u.id===user.id?"Meu perfil":"Editar",()=>openUserEditor(u.id)));
      if(u.id!==user.id)controls.append(button("Desativar",()=>changeAccountAccess(u.id,false),"quiet danger"));
    }
    row.append(copy,controls);list.append(row);
  }
}
async function changeAccountAccess(id,activate){
  const target=allUsers.find(u=>u.id===id);
  if(!target || !user || user.role!=="admin" || id===user.id)return;
  const active=token;
  const accepted=await confirmAction(activate?"Reativar usuário":"Desativar usuário",
    activate?"Restaurar o acesso de "+target.name+"?":"Bloquear o acesso de "+target.name+"? Chamados não encerrados atribuídos a essa conta voltarão à fila. O histórico será mantido.",
    activate?"Reativar usuário":"Desativar usuário",activate?"positive":"danger");
  if(!accepted || token!==active)return;
  busy++;
  try{
    const result=activate?await send("/users/"+id+"/reactivate",{}):await api("/users/"+id,{method:"DELETE"});
    if(token!==active)return;
    if($("edit-user-dialog").open)$("edit-user-dialog").close();
    notify(activate?"Usuário reativado.":"Usuário desativado. Chamados devolvidos à fila: "+result.released+".");
    await refresh();
  }catch(e){
    if($("edit-user-dialog").open)$("edit-user-error").textContent=e.message;
    else notify(e.message,true);
  }finally{busy--;}
}
$("deactivate-user").addEventListener("click",()=>changeAccountAccess(editingUser,false));
function openUserEditor(id){
  if(!user || user.role!=="admin")return;
  const target=allUsers.find(u=>u.id===id);
  if(!target || target.active===false)return;
  const form=$("edit-user-form");
  form.reset();
  editingUser=id;
  for(const k of ["name","username","department","role"])form.elements[k].value=target[k];
  form.elements.role.disabled=id===user.id;
  $("role-locked").hidden=id!==user.id;
  $("deactivate-user").hidden=id===user.id;
  $("edit-user-title").textContent=id===user.id?"Meu perfil":"Editar usuário";
  $("edit-user-error").textContent="";
  $("edit-user-dialog").showModal();
}
$("edit-user-dialog").addEventListener("close",()=>{
  editingUser=null;
  $("edit-user-form").reset();
});
$("edit-user-form").addEventListener("submit",e=>{
  e.preventDefault();
  const form=e.currentTarget;
  withForm(form,async()=>{
    const id=editingUser, active=token;
    const payload=values(form);
    payload.role=form.elements.role.value;
    if(!payload.password)delete payload.password;
    const result=await send("/users/"+id,payload,"PATCH");
    if(token!==active)return;
    $("edit-user-dialog").close();
    if(id===user.id && result.sessions_revoked){
      resetSession();
      $("login-error").textContent="Dados atualizados. Entre novamente com suas novas credenciais.";
      return;
    }
    if(id===user.id){
      user=result.user;
      $("account-name").textContent=user.name;
      $("greeting").textContent="Olá, "+user.name+".";
    }
    notify("Usuário atualizado.");
    await refresh();
  },"edit-user-error");
});
async function refresh({background=false}={}){
  if (!token || !user) return;
  const active = token, revision = ++refreshRevision;
  const params=new URLSearchParams({limit:String(TICKET_PAGE_SIZE+1),offset:String(ticketPage*TICKET_PAGE_SIZE)});
  for(const [field,id] of [["q","search"],["status","filter-status"],["priority","filter-priority"]]){
    if($(id).value.trim())params.set(field,$(id).value.trim());
  }
  const [page,dash,users,notifications]=await Promise.all([api("/tickets?"+params),api("/dashboard"),user.role==="admin"?api("/users"):Promise.resolve([]),api("/notifications")]);
  if(token!==active || revision!==refreshRevision || (background && busy)) return;
  if(!page.length && ticketPage>0){ticketPage=0;return refresh({background});}
  ticketHasMore=page.length>TICKET_PAGE_SIZE;
  const tickets=page.slice(0,TICKET_PAGE_SIZE);
  const ticketsChanged = !same(tickets,allTickets);
  const usersChanged = !same(users,allUsers);
  const dashboardChanged = !same(dash,dashboardSnapshot);
  allTickets=tickets; allUsers=users; dashboardSnapshot=dash;
  if(ticketsChanged || !document.querySelector("#ticket-list tr")) renderTickets();
  $("ticket-prev").disabled=ticketPage===0;
  $("ticket-next").disabled=!ticketHasMore;
  $("ticket-page-label").textContent="Página "+(ticketPage+1);
  if(ticketsChanged || dashboardChanged) renderDashboard(dash);
  if(usersChanged) renderUsers();
  renderNotifications(notifications);
}

function renderNotifications(data){
  if(same(data,notificationsSnapshot))return;
  notificationsSnapshot=data;
  const count=$("notification-count");
  count.textContent=data.unread>99?"99+":String(data.unread);
  count.hidden=!data.unread;
  $("notification-bell").setAttribute("aria-label","Notificações: "+data.unread+" não lidas");
  $("read-all-notifications").disabled=!data.unread;
  const list=$("notification-list");list.replaceChildren();
  if(!data.items.length)list.append(node("p","Nenhuma resposta recebida.","empty"));
  for(const n of data.items){
    const item=button("",async()=>{
      const active=token;
      busy++;
      try{
        await send("/notifications/"+n.id+"/read",{});
        if(token!==active)return;
        $("notification-dialog").close();
        await openDetail(n.ticket_id);
        await refresh();
      }finally{busy--;}
    },"notification-item"+(n.unread?" unread":""));
    item.append(node("strong","#"+n.ticket_id+" · "+n.title),node("span",n.author+": "+n.message),
      node("small",new Date(n.created_at).toLocaleString("pt-BR")+(n.unread?" · Nova resposta":"")));
    list.append(item);
  }
}
$("notification-bell").addEventListener("click",async()=>{
  $("notification-dialog").showModal();
  try{await refresh();}catch(e){if(token)notify(e.message,true);}
});
$("read-all-notifications").addEventListener("click",async()=>{
  busy++;
  try{await send("/notifications/read-all",{});await refresh();}
  catch(e){notify(e.message,true);}
  finally{busy--;}
});
async function sync(){
  if(!token || !user || polling || busy || document.hidden) return;
  polling = true;
  const active = token;
  try {
    await refresh({background:true});
    if(token===active && !busy && !detailPending && selected!==null && $("detail-dialog").open){
      await openDetail(selected,{background:true});
    }
  } catch(e) {
    // A temporary connection failure is retried on the next interval.
    // api() handles expired sessions independently.
    console.debug("Sincronização indisponível:", e.message);
  } finally {
    polling = false;
  }
}
setInterval(sync,SYNC_INTERVAL);
document.addEventListener("visibilitychange",()=>{if(!document.hidden)void sync();});
$("ticket-form").addEventListener("submit", e=>{
  e.preventDefault();withForm(e.currentTarget,async()=>{
    const t=await send("/tickets",values($("ticket-form")));
    $("new-dialog").close();notify("Chamado #"+t.id+" aberto com sucesso.");
    ticketPage=0;await refresh();showPage("tickets");
  },"ticket-error");
});
$("user-form").addEventListener("submit",e=>{
  e.preventDefault();withForm(e.currentTarget,async()=>{
    await send("/users",values($("user-form")));$("user-form").reset();notify("Usuário cadastrado.");await refresh();
  });
});
$("export").addEventListener("click",async()=>{
  try{
    const r=await fetch("/api/tickets/export.csv",{credentials:"same-origin",cache:"no-store"});
    if(!r.ok) throw new Error("Não foi possível exportar.");
    const url=URL.createObjectURL(await r.blob());const a=node("a");a.href=url;a.download="chamados.csv";a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  }catch(e){notify(e.message,true);}
});
function cacheTicketHistory(){
  if(selected===null || !historySnapshot)return;
  ticketHistoryCache.delete(selected);
  ticketHistoryCache.set(selected,{items:historySnapshot,more:historyHasMore});
  while(ticketHistoryCache.size>5)ticketHistoryCache.delete(ticketHistoryCache.keys().next().value);
}
// Icons are fixed local paths; user content is always assigned as text.
const detailIcons={
  employee:["M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2","M16 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0"],
  technician:["M3 14v-3a9 9 0 0 1 18 0v3","M3 14v3a2 2 0 0 0 2 2h2v-7H5a2 2 0 0 0-2 2Z","M21 14v3a2 2 0 0 1-2 2h-2v-7h2a2 2 0 0 1 2 2Z","M21 17v1a4 4 0 0 1-4 4h-4"],
  admin:["M12 22s8-4 8-11V5l-8-3-8 3v6c0 7 8 11 8 11Z","m9 12 2 2 4-4"],
  status:["M20 7 9 18l-5-5"],
  assign:["M16 21v-2a4 4 0 0 0-4-4H7a4 4 0 0 0-4 4v2","M13 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0","M19 8v6m-3-3h6"],
  remove:["M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0","M8 12h8"],
  close:["M7 7l10 10M17 7 7 17"],
  reopen:["M3 12a9 9 0 1 1 3 6.7","M3 4v8h8"]
};
function detailIcon(name){
  const ns="http://www.w3.org/2000/svg",svg=document.createElementNS(ns,"svg");
  for(const [key,value] of Object.entries({viewBox:"0 0 24 24",fill:"none",stroke:"currentColor","stroke-width":"1.7","stroke-linecap":"round","stroke-linejoin":"round","aria-hidden":"true",focusable:"false"}))svg.setAttribute(key,value);
  for(const d of detailIcons[name]||detailIcons.employee){
    const path=document.createElementNS(ns,"path");path.setAttribute("d",d);svg.append(path);
  }
  return svg;
}
function detailButton(text,action,className,icon){
  const b=button(text,action,className);b.classList.add("with-detail-icon");b.prepend(detailIcon(icon));return b;
}
function renderHistory(entries){
  if(!same(entries,historySnapshot)){
    const history=$("history");history.replaceChildren();
    const kinds={created:"Abertura",assigned:"Atribuição",reassigned:"Transferência",unassigned:"Remoção de responsável",status:"Alteração de status"};
    for(const h of entries){
      const role=["admin","technician","employee"].includes(h.author_role)?h.author_role:"unknown";
      const article=node("article",undefined,"history-card"+(h.kind==="comment"?"":" history-event"));
      const avatar=node("span",undefined,"history-avatar role-"+role);
      avatar.append(detailIcon(role));
      const content=node("div",undefined,"history-content"),head=node("div",undefined,"history-card-head");
      const identity=node("div",undefined,"history-identity");
      identity.append(node("strong",h.author));
      if(role!=="unknown"){
        const roleLabel=node("span",labels[role],"history-role");roleLabel.title="Perfil atual do autor";identity.append(roleLabel);
      }
      const date=new Date(h.created_at),time=node("time",date.toLocaleString("pt-BR",{day:"2-digit",month:"2-digit",year:"numeric",hour:"2-digit",minute:"2-digit"}));
      if(!Number.isNaN(date.getTime()))time.dateTime=date.toISOString();
      head.append(identity,time);content.append(head);
      if(kinds[h.kind])content.append(node("span",kinds[h.kind],"history-kind"));
      content.append(node("p",h.message));article.append(avatar,content);history.append(article);
    }
    historySnapshot=entries;
  }
  $("history-more").hidden=!historyHasMore;
}
$("history-more").addEventListener("click",async()=>{
  const id=selected, active=token, first=historySnapshot?.[0]?.id;
  if(!id || !first || !historyHasMore || $("history-more").disabled)return;
  const control=$("history-more");control.disabled=true;busy++;
  try{
    const page=await api("/tickets/"+id+"/history?before_id="+first);
    if(token!==active || selected!==id || !$("detail-dialog").open || historySnapshot?.[0]?.id!==first)return;
    const scroll=$("detail-scroll"),height=scroll.scrollHeight,top=scroll.scrollTop;
    historyHasMore=page.has_more;
    renderHistory([...page.items,...historySnapshot]);
    scroll.scrollTop=top+scroll.scrollHeight-height;
    rememberTicketScroll();cacheTicketHistory();
  }catch(e){if(token===active && selected===id)$("detail-error").textContent=e.message;}
  finally{busy--;control.disabled=false;}
});
function rememberTicketScroll(){
  if(selected===null || !$("detail-dialog").open)return;
  const scroll=$("detail-scroll");
  ticketScrollPositions.set(selected,{top:scroll.scrollTop,follow:nearBottom(scroll)});
}
$("detail-scroll").addEventListener("scroll",rememberTicketScroll,{passive:true});
$("detail-dialog").addEventListener("close",()=>{
  if($("detail-dialog").open) return;
  cacheTicketHistory();
  selected=null; detailRevision++; detailActionsSnapshot=null; historySnapshot=null; historyHasMore=false;
  $("comment-form").reset();
});

function confirmAction(title,message,accept,style="danger"){
  const dialog=$("confirm-dialog");
  if(dialog.open)return Promise.resolve(false);
  $("confirm-title").textContent=title;
  $("confirm-message").textContent=message;
  const yes=$("confirm-yes");
  yes.textContent=accept; yes.className="quiet "+style;
  dialog.returnValue="cancel";
  return new Promise(resolve=>{
    dialog.addEventListener("close",()=>resolve(dialog.returnValue==="confirm"),{once:true});
    dialog.showModal();
  });
}
function canCloseTicket(t){
  return !!user && t.status!=="closed" &&
    (user.role==="admin" || (user.role==="technician" && t.assignee_id===user.id && t.status==="resolved"));
}
function confirmTicketClosure(t){
  const dialog=$("ticket-close-dialog"), form=$("ticket-close-form"), field=$("ticket-close-reason");
  if(dialog.open || $("confirm-dialog").open)return Promise.resolve(null);
  form.reset();
  dialog.returnValue="cancel";
  const required=t.status!=="resolved";
  $("ticket-close-message").textContent="Encerrar o chamado #"+t.id+" · "+t.title+"? O histórico será preservado.";
  $("ticket-close-reason-label").textContent=required?"Justificativa (obrigatória)":"Justificativa (opcional)";
  field.required=required;
  $("ticket-close-error").textContent="";
  return new Promise(resolve=>{
    dialog.addEventListener("close",()=>{
      const result=dialog.returnValue==="confirm"?{status:"closed",expected_status:t.status}:null;
      if(result && field.value.trim())result.reason=field.value.trim();
      form.reset();
      resolve(result);
    },{once:true});
    dialog.showModal();
  });
}
$("ticket-close-cancel").addEventListener("click",()=>$("ticket-close-dialog").close("cancel"));
$("ticket-close-reason").addEventListener("input",()=>{$("ticket-close-error").textContent="";});
$("ticket-close-form").addEventListener("submit",e=>{
  const field=$("ticket-close-reason");
  if(field.required && !field.value.trim()){
    e.preventDefault();
    $("ticket-close-error").textContent="Informe uma justificativa válida.";
    field.focus();
  }
});
async function closeTicket(t){
  if(!token || !canCloseTicket(t))return;
  const active=token;
  busy++;
  try{
    const payload=await confirmTicketClosure(t);
    if(!payload || active!==token || !canCloseTicket(t))return;
    await send("/tickets/"+t.id+"/status",payload,"PATCH");
    if(active!==token)return;
    notify("Chamado #"+t.id+" encerrado com sucesso.");
    await refresh();
    if(active===token && selected===t.id && $("detail-dialog").open)await openDetail(t.id);
  }catch(e){
    if(active!==token)return;
    if(selected===t.id && $("detail-dialog").open)$("detail-error").textContent=e.message;
    else notify(e.message,true);
    if(e.status===409){
      try{
        await refresh();
        if(active===token && selected===t.id && $("detail-dialog").open)await openDetail(t.id);
      }catch{}
    }
  }finally{busy--;}
}
async function acknowledgeTicket(t){
  if(!token || !user || document.hidden || !$("detail-dialog").open || selected!==t.id)return;
  if(user.role!=="admin" && t.requester_id!==user.id &&
     !(user.role==="technician" && t.assignee_id===user.id))return;
  const through=t.history.reduce((max,h)=>Math.max(max,h.id),0);
  if(!through || through<=(readThroughByTicket.get(t.id)||0))return;
  const active=token;
  try{
    await send("/tickets/"+t.id+"/notifications/read?through_id="+through,{});
    if(token!==active)return;
    readThroughByTicket.set(t.id,Math.max(through,readThroughByTicket.get(t.id)||0));
    // Invalidate older in-flight refreshes before fetching the current unread count.
    const revision=++refreshRevision;
    const data=await api("/notifications");
    if(token===active && revision===refreshRevision)renderNotifications(data);
  }catch(e){
    if(token===active)console.debug("Leitura de notificações indisponível:",e.message);
  }
}
async function openDetail(id,{background=false,followLatest=false}={}){
  const dialog=$("detail-dialog");
  if(!token || !user || (background && (!dialog.open || selected!==id))) return;
  const active=token, revision=++detailRevision;
  detailPending++;
  let t;
  try {
    t=await api("/tickets/"+id);
  } catch(e) {
    if(background && e.status===404 && active===token && revision===detailRevision && selected===id && dialog.open){
      dialog.close();
      notify("Este chamado não está mais disponível para você.",true);
      return;
    }
    throw e;
  } finally {
    detailPending--;
  }
  if(active!==token || revision!==detailRevision || (background && (busy || !dialog.open || selected!==id)))return;
  const newDetail=!dialog.open || selected!==t.id;
  const scroll=$("detail-scroll");
  if(dialog.open && selected!==null)rememberTicketScroll();
  const saved=ticketScrollPositions.get(t.id);
  const previousTop=newDetail?(saved?.top ?? 0):scroll.scrollTop;
  const follow=followLatest || (newDetail?(saved?.follow ?? true):nearBottom(scroll));
  if(newDetail){
    cacheTicketHistory();
    $("comment-form").reset();
    detailActionsSnapshot=null; historySnapshot=null; historyHasMore=false;
    $("detail-error").textContent="";
  }
  selected=t.id;
  $("detail-title").textContent="#"+t.id+" · "+t.title;
  $("detail-meta").textContent=[labels[t.category],labels[t.priority],"Solicitante: "+t.requester,"Responsável: "+(t.assignee || "Não atribuído")].join(" · ");
  $("detail-description").textContent=t.description;
  const actions=$("detail-actions"), assignment=$("detail-assignment");
  $("detail-status").replaceChildren(node("span","Status atual: "),pill(t.status));
  const canManage=user.role==="admin" || (user.role==="technician"&&t.assignee_id===user.id);
  const technicians=allUsers.filter(u=>u.role==="technician" && u.active!==false);
  const actionState=[t.id,t.status,t.assignee_id,canManage,user.role,technicians.map(u=>[u.id,u.name])];
  const action=async(path,data,method="POST")=>{
    busy++;
    $("detail-error").textContent="";
    try{
      await send("/tickets/"+id+path,data,method);
      await refresh();
      if(dialog.open && selected===id && token===active) await openDetail(id);
    } catch(e){if(dialog.open && selected===id) $("detail-error").textContent=e.message;}
    finally{busy--;}
  };
  if(!same(actionState,detailActionsSnapshot)){
  const previousChoice=assignment.querySelector("select")?.value;
  actions.replaceChildren(); assignment.replaceChildren();
  const assignmentControls=node("div",undefined,"actions");
  const statusControls=node("div",undefined,"actions");
  detailActionsSnapshot=actionState;
  if(t.status==="open" && !t.assignee_id && user.role==="technician"){
    assignmentControls.append(detailButton("Assumir chamado",()=>action("/assign",{}),"primary","assign"));
  }
  if(t.status==="open" && !t.assignee_id && user.role==="admin"){
    const sel=node("select");sel.setAttribute("aria-label","Técnico responsável");
    for(const u of technicians){const o=node("option",u.name);o.value=u.id;sel.append(o);}
    if(Array.from(sel.options).some(o=>o.value===previousChoice))sel.value=previousChoice;
    if(sel.options.length)assignmentControls.append(sel,detailButton("Atribuir",()=>action("/assign",{technician_id:Number(sel.value)}),"primary","assign"));
    else assignmentControls.append(node("p","Cadastre um técnico para atribuir o chamado.","muted"));
  }
  if(t.assignee_id && t.status!=="closed" && user.role==="admin"){
    const sel=node("select");sel.setAttribute("aria-label","Alterar técnico responsável");
    const placeholder=node("option","Selecionar outro técnico");placeholder.value="";sel.append(placeholder);
    for(const u of technicians.filter(u=>u.id!==t.assignee_id)){
      const o=node("option",u.name);o.value=String(u.id);sel.append(o);
    }
    if(previousChoice && Array.from(sel.options).some(o=>o.value===previousChoice))sel.value=previousChoice;
    if(sel.options.length>1){
      assignmentControls.append(sel,detailButton("Trocar responsável",async()=>{
        if(!sel.value){$("detail-error").textContent="Selecione outro técnico.";return;}
        await action("/assignment",{technician_id:Number(sel.value)},"PATCH");
      },"quiet","assign"));
    }
    assignmentControls.append(detailButton("Remover responsável",async()=>{
      if(await confirmAction("Remover responsável","O chamado voltará à fila de abertos. O histórico será preservado.","Remover responsável") && token===active && selected===id){
        await action("/assignment",{technician_id:null},"PATCH");
      }
    },"quiet danger","remove"));
  }
  if(canManage){
    const transitions={in_progress:["resolved"],resolved:["in_progress"]};
    const actionLabels={resolved:"Marcar como resolvido",in_progress:"Reabrir atendimento"};
    for(const s of transitions[t.status] || []) statusControls.append(detailButton(actionLabels[s],async()=>{
      if(token!==active || selected!==id)return;
      await action("/status",{status:s},"PATCH");
    },"quiet "+({resolved:"positive",in_progress:"warning"}[s] || ""),s==="resolved"?"status":"reopen"));
    if(canCloseTicket(t))statusControls.append(detailButton("Encerrar chamado",()=>closeTicket(t),"quiet danger","close"));
  }
  if(statusControls.childElementCount)actions.append(node("h3","Alterar status","action-heading"),statusControls);
  if(assignmentControls.childElementCount)assignment.append(node("h3","Responsável pelo atendimento","action-heading"),assignmentControls);
  }
  const cached=newDetail?ticketHistoryCache.get(t.id):{items:historySnapshot,more:historyHasMore};
  const previous=cached?.items||[];
  // Only join overlapping windows, never silently bridge a gap in history.
  if(previous.length && t.history.some(h=>h.id===previous.at(-1).id)){
    const merged=new Map([...previous,...t.history].map(h=>[h.id,h]));
    historyHasMore=cached.more;
    renderHistory([...merged.values()].sort((a,b)=>a.id-b.id));
  }else{
    historyHasMore=t.history_has_more;
    renderHistory(t.history);
  }
  cacheTicketHistory();
  $("comment-form").hidden=t.status==="closed" || !(canManage||t.requester_id===user.id);
  $("detail-footer").hidden=$("comment-form").hidden && !actions.childElementCount && !assignment.childElementCount;
  if(!dialog.open)dialog.showModal();
  scroll.scrollTop=follow?scroll.scrollHeight:previousTop;
  rememberTicketScroll();
  if(nearBottom(scroll) && !$("confirm-dialog").open)await acknowledgeTicket(t);
}
$("comment-form").elements.message.addEventListener("keydown",e=>{
  if(e.key!=="Enter" || e.shiftKey || e.isComposing || e.keyCode===229)return;
  e.preventDefault();
  const form=e.currentTarget.form;
  const submit=form.querySelector('[type="submit"]');
  if(e.repeat || submit.disabled || form.hidden || !form.elements.message.value.trim())return;
  form.requestSubmit(submit);
});
$("comment-form").addEventListener("submit",e=>{
  e.preventDefault();
  const form=e.currentTarget;
  if(form.hidden || form.querySelector('[type="submit"]').disabled || !form.elements.message.value.trim())return;
  withForm(form,async()=>{
    const id=selected, active=token, form=$("comment-form");
    const message=values(form);
    await send("/tickets/"+id+"/comments",message);
    if(token===active && selected===id && values(form).message===message.message)form.reset();
    await refresh();
    if(token===active && selected===id && $("detail-dialog").open)await openDetail(id,{followLatest:true});
  },"detail-error");
});

async function restoreSession(){
  const submit=$("login-form").querySelector('[type="submit"]');
  submit.disabled=true;
  try{
    const account=await api("/me");
    await enterSession(account);
  } catch(e){
    if(e.status!==401)$("login-error").textContent="Não foi possível restaurar a sessão. Tente entrar novamente.";
  } finally {submit.disabled=false;}
}
void restoreSession();
