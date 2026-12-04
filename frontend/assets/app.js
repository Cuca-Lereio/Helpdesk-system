"use strict";
const $ = id => document.getElementById(id);
const labels = {
  open:"Aberto", in_progress:"Em atendimento", resolved:"Resolvido", closed:"Encerrado",
  low:"Baixa", medium:"Média", high:"Alta", urgent:"Urgente",
  software:"Software", hardware:"Hardware", network:"Rede", access:"Acessos", other:"Outros",
  employee:"Funcionário", technician:"Técnico", admin:"Administrador"
};
let token = null, user = null, allTickets = [], allUsers = [], selected = null;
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
  $("notice").textContent = message;
  $("notice").classList.toggle("bad", bad);
  $("notice").hidden = !message;
}
function resetSession() {
  token = null; user = null; allTickets = []; allUsers = []; selected = null;
  document.querySelectorAll("dialog[open]").forEach(d => d.close());
  $("app").hidden = true; $("login-screen").hidden = false;
  $("login-form").reset(); $("user-form").reset(); $("ticket-form").reset(); $("comment-form").reset();
  for (const id of ["ticket-list","recent","user-list","history","detail-actions","category-chart"]) $(id).replaceChildren();
  $("detail-title").textContent = ""; $("detail-description").textContent = "";
  notify("");
}
async function api(path, options={}) {
  const headers = new Headers(options.headers || {});
  if (token) headers.set("Authorization", "Bearer " + token);
  if (options.body) headers.set("Content-Type", "application/json");
  const r = await fetch("/api" + path, {...options, headers, cache:"no-store"});
  if (!r.ok) {
    if (r.status === 401 && token) { resetSession(); $("login-error").textContent = "Sessão encerrada. Entre novamente."; }
    let d;
    try { d = (await r.json()).detail; } catch { d = null; }
    throw new Error(typeof d === "string" ? d : r.status === 422 ? "Verifique os campos informados." : "Não foi possível concluir a operação.");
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
  if (errorId) $(errorId).textContent = "";
  try { await fn(); }
  catch(e) { if(errorId) $(errorId).textContent = e.message; else notify(e.message,true); }
  finally { b.disabled = false; }
}
$("login-form").addEventListener("submit", e => {
  e.preventDefault();
  withForm(e.currentTarget, async () => {
    const data = await send("/auth/login",values($("login-form")));
    token = data.token; user = data.user;
    $("login-form").reset(); $("account-name").textContent = user.name;
    $("account-role").textContent = labels[user.role];
    $("greeting").textContent = "Olá, " + user.name + ".";
    $("users-nav").hidden = user.role !== "admin";
    $("login-screen").hidden = true; $("app").hidden = false;
    showPage("dashboard");
    try { await refresh(); } catch(err) { notify(err.message,true); }
  },"login-error");
});
$("logout").addEventListener("click", async () => {
  try { await api("/auth/logout",{method:"POST"}); }
  catch(e) { $("login-error").textContent = e.message; }
  finally { resetSession(); }
});
document.querySelectorAll("[data-page]").forEach(b => b.addEventListener("click", () => showPage(b.dataset.page)));
document.querySelectorAll(".new-ticket").forEach(b => b.addEventListener("click", () => {
  $("ticket-form").reset(); $("ticket-error").textContent = ""; $("new-dialog").showModal();
}));
document.querySelectorAll(".close-dialog").forEach(b => b.addEventListener("click", () => b.closest("dialog").close()));
for(const id of ["search","filter-status","filter-priority"]) $(id).addEventListener("input",renderTickets);
function renderTickets() {
  const q = $("search").value.trim().toLowerCase();
  const s = $("filter-status").value, p = $("filter-priority").value;
  const list = allTickets.filter(t => (!q || (String(t.id) + " " + t.title).toLowerCase().includes(q))
    && (!s || t.status === s) && (!p || t.priority === p));
  const tbody = $("ticket-list"); tbody.replaceChildren();
  for(const t of list) {
    const tr = node("tr"), first = node("td");
    first.append(button("#"+t.id+" · "+t.title,()=>openDetail(t.id),"link-btn"));
    const category=node("td",labels[t.category]), priority=node("td"), status=node("td");
    priority.append(pill(t.priority)); status.append(pill(t.status));
    const action=node("td"); action.append(button("Abrir",()=>openDetail(t.id)));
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
  if(!allTickets.length) recent.append(node("p","Nenhum chamado registrado.","empty"));
  for(const t of allTickets.slice(0,5)) {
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
    row.append(copy,pill(u.role));list.append(row);
  }
}
async function refresh(){
  const active = token;
  const [tickets,dash,users]=await Promise.all([api("/tickets"),api("/dashboard"),user.role==="admin"?api("/users"):Promise.resolve([])]);
  if(token!==active) return;
  allTickets=tickets;allUsers=users;renderTickets();renderDashboard(dash);renderUsers();
}
$("ticket-form").addEventListener("submit", e=>{
  e.preventDefault();withForm(e.currentTarget,async()=>{
    const t=await send("/tickets",values($("ticket-form")));
    $("new-dialog").close();notify("Chamado #"+t.id+" aberto com sucesso.");await refresh();showPage("tickets");
  },"ticket-error");
});
$("user-form").addEventListener("submit",e=>{
  e.preventDefault();withForm(e.currentTarget,async()=>{
    await send("/users",values($("user-form")));$("user-form").reset();notify("Usuário cadastrado.");await refresh();
  });
});
$("export").addEventListener("click",async()=>{
  try{
    const r=await fetch("/api/tickets/export.csv",{headers:{Authorization:"Bearer "+token}});
    if(!r.ok) throw new Error("Não foi possível exportar.");
    const url=URL.createObjectURL(await r.blob());const a=node("a");a.href=url;a.download="chamados.csv";a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  }catch(e){notify(e.message,true);}
});
async function openDetail(id){
  const t=await api("/tickets/"+id);selected=t.id;
  $("detail-title").textContent="#"+t.id+" · "+t.title;
  $("detail-meta").textContent=[labels[t.category],labels[t.priority],labels[t.status],t.requester,t.assignee || "Sem técnico"].join(" · ");
  $("detail-description").textContent=t.description;
  $("detail-error").textContent="";
  const actions=$("detail-actions");actions.replaceChildren();
  const canManage=user.role==="admin" || (user.role==="technician"&&t.assignee_id===user.id);
  const action=async(path,data,method="POST")=>{
    try{await send("/tickets/"+id+path,data,method);await refresh();await openDetail(id);}
    catch(e){$("detail-error").textContent=e.message;}
  };
  if(t.status==="open" && !t.assignee_id && user.role==="technician"){
    actions.append(button("Assumir chamado",()=>action("/assign",{}),"primary"));
  }
  if(t.status==="open" && !t.assignee_id && user.role==="admin"){
    const sel=node("select");sel.setAttribute("aria-label","Técnico responsável");
    for(const u of allUsers.filter(u=>u.role==="technician")){const o=node("option",u.name);o.value=u.id;sel.append(o);}
    if(sel.options.length)actions.append(sel,button("Atribuir",()=>action("/assign",{technician_id:Number(sel.value)}),"primary"));
    else actions.append(node("p","Cadastre um técnico para atribuir o chamado.","muted"));
  }
  if(canManage){
    const transitions={in_progress:["resolved"],resolved:["closed","in_progress"]};
    for(const s of transitions[t.status] || []) actions.append(button(labels[s],()=>action("/status",{status:s},"PATCH")));
  }
  const history=$("history");history.replaceChildren();
  for(const h of t.history){
    const article=node("article"),date=new Date(h.created_at);
    article.append(node("strong",h.author),node("p",h.message),node("small",date.toLocaleString("pt-BR")));
    history.append(article);
  }
  $("comment-form").hidden=t.status==="closed" || !(canManage||t.requester_id===user.id);
  $("comment-form").reset();
  if(!$("detail-dialog").open)$("detail-dialog").showModal();
}
$("comment-form").addEventListener("submit",e=>{
  e.preventDefault();withForm(e.currentTarget,async()=>{
    const id=selected;await send("/tickets/"+id+"/comments",values($("comment-form")));await refresh();await openDetail(id);
  },"detail-error");
});
