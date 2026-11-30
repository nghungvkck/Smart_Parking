// PARKING_UI được /config.js cấp từ config/; không giữ bản sao tham số ở trình duyệt.
const $=id=>document.getElementById(id);
// Dùng cùng giới hạn với API để form và backend không lệch nhau khi sửa config.
for(const [name,[min,max]] of Object.entries(PARKING_UI.settingLimits)){
 const input=$('settings-form').elements[name];
 if(input){input.min=min;input.max=max;}
}
for(const id of ['card-form','simulate-form']){
 const fields=$(id).elements;
 if(fields.uid)fields.uid.maxLength=PARKING_UI.uidMaxLength;
 if(fields.plate)fields.plate.maxLength=PARKING_UI.plateMaxLength;
 if(fields.owner)fields.owner.maxLength=PARKING_UI.ownerMaxLength;
}
$('history-limit').textContent=PARKING_UI.historyLimit+' lượt gần nhất';
let current=null, settingsLoaded=false, pending=false, resetVersion=null;
const money=n=>new Intl.NumberFormat(PARKING_UI.locale).format(n)+' đ';
const date=n=>n?new Date(n*1000).toLocaleString(PARKING_UI.locale):'Đang đỗ';
// Mọi thay đổi gửi JSON cùng origin; lỗi API được chuyển thành thông báo trên form.
async function api(path,data){
 const options=data?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}:{};
 const response=await fetch(path,options);
 if(!response.ok){
  let message;
  try{message=(await response.json()).error;}
  catch{message='Không thể kết nối máy chủ';}
  throw Error(message);
 }
 return response.json();
}
// Dùng textContent cho dữ liệu nhập/OCR để không biến nội dung thẻ thành HTML.
function table(id,rows,columns){
 const body=$(id);
 body.replaceChildren();
 if(!rows.length){
  const tr=document.createElement('tr'),td=document.createElement('td');
  td.colSpan=columns.length;td.textContent='Chưa có dữ liệu';td.className='muted';
  tr.append(td);body.append(tr);
  return;
 }
 for(const row of rows){
  const tr=document.createElement('tr');
  for(const col of columns){
   const td=document.createElement('td');
   if(col.photo){
    const name=row[col.photo];
    if(name){
     const a=document.createElement('a'),img=document.createElement('img');
     a.href='/photos/'+name;a.target='_blank';a.rel='noopener';
     img.src=a.href;img.alt='Ảnh xe '+row.plate;img.loading='lazy';
     a.append(img);td.append(a);
    }else td.textContent='Chưa có ảnh';
   }else td.textContent=col.value(row);
   tr.append(td);
  }
  body.append(tr);
 }
}
// pending ngăn request chồng nhau; form cấu hình chỉ nạp lần đầu để không mất nội dung đang sửa.
async function refresh(){
 if(pending)return;
 pending=true;
 try{
  current=await api('/api/status');
  const s=current,h=s.hardware;
  applyResetVersion(h);updateLiveCamera(h);updateDistance(h,s.server_time);updateParkingDetails(s);
  $('connection').textContent='● Đã kết nối · '+new Date().toLocaleTimeString(PARKING_UI.locale);
  $('mode').textContent=h.mode;
  $('available').textContent=s.available;$('occupied').textContent=s.occupied;
  $('capacity').textContent='Tổng sức chứa: '+s.settings.capacity+' xe';
  $('revenue').textContent=money(s.revenue);
  $('gate').textContent=h.gate_open===true?'Đã ra lệnh mở':h.gate_open===false?'Đã ra lệnh đóng':'Chờ quẹt thẻ';
  $('active-count').textContent=s.occupied+' xe';
  const event=h.last_event;
  $('event').hidden=!event;
  if(event){
   $('event').className='notice'+(event.ok?'':' error');
   $('event').textContent=event.ok
    ?`${event.action==='entry'?'XE VÀO':'XE RA'} · ${event.plate}${event.action==='exit'?' · '+money(event.fee):''}${event.warning?' · '+event.warning:''}`
    :event.message;
  }else{
   $('event').className='notice';$('event').textContent='';
  }
  table('active',s.active,[{value:r=>r.plate},{value:r=>r.uid},{value:r=>date(r.entered)},{photo:'entry_photo'}]);
  table('recent',s.recent,[{value:r=>r.plate},{value:r=>r.uid},{value:r=>date(r.entered)},{value:r=>date(r.exited)},
   {value:r=>r.exited?money(r.fee):'—'},{photo:'entry_photo'},{photo:'exit_photo'}]);
  table('cards',s.cards,[{value:r=>r.plate},{value:r=>r.owner||'—'},{value:r=>r.uid}]);
  $('simulate-panel').hidden=h.mode!=='Mô phỏng';
  if(!settingsLoaded){
   const form=$('settings-form');
   for(const [key,value] of Object.entries(s.settings)){
    if(form.elements[key])form.elements[key].value=value;
   }
   settingsLoaded=true;
  }
 }catch(error){
  $('connection').textContent='Mất kết nối · '+error.message;
 }finally{pending=false;}
}
$('use-uid').onclick=()=>{if(current?.hardware.last_uid)$('uid').value=current.hardware.last_uid;else $('form-message').textContent='Chưa có thẻ vừa quẹt.';};
// Khóa nút trong lúc gửi để tránh người dùng tạo cùng thao tác hai lần.
function submit(formId,path,messageId,transform){
 $(formId).addEventListener('submit',async event=>{
  event.preventDefault();
  const button=event.target.querySelector('button');
  button.disabled=true;
  try{
   let data=Object.fromEntries(new FormData(event.target));
   if(transform)data=transform(data,event.target);
   const result=await api(path,data);
   $(messageId).textContent=result.ok===false?result.message:'Đã lưu thành công.';
   await refresh();
  }catch(error){$(messageId).textContent=error.message;}
  finally{button.disabled=false;}
 });
}
submit('card-form','/api/cards','form-message');submit('simulate-form','/api/simulate','simulate-message');submit('settings-form','/api/settings','settings-message',(data,form)=>{for(const k of Object.keys(data))data[k]=Number(data[k]);return data;});setTimeout(refresh,0);setInterval(refresh,PARKING_UI.refreshMs);

