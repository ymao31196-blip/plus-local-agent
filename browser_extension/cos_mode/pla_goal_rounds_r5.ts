/** Durable, receipt-based PLA round budget. One reservation per activation.
 * A reservation is not a completed round; ambiguous native delivery stays
 * blocked rather than being guessed successful or silently retried.
 */
import { z } from 'zod';
import { readDurable, writeDurableNow } from './durable.js';

const STATE='pla-goal-rounds';
const rowSchema=z.object({
  conversationId:z.string().min(8).max(256),runKey:z.string().regex(/^[a-f0-9]{64}$/),
  confirmed:z.number().int().nonnegative(),lastToken:z.string().max(256).optional(),
  reservation:z.object({token:z.string().min(1).max(256),clientId:z.string().max(100),at:z.number().int().positive()}).strict().optional()
}).strict();
type Row=z.infer<typeof rowSchema>;
const snapshotSchema=z.object({version:z.literal(1),rows:z.array(rowSchema).max(1000)}).strict();
let rows=new Map<string,Row>(),serial:Promise<unknown>=Promise.resolve(),healthy=false;
const key=(conversationId:string,runKey:string)=>conversationId+'|'+runKey;
export async function restorePlaGoalRounds(){
  const raw=await readDurable<unknown>(STATE,{strict:true});
  const parsed=raw===null?{success:true as const,data:{version:1,rows:[] as Row[]}}:snapshotSchema.safeParse(raw);
  if(!parsed.success)throw Error('invalid_pla_goal_round_ledger');
  const next=new Map(parsed.data.rows.map(row=>[key(row.conversationId,row.runKey),row]));
  if(next.size!==parsed.data.rows.length)throw Error('duplicate_pla_goal_round_ledger');
  rows=next;healthy=true;
}
function transact<T>(work:()=>Promise<T>):Promise<T>{
  const next=serial.then(work,work);serial=next.catch(()=>undefined);return next;
}
async function publish(row:Row){
  const next=new Map(rows);next.set(key(row.conversationId,row.runKey),row);
  if(next.size>1000)throw Error('pla_round_ledger_capacity');
  await writeDurableNow(STATE,{version:1,rows:[...next.values()]});rows=next;
}
export function plaRoundStatus(conversationId:string,runKey:string,limit:number|null){
  const row=rows.get(key(conversationId,runKey)),confirmed=row?.confirmed??0;
  return {confirmed,limit,blocked:!healthy?'ledger':row?.reservation?'receipt':limit!==null&&confirmed>=limit?'limit':null};
}
export function reservePlaRound(conversationId:string,runKey:string,token:string,clientId:string,limit:number|null){
  return transact(async()=>{
    const old=rows.get(key(conversationId,runKey)),status=plaRoundStatus(conversationId,runKey,limit);
    if(status.blocked||!token||token.length>256||old?.lastToken===token)return false;
    await publish({conversationId,runKey,confirmed:old?.confirmed??0,lastToken:old?.lastToken,reservation:{token,clientId,at:Date.now()}});
    return true;
  });
}
export function releasePlaRound(conversationId:string,token:string,clientId:string){
  return transact(async()=>{
    const row=[...rows.values()].find(r=>r.conversationId===conversationId&&r.reservation?.token===token&&r.reservation.clientId===clientId);
    if(!row)return false;
    const {reservation:_,...remaining}=row;await publish(remaining);return true;
  });
}
export function confirmPlaRound(conversationId:string,token:string,clientId:string){
  return transact(async()=>{
    const row=[...rows.values()].find(r=>r.conversationId===conversationId&&r.reservation?.token===token&&r.reservation.clientId===clientId);
    // A replay of an already durable confirmation has no effect.
    if(!row)return false;
    const {reservation:_,...remaining}=row;
    await publish({...remaining,confirmed:row.confirmed+1,lastToken:token});return true;
  });
}
