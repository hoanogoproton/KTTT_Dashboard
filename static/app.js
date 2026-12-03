"use strict";
const $ = s => document.querySelector(s);
const csrf = $('meta[name="csrf-token"]').content;
const form = $("#filters");
let page=1, limit=25, total=0, activeId=null, activeVersion=null, query=new URLSearchParams(), busy=false;
let optionsInitialized=false;
function el(tag, text, cls) { const n=document.createElement(tag); if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n; }
function notify(text) {$("#notice").textContent=text;$("#notice").hidden=!text;}
async function api(url, options={}) {
  const res=await fetch(url,{...options,headers:{"X-CSRF-Token":csrf,...(options.headers||{})}});
  if(res.status===401){location.href="/login";throw Error("Phiên đăng nhập hết hạn");}
  const data=await res.json();if(!res.ok)throw Error(data.error||`HTTP ${res.status}`);return data;
}
function badge(status) {
  const cls=status==="Đã xác nhận"?"confirmed":status==="Không phải vi phạm"?"rejected":status==="Không áp dụng"?"neutral":"pending";
  return el("span",status,"badge "+cls);
}
function resultBadge(result) {
  return el("span",result||"—","badge "+(result==="OK"?"confirmed":result==="NG"?"rejected":"neutral"));
}
function formatDate(text){return text.replace("T"," ").slice(0,19);}
function fillSelect(name, values) {
  const select=form.elements[name], old=select.value;
  select.replaceChildren(new Option("Tất cả",""));
  for(const v of values)select.add(new Option(v,v));
  if(values.includes(old))select.value=old;
}
function bars(selector, values) {
  const box=$(selector);box.replaceChildren();
  const max=Math.max(1,...values.map(v=>v[1]));
  if(!values.length){box.append(el("p","Không có dữ liệu.","muted"));return;}
  for(const [label,count] of values){
    const row=el("div",undefined,"bar-row"),bar=el("div",undefined,"bar"),fill=el("div",undefined,"bar-fill");
    // Avoid inline style (CSP): native progress semantics, widths via SVG attributes.
    const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
    svg.setAttribute("viewBox","0 0 100 10");svg.setAttribute("width","100%");svg.setAttribute("height","10");
    svg.setAttribute("preserveAspectRatio","none");
    const rect=document.createElementNS(svg.namespaceURI,"rect");
    rect.setAttribute("width",String(count/max*100));rect.setAttribute("height","10");rect.setAttribute("fill","#3b82f6");svg.append(rect);bar.append(svg);
    row.append(el("span",label),bar,el("strong",String(count)));box.append(row);
  }
}
async function refresh() {
  if(busy)return;busy=true;
  try{
    const params=new URLSearchParams(query);params.set("page",page);params.set("limit",limit);
    const [data,stats]=await Promise.all([api("/api/events?"+params),api("/api/stats?"+query)]);
    total=data.total;
    if(page>1 && (page-1)*limit>=total){page=Math.max(1,Math.ceil(total/limit));busy=false;return refresh();}
    $("#ok-count").textContent=stats.ok;$("#ng-count").textContent=stats.ng;
    $("#total").textContent=stats.total;$("#pending").textContent=stats.pending;
    $("#video-count").textContent=stats.with_video;$("#missing-count").textContent=stats.without_video;
    $("#sync").textContent=`Quét gần nhất: ${stats.last_scan?formatDate(stats.last_scan):"chưa thành công"} · Chu kỳ ${stats.scan_seconds}s · Màn hình cập nhật 5s`;
    $("#source-path").textContent="Thư mục theo dõi: "+stats.output_dir;
    $("#scan-errors").textContent=stats.errors.join("\n");
    fillSelect("camera",stats.cameras);fillSelect("violation",stats.violations);fillSelect("status",stats.statuses);
    bars("#daily",stats.daily.map(d=>[d.day,d.count]));
    bars("#cameras",Object.entries(stats.by_camera).sort((a,b)=>b[1]-a[1]));
    const tbody=$("#rows");tbody.replaceChildren();
    for(const i of data.items){
      const tr=el("tr");tr.tabIndex=0;tr.setAttribute("aria-label",`Xem ${i.camera} ${formatDate(i.occurred_at)}`);
      for(const v of [formatDate(i.occurred_at),i.camera,i.violation])tr.append(el("td",v));
      const result=el("td");result.append(resultBadge(i.process_status));tr.append(result);
      const reason=el("td",i.reason||"—","reason-cell");reason.title=i.reason||"";tr.append(reason);
      const state=el("td");state.append(badge(i.status));tr.append(state);
      tr.append(el("td",`${i.has_video?"▶ Video":"Không có video"}${i.has_image?" · Ảnh":""}`));
      tr.append(el("td",!i.present?"Nguồn đã mất":i.source==="csv"?"CSV":i.source==="excel"?"Excel":i.source==="media_ambiguous"?"Media · Không thể ghép":"Chỉ media"));
      tr.addEventListener("click",()=>openDetail(i.id));
      tr.addEventListener("keydown",e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();openDetail(i.id);}});
      tbody.append(tr);
    }
    if(!data.items.length){const tr=el("tr"),td=el("td","Không có bản ghi phù hợp.");td.colSpan=8;tr.append(td);tbody.append(tr);}
    $("#page-info").textContent=`Trang ${page}/${Math.max(1,Math.ceil(total/limit))} · ${total} bản ghi`;
    $("#prev").disabled=page<=1;$("#next").disabled=page*limit>=total;
    $("#export").href="/api/export?"+query;
  }catch(e){notify(e.message);}finally{busy=false;}
}
async function openDetail(id) {
  activeId=id;$("#detail-title").textContent="Đang tải…";$("#detail-body").replaceChildren();
  if(!$("#detail").open)$("#detail").showModal();
  try{
    const i=await api("/api/events/"+id);
    if(activeId!==id)return;
    activeVersion=i.updated_at;
    $("#detail-title").textContent=`${i.camera} · ${formatDate(i.occurred_at)}`;
    const grid=el("div",undefined,"detail-grid"),left=el("div"),right=el("div");
    if(!i.media.length)left.append(el("p","Chưa có ảnh/video gắn với bản ghi này. File có thể chưa được tạo, đã bị xóa hoặc không thể ghép duy nhất.","notice"));
    if(i.source==="media_ambiguous")left.append(el("p","Có nhiều dòng lịch sử hoặc nhiều bộ media cùng camera/thời gian. Không tự gán bằng chứng cho một dòng cụ thể.","notice"));
    if(!i.present)left.append(el("p","Nguồn không còn trong thư mục. Lịch sử đã được giữ lại trong dashboard.","notice"));
    for(const m of i.media){
      const block=el("div",undefined,"media-block");
      if(m.available){
        const node=el(m.kind==="video"?"video":"img");
        node.src=m.url;
        if(m.kind==="video"){
          node.controls=true;node.preload="metadata";node.setAttribute("playsinline","");
          node.addEventListener("error",()=>{block.append(el("p","Trình duyệt không phát được video. Tải file để xem hoặc chuyển sang MP4/H.264 + AAC.","notice"));});
        }else{node.alt="Ảnh bằng chứng "+m.name;node.loading="lazy";}
        block.append(node);
      }else block.append(el("p","File không còn tồn tại: "+m.name,"notice"));
      const caption=el("p",`${m.name} · ${(m.bytes/1024/1024).toFixed(2)} MB `,"media-caption");
      if(m.available){const a=el("a","Tải file");a.href=m.url+"?download=1";caption.append(a);}
      block.append(caption);
      if(m.available && m.kind==="video"){
        const compatible=el("button","Tạo / mở bản xem H.264","secondary");
        compatible.type="button";
        const feedback=el("p","","muted");
        const endpoint="/api/events/"+id+"/preview?relative="+encodeURIComponent(m.path);
        async function setPreview(data){
          if(activeId!==id || !$("#detail").open)return;
          if(data.state==="ready"){
            const video=block.querySelector("video");video.src=data.url;video.load();
            compatible.disabled=false;compatible.textContent="Mở lại bản xem H.264";
            feedback.textContent="Đang xem bản H.264. Video gốc được giữ nguyên.";return;
          }
          if(data.state==="error")throw Error(data.error||"Chuyển video thất bại.");
          feedback.textContent=data.state==="queued"?"Đang chờ chuyển video…":"Đang chuyển video trên máy chủ…";
          setTimeout(async()=>{
            if(activeId!==id || !$("#detail").open)return;
            try{await setPreview(await api(endpoint));}catch(err){feedback.textContent=err.message;compatible.disabled=false;}
          },2000);
        }
        compatible.addEventListener("click",async()=>{
          compatible.disabled=true;
          try{await setPreview(await api(endpoint,{method:"POST"}));}
          catch(err){feedback.textContent=err.message;compatible.disabled=false;}
        });
        // Reuse an existing compatible cache immediately, without transcoding automatically.
        api(endpoint).then(data=>{
          if(data.state==="ready" && activeId===id && $("#detail").open){
            block.querySelector("video").src=data.url;
            feedback.textContent="Đang xem bản H.264 đã được tạo trước đó.";
          }
        }).catch(()=>{});
        block.append(compatible,feedback);
      }
      left.append(block);
    }
    const kv=el("dl",undefined,"kv");
    const pairs=[["Mã dashboard",i.id],["UUID sự kiện",i.event_uuid||"Không có/không ghép được"],
      ["Camera",i.camera],["Thời gian",formatDate(i.occurred_at)],["Loại vi phạm",i.violation],
      ["Kết quả quy trình",i.process_status||"—"],["Nguyên nhân",i.reason||"—"],
      ["Mã chu trình",i.cycle_uuid||"—"],["Trạng thái xác minh nguồn",i.source_status],["File nguồn",i.source_file||"Chỉ có media"],
      ["Sheet / dòng",i.source_sheet?`${i.source_sheet} / ${i.source_row}`:i.source_row?`CSV / ${i.source_row}`:"—"]];
    for(const [k,v]of pairs)kv.append(el("dt",k),el("dd",v));right.append(kv);
    const review=el("form",undefined,"review"),label=el("label","Trạng thái xác minh"),select=el("select");
    for(const status of ["Chờ xác minh","Đã xác nhận","Không phải vi phạm","Không áp dụng"])select.add(new Option(status,status));
    if(![...select.options].some(o=>o.value===i.status))select.add(new Option(i.status,i.status));
    select.value=i.status;label.append(select);
    const noteLabel=el("label","Ghi chú"),note=el("textarea");note.value=i.note;note.maxLength=5000;noteLabel.append(note);
    const save=el("button","Lưu xác minh");save.type="submit";
    const message=el("p","","muted");message.setAttribute("role","status");
    review.append(label,noteLabel,save,message);
    review.addEventListener("submit",async e=>{
      e.preventDefault();save.disabled=true;
      try{
        const updated=await api("/api/events/"+id,{method:"PATCH",headers:{"Content-Type":"application/json"},
          body:JSON.stringify({status:select.value,note:note.value,version:activeVersion})});
        activeVersion=updated.updated_at;message.textContent="Đã lưu. File CSV/Excel nguồn không bị thay đổi.";
        drawAudit(updated.audit,audit);refresh();
      }catch(err){message.textContent=err.message;}finally{save.disabled=false;}
    });
    right.append(review);
    const audit=el("section",undefined,"audit");drawAudit(i.audit,audit);right.append(audit);
    grid.append(left,right);$("#detail-body").replaceChildren(grid);
  }catch(e){$("#detail-body").replaceChildren(el("p",e.message,"notice"));}
}
function drawAudit(items,box){
  box.replaceChildren(el("h2","Lịch sử xác minh trên dashboard"));
  if(!items.length)box.append(el("p","Chưa có thao tác xác minh.","muted"));
  for(const h of items)box.append(el("div",`${formatDate(h.changed_at)} · ${h.actor}\n${h.old_status} → ${h.new_status}\nGhi chú cũ: ${h.old_note||"—"}\nGhi chú mới: ${h.new_note||"—"}`,"audit-item"));
}
function closeDetail(){for(const v of $("#detail").querySelectorAll("video")){v.pause();v.removeAttribute("src");v.load();}activeId=null;}
$("#close").addEventListener("click",()=>$("#detail").close());
$("#detail").addEventListener("close",closeDetail);
form.addEventListener("submit",e=>{e.preventDefault();query=new URLSearchParams(new FormData(form));for(const [k,v]of [...query])if(!v)query.delete(k);page=1;notify("");refresh();});
form.addEventListener("reset",()=>setTimeout(()=>{query=new URLSearchParams();page=1;notify("");refresh();},0));
$("#prev").addEventListener("click",()=>{if(page>1){page--;refresh();}});
$("#next").addEventListener("click",()=>{if(page*limit<total){page++;refresh();}});
$("#scan").addEventListener("click",async()=>{
  $("#scan").disabled=true;
  try{const data=await api("/api/rescan",{method:"POST"});notify(data.ok?(data.errors.length?"Đã quét, có cảnh báo. Xem thông tin nguồn.":"Đã quét lại thư mục."):"Đang có lượt quét khác hoặc quét lỗi. Xem thông tin nguồn.");await refresh();}
  catch(e){notify(e.message);}finally{$("#scan").disabled=false;}
});
refresh();setInterval(()=>{if(!document.hidden)refresh();},5000);

