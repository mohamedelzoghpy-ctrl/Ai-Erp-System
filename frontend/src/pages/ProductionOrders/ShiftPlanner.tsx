import { useState } from "react";
import { api } from "../../api";
import { useAction, useFetch } from "../../hooks";
import type { ProductionLine } from "../../types";
import { Alert } from "../../ui";
import "./ShiftPlanner.css";

type Shift = { name: string; start: string; end: string };
type Slot = { operation: string; resource: string; shift: string; start: string; end: string; minutes: number };
type Booking = Slot & { code: string; order_id: number };
type Plan = {
  revision: string;
  timezone: string;
  proposed: { id: number; code: string; priority: number; line?: string; quantity: string; slots: Slot[] }[];
  skipped: { code: string; reason: string }[];
};

const base = "/production-orders/planning/";
const days = ["الإثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"];
const nextDay = () => {
  const day = new Date();
  day.setDate(day.getDate() + 1);
  return [day.getFullYear(), String(day.getMonth()+1).padStart(2,"0"), String(day.getDate()).padStart(2,"0")].join("-");
};

export function SlotTable({ slots }: { slots: Booking[] }) {
  return <div className="table-wrap"><table>
    <thead><tr>{["الأمر","الماكينة أو الخط","العملية","الوردية","البداية","النهاية","دقائق"].map(title =>
      <th key={title}>{title}</th>)}</tr></thead>
    <tbody>{slots.map((s,i) => <tr key={s.order_id + "-" + i}>
      <td dir="ltr">{s.code}</td><td>{s.resource}</td><td>{s.operation}</td><td>{s.shift}</td>
      <td dir="ltr">{s.start.slice(0,16).replace("T"," ")}</td>
      <td dir="ltr">{s.end.slice(0,16).replace("T"," ")}</td><td>{s.minutes}</td>
    </tr>)}</tbody>
  </table></div>;
}

