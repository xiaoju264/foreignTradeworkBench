import type {CaseRecord,Template} from './types';
import {imageSrc} from './api';

const exampleValues:Record<string,string>={
  'item.sku':'HP-001','item.description':'Stainless steel product','item.specification':'Model A',
  'item.quantity':'500','item.unit':'PCS','item.unit_price':'3.60','item.amount':'1,800.00',
  'item.origin':'China','item.hs_code':'821599','item.carton_no':'1–25','item.packages':'25',
  'item.packing':'Carton','item.qty_per_carton':'20','item.net_weight':'140','item.gross_weight':'155',
  'item.carton_size':'50 × 40 × 25','item.cbm':'1.25','item.moq':'100',
  'total.total_quantity':'500','total.unit':'PCS','total.total_amount':'1,800.00','total.subtotal':'1,800.00',
  'total.total_packages':'25','total.total_net_weight':'140','total.total_gross_weight':'155','total.total_cbm':'1.25',
};

export function TemplateThumbnail({template,sample}:{template:Template;sample:CaseRecord}){
  // Use static, non-sensitive demo data in the actual row/column geometry.
  const rows=template.rows;
  const width=template.columns.reduce((sum,w)=>sum+w,0);
  const height=rows.reduce((sum,r)=>sum+r.height,0);
  const landscape=template.page.orientation==='landscape';
  const paperWidth=Math.max(width+48,landscape?1122:794);
  const paperHeight=Math.max(height+56,landscape?794:1122);
  const scale=Math.min(218/paperHeight,230/paperWidth);
  const value=(key?:string)=>key?exampleValues[key]||String(sample.fields[key]??''):'';
  return <div className="template-thumbnail" aria-hidden="true" style={{width:paperWidth*scale,height:paperHeight*scale}}>
    <div className="template-thumbnail-paper" style={{width:paperWidth,height:paperHeight,transform:`scale(${scale})`}}>
      <div className="template-thumbnail-grid" style={{width,gridTemplateColumns:template.columns.map(w=>w+'px').join(' '),gridTemplateRows:rows.map(r=>r.height+'px').join(' ')}}>
        {rows.flatMap((r,ri)=>r.cells.map((c,ci)=>{
          const st=c.style||{};
          const border=(side?:string)=>side?`1px solid #${side}`:st.border?`1px solid #${st.border_color||'A4B2BD'}`:'0 solid transparent';
          return <div key={ri+'-'+ci} className="template-thumbnail-cell" style={{
            gridColumn:`${c.col+1} / span ${c.span||1}`,gridRow:`${ri+1} / span ${c.row_span||1}`,
            backgroundColor:st.fill?'#'+st.fill:undefined,color:st.color?'#'+st.color:'#263746',
            textAlign:st.align||'left',fontWeight:st.bold?700:400,fontSize:(st.size||10)*1.25,
            borderTop:border(st.border_top),borderRight:border(st.border_right),borderBottom:border(st.border_bottom),borderLeft:border(st.border_left)
          }}>{c.field?(c.prefix||'')+value(c.field):c.text}</div>;
        }))}
        {template.images?.map((asset,index)=><img key={'asset-'+index} alt="" className="template-thumbnail-asset" src={imageSrc(asset)} style={{
          left:template.columns.slice(0,asset.col).reduce((a,b)=>a+b,0)+(asset.x_offset||0),
          top:template.rows.slice(0,asset.row).reduce((a,b)=>a+b.height,0)+(asset.y_offset||0),
          width:asset.width,height:asset.height,opacity:asset.opacity??1,zIndex:asset.layer==='background'?0:2,
        }}/>)}
      </div>
    </div>
  </div>;
}