// Số phiên reset thay đổi: bỏ cache form/thông báo cũ để không hiện lại dữ liệu đã xóa.
function applyResetVersion(h){
 if(resetVersion===h.reset_version)return;
 const changed=resetVersion!==null;
 resetVersion=h.reset_version;settingsLoaded=false;
 if(changed){
  $('card-form').reset();$('simulate-form').reset();
  for(const id of ['form-message','settings-message','history-message','simulate-message'])$(id).textContent='';
 }
}
// Chỉ gọi endpoint phá hủy sau khi người dùng xác nhận; mô tả lấy mặc định từ server.
async function resetAll(){
 const d=PARKING_UI.defaults;
 if(!window.confirm(`Reset toàn bộ bãi xe? Xóa tất cả thẻ đăng ký, thẻ vãng lai, lượt xe (kể cả xe đang trong bãi), tiền và ảnh. Cấu hình về ${d.capacity} chỗ, ${money(d.fee_per_block)}/${d.billing_seconds} giây, miễn ${d.free_seconds} giây. Không thể hoàn tác trên giao diện.`))return;
 const button=$('reset-all');button.disabled=true;
 try{
  const result=await api('/api/reset',{confirm:true});
  $('reset-message').textContent='Đã reset toàn bộ dữ liệu bãi xe.'+(result.warning?' '+result.warning:'');
  settingsLoaded=false;await refresh();
 }catch(error){$('reset-message').textContent=error.message;}
 finally{button.disabled=false;}
}
$('reset-all').addEventListener('click',resetAll);

