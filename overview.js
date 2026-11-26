'use strict';
const data=JSON.parse(document.getElementById('data').textContent);
const $=id=>document.getElementById(id), nf=new Intl.NumberFormat('en-GB');
const fmt=n=>nf.format(n), signed=n=>n>0?'+'+fmt(n):n<0?'−'+fmt(-n):'0';
const DAY=86400000, time=k=>Date.parse(k+'T00:00:00Z'), key=t=>new Date(t).toISOString().slice(0,10);
const dateFmt=new Intl.DateTimeFormat('en-GB',{day:'numeric',month:'short',timeZone:'UTC'});
const stamp=k=>dateFmt.format(time(k)), full=k=>stamp(k)+' '+k.slice(0,4);
const span=(a,b)=>a===b?full(a):((a.slice(0,4)===b.slice(0,4)?stamp(a):full(a))+' – '+full(b));
const presets={weekToDate:'This week',week:'Last 7 days',month:'This month',quarter:'Last 3 months',all:'All history'};
const codes={i:[['o','Opened'],['c','Closed'],['r','Reopened']],p:[['o','Opened'],['m','Merged'],['c','Closed unmerged'],['r','Reopened']]};
const names={i:'Issues',p:'Pull requests'}, series={i:'Closed',p:'Merged'};
const first=time(data.first), end=time(data.through), rows=data.daily;
let selected='week',bins=[],unit='day',single=false;
function bounds(p){
  const monday=end-((new Date(end).getUTCDay()+6)%7)*DAY;
  const requested={weekToDate:monday,week:end-6*DAY,month:time(data.through.slice(0,7)+'-01'),quarter:end-89*DAY,all:first}[p];
  return {lo:Math.max(first,requested),clipped:requested<first};
}
function total(list){
  const last=list.at(-1),result={start:list[0].date,end:last.date,size:last.size,add:0,del:0};
  for(const k of ['i','p']){
    const out={o:0,r:0,c:0,m:0,q:last[k].q};
    for(const r of list)for(const c of ['o','r','c','m'])out[c]+=r[k][c];
    out.net=out.o+out.r-out.c-out.m+list.reduce((n,r)=>n+(r.adjustment?.[k]??0),0);out.initial=out.q-out.net;
    result[k]=out;
  }
  for(const r of list){result.add+=r.add;result.del+=r.del}
  const correction=list.reduce((sum,r)=>sum+Object.values(r.adjustment?.languages??{}).reduce((a,b)=>a+b,0),0);
  result.initial=result.size-result.add+result.del-correction;return result;
}
function groups(list,unit){
  const grouped=new Map();
  for(const row of list){
    let group=row.date;
    if(unit==='week'){const t=time(group);group=key(t-(new Date(t).getUTCDay()+6)%7*DAY)}
    if(unit==='month')group=group.slice(0,7);
    if(!grouped.has(group))grouped.set(group,[]);
    grouped.get(group).push(row);
  }
  return [...grouped.values()].map(total);
}
function partial(b){
  if(unit==='week')return time(b.end)-time(b.start)!==6*DAY;
  if(unit==='month'){const dt=new Date(time(b.end)+DAY);return b.start.slice(-2)!=='01'||dt.getUTCDate()!==1}
  return false;
}
function binLabel(b){return span(b.start,b.end)+(partial(b)?' (partial '+unit+')':'')}
function balanceChange(delta,opening,date){
  return (delta===0?'unchanged':signed(delta))+' from '+fmt(opening)+' at the start of '+stamp(date);
}
function workPanel(k,t,prev){
  const v=t[k],ending=k==='i'?'issues':'PRs';
  const stats=codes[k].map(([c,label])=>'<div><span>'+label+'</span><strong>'+fmt(v[c])+'</strong>'+(prev?'<small>'+signed(v[c]-prev[k][c])+' vs prior</small>':'')+'</div>').join('');
  const phrase=balanceChange(v.net,v.initial,t.start);
  return '<section class="panel"><h2>'+names[k]+'</h2><div class="summary"><strong class="big">'+fmt(v.q)+'</strong><span class="sub">still open</span><span class="delta">· '+phrase+'</span></div><div class="counts">'+stats+'</div>'+
    (single?'<p class="foot">'+fmt(v.initial)+' open '+ending+' at start → '+fmt(v.q)+' at end.</p>':
     '<div class="legend"><span><i class="l-open"></i>Opened</span><span><i class="l-done"></i>'+series[k]+'</span></div><svg class="plot" id="'+k+'plot"></svg><p class="readout" id="'+k+'read"></p>')+'</section>';
}
function steps(max){
  const rough=Math.max(1,max/3),mag=10**Math.floor(Math.log10(rough));
  return [1,2,2.5,5,10].map(n=>n*mag).find(n=>n>=rough&&Number.isInteger(n));
}
function scale(lo,hi,zero){
  const step=steps(zero?hi:hi-lo);
  const base=zero?0:Math.max(0,Math.floor(lo/step)*step);
  return [base,Math.max(base+step,Math.ceil(hi/step)*step),step];
}
function chart(id,lines,limits,barKey){
  const el=$(id), width=Math.max(100,Math.round(el.clientWidth)),height=el.clientHeight;
  const [low,high,step]=limits;
  const label=n=>high>=1000000?(n/1000000).toLocaleString('en-GB',{maximumFractionDigits:5})+'m':high>=10000?(n/1000).toLocaleString('en-GB',{maximumFractionDigits:2})+'k':fmt(n);
  const left=Math.max(...[low,high,low+step].map(n=>label(n).length))*7+10;
  const right=lines?.length>1?53:8, top=12, bottom=height-26,available=width-right-left;
  const y=n=>bottom-(n-low)/(high-low)*(bottom-top);
  const slot=available/bins.length,x=i=>left+(i+.5)*slot;
  // Stock charts include the opening balance and run through the end of the last bucket.
  const edge=i=>left+i*slot;
  let svg='<title>'+({iplot:'Issue activity',pplot:'Pull request activity',queueplot:'Open queues',codeplot:'Project source lines'}[id])+'</title>';
  for(let tick=low;tick<=high;tick+=step){
    const yy=y(tick);svg+='<path d="M'+left+' '+yy+'h'+available+'" stroke="#393d4e"/><text text-anchor="end" x="'+(left-5)+'" y="'+(yy+4)+'">'+label(tick)+'</text>';
  }
  const stride=Math.ceil(bins.length/Math.max(2,Math.floor(available/64)));
  function tickText(dx,anchor,text){
    svg+='<text x="'+dx+'" y="'+(height-5)+'" text-anchor="'+anchor+'">'+text+'</text>';
  }
  if(barKey){
    bins.forEach((b,i)=>{
      if(i%stride===0)tickText(Math.max(left+14,Math.min(width-right-12,x(i))),'middle',
        (unit==='month'?b.start.slice(0,7):stamp(b.start))+(partial(b)?'*':''));
    });
  }else{
    tickText(left,'start','Start');
    bins.forEach((b,i)=>{
      const last=i===bins.length-1;
      const room=edge(i+1)-left>=48 && (last||edge(bins.length)-edge(i+1)>=58);
      if(room&&(last||(i+1)%stride===0)){
        tickText(edge(i+1),last?'end':'middle',
          (unit==='month'?b.end.slice(0,7):stamp(b.end))+(partial(b)?'*':''));
      }
    });
  }
  if(barKey){
    const done=barKey==='i'?'c':'m', bw=Math.min(18,slot*.34), gap=Math.min(3,slot*.12);
    bins.forEach((b,i)=>{
      for(const [j,k] of ['o',done].entries()){
        const n=b[barKey][k];if(!n)continue;
        svg+='<rect x="'+(x(i)+(j-1)*bw+(j-.5)*gap)+'" y="'+y(n)+'" width="'+Math.max(.6,bw-.6)+'" height="'+(bottom-y(n))+'" rx="1" '+(j?'fill="#bba3ec"':'fill="#253e3c" stroke="#82d7c1"')+'/>';
      }
    });
  }else{
    let priorY=-100;
    for(const s of lines){
      const coords=s.values.map((v,i)=>edge(i)+','+y(v)).join(' ');
      if(id==='codeplot')svg+='<polygon points="'+left+','+bottom+' '+coords+' '+edge(bins.length)+','+bottom+'" fill="#94c9f6" opacity=".08"/>';
      svg+='<polyline points="'+coords+'" fill="none" stroke="'+s.color+'" stroke-width="2.8" stroke-linejoin="round" '+(s.dash?'stroke-dasharray="6 4"':'')+'/>';
      if(lines.length>1){
        let yy=y(s.values.at(-1));if(Math.abs(yy-priorY)<14)yy=priorY>top+16?priorY-15:priorY+15;
        svg+='<text class="endLabel" x="'+(width-right+6)+'" y="'+(yy+4)+'">'+s.name+'</text>';priorY=yy;
      }
    }
  }
  bins.forEach((b,i)=>{
    const label=binLabel(b),desc=barKey?label+' · '+fmt(b[barKey].o)+' opened / '+fmt(b[barKey][barKey==='i'?'c':'m'])+' '+series[barKey].toLowerCase():id==='queueplot'?label+' · '+fmt(b.i.q)+' open issues / '+fmt(b.p.q)+' open PRs':label+' · '+fmt(b.size)+' project source lines';
    svg+='<g class="point" data-bin="'+i+'" role="img" aria-label="'+desc+'" tabindex="'+(i===0?'0':'-1')+'"><title>'+desc+'</title><rect x="'+edge(i)+'" y="0" width="'+slot+'" height="'+bottom+'" fill="transparent"/></g>';
  });
  el.setAttribute('viewBox','0 0 '+width+' '+height);el.innerHTML=svg;
}
function draw(){
  if(single)return;
  const max=Math.max(...bins.flatMap(b=>[b.i.o,b.i.c,b.p.o,b.p.m]));
  for(const k of ['i','p'])chart(k+'plot',null,scale(0,max,true),k);
  const issues=[bins[0].i.initial,...bins.map(b=>b.i.q)],prs=[bins[0].p.initial,...bins.map(b=>b.p.q)];
  chart('queueplot',[{name:'Issues',values:issues,color:'#94c9f6'},{name:'PRs',values:prs,color:'#bba3ec',dash:true}],scale(0,Math.max(...issues,...prs),true));
  const sizes=[bins[0].initial,...bins.map(b=>b.size)];
  chart('codeplot',[{values:sizes,color:'#94c9f6'}],scale(Math.min(...sizes),Math.max(...sizes),false));
}
let defaultNotes={};
function readPoint(el,i){
  const b=bins[i],id=el.id;
  if(id==='queueplot')$('queuefoot').textContent=binLabel(b)+' · '+fmt(b.i.q)+' open issues · '+fmt(b.p.q)+' open PRs';
  else if(id==='codeplot')$('codefoot').textContent=binLabel(b)+' · '+fmt(b.size)+' lines · '+signed(b.size-b.initial)+' net';
  else{const k=id[0];$(k+'read').textContent=binLabel(b)+' · '+codes[k].map(([c,label])=>fmt(b[k][c])+' '+label.toLowerCase()).join(' · ')}
}
function render(){
  const {lo,clipped}=bounds(selected),list=rows.filter(r=>r.date>=key(lo)),days=list.length;
  const t=total(list),offset=selected==='weekToDate'?7*DAY:days*DAY;
  const prevLo=lo-offset,prevEnd=end-offset;
  const prior=selected!=='all'&&!clipped&&prevLo>=first?total(rows.filter(r=>r.date>=key(prevLo)&&r.date<=key(prevEnd))):null;
  single=days===1;unit=days<=31?'day':days<=180?'week':'month';bins=groups(list,unit);
  $('period').textContent=span(key(lo),data.through)+' UTC'+(clipped?' · Available since '+full(data.first):'')+(prior?(selected==='weekToDate'?' · Same weekdays last week: ':' · Prior period ')+span(key(prevLo),key(prevEnd)):selected!=='all'?' · Insufficient earlier history for comparison':'');
  for(const b of $('ranges').children)b.setAttribute('aria-pressed',String(b.dataset.key===selected));
  $('work').innerHTML=workPanel('i',t,prior)+workPanel('p',t,prior);
  for(const id of ['queueplot','codeplot'])$(id).toggleAttribute('hidden',single);
  $('net').textContent='Issues '+signed(t.i.net)+' · PRs '+signed(t.p.net)+' over the range';
  $('size').textContent=fmt(t.size);$('sizedelta').textContent=balanceChange(t.size-t.initial,t.initial,t.start);
  $('churn').innerHTML='<span><strong>'+fmt(t.add)+'</strong> added</span><span><strong>'+fmt(t.del)+'</strong> removed</span>';
  const prevRow=rows.find(r=>r.date===key(lo-DAY)), langs=list.at(-1).languages;
  const leaders=Object.entries(langs).sort((a,b)=>b[1]-a[1]).slice(0,2);
  $('langsummary').textContent='Languages · '+leaders.map(([k,v])=>k+' '+(100*v/t.size).toFixed(1)+'%').join(' · ');
  $('langs').innerHTML=[...new Set([...Object.keys(langs),...Object.keys(prevRow?.languages??{})])].sort((a,b)=>(langs[b]||0)-(langs[a]||0)).map(k=>'<tr><th>'+k+'</th><td>'+fmt(langs[k]||0)+'</td><td>'+signed((langs[k]||0)-(prevRow?.languages[k]||0))+'</td></tr>').join('');
  const [authors,newAuthors,forks,inspected]=data.community[selected];
  $('people').textContent=authors===null?'—':fmt(authors);$('new').textContent=fmt(newAuthors);$('forks').textContent=forks===null?'—':fmt(forks)+' of '+fmt(inspected);
  $('communityfoot').hidden=forks!==null;
  const captions={queueplot:single?'Issues '+fmt(t.i.initial)+' → '+fmt(t.i.q)+' · PRs '+fmt(t.p.initial)+' → '+fmt(t.p.q):'Opening balance through the end of each '+unit+'.',
    codeplot:single?fmt(t.initial)+' → '+fmt(t.size)+' project source lines.':'Opening size through the end of each '+unit+'.'};
  for(const k of ['i','p'])captions[k+'plot']='Per '+unit+' · same scale on both activity charts';
  defaultNotes=captions;
  for(const [id,caption] of Object.entries(captions)){const el=$(noteId(id));if(el)el.textContent=caption}
  if(bins.some(partial))$('period').textContent+=' · * partial '+unit;
  $('tablelabel').textContent='Exact '+({day:'daily',week:'weekly',month:'monthly'}[unit])+' figures';
  $('rows').innerHTML=bins.map(b=>'<tr><th>'+binLabel(b)+'</th>'+[b.i.o,b.i.c,b.i.r,b.i.q,b.p.o,b.p.m,b.p.c,b.p.r,b.p.q,b.size,b.add,b.del].map(x=>'<td>'+fmt(x)+'</td>').join('')+'</tr>').reverse().join('');
  draw();
}
function noteId(id){return id==='codeplot'?'codefoot':id==='queueplot'?'queuefoot':id[0]+'read'}
for(const [k,label] of Object.entries(presets)){const b=document.createElement('button');b.dataset.key=k;b.textContent=label;b.onclick=()=>{selected=k;render()};$('ranges').append(b)}
$('stamp').textContent='Public GitHub data through '+full(data.through)+' UTC · Updated '+data.updated;
const [inspected,listed,reported]=data.forkCoverage;
$('coverage').textContent='Available history '+span(data.first,data.through)+'. This week runs from Monday through the latest complete UTC day. Last 7 days is a rolling seven-day window. This month starts on the first of the month containing the last complete day. Last 3 months spans 90 days. Partial weeks and months are marked in the exact figures. Public forks at collection: '+inspected+' inspected, '+listed+' listed, '+reported+' reported by GitHub.';
const adjustments=rows.filter(r=>r.adjustment);
if(adjustments.length){
  const note=document.createElement('p');
  note.textContent='Frozen history adjustments · '+adjustments.map(row=>{
    const a=row.adjustment, fields=[];
    if(a.i)fields.push('issues '+signed(a.i));
    if(a.p)fields.push('PRs '+signed(a.p));
    for(const [lang,n] of Object.entries(a.languages??{}))fields.push(lang+' lines '+signed(n));
    return full(row.date)+' · '+fields.join(', ')+'. '+a.reason+'.';
  }).join(' ');
  $('coverage').after(note);
}
for(const event of ['pointerover','focusin'])document.addEventListener(event,e=>{const p=e.target.closest('.point');if(p)readPoint(p.closest('svg'),Number(p.dataset.bin))});
for(const event of ['pointerout','focusout'])document.addEventListener(event,e=>{const p=e.target.closest('.point');if(p){const id=p.closest('svg').id;$(noteId(id)).textContent=defaultNotes[id]}});
document.addEventListener('keydown',e=>{
  const p=e.target.closest('.point');if(!p)return;
  const i=Number(p.dataset.bin),n={ArrowRight:i+1,ArrowLeft:i-1,Home:0,End:bins.length-1}[e.key];
  if(n===undefined)return;e.preventDefault();const dest=p.closest('svg').querySelector('[data-bin="'+Math.max(0,Math.min(bins.length-1,n))+'"]');p.setAttribute('tabindex','-1');dest.setAttribute('tabindex','0');dest.focus();
});
render();
let width=document.documentElement.clientWidth;
new ResizeObserver(()=>{const next=document.documentElement.clientWidth;if(next!==width){width=next;draw()}}).observe(document.documentElement);
