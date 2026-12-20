import type {Bootstrap,CaseRecord,Cell,Item,Template} from './types';

export type FormField={key:string;label:string;english:string;numeric?:boolean;bound?:boolean};
const internalItemKeys=new Set(['photos','translations','description_parts','row_number','amount','photo']);
const itemBasics=['sku','specification','description','quantity','unit','unit_price','hs_code','origin','packages','net_weight','gross_weight','cbm'];
export const packingKeys=new Set(['packages','net_weight','gross_weight','cbm','carton_no','packing','qty_per_carton','carton_size']);
export const computedFieldFallback=['item.row_number','item.amount','item.photo','total.total_quantity','total.total_packages','total.total_net_weight','total.total_gross_weight','total.total_cbm','total.subtotal','total.total_amount','total.unit'];
const numericFieldFallback=['quantity','unit_price','packages','net_weight','gross_weight','cbm','qty_per_carton','moq'];

export function templateBindings(template:Template):Map<string,string>{
  const result=new Map<string,string>();
  template.rows.forEach((row,ri)=>row.cells.forEach(cell=>{
    if(!cell.field||result.has(cell.field))return;
    const previous=row.cells.find(c=>!c.field&&c.col+c.span===cell.col&&c.text.trim());
    const heading=template.rows[ri-1]?.cells.find(c=>!c.field&&c.col<=cell.col&&c.col+c.span>cell.col&&c.text.trim());
    const label=template.field_labels?.[cell.field]||cell.text||cell.prefix||(cell.field.startsWith('item.')?heading?.text:previous?.text)||cell.field.replace(/^item\./,'');
    result.set(cell.field,label);
  }));
  return result;
}

export function productFieldCatalog(bootstrap:Bootstrap,template:Template,record:CaseRecord,all:boolean):FormField[]{
  const numericFields=bootstrap.numeric_item_fields??numericFieldFallback;
  const known=new Map(bootstrap.item_fields.map(([key,label,english])=>[key,{key,label,english:english||key,numeric:numericFields.includes(key)}]));
  const bindings=templateBindings(template);
  const bound=new Map([...bindings].filter(([key])=>key.startsWith('item.')&&!internalItemKeys.has(key.slice(5))).map(([key,label])=>[key.slice(5),label]));
  const saved=Object.keys(record.custom_item_fields||{});
  const encountered=record.items.flatMap(item=>Object.keys(item).filter(k=>!known.has(k)&&!internalItemKeys.has(k)&&!k.startsWith('_')));
  const keys=new Set([...itemBasics,...bound.keys(),...saved,...encountered,...(all?[...known.keys()]:[])]);
  return [...keys].filter(key=>!internalItemKeys.has(key)).map(key=>{
    const basic=known.get(key);
    const templateLabel=template.field_labels?.['item.'+key];
    const label=record.custom_item_fields?.[key]||(templateLabel&&/[\u3400-\u9fff]/u.test(templateLabel)?templateLabel:undefined)||basic?.label||bound.get(key)||key;
    return {key,label,english:templateLabel&&!/[\u3400-\u9fff]/u.test(templateLabel)?templateLabel:basic?.english||bound.get(key)||record.custom_item_fields?.[key]||key.replace(/^custom_/,''),numeric:basic?.numeric??false,bound:bound.has(key)};
  });
}

export function newCustomKey(label:string):string{
  return 'custom_'+label.normalize('NFKC').trim().toLowerCase().replace(/[^\p{L}\p{N}]+/gu,'_').replace(/^_+|_+$/g,'').slice(0,60);
}

export function appendProductColumn(template:Template,field:FormField):Template{
  if(template.columns.length>=40)throw new Error('模板最多支持 40 列，请先调整现有列。');
  if([...templateBindings(template).keys()].includes('item.'+field.key))throw new Error('该商品字段已经存在于模板中。');
  const detailIndex=template.rows.findIndex(row=>row.repeat);
  if(detailIndex<0)throw new Error('请先在模板编辑器中设置商品重复行。');
  const next=structuredClone(template);
  const col=next.columns.length;
  next.columns.push(field.numeric?100:130);
  const blank=(style:Cell['style']={}):Cell=>({col,span:1,row_span:1,text:'',style});
  next.rows.forEach((row,index)=>{
    const last=row.cells.filter(c=>c.col+c.span===col).at(-1);
    if(row.repeat){
      const cell:Cell={...blank({...last?.style,align:field.numeric?'right':'left'}),field:'item.'+field.key};
      if(field.key==='amount')cell.number_format='0.00';
      row.cells.push(cell);
    }else if(index===detailIndex-1){
      row.cells.push({...blank({...last?.style,bold:true,align:'center'}),text:field.english,translations:field.label!==field.english?{zh:field.label,'en-zh':field.english+'\n'+field.label}:undefined});
    }else if(last&&(last.row_span||1)===1){
      last.span+=1;
    }else{
      row.cells.push(blank());
    }
  });
  next.field_labels={...next.field_labels,['item.'+field.key]:field.label};
  if(next.builtin)next.name=next.name+' · 扩展';
  return next;
}

function normalize(value:string){return value.normalize('NFKC').toLowerCase().replace(/[\s.：:#()（）/\-]+/g,'');}

export function parseProductTable(text:string,fields:FormField[]):{items:Item[];customFields:Record<string,string>}{
  const lines=text.replace(/^[\r\n]+|[\r\n]+$/g,'').split(/\r?\n/).filter(line=>line.trim());
  if(!lines.length)return {items:[],customFields:{}};
  const aliases=new Map<string,string>();
  fields.forEach(field=>[field.key,field.label,field.english].forEach(value=>aliases.set(normalize(value),field.key)));
  Object.entries({'货号':'sku','品名':'description','商品名称':'description','商品描述':'description','description':'description','qty':'quantity','quantity':'quantity','件数':'packages','箱数':'packages','净重':'net_weight','毛重':'gross_weight','体积':'cbm','原产国':'origin','hs code':'hs_code','规格':'specification','原始金额':'amount','金额':'amount','amount':'amount'}).forEach(([label,key])=>aliases.set(normalize(label),key));
  const titles=lines[0].split('\t');
  const first=titles.map(value=>aliases.get(normalize(value)));
  const header=first.filter(Boolean).length>=2||(lines.length>1&&titles.length>1&&first.some(key=>key==='description'||key==='sku'));
  const customFields:Record<string,string>={};
  const columns=header?first.map((key,i)=>{
    if(key||!titles[i].trim())return key;
    const custom=newCustomKey(titles[i]);
    if(custom==='custom_')return undefined;
    customFields[custom]=titles[i].trim();
    return custom;
  }):['sku','description','quantity','unit','unit_price','packages','net_weight','gross_weight','cbm','origin','hs_code','specification','carton_no','packing','qty_per_carton','carton_size'];
  const items=lines.slice(header?1:0).map(line=>{
    const values=line.split('\t');
    return Object.fromEntries(columns.flatMap((key,i)=>key?[[key,values[i]??'']]:[]));
  }).filter(item=>Object.values(item).some(value=>String(value).trim()));
  return {items,customFields};
}