const settingsForm = $("#settings-form");
$("#settings-open").addEventListener("click", async () => {
  settingsForm.reset();
  $("#settings-message").textContent = "Đang đọc cấu hình…";
  $("#settings-dialog").showModal();
  $("#settings-save").disabled = true;
  try {
    const data = await api("/api/settings");
    settingsForm.elements.output_dir.value = data.output_dir;
    settingsForm.elements.network_username.value = data.network_username;
    $("#network-info").textContent = (data.network_password_set ? "Đã lưu mật khẩu mạng. " : "Chưa lưu mật khẩu mạng. ") +
      (data.network_supported ? "Windows hỗ trợ kết nối UNC trực tiếp." :
       "Linux/Docker: cần mount SMB trên máy chủ trước, rồi nhập đường dẫn mount; dashboard không tự mount.");
    $("#settings-message").textContent = "";
    $("#settings-save").disabled = false;
  } catch (err) { $("#settings-message").textContent = err.message; }
});
$("#settings-close").addEventListener("click", () => $("#settings-dialog").close());
$("#settings-dialog").addEventListener("close", () => {
  for (const name of ["network_password", "new_password", "confirm_password", "current_password"]) {
    settingsForm.elements[name].value = "";
  }
});
settingsForm.addEventListener("submit", async e => {
  e.preventDefault();
  const body = Object.fromEntries(new FormData(settingsForm));
  if (body.new_password !== body.confirm_password) {
    $("#settings-message").textContent = "Hai lần nhập mật khẩu dashboard mới không khớp.";
    return;
  }
  delete body.confirm_password;
  body.clear_network_password = settingsForm.elements.clear_network_password.checked;
  $("#settings-save").disabled = true;
  $("#settings-message").textContent = "Đang kiểm tra và lưu cấu hình…";
  try {
    const data = await api("/api/settings", {method: "POST",
      headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
    for (const name of ["network_password", "new_password", "confirm_password", "current_password"]) {
      settingsForm.elements[name].value = "";
    }
    $("#settings-message").textContent = data.scan_ok ?
      "Đã lưu cấu hình và quét nguồn. Thay đổi có hiệu lực ngay, không cần khởi động lại." :
      "Đã lưu cấu hình, nhưng chưa quét được nguồn. Xem cảnh báo trong thông tin nguồn.";
    page = 1;
    if ($("#detail").open) $("#detail").close();
    await refresh();
  } catch (err) { $("#settings-message").textContent = err.message; }
  finally { $("#settings-save").disabled = false; }
});
