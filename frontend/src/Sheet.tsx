import {imageSrc} from './api';
import {useEffect,useRef,useState} from 'react';
import type {Cell,Rendered,Template} from './types';

type Props={sheet:Rendered|Template;zoom?:number;editor?:boolean;selected?:[number,number];onSelect?:(row:number,cell:number)=>void};
export function Sheet({sheet,zoom=1,editor=false,selected,onSelect}:Props){
  const container=useRef<HTMLDivElement>(null);
  const [available,setAvailable]=useState(700);
  useEffect(()=>{if(!container.current)return;const observer=new ResizeObserver(entries=>setAvailable(entries[0].contentRect.width));observer.observe(container.current);return()=>observer.disconnect();},[]);
  const rowOffsets:number[]=[];const displayRows=sheet.rows.flatMap((r,i)=>{rowOffsets[i]=i?rowOffsets[i-1]+(editor?(sheet.rows[i-1].min_repeat||1):1):0;return Array.from({length:editor?(r.min_repeat||1):1},(_,repeat)=>({row:r,original:i,repeat}));});
  const rtl='language' in sheet&&sheet.language==='ar';
  const images=sheet.images?.map(a=>({...a,row:editor?rowOffsets[a.row]??a.row:a.row}));
  const width=sheet.columns.reduce((a,b)=>a+b,0), height=displayRows.reduce((a,b)=>a+b.row.height,0);
  const pageWidth=sheet.page.orientation==='landscape'?1122:794;
  const fullWidth=sheet.visual_layout?width:editor?width+24:Math.max(width+56,pageWidth), fullHeight=sheet.visual_layout?height:editor?height+24:Math.max(height+70,sheet.page.orientation==='landscape'?794:1122);
  const scale=editor?Math.max(.55,Math.min(1,(available-14)/fullWidth)):Math.max(.2,Math.min(1,(available-16)/fullWidth))*zoom;
  const yAt=(ri:number)=>displayRows.slice(0,ri).reduce((sum,r)=>sum+r.row.height,0);
  const xAt=(ci:number)=>sheet.columns.slice(0,ci).reduce((sum,w)=>sum+w,0);
  function style(c:Cell,ri:number){const s=c.style||{};const artwork=c.artwork_field&&images?.some(a=>a.source_artwork&&yAt(ri)>=yAt(a.row)-1&&yAt(ri)<yAt(a.row)+a.height-1);const side=(color?:string,lineStyle?:string)=>{if(color){const css=lineStyle==='medium'||lineStyle==='thick'?'2px solid':lineStyle==='double'?'3px double':lineStyle==='dashed'?'1px dashed':lineStyle==='dotted'?'1px dotted':'1px solid';return `${css} #${color}`;}return !artwork&&s.border?`1px solid #${s.border_color||'A4B2BD'}`:editor&&displayRows[ri].row.repeat?'1px dashed #24998b':'0px solid transparent';};return {fontFamily:s.font||'Arial',fontSize:Math.max(9,(s.size||10)*1.22),fontWeight:s.bold?700:400,fontStyle:s.italic?'italic':'normal',color:s.color?`#${s.color}`:undefined,background:artwork&&!c.artwork_cover?'transparent':s.fill?`#${s.fill}`:undefined,textAlign:rtl&&(!s.align||s.align==='left')?'right':s.align||'left',justifyContent:s.align==='center'?'center':s.align==='right'?'flex-end':'flex-start',alignItems:s.valign==='top'?'flex-start':s.valign==='bottom'?'flex-end':'center',whiteSpace:s.wrap===false?'nowrap':'pre-wrap',borderTop:side(s.border_top,s.border_top_style),borderBottom:side(s.border_bottom,s.border_bottom_style),borderLeft:side(s.border_left,s.border_left_style),borderRight:side(s.border_right,s.border_right_style),zIndex:c.artwork_field?2:undefined} as const;}
  return <div className={`sheet-scroll ${editor?'editor-sheet':''}`} ref={container}>
    <div className="sheet-sizer" style={{width:fullWidth*scale,height:fullHeight*scale}}>
      <div className="paper" style={{width:fullWidth,height:fullHeight,transform:`scale(${scale})`,padding:sheet.visual_layout?0:editor?12:28}}>
        <div className="sheet-grid" style={{width,height,direction:rtl?'rtl':'ltr',gridTemplateColumns:sheet.columns.map(x=>`${x}px`).join(' '),gridTemplateRows:displayRows.map(x=>`${x.row.height}px`).join(' ')}}>
          {displayRows.flatMap(({row:r,original,repeat},ri)=>r.cells.map((c,ci)=><div key={`${ri}-${ci}`} tabIndex={editor?0:undefined} role={editor?'button':undefined} onClick={()=>onSelect?.(original,ci)} onKeyDown={e=>{if(e.key==='Enter')onSelect?.(original,ci);}} className={`sheet-cell ${editor?'editable-cell':''} ${c.artwork_field?'artwork-field':''} ${r.repeat?'repeat-cell':''} ${selected?.[0]===original&&selected?.[1]===ci?'selected-cell':''}`} style={{gridColumn:`${c.col+1} / span ${c.span||1}`,gridRow:`${ri+1} / span ${c.row_span||1}`,...style(c,ri)}}><span>{editor&&c.field?(repeat?'':('field_labels' in sheet&&sheet.field_labels?.[c.field]||`${c.prefix||''}{${c.field}}`)):c.rich_text?c.rich_text.map((part,i)=><span key={i} style={{fontWeight:part.bold?700:400,fontStyle:part.italic?'italic':'normal',color:part.color?`#${part.color}`:undefined,fontSize:part.size?part.size*1.22:undefined}}>{part.text}</span>):c.display??c.text}</span></div>))}
          {images?.map((image,index)=><img key={index} alt="模板图片" className="sheet-image" src={imageSrc(image)} style={{left:rtl?width-xAt(image.col)-image.width-(image.x_offset||0):xAt(image.col)+(image.x_offset||0),top:yAt(image.row)+(image.y_offset||0),width:image.width,height:image.height,zIndex:image.source_artwork?0:image.layer==='background'?1:3,opacity:image.opacity??1}}/>)}
        </div>
      </div>
    </div>
  </div>;
}
