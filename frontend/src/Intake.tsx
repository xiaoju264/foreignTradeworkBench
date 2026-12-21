import {useEffect,useRef,useState} from 'react';
import {Camera, FileUp, X, FileText, CheckCircle2, LoaderCircle, ClipboardPaste, LayoutTemplate, Sparkles} from 'lucide-react';
import {api,json} from './api';
import type {Candidate,Extraction,Item,Template} from './types';

type Job={id:string;status:string;filename:string;file_id:string;result?:Extraction|Template;error?:string};
export type IntakeApplyOptions={file?:{id:string;name:string};docType?:string;mode?:'append'|'replace';template?:Template;numberStyle?:'auto'|'dot'|'comma';openEditor?:boolean};

const ITEM_PREVIEW_COLS:[string,string][]=[
  ['sku','货号'],
  ['description','商品描述'],
  ['specification','规格'],
  ['quantity','数量'],
  ['unit','单位'],
  ['unit_price','单价'],
  ['amount','金额'],
  ['packages','件数/箱数'],
  ['net_weight','净重'],
  ['gross_weight','毛重'],
  ['cbm','体积'],
];

export function Intake({purpose,docType,onClose,onApply,onTemplate,fieldNames,cloud}:{purpose:'data'|'template'|'external';docType:string;onClose:()=>void;onApply:(candidates:Candidate[],items:Item[],options?:IntakeApplyOptions)=>void;onTemplate:(t:Template)=>void;fieldNames:Record<string,string>;cloud?:boolean}){
  const [selectedType,setSelectedType]=useState(docType);
  const [dataWorkflow,setDataWorkflow]=useState<'data'|'document'>('data');
  const [mode,setMode]=useState<'append'|'replace'>('append');
  const input=useRef<HTMLInputElement>(null),camera=useRef<HTMLInputElement>(null);
  const video=useRef<HTMLVideoElement>(null);
  const [stream,setStream]=useState<MediaStream>();
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[result,setResult]=useState<Extraction>(),[job,setJob]=useState<Job>(),[selected,setSelected]=useState<Set<number>>(new Set()),[includeItems,setIncludeItems]=useState(true),[paste,setPaste]=useState(''),[preview,setPreview]=useState(''),[active,setActive]=useState<number>();
  useEffect(()=>{if(stream&&video.current)video.current.srcObject=stream;return()=>stream?.getTracks().forEach(track=>track.stop());},[stream]);
  useEffect(()=>()=>{if(preview)URL.revokeObjectURL(preview);},[preview]);
  const effectivePurpose=purpose==='data'?dataWorkflow:purpose;
  function show(r:Extraction){
    setResult(r);
    if(r.inferred_doc_type)setSelectedType(r.inferred_doc_type);
    setSelected(new Set(r.candidates.map((c,i)=>(c.score==null||c.score>=.75)&&r.candidates.filter(x=>x.field===c.field).length===1?i:-1).filter(i=>i>=0)));
    if(dataWorkflow==='document'&&r.items.length>0)setMode('replace');
    setBusy(false);
  }
  function selectAll(){if(result)setSelected(new Set(result.candidates.map((c,i)=>result.candidates.filter(x=>x.field===c.field).length===1?i:-1).filter(i=>i>=0)));}
  function selectCandidate(i:number,checked:boolean){setSelected(old=>{const next=new Set(old);if(checked){for(const j of next)if(result?.candidates[j].field===result?.candidates[i].field)next.delete(j);next.add(i);}else next.delete(i);return next;});}
  async function upload(file?:File){
    if(!file)return;
    setBusy(true);setError('');setResult(undefined);
    setPreview(file.type.startsWith('image/')?URL.createObjectURL(file):'');
    try{
      const uploadPurpose=effectivePurpose;
      const data=new FormData();data.append('file',file);data.append('purpose',uploadPurpose);data.append('doc_type',selectedType);
      let j:Job;
      if(cloud){
        const prepared=await api<{id:string;upload_url:string}>('/intake/prepare',json('POST',{filename:file.name,size:file.size,purpose:uploadPurpose,doc_type:selectedType}));
        const uploaded=await fetch(prepared.upload_url,{method:'PUT',body:file});
        if(!uploaded.ok)throw new Error('文件上传失败');
        j=await api<Job>('/intake/complete',json('POST',{id:prepared.id}));
      }else j=await api<Job>('/intake',{method:'POST',body:data});
      setJob(j);
      while(j.status==='queued'||j.status==='processing'){await new Promise(r=>setTimeout(r,700));j=await api<Job>(`/jobs/${j.id}`);setJob(j);}
      if(j.status!=='completed')throw new Error(j.error||'识别失败');
      if(purpose==='template'){onTemplate(j.result as Template);return;}
      show(j.result as Extraction);
    }catch(e){setError((e as Error).message);setBusy(false);}
  }
  async function pasteText(){if(!paste.trim())return;setBusy(true);setError('');try{show(await api<Extraction>('/intake/text',json('POST',{text:paste})));}catch(e){setError((e as Error).message);setBusy(false);}}
  async function openCamera(){if(!navigator.mediaDevices?.getUserMedia){camera.current?.click();return;}try{setStream(await navigator.mediaDevices.getUserMedia({video:{facingMode:{ideal:'environment'}},audio:false}));}catch{camera.current?.click();}}
  function capture(){const source=video.current;if(!source||!source.videoWidth)return;const canvas=document.createElement('canvas');canvas.width=source.videoWidth;canvas.height=source.videoHeight;canvas.getContext('2d')?.drawImage(source,0,0);canvas.toBlob(blob=>{if(blob){setStream(undefined);upload(new File([blob],`camera-${Date.now()}.jpg`,{type:'image/jpeg'}));}},'image/jpeg',.94);}
  const candidate=active!=null?result?.candidates[active]:undefined;
  const activeItemCols=result?.items?.length?ITEM_PREVIEW_COLS.filter(([key])=>key==='description'||result.items.some(it=>it[key]!=null&&String(it[key]).trim()!=='')):[];
  const hasItemPhotos=!!result?.items?.some(it=>Array.isArray(it.photos)&&it.photos.length>0);
  function submitApply(openEditor=false){
    if(!result)return;
    onApply(result.candidates.filter((_,i)=>selected.has(i)),includeItems?result.items:[],{
      file:job?{id:job.file_id,name:job.filename}:undefined,
      docType:selectedType,
      mode,
      template:result.template,
      numberStyle:result.inferred_number_style,
      openEditor,
    });
  }
  return <div className="overlay"><section className="intake-dialog"><header className="dialog-head"><div><div className="eyebrow">{purpose==='template'?'模板设计':purpose==='external'?'预审资料':'OCR 智能录入'}</div><h2>{purpose==='template'?'从原件生成模板':purpose==='external'?'导入外部单证':'导入业务资料'}</h2></div><button className="icon-btn" title="关闭" onClick={onClose}><X/></button></header>
    <div className="intake-content">
      {purpose==='data'&&<div className="mode-switch" role="radiogroup" aria-label="资料导入方式">
        <button type="button" className={`mode-card ${dataWorkflow==='data'?'active':''}`} disabled={busy} onClick={()=>{setDataWorkflow('data');setResult(undefined);}}><FileText size={18}/><div><strong>提取业务数据</strong><span>识别客户、商品、数量、单价和金额，填入当前单证模板</span></div></button>
        <button type="button" className={`mode-card ${dataWorkflow==='document'?'active':''}`} disabled={busy} onClick={()=>{setDataWorkflow('document');setResult(undefined);}}><Sparkles size={18}/><div><strong>按原件生成单证</strong><span>同时提取业务数据与高保真还原原件版式，生成新的可编辑单证</span></div></button>
      </div>}
      {(purpose!=='data'||dataWorkflow==='document')&&<label className="intake-type">单证类别<select value={selectedType} disabled={busy} onChange={e=>setSelectedType(e.target.value)}>{Object.entries({QT:'报价单 QT',PI:'形式发票 PI',SC:'销售合同 SC',CI:'商业发票 CI',PL:'装箱单 PL',CUSTOM:'其他单证'}).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>}
      <div className="dropzone" onDragOver={e=>e.preventDefault()} onDrop={e=>{e.preventDefault();if(!busy)upload(e.dataTransfer.files[0]);}}><div className="drop-icon"><FileUp/></div><h3>拖放文件或选择上传</h3><p>{effectivePurpose==='template'||effectivePurpose==='document'?'支持 XLSX、图片（JPG/PNG/WebP）或 PDF · 自动识别版式、表格、颜色与字段':'支持 JPG、PNG、PDF、XLSX、DOCX、TXT · 25 MB 以内'}</p><div className="button-row"><button className="btn primary" disabled={busy} onClick={()=>input.current?.click()}><FileUp size={16}/>选择文件</button><button className="btn" disabled={busy} onClick={openCamera}><Camera size={16}/>拍照</button></div><input ref={input} type="file" accept={effectivePurpose==='template'||effectivePurpose==='document'?'.xlsx,.pdf,image/*':'.xlsx,.docx,.pdf,.txt,image/*'} hidden onChange={e=>upload(e.target.files?.[0])}/><input ref={camera} type="file" accept="image/*" capture="environment" hidden onChange={e=>upload(e.target.files?.[0])}/></div>
      {stream&&<div className="camera-panel"><video ref={video} autoPlay playsInline muted/><div className="button-row"><button className="btn primary" onClick={capture}><Camera size={18}/>拍摄并识别</button><button className="btn" onClick={()=>setStream(undefined)}>关闭相机</button></div></div>}
      {!busy&&purpose!=='template'&&dataWorkflow!=='document'&&!result&&<div className="paste-box"><label>或粘贴订单 / 聊天文字<textarea placeholder="例如 Invoice No.: INV-001&#10;Buyer: ABC Trading&#10;Currency: USD" value={paste} onChange={e=>setPaste(e.target.value)} rows={4}/></label><button className="btn" onClick={pasteText}><ClipboardPaste size={16}/>提取字段</button></div>}
      {busy&&<div className="progress"><LoaderCircle className="spinner" size={21}/><div><strong>{job?.status==='processing'?(effectivePurpose==='document'?'正在识别数据并高保真还原版式…':'正在识别原件…'):'正在准备识别…'}</strong><p>首次运行 OCR 需要加载免费识别模型，请稍候。</p></div></div>}
      {error&&<div className="error-banner">{error}</div>}
      {result&&<div className="recognition-result">
        <div className="result-head"><h3><CheckCircle2 size={18}/>识别结果</h3><div className="result-badges">{result.inferred_doc_type&&<span className="tag">单证 {result.inferred_doc_type}</span>}{result.inferred_currency&&<span className="tag">币种 {result.inferred_currency}</span>}{result.inferred_number_style&&result.inferred_number_style!=='auto'&&<span className="tag">格式 {result.inferred_number_style==='dot'?'1,234.56':'1.234,56'}</span>}{result.template&&<span className="tag fidelity-tag"><LayoutTemplate size={12}/>已还原版式 · {result.template.columns.length}列×{result.template.rows.length}行</span>}<button className="text-btn" onClick={selectAll}>全选无冲突字段</button></div></div>
        <p className="muted">请核对内容，勾选需要应用的字段。货币符号与千分位已自动规范化解析；低置信度或存在多个候选的字段默认不选。</p>
        <div className="recognition-grid"><div>{result.candidates.length===0&&<p className="empty-small">未自动匹配常用字段，可查看原文后手动填写。</p>}{result.candidates.map((c,i)=><label key={i} className={`candidate ${active===i?'active':''}`} onMouseEnter={()=>setActive(i)}><input type="checkbox" checked={selected.has(i)} onChange={e=>selectCandidate(i,e.target.checked)}/><div><strong>{fieldNames[c.field]||c.field}</strong><span>{String(c.value??'')}</span><small>{c.location} {c.score!=null?`· ${(c.score*100).toFixed(0)}%`:''}</small></div></label>)}</div><div className="evidence"><h4>原件与识别依据</h4>{preview&&<div className="image-evidence"><img src={preview} alt="原始资料"/>{candidate?.box&&result.width&&result.height&&<div className="highlight-box" style={{left:`${candidate.box[0]/result.width*100}%`,top:`${candidate.box[1]/result.height*100}%`,width:`${(candidate.box[2]-candidate.box[0])/result.width*100}%`,height:`${(candidate.box[3]-candidate.box[1])/result.height*100}%`}}/>}</div>}{candidate&&<p>{candidate.source_text}</p>}{job&&<a href={`/api/files/${job.file_id}`}>下载原件 · {job.filename}</a>}<details><summary><FileText size={15}/>查看识别原文</summary><div className="raw-text">{result.blocks.map(b=>b.text).join('\n')}</div></details></div></div>
        {result.items.length>0&&<div className="recognized-items"><label><input type="checkbox" checked={includeItems} onChange={e=>setIncludeItems(e.target.checked)}/> 应用识别到的 {result.items.length} 条商品明细{hasItemPhotos?'（含商品图片）':''}</label><div className="items-preview-wrap"><table className="items-preview-table"><thead><tr><th>#</th>{activeItemCols.map(([key,label])=><th key={key}>{label}</th>)}{hasItemPhotos&&<th>图片</th>}</tr></thead><tbody>{result.items.slice(0,20).map((it,index)=><tr key={index}><td>{index+1}</td>{activeItemCols.map(([key])=><td key={key} className={key==='description'?'desc-cell':''}>{String(it[key]??'')}</td>)}{hasItemPhotos&&<td>{Array.isArray(it.photos)&&it.photos.length?`${it.photos.length}张`:'-'}</td>}</tr>)}</tbody></table></div></div>}
      </div>}
    </div>
    <footer className="dialog-foot"><span>{result?`已选 ${selected.size} 个字段 · ${includeItems?result.items.length:0} 条商品`:'原件保留在工作台，便于核对'}</span><div className="button-row">{purpose==='data'&&!!result?.items.length&&includeItems&&<label className="inline-select">商品处理<select value={mode} onChange={e=>setMode(e.target.value as 'append'|'replace')}><option value="append">追加商品</option><option value="replace">替换商品明细</option></select></label>}{result?.template&&<button className="btn outline" disabled={busy} onClick={()=>submitApply(true)}><LayoutTemplate size={15}/>生成并微调版式</button>}<button className="btn primary" disabled={!result||busy} onClick={()=>submitApply(false)}>{purpose==='external'?'添加至预审资料':result?.template?'按原件生成单证':'确认并填入表单'}</button></div></footer></section></div>;
}
