// Mode-local, positive evidence only. Not a send/ownership ledger.
import { readDurable, writeDurableNow } from './durable.js';
import { finishEvidence, unresolvedFinish } from './pla-finish-evidence.js';
const NAME='pla-finish-review-evidence';
type Evidence=NonNullable<ReturnType<typeof finishEvidence>>;
type Row={evidence:Evidence, blocked:boolean};
const rows=new Map<string,Row>();
const key=(chat:string,turn:string)=>JSON.stringify([chat,turn]);
const MAX=4096;

export async function restorePlaFinishEvidence() {
  const data=await readDurable<{version:number,rows:[string,Row][]}>(NAME,{strict:true});
  if(!data)return;
  if(data.version!==1||!Array.isArray(data.rows)||data.rows.length>MAX)throw new Error('invalid_pla_finish_evidence');
  for(const [k,v] of data.rows){
    if(typeof k!=='string'||k.length>600||rows.has(k)||typeof v?.blocked!=='boolean'||!finishEvidence(v.evidence))
      throw new Error('invalid_pla_finish_evidence');
    rows.set(k,{evidence:finishEvidence(v.evidence)!,blocked:v.blocked||unresolvedFinish(v.evidence)});
  }
}
export function plaFinishEvidence(chat:string,turn:string){return rows.get(key(chat,turn))?.evidence??null;}
export function plaFinishBlocked(chat:string,turn:string){return rows.get(key(chat,turn))?.blocked===true;}
export async function observePlaFinishEvidence(chat:string,turn:string,value:unknown){
  if(value==null)return;
  const evidence=finishEvidence(value);
  if(!evidence)throw new Error('invalid_pla_finish_evidence');
  if(!evidence.noticeCount)return;  // No negative inference from zero.
  const k=key(chat,turn),old=rows.get(k);
  if(!old&&rows.size>=MAX)throw new Error('pla_finish_evidence_capacity');
  const conflicting=old?.evidence.notices.some((a:any)=>evidence.notices.some((b:any)=>
    a.call_id!==b.call_id||JSON.stringify(a.notice)!==JSON.stringify(b.notice)))??false;
  rows.set(k,{evidence,blocked:!!old?.blocked||unresolvedFinish(evidence)||conflicting});
  await writeDurableNow(NAME,{version:1,rows:[...rows]});
}
