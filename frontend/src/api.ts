export type Profile={id:number;name:string;enrollment:string;role:'admin'|'student';enrolled:boolean};
export type Session={id:number;title:string;opened_at:string;closed_at:string|null};
export type RecordRow={session_id:number;title:string;marked_at:string};
export type Overview={active:Session|null;records:RecordRow[]};
export type AdminRecord={student:string;enrollment:string;marked_at:string};
type Tokens={access_token:string;refresh_token:string};
let tokens:Tokens|null=null;
let refreshing:Promise<void>|null=null;
let epoch=0;
export function clear(){epoch++;tokens=null;refreshing=null;}
async function send(path:string,init:RequestInit={},token?:string){
 const headers=new Headers(init.headers); if(token)headers.set('Authorization',`Bearer ${token}`);
 if(init.body && !(init.body instanceof FormData))headers.set('Content-Type','application/json');
 return fetch(`/api/v1${path}`,{...init,headers,credentials:'omit',cache:'no-store'});
}
async function decode<T>(r:Response):Promise<T>{const data=await r.json().catch(()=>({}));if(!r.ok)throw Error(typeof data.error==='string'?data.error:typeof data.detail==='string'?data.detail:r.status===422?'Check the supplied fields.':`Request failed (${r.status}).`);return data as T;}
export async function login(enrollment:string,password:string){clear();tokens=await decode<Tokens>(await send('/auth/login',{method:'POST',body:JSON.stringify({enrollment,password})}));}
export async function logout(){const old=tokens;clear();if(old)await decode(await send('/auth/logout',{method:'POST',body:JSON.stringify({refresh_token:old.refresh_token})}));}
export async function register(data:object){return decode<Profile>(await send('/auth/register',{method:'POST',body:JSON.stringify(data)}));}
export async function api<T>(path:string,init:RequestInit={}):Promise<T>{
 if(!tokens)throw Error('Sign in required.'); const generation=epoch;const used=tokens.access_token;
 let response=await send(path,init,used);
 if(response.status===401 && tokens && epoch===generation){
  if(tokens.access_token===used){if(!refreshing){const refresh=tokens.refresh_token;refreshing=(async()=>{try{const next=await decode<Tokens>(await send('/auth/refresh',{method:'POST',body:JSON.stringify({refresh_token:refresh})}));if(epoch===generation)tokens=next;}catch(e){if(epoch===generation){clear();window.dispatchEvent(new Event('auth-expired'));}throw e;}finally{if(epoch===generation)refreshing=null;}})();}await refreshing;}
  if(tokens && epoch===generation)response=await send(path,init,tokens.access_token);
 }
 if(epoch!==generation)throw Error('Session ended.');return decode<T>(response);
}