// Một src giữ một kết nối MJPEG; bỏ src khi đổi tab để giải phóng stream không dùng.
function updateLiveCamera(h){
 const img=$('live-camera'),hint=$('camera-placeholder');
 if($('monitor-panel').hidden){img.removeAttribute('src');img.hidden=true;return;}
 $('live-status').textContent=h.camera_live?'● Trực tiếp':'Chưa có hình';
 if(h.camera_live){
  if(!img.getAttribute('src'))img.src='/camera/stream?t='+Date.now();
 }else{
  img.hidden=true;img.removeAttribute('src');hint.hidden=false;
  hint.textContent=h.mode==='Mô phỏng'?'Chế độ mô phỏng không có camera thật':'Camera chưa sẵn sàng. Đang kết nối lại…';
 }
}
$('live-camera').onload=()=>{$('live-camera').hidden=false;$('camera-placeholder').hidden=true;};
$('live-camera').onerror=()=>{$('live-camera').hidden=true;$('live-camera').removeAttribute('src');$('camera-placeholder').hidden=false;$('camera-placeholder').textContent='Đang kết nối lại camera…';$('live-status').textContent='Đang kết nối lại';};

// Ưu tiên visit_id của sự kiện; không chọn theo biển số OCR vì có thể nhận diện sai.
function selectParkingVisit(s){
 const e=s.hardware.last_event;
 if(e){
  if(!e.ok)return null;
  if(e.visit_id!=null)return [...s.active,...s.recent,...(s.last_exit?[s.last_exit]:[])].find(v=>v.id===e.visit_id)||null;
  if(e.action==='entry')return s.active.find(v=>v.uid===e.uid)||null;
  if(s.last_exit?.uid===e.uid)return s.last_exit;
  return [...s.recent].filter(v=>v.uid===e.uid&&v.exited!=null).sort((a,b)=>b.exited-a.exited)[0]||null;
 }
 const candidates=[...s.active,...(s.last_exit?[s.last_exit]:[])];
 return candidates.sort((a,b)=>(b.exited??b.entered)-(a.exited??a.entered))[0]||null;
}
// Chỉ định dạng thời gian cho web; thời điểm và phí chính thức thuộc SQLite.
function parkingDuration(seconds){
 seconds=Math.max(0,Math.floor(seconds));const hours=Math.floor(seconds/3600),minutes=Math.floor(seconds%3600/60);
 return (hours?hours+' giờ ':'')+minutes+' phút '+seconds%60+' giây';
}
// Xe đã ra dùng phí đã chốt; xe đang đỗ chỉ hiển thị dự tính theo biểu phí hiện tại.
function parkingFee(v,settings,now){
 if(v.exited!=null)return v.fee;
 const billable=Math.max(0,now-v.entered-settings.free_seconds);
 return Math.ceil(billable/settings.billing_seconds)*settings.fee_per_block;
}
// Lấy chủ thẻ đã đăng ký nếu có; thẻ không đăng ký luôn hiển thị khách vãng lai.
function updateParkingDetails(s){
 const v=selectParkingVisit(s),card=v?s.cards.find(c=>c.uid===v.uid):null;
 const now=s.server_time??Date.now()/1000;
 $('parking-owner').textContent=v?(card?.owner||(card?'Chưa nhập tên':'Khách vãng lai')):'—';
 $('parking-card-type').textContent=v?(card?'Đã đăng ký':'Vãng lai'):'';
 $('parking-plate').textContent=v?v.plate:'—';
 $('parking-uid').textContent=v?v.uid:'—';
 $('parking-entered').textContent=v?date(v.entered):'—';
 $('parking-exited').textContent=v?(v.exited!=null?date(v.exited):'Đang gửi'):'—';
 $('parking-duration').textContent=v?parkingDuration((v.exited??now)-v.entered):'—';
 $('parking-fee-label').textContent=v&&v.exited==null?'TIỀN GỬI TẠM TÍNH':'TIỀN GỬI XE';
 $('parking-fee').textContent=v?money(parkingFee(v,s.settings,now)):'—';
 $('fee-policy').textContent='Biểu phí: '+money(s.settings.fee_per_block)+' / '+s.settings.billing_seconds+' giây · Miễn '+s.settings.free_seconds+' giây đầu · Làm tròn lên từng block.';
}

