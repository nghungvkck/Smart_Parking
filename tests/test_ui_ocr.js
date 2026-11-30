// Minimal DOM exercise for OCR rendering; no browser/package dependencies.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const {execFileSync}=require('node:child_process');
const elements=new Map();
const html=fs.readFileSync(__dirname+'/../app/static/index.html','utf8');
const validIds=new Set([...html.matchAll(/id="([^"]+)"/g)].map(m=>m[1]));
assert.ok(validIds.has('card-form'));
assert.ok(validIds.has('cards'));
assert.ok(validIds.has('use-uid'));
assert.ok(!validIds.has('ocr-mode'));

function element(id){
 if(id!=='created')assert.ok(validIds.has(id),'Missing HTML element: '+id);
 if(!elements.has(id))elements.set(id,{textContent:'',hidden:false,style:{},naturalWidth:1280,naturalHeight:720,
  setAttribute(){},removeAttribute(){},getAttribute(){return null},addEventListener(){},replaceChildren(){},append(){},
  getBoundingClientRect(){return {width:640,height:480}},elements:{},focus(){},reset(){this.resetCalls=(this.resetCalls||0)+1}});
 return elements.get(id);
}
const snapshot={hardware:{ocr_enabled:true,camera_live:true,ocr_busy:false,ocr_config:{roi:[.05,.2,.9,.6]},
 mode:'Phần cứng',reset_version:0,last_event:{ok:true,action:'entry',uid:'04AABBCC',plate:'59A1-12345',warning:'Không đọc được biển số xe'}},
 settings:{capacity:10,fee_per_block:5000,billing_seconds:10,free_seconds:0},server_time:100,
 active:[{uid:'04AABBCC',plate:'59A1-12345',entered:90}],recent:[],cards:[],occupied:1,available:9,revenue:0,last_exit:null};
const context=vm.createContext({document:{getElementById:element,createElement:()=>element('created')},
 history:{replaceState(){}},location:{hash:''},window:{confirm:()=>false},
 ResizeObserver:class{observe(){}},setTimeout(){},setInterval(){},console,
 fetch:async()=>({ok:true,json:async()=>structuredClone(snapshot)})});
// Nạp đúng tham số Python dùng trên server để phát hiện cấu hình UI bị lệch.
const configJSON=execFileSync(process.env.PYTHON||'python3',
 ['-c','import json; from config.settings import public_config; print(json.dumps(public_config()))'],
 {cwd:__dirname+'/..',encoding:'utf8'});
vm.runInContext('const PARKING_UI = Object.freeze('+configJSON+');',context);
vm.runInContext(fs.readFileSync(__dirname+'/../app/static/ui.js','utf8'),context);
(async()=>{
 await vm.runInContext('refresh()',context);
 assert.ok(element('event').textContent.includes('Không đọc được biển số xe'));
 assert.ok(!element('event').textContent.includes('${e.warning}'));
 vm.runInContext('renderOCR({status:"ok",plate:"59A1-12345",match:true,accepted:true,action:"exit",seconds:1.2,confidence:91})',context);
 assert.equal(element('ocr-plate').textContent,'59A1-12345');
 assert.ok(element('ocr-status').textContent.includes('Đã ghi lượt ra theo thẻ'));
 vm.runInContext('renderOCR({status:"ok",plate:"30A-12345",match:false,accepted:true,seconds:1.2,confidence:91})',context);
 assert.ok(element('ocr-status').textContent.includes('Đã xử lý theo thẻ'));
 assert.ok(!element('ocr-status').textContent.includes('từ chối'));
 vm.runInContext('renderOCR({status:"ok",plate:"59A1-12345",source:"scan",action:"entry",photo:"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.jpg",seconds:1})',context);
 assert.equal(element('ocr-photo').src,'/photos/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.jpg');
 assert.equal(element('ocr-photo-link').hidden,false);
 assert.ok(element('ocr-detail').textContent.includes('Tự động sau quẹt thẻ'));
 vm.runInContext('renderOCR({status:"unreadable",plate:null,seconds:1.2,confidence:0,message:"Không đọc được biển số xe"})',context);
 assert.equal(element('ocr-plate').textContent,'Không đọc được biển số xe');
 assert.equal(element('ocr-photo-link').hidden,true);
 // Confident text rejected by the plate format is still useful as a prediction.
 vm.runInContext('renderOCR({status:"unreadable",raw:" 59A1 12B45 ",confidence:91.5,seconds:2.527})',context);
 assert.equal(element('ocr-plate').textContent,'Dự đoán: 59A1 12B45');
 assert.equal(element('ocr-status').textContent,'Chưa xác nhận · Chưa đúng định dạng biển số');
 assert.ok(element('ocr-detail').textContent.includes('Điểm OCR ký tự: 91.5/100'));
 vm.runInContext('renderOCR({status:"low_confidence",raw:"59a1-12345",confidence:20,seconds:1})',context);
 assert.equal(element('ocr-plate').textContent,'Dự đoán: 59A1-12345');
 assert.equal(element('ocr-status').textContent,'Chưa xác nhận · Độ tin cậy thấp');
 // No invented candidate for empty/noise output; errors discard the previous guess.
 for(const result of [{status:'unreadable',raw:'   '},{status:'unreadable',raw:'- .'},
                      {status:'error',raw:'59A1-12345'},{status:'timeout',raw:'59A1-12345'}]){
  context.nextResult=result;
  vm.runInContext('renderOCR(nextResult)',context);
  assert.equal(element('ocr-plate').textContent,'Không đọc được biển số xe');
 }
 vm.runInContext('renderOCR({status:"unreadable",raw:"12-81 168.88",accepted:true,seconds:1})',context);
 assert.equal(element('ocr-plate').textContent,'Dự đoán: 12-81 168.88');
 assert.ok(element('ocr-status').textContent.includes('Đã ghi lượt theo thẻ'));
 assert.equal(element('parking-card-type').textContent,'Vãng lai');
 assert.equal(element('parking-owner').textContent,'Khách vãng lai');
 snapshot.cards=[{uid:'04AABBCC',plate:'59A1-12345',owner:'An'}];
 await vm.runInContext('refresh()',context);
 assert.equal(element('parking-card-type').textContent,'Đã đăng ký');
 assert.equal(element('parking-owner').textContent,'An');
 // Predictions never change the plate taken from the NFC record.
 assert.equal(element('parking-plate').textContent,'59A1-12345');
 // 16:9 image in a 640x480 box: 60px letterbox above, ROI begins 72px into image.
 element('live-camera').hidden=false;
 vm.runInContext('positionOCRRegion()',context);
 assert.equal(element('ocr-roi').style.left,'32px');
 assert.equal(element('ocr-roi').style.top,'132px');
 assert.equal(element('ocr-roi').style.width,'576px');
 assert.equal(element('ocr-roi').style.height,'216px');
 // Cancel never calls the destructive endpoint; confirmation resets forms and tariffs.
 const resetCalls=[];
 context.fetch=async(path,options)=>{
  resetCalls.push({path,options});
  if(path==='/api/reset'){
   assert.equal(JSON.parse(options.body).confirm,true);
   snapshot.hardware.reset_version=1;snapshot.hardware.last_event=null;snapshot.hardware.last_ocr=null;
   snapshot.hardware.last_uid='';snapshot.active=[];snapshot.recent=[];snapshot.cards=[];
   snapshot.occupied=0;snapshot.available=10;snapshot.revenue=0;snapshot.last_exit=null;
   return {ok:true,json:async()=>({ok:true,warning:''})};
  }
  return {ok:true,json:async()=>structuredClone(snapshot)};
 };
 await vm.runInContext('resetAll()',context);
 assert.equal(resetCalls.length,0);
 element('settings-form').elements.fee_per_block={value:9999};
 context.window.confirm=()=>true;
 await vm.runInContext('resetAll()',context);
 assert.equal(resetCalls.filter(c=>c.path==='/api/reset').length,1);
 assert.equal(element('cards').hidden,false);
 assert.equal(element('parking-plate').textContent,'—');
 assert.equal(element('card-form').resetCalls,1);
 assert.equal(element('simulate-form').resetCalls,1);
 assert.equal(element('settings-form').elements.fee_per_block.value,5000);
 assert.equal(element('reset-all').disabled,false);
 assert.ok(element('reset-message').textContent.includes('Đã reset'));
 context.fetch=async()=>({ok:false,json:async()=>({error:'Đang xử lý lượt xe'})});
 await vm.runInContext('resetAll()',context);
 assert.ok(element('reset-message').textContent.includes('Đang xử lý'));
 assert.equal(element('reset-all').disabled,false);
 console.log('Registered/visitor UI, OCR/ROI and confirmed/cancelled/busy reset: OK');
})().catch(error=>{console.error(error);process.exitCode=1});