export function ShiftPlanner({ lines, from, refreshKey, onApplied }: {
  lines: ProductionLine[]; from: string; refreshKey: number; onApplied: (day: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [start, setStart] = useState(nextDay);
  const [length, setLength] = useState("7");
  const [weekdays, setWeekdays] = useState([0,1,2,3,5,6]);
  const [lineIds, setLineIds] = useState<number[]>([]);
  const [shifts, setShifts] = useState<Shift[]>([
    {name:"صباحية",start:"08:00",end:"16:00"}, {name:"مسائية",start:"16:00",end:"00:00"}
  ]);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [message, setMessage] = useState("");
  const {busy, error, run, setError} = useAction();
  const week = useFetch(() => api.get<Booking[]>(base+"week?start="+from), "planned-"+from+"-"+refreshKey);
  function reset() {
    setPlan(null);
    setMessage("");
    setError(null);
  }
  function toggle(list: number[], id: number) {
    return list.includes(id) ? list.filter(x => x!==id) : [...list,id];
  }
  function submit(apply: boolean) {
    if (busy || (apply && !plan?.proposed.length)) return;
    const request = { start, days:Number(length), weekdays, shifts, line_ids:lineIds };
    setMessage("");
    void run(async () => {
      if (apply && plan) {
        const revision = plan.revision;
        setPlan(null);
        const saved = await api.post<Plan>(base+"apply", {...request,revision});
        setMessage("تم اعتماد الجدولة لعدد " + saved.proposed.length + " من أوامر الإنتاج");
        onApplied(saved.proposed.map(p=>p.slots[0].start.slice(0,10)).sort()[0]);
        setOpen(false);
      } else {
        setPlan(null);
        setPlan(await api.post<Plan>(base+"preview",request));
      }
    });
  }
  return <section className="card card-pad auto-plan">
    <div className="plan-bar"><strong>الماكينات والورديات</strong>
      <button className="btn btn-primary btn-sm" disabled={busy} aria-expanded={open}
        onClick={() => {reset();setOpen(!open);}}>{open ? "إغلاق الإعدادات" : "جدولة تلقائية"}</button>
    </div>
    {message && <Alert kind="info">{message}</Alert>}
    {week.error && <Alert kind="error">{week.error}</Alert>}
    {!!week.data?.length && <details open><summary>فترات التشغيل المعتمدة لهذا الأسبوع ({week.data.length})</summary>
      <SlotTable slots={week.data}/></details>}
    {open && <>
      <p>للمسودات غير المجدولة فقط، حسب الأولوية ثم ترتيب الإنشاء. تُحجز الماكينة المحددة في كل مرحلة، ولا يبدأ التنفيذ أو صرف الخامات عند الاعتماد.</p>
      <fieldset disabled={busy} onChange={reset}>
        <div className="plan-bar">
          <label>بداية التخطيط <input type="date" value={start} onChange={e=>setStart(e.target.value)}/></label>
          <label>عدد الأيام <input type="number" min={1} max={90} value={length} onChange={e=>setLength(e.target.value)}/></label>
        </div>
        <div className="plan-bar">{[5,6,0,1,2,3,4].map(i=><label key={i}>
          <input type="checkbox" checked={weekdays.includes(i)} onChange={()=>setWeekdays(toggle(weekdays,i))}/> {days[i]}
        </label>)}</div>
        <p>أوقات الورديات بتوقيت المصنع. انتهاء الوردية قبل ساعة بدايتها يعني أنها تنتهي في اليوم التالي.</p>
        {shifts.map((shift,i)=><div className="plan-bar" key={i}>
          {(["name","start","end"] as const).map((key,j)=><label key={key}>
            {["اسم الوردية","من","إلى"][j]} <input type={j?"time":"text"} value={shift[key]} maxLength={50}
              onChange={e=>setShifts(shifts.map((s,n)=>n===i?{...s,[key]:e.target.value}:s))}/>
          </label>)}
          <button className="btn btn-sm" disabled={shifts.length===1} onClick={()=>{reset();setShifts(shifts.filter((_,n)=>n!==i));}}>حذف الوردية</button>
        </div>)}
        <button className="btn btn-sm" disabled={shifts.length>=6} onClick={()=>{reset();setShifts([...shifts,{name:"وردية "+(shifts.length+1),start:"00:00",end:"08:00"}]);}}>+ إضافة وردية</button>
        <p>للأوامر بلا مراحل أو خط محدد، اختر الخطوط المتوافقة فقط. يختار النظام الخط الذي ينتهي أولًا.</p>
        <div className="plan-bar">{lines.filter(l=>l.is_active).map(l=><label key={l.id}>
          <input type="checkbox" disabled={!l.capacity_per_hour} checked={lineIds.includes(l.id)} onChange={()=>setLineIds(toggle(lineIds,l.id))}/>
          {" "}{l.name} · {l.capacity_per_hour ? l.capacity_per_hour+" وحدة/ساعة" : "السعة غير محددة"}
        </label>)}</div>
        {!lines.some(l=>l.is_active && l.capacity_per_hour) && <p>لا يوجد خط نشط بسعة محددة. يمكن جدولة المراحل المرتبطة بماكينات لها زمن تشغيل.</p>}
        <button className="btn btn-primary" disabled={!start || !weekdays.length || !Number.isInteger(+length) || +length<1 || +length>90 || shifts.some(s=>!s.name.trim() || !s.start || !s.end)}
          onClick={()=>submit(false)}>معاينة الخطة</button>
      </fieldset>
      {busy && <p role="status">جارٍ معالجة الخطة…</p>}
      {error && <Alert kind="error">{error}</Alert>}
      {plan && <div aria-live="polite">
        <h3>معاينة · {plan.proposed.length} أوامر قابلة للجدولة · {plan.timezone}</h3>
        {!plan.proposed.length && !plan.skipped.length && <p>لا توجد مسودات غير مجدولة ضمن صلاحياتك.</p>}
        {plan.skipped.map(p=><p key={p.code}><bdi>{p.code}</bdi> · {p.reason}</p>)}
        {plan.proposed.map(p=><div key={p.id}>
          <p><bdi>{p.code}</bdi> · الكمية {Number(p.quantity)} · الأولوية {p.priority}{p.line && " · "+p.line}</p>
          <SlotTable slots={p.slots.map(s=>({...s,code:p.code,order_id:p.id}))}/>
        </div>)}
        {!!plan.proposed.length && <button className="btn btn-primary" disabled={busy} onClick={()=>submit(true)}>اعتماد الجدولة</button>}
      </div>}
    </>}
  </section>;
}
