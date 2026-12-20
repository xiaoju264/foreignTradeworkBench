export async function api<T>(path:string, options:RequestInit={}):Promise<T>{
  const response=await fetch(`/api${path}`,{...options,headers:{...(options.body instanceof FormData?{}:{'Content-Type':'application/json'}),...options.headers}});
  if(!response.ok){let detail=response.statusText;try{detail=(await response.json()).detail||detail;}catch{/* use status */}throw new Error(typeof detail==='string'?detail:JSON.stringify(detail));}
  return response.json() as Promise<T>;
}
export function json(method:string,data:unknown):RequestInit{return {method,body:JSON.stringify(data)};}
export async function download(body:unknown){return downloadFile('/api/exports',body);}
export async function downloadFile(path:string,body:unknown){
  const response=await fetch(path,{...json('POST',body),headers:{'Content-Type':'application/json'}});
  if(!response.ok){const data=await response.json();throw new Error(data.detail||'导出失败');}
  if(response.headers.get('content-type')?.includes('application/json')){const data=await response.json();const link=document.createElement('a');link.href=data.download_url;link.download=data.filename;link.rel='noreferrer';link.click();return;}
  const match=response.headers.get('content-disposition')?.match(/filename\*=UTF-8''([^;]+)/i);
  const url=URL.createObjectURL(await response.blob());
  const link=document.createElement('a');link.href=url;link.download=match?decodeURIComponent(match[1]):'documents.xlsx';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}

export function imageSrc(image:{data?:string;asset_id?:string}){return image.asset_id?'/api/assets/'+image.asset_id:'data:image/png;base64,'+(image.data||'');}