// Đồng bộ tab, ARIA và hash URL; giữ điều hướng bằng bàn phím cho cả hai chế độ.
function selectTab(name,focus=false){
 for(const key of ['monitor','management']){
  const selected=key===name,button=$(key+'-tab');
  button.setAttribute('aria-selected',String(selected));button.tabIndex=selected?0:-1;
  $(key+'-panel').hidden=!selected;
  if(selected&&focus)button.focus();
 }
 history.replaceState(null,'','#'+name);
 if(current)updateLiveCamera(current.hardware);
}
for(const name of ['monitor','management']){$(name+'-tab').addEventListener('click',()=>selectTab(name));$(name+'-tab').addEventListener('keydown',e=>{if(['ArrowLeft','ArrowRight','Home','End'].includes(e.key)){e.preventDefault();const target=e.key==='Home'?'monitor':e.key==='End'?'management':name==='monitor'?'management':'monitor';selectTab(target,true);}});}
selectTab(location.hash==='#management'?'management':'monitor');

$("clear-history").addEventListener("click",async()=>{if(!window.confirm("Xóa toàn bộ lượt vào/ra đã kết thúc và ảnh tương ứng? Tổng phí đã ghi nhận sẽ về 0. Xe đang trong bãi được giữ lại."))return;const button=$("clear-history");button.disabled=true;try{const result=await api("/api/history/clear",{confirm:true});$("history-message").textContent="Đã xóa "+result.deleted+" lượt đã kết thúc."+(result.warning?" "+result.warning:"");await refresh();}catch(error){$("history-message").textContent=error.message;}finally{button.disabled=false;}});

// Đồng hồ server quyết định độ cũ số đo; không dùng giờ máy khách để so sánh.
function updateDistance(h,now){
 updateOCR(h);
 const valid=Number.isFinite(h.distance_cm)&&Number.isFinite(h.distance_updated)&&Number.isFinite(now)&&now-h.distance_updated<=PARKING_UI.distanceMaxAge;
 $('distance-value').textContent=valid?h.distance_cm.toFixed(1)+' cm':'—';
 $('distance-status').textContent=valid?(h.distance_status||'Đang đo'):(Number.isFinite(h.distance_cm)?'Dữ liệu đã cũ':h.distance_status||'Chưa bật cảm biến');
}

