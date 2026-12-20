import {api,json,imageSrc} from './api';
import {useEffect,useRef,useState} from 'react';
import {Bold,Italic,List,ImagePlus,X} from 'lucide-react';
import type {Item,Photo,RichPart} from './types';

function serialize(root:HTMLElement):RichPart[]{
  const parts:RichPart[]=[];
  function add(text:string,bold:boolean,italic:boolean,color?:string,size?:number){
    if(!text)return;
    const previous=parts.at(-1);
    if(previous&&!!previous.bold===bold&&!!previous.italic===italic&&previous.color===color&&previous.size===size)previous.text+=text;
    else parts.push({text,bold,italic,color,size});
  }
  function visit(node:Node,bold=false,italic=false,color?:string,size?:number){
    if(node.nodeType===Node.TEXT_NODE){add(node.textContent||'',bold,italic,color,size);return;}
    if(!(node instanceof HTMLElement))return;
    const tag=node.tagName;
    const rgb=node.style.color.match(/\d+/g);
    const localColor=rgb&&rgb.length>=3?rgb.slice(0,3).map(x=>Number(x).toString(16).padStart(2,'0')).join('').toUpperCase():color;
    const localSize=node.style.fontSize.endsWith('pt')?Number.parseFloat(node.style.fontSize):size;
    if(tag==='BR'){add('\n',bold,italic,localColor,localSize);return;}
    if(['DIV','P','LI'].includes(tag)&&parts.length&&!parts.at(-1)?.text.endsWith('\n'))add('\n',bold,italic,localColor,localSize);
    if(tag==='LI')add('• ',bold,italic,localColor,localSize);
    for(const child of node.childNodes)visit(child,bold||['B','STRONG'].includes(tag)||node.style.fontWeight==='bold',italic||['I','EM'].includes(tag)||node.style.fontStyle==='italic',localColor,localSize);
  }
  for(const node of root.childNodes)visit(node);
  return parts;
}

export function ProductDescription({item,language,languages,onChange}:{item:Item;language:string;languages:Record<string,string>;onChange:(item:Item)=>void}){
  const [editingLanguage,setEditingLanguage]=useState(language==='en-zh'?'en':language);
  const [error,setError]=useState('');
  const editor=useRef<HTMLDivElement>(null);
  useEffect(()=>{setEditingLanguage(language==='en-zh'?'en':language);},[language]);
  useEffect(()=>{
    if(!editor.current)return;
    const parts=item.description_parts?.[editingLanguage]||[{text:item.translations?.description?.[editingLanguage]??(editingLanguage==='en'?String(item.description??''):'')}];
    const normalize=(runs:RichPart[])=>runs.filter(p=>p.text).map(p=>({text:p.text,bold:!!p.bold,italic:!!p.italic,color:p.color,size:p.size}));
    if(JSON.stringify(normalize(serialize(editor.current)))===JSON.stringify(normalize(parts)))return;
    editor.current.replaceChildren(...parts.map(part=>{const span=document.createElement('span');span.textContent=part.text;span.style.fontWeight=part.bold?'bold':'normal';span.style.fontStyle=part.italic?'italic':'normal';if(part.color)span.style.color='#'+part.color;if(part.size)span.style.fontSize=part.size+'pt';return span;}));
  },[editingLanguage,item.description_parts,item.translations,item.description]); // Preserve the live selection while the case autosaves.
  function save(){
    if(!editor.current)return;
    const parts=serialize(editor.current), value=parts.map(p=>p.text).join('');
    onChange({...item,description:editingLanguage==='en'?value:item.description||value,translations:{...item.translations,description:{...item.translations?.description,[editingLanguage]:value}},description_parts:{...item.description_parts,[editingLanguage]:parts}});
  }
  function format(command:string){editor.current?.focus();document.execCommand(command,false);save();}
  async function photos(files:File[]){
    try{
      setError('');const result:Photo[]=[...(item.photos||[])];
      for(const file of files.slice(0,Math.max(0,3-result.length))){
        if(!file.type.startsWith('image/'))continue;
        const url=URL.createObjectURL(file);
        try{
          const img=new Image();img.src=url;await img.decode();
          const ratio=Math.min(1,800/Math.max(img.width,img.height));
          const canvas=document.createElement('canvas');canvas.width=Math.max(1,Math.round(img.width*ratio));canvas.height=Math.max(1,Math.round(img.height*ratio));
          canvas.getContext('2d')?.drawImage(img,0,0,canvas.width,canvas.height);
          result.push(await api<Photo>('/assets',json('POST',{width:canvas.width,height:canvas.height,data:canvas.toDataURL('image/png').split(',')[1]})));
        }finally{URL.revokeObjectURL(url);}
      }
      onChange({...item,photos:result});
    }catch{setError('图片读取失败，请选择 JPG 或 PNG 文件。');}
  }
  return <div className="description-editor wide">
    <div className="description-heading"><strong>商品图文描述</strong><select aria-label="描述语言" value={editingLanguage} onChange={e=>setEditingLanguage(e.target.value)}>{Object.entries(languages).filter(([k])=>k!=='en-zh').map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></div>
    <div className="rich-toolbar"><button type="button" className="icon-btn" title="加粗" onMouseDown={e=>e.preventDefault()} onClick={()=>format('bold')}><Bold size={15}/></button><button type="button" className="icon-btn" title="斜体" onMouseDown={e=>e.preventDefault()} onClick={()=>format('italic')}><Italic size={15}/></button><button type="button" className="icon-btn" title="项目列表" onMouseDown={e=>e.preventDefault()} onClick={()=>format('insertUnorderedList')}><List size={15}/></button></div>
    <div className="rich-content" ref={editor} dir={editingLanguage==='ar'?'rtl':'auto'} role="textbox" aria-label="商品描述" contentEditable suppressContentEditableWarning onInput={save} onDrop={e=>{const files=Array.from(e.dataTransfer.files);if(files.length){e.preventDefault();void photos(files);}}} onPaste={e=>{const files=Array.from(e.clipboardData.files);e.preventDefault();if(files.length)void photos(files);else{document.execCommand('insertText',false,e.clipboardData.getData('text/plain'));save();}}}/>
    <div className="photos-list">{item.photos?.map((p,i)=><div className="photo-thumb" key={i}><img src={imageSrc(p)} alt={'商品图片 '+(i+1)}/><button type="button" className="icon-btn" title="删除图片" onClick={()=>onChange({...item,photos:item.photos?.filter((_,n)=>n!==i)})}><X size={13}/></button></div>)}{(item.photos?.length||0)<3&&<label className="btn small photo-upload"><ImagePlus size={16}/>添加图片<input type="file" multiple hidden accept="image/*" onChange={e=>{void photos(Array.from(e.target.files||[]));e.target.value='';}}/></label>}</div>
    <small className="muted">最多 3 张图片 · 支持粘贴、拖放</small>{error&&<p className="warning-text">{error}</p>}
  </div>;
}