let previewPending=false;
// Tách kết quả nhận diện khỏi kết quả ghi lượt; dự đoán không được sửa biển số đã lưu.
function renderOCR(result){
 const raw=typeof result?.raw==='string'?result.raw.trim().replace(/\s+/gu,' ').toUpperCase().slice(0,PARKING_UI.rawTextMaxLength):'';
 const predicted=['unreadable','low_confidence'].includes(result?.status)&&/[A-Z0-9]/u.test(raw);
 $('ocr-plate').textContent=result?.status==='ok'?result.plate:predicted?'Dự đoán: '+raw:'Không đọc được biển số xe';
 $('ocr-status').textContent=result?.status==='ok'
  ?(result.accepted===true?(result.match===false?'OCR khác biển số lưu · Đã xử lý theo thẻ':result.action==='exit'?'Đã ghi lượt ra theo thẻ':result.card_type==='registered'?'Thẻ đã đăng ký · Đã ghi lượt vào':'Khách vãng lai · Đã ghi lượt vào'):result.accepted===false?(result.rejection_reason||'Chưa ghi lượt xe'):'Đọc thử · Chưa ghi lượt xe')
  :predicted?'Chưa xác nhận · '+(result.status==='low_confidence'?'Độ tin cậy thấp':'Chưa đúng định dạng biển số')
  :(result?.message||'Không đọc được biển số xe').replace(/\s*Đặt giấy[^.!?]*(?:[.!?]|$)/gu,'').trim();
 if(result?.accepted===true&&result.status!=='ok')$('ocr-status').textContent+=' · Đã ghi lượt theo thẻ';
 $('ocr-detail').textContent=result?`Thời gian: ${result.seconds} giây${Number.isFinite(result.confidence)?' · Điểm OCR ký tự: '+result.confidence+'/100':''}`:'';
 if(result?.source==='scan')$('ocr-detail').textContent+=' · Tự động sau quẹt thẻ'+(result.action==='entry'?' · Xe vào':result.action==='exit'?' · Xe ra':'');
 const photo=result?.photo;
 $('ocr-photo-link').hidden=!photo;
 if(photo){const url='/photos/'+photo;$('ocr-photo-link').href=url;if($('ocr-photo').getAttribute('src')!==url)$('ocr-photo').src=url;}
 else $('ocr-photo').removeAttribute('src');
}
// Khi OCR bận, ẩn ảnh/kết quả trước để tránh tưởng nhầm là kết quả của lượt hiện tại.
function updateOCR(h){
 $('ocr-preview').disabled=!h.ocr_enabled||!h.camera_live||h.ocr_busy||previewPending;
 if(h.ocr_busy||previewPending){$('ocr-status').textContent='Đang đọc biển số…';$('ocr-plate').textContent='Đang xử lý…';$('ocr-detail').textContent='';$('ocr-photo-link').hidden=true;}
 else if(h.last_ocr)renderOCR(h.last_ocr);
 else{$('ocr-status').textContent=h.ocr_status||'Chưa bật OCR';$('ocr-plate').textContent='Chưa đọc biển số';$('ocr-detail').textContent='';$('ocr-photo-link').hidden=true;}
 positionOCRRegion();
}
// Tính offset letterbox/crop theo object-fit trước khi ánh xạ ROI chuẩn hóa lên CSS pixel.
function positionOCRRegion(){
 const overlay=$('ocr-roi'),img=$('live-camera'),config=current?.hardware.ocr_config;
 overlay.hidden=!current?.hardware.ocr_enabled||!config||img.hidden||!img.naturalWidth;
 if(overlay.hidden)return;
 const [x,y,w,h]=config.roi,box=img.getBoundingClientRect();
 const cover=typeof getComputedStyle==='function'&&getComputedStyle(img).objectFit==='cover';
 const scale=(cover?Math.max:Math.min)(box.width/img.naturalWidth,box.height/img.naturalHeight);
 const width=img.naturalWidth*scale,height=img.naturalHeight*scale;
 overlay.style.left=((box.width-width)/2+x*width)+'px';
 overlay.style.top=((box.height-height)/2+y*height)+'px';
 overlay.style.width=(w*width)+'px';overlay.style.height=(h*height)+'px';
}
new ResizeObserver(positionOCRRegion).observe($('live-camera'));
$('live-camera').addEventListener('load',positionOCRRegion);
if(typeof $('camera-view').requestFullscreen!=='function')$('camera-fullscreen').hidden=true;
$('camera-fullscreen').addEventListener('click',async()=>{
 try{if(document.fullscreenElement)await document.exitFullscreen();else await $('camera-view').requestFullscreen();}
 catch(error){$('camera-fullscreen').title='Trình duyệt chưa cho phép toàn màn hình: '+error.message;}
});
$('ocr-preview').addEventListener('click',async()=>{
 previewPending=true;$('ocr-preview').disabled=true;$('ocr-status').textContent='Đang đọc biển số…';
 try{const result=await api('/api/ocr/preview',{});renderOCR(result.ocr);}
 catch(error){$('ocr-plate').textContent='Không đọc được biển số xe';$('ocr-status').textContent=error.message;}
 finally{previewPending=false;await refresh();}
});
